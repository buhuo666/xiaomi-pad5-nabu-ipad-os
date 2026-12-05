"""Host resource progress and a read-only viewer, including older active downloads."""
import argparse
import os
from collections import deque
import json
from pathlib import Path
import sys
import time

LABELS = {
    'starting': '准备资源', 'downloading': '下载 IPSW', 'assembling': '合并下载分块',
    'verify-zip': '校验 IPSW / ZIP CRC', 'extract-OS': '提取 OS.dmg',
    'extract-SystemOS': '提取 SystemOS', 'unpack-OS': '解包 OS APFS',
    'verify-20F66-OS.apfs': '校验 OS APFS',
    'verify-20F66-SystemOS.apfs': '校验 SystemOS APFS',
    'extracting': '解包 / 校验系统', 'ready': '资源就绪', 'failed': '资源准备失败',
}


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def size(path):
    try:
        return Path(path).stat().st_size
    except FileNotFoundError:
        return 0


def snapshot(root, state=None):
    root = Path(root)
    state = state if state is not None else read_json(root/'resources.json') or {'status': 'starting'}
    status = state['status']
    if status in ('ready', 'failed'):
        return dict(phase=status, done=1 if status == 'ready' else 0,
                    total=1 if status == 'ready' else None, detail=state.get('error', ''))
    report = read_json(root/'resource-progress.json')
    if report:
        return report
    # An already-running r4 worker cannot load new code. Observe its output files only.
    cfg = read_json(root/'configs/firmware.json')
    if status == 'downloading' and cfg:
        original = root/cfg['directory']/'original'
        name = cfg['url'].rsplit('/', 1)[-1]
        total = cfg['total_bytes']
        if (original/name).exists():
            return dict(phase='downloading', done=total, total=total, detail='下载已完成，等待解包')
        assembling = original/(name+'.assembling')
        if assembling.exists():
            done = size(assembling)
            if done >= total:
                return dict(phase='verify-zip', done=0, total=None,
                            detail='旧任务未记录逐字节校验进度')
            return dict(phase='assembling', done=done, total=total)
        chunks = original/(name+'.chunks')
        plan = read_json(chunks/'plan.json')
        done = 0
        if plan:
            done = plan.get('prefix_bytes', 0)
            done += sum(min(size(chunks/f'{start:012d}.part'), end-start+1)
                        for start, end in plan['ranges'])
        return dict(phase='downloading', done=min(done, total), total=total)
    if status == 'extracting':
        return dict(phase=status, done=0, total=None, detail='旧任务未记录逐字节解包进度')
    return dict(phase=status, done=0, total=None)


def human_size(value):
    return f'{value/1024**3:.2f} GiB' if value >= 1024**3 else f'{value/1024**2:.2f} MiB'


def duration(seconds):
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return f'{hours:02d}:{minutes:02d}:{seconds:02d}'


class Display:
    def __init__(self):
        self.key = None
        self.samples = deque()
        self.started = 0

    def line(self, report, now=None):
        now = time.monotonic() if now is None else now
        phase = report['phase']
        done, total = report.get('done', 0), report.get('total')
        key = (phase, total)
        if key != self.key or (self.samples and done < self.samples[-1][1]):
            self.samples.clear()
            self.started = now
            self.key = key
        self.samples.append((now, done))
        while len(self.samples) > 2 and self.samples[1][0] <= now-10:
            self.samples.popleft()
        elapsed = now-self.samples[0][0]
        rate = max(0, done-self.samples[0][1])/elapsed if elapsed > 0 else None
        label = LABELS.get(phase, phase)
        if phase == 'ready':
            return '资源准备：100.0% | 资源就绪'
        if phase == 'failed':
            return '资源准备失败：'+report.get('detail', '')
        if total:
            percent = min(100, 100*done/total)
            speed = f'{rate/1024**2:.2f} MiB/s' if rate is not None else '计算中'
            eta = duration((total-done)/rate) if rate else '--'
            line = f'{label}：{percent:.1f}% | {human_size(done)} / {human_size(total)} | {speed} | 剩余 {eta}'
        else:
            line = f'{label}：进度 / 速度待记录 | 已等待 {duration(now-self.started)}'
        if report.get('detail'):
            line += ' | '+report['detail']
        return line


class Progress:
    """One phase, one writer. The downloader aggregates its parallel workers."""
    def __init__(self, root, phase, total, done=0):
        self.path = Path(root)/'resource-progress.json'
        self.phase, self.total = phase, total
        self.last = float('-inf')
        self.display = Display()
        self.update(done, force=True)

    def update(self, done, force=False):
        now = time.monotonic()
        if not force and now-self.last < 1:
            return
        report = dict(phase=self.phase, done=done, total=self.total, updated=time.time())
        temp = self.path.with_suffix('.json.new')
        temp.write_text(json.dumps(report)+'\n', encoding='utf-8')
        # Windows sharing violations are transient. Retry the same atomic status-file rename only.
        for delay in (0.025,0.05,0.1,0.2,0.4,None):
            try:
                temp.replace(self.path)
                break
            except PermissionError as e:
                if os.name!='nt' or getattr(e,'winerror',None) not in (5,32,33) or delay is None:raise
                time.sleep(delay)
        print(self.display.line(report, now), flush=True)
        self.last = now


def main():
    parser = argparse.ArgumentParser(description='只读查看资源进度；不会启动下载、部署或设备命令。')
    parser.add_argument('--session', type=Path)
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    root = args.session or Path(input('请输入正在部署的完整工作目录：').strip().strip('"'))
    if not (root/'configs/firmware.json').is_file():
        parser.error('该目录不是有效的部署工作目录')
    print('只读查看资源进度；Ctrl+C 仅关闭此查看窗口。百分比按当前阶段计算。', flush=True)
    display = Display()
    try:
        while True:
            state = read_json(root/'resources.json') or {'status': 'starting'}
            print(display.line(snapshot(root, state)), flush=True)
            if args.once or state['status'] in ('ready', 'failed'):
                return
            time.sleep(2)
    except KeyboardInterrupt:
        print('\n已关闭进度查看，原部署任务继续。')


if __name__ == '__main__':
    main()
