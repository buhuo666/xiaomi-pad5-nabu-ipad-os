"""Explicit continuation of a verified OS/SystemOS image after host ADB failure."""
from pathlib import Path
import hashlib,json,os,re,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from core import Journal,Transport,load,save,require,sha,digest,read_required,MIB,backup_policy
from usb_link import query,server_unavailable
import deploy

STEP='payload-after-disconnect'
EVIDENCE='payload-disconnect-evidence.json'

def binding(root,j):
    s=j.data['steps'];plan=load(root/'partition-plan.json');consent=load(root/'erase-consent.json')
    require(j.data['profile_name'] in ('GPU365','hackios010') and plan['mode']==j.data['install_mode']
            and plan['mode'] in ('fresh','reinstall','resize') and s['plan']['status']=='done'
            and s['plan']['result']==plan,'接续的安装方式或方案不同')
    backup_policy(root,plan['mode'],plan,s,j.data['serial'])
    require(consent['mode']==plan['mode'] and consent['total_gib']==plan['total_gib']
            and consent['device_serial_sha256']==sha(j.data['serial'].encode()),'原清空确认不匹配')
    require(s['format']['status']=='done' and s['format']['result']['android_formatted']==plan['format_android'],
            '原格式化没有完成收据；不能接续资源写入')
    if plan['changes_gpt']:
        require(s['write-gpt']['status']=='done' and s['write-gpt']['result']['status']=='both-copies-readback-verified',
                '原分区表写入未完成')
    phase=next((p for p in ('format-repair-enter','recovery-refresh','recovery-reenter','recovery-enter') if p in s),None)
    note=load(root/'recovery-usb'/phase)
    require(s[phase]['status']=='done' and note['phase']=='verified' and note['boot_id']==s[phase]['result']['boot_id']
            and note['image_sha256']==load(root/'recovery-selection.json')['sha256'],'原 Recovery 收据不匹配')
    old=s['payload-write']
    require(old['status']=='failed' and old.get('destructive') is True and server_unavailable(old.get('error','')),
            '不是有明确主机 ADB 服务失败记录的资源写入')
    return dict(boot_id=note['boot_id'],device_sha256=consent['device_serial_sha256'],mode=plan['mode'],
        failure_sha256=sha(json.dumps(old,sort_keys=True).encode()),plan_sha256=digest(root/'partition-plan.json'),
        consent_sha256=digest(root/'erase-consent.json'),layout_sha256=digest(root/'configs/selected-layout.json'),
        gpt_primary_sha256=digest(root/'gpt/after/primary.bin'),gpt_backup_sha256=digest(root/'gpt/after/backup.bin'))

def evidence(root,j):
    p=root/EVIDENCE;require(p.is_file(),'缺少本次中断的独立边界证据；不会按屏幕百分比重试')
    rec=load(p);require(rec['kind'] in ('first-system-image-host-adb','system-image-host-adb') and rec['binding']==binding(root,j),
                        '资源中断证据与原会话不同')
    return rec

def verify_prefix(d,root,rec):
    cfg=load(root/'configs/selected-layout.json');index=rec.get('source_index',0)
    require(type(index) is int and 0<=index<len(cfg['system_windows']),'接续系统窗口编号无效')
    item=cfg['system_windows'][index];n=rec['prefix_bytes']
    require(d.pin and d.pin[-1]==rec['binding']['boot_id'],'不是原资源写入的 Recovery 启动')
    require(item['filename']==rec['source_name'] and item['offset']==rec['source_offset']
            and item['sha256']==rec['source_sha256'] and type(n) is int and 0<n<item['bytes'] and n%(16*MIB)==0,
            '接续系统镜像或分块边界不匹配')
    source=root/'system'/item['filename'];require(source.stat().st_size==item['bytes'] and digest(source)==item['sha256'],
                                               '本地主系统镜像不匹配')
    require(d.read('/dev/block/sda36',0,4096)==b'NABUINIT'+bytes(4088),'系统头已提交或发生变化，不能接续原早期写入')
    require(rec.get('completed_windows',[])==cfg['system_windows'][:index],'之前系统窗口的完成证据不匹配')
    for previous in cfg['system_windows'][:index]:
        file=root/'system'/previous['filename'];require(file.stat().st_size==previous['bytes'] and digest(file)==previous['sha256'],'之前系统镜像已改变')
        cmd=f'set -e; set -o pipefail; dd if=/dev/block/sda36 bs=4096 skip={previous["offset"]//4096} count={previous["bytes"]//4096} 2>/dev/null | sha256sum'
        raw=read_required(d,cmd,timeout=1800).split();require(raw and raw[0].decode()==previous['sha256'],'之前系统窗口完整读回不匹配')
    h=hashlib.sha256()
    with source.open('rb') as f:
        remaining=n
        while remaining:
            data=f.read(min(16*MIB,remaining));require(data,'本地镜像长度不足');h.update(data);remaining-=len(data)
    require(h.hexdigest()==rec['prefix_sha256'],'原已核对前缀摘要不同')
    cmd=f'set -e; set -o pipefail; dd if=/dev/block/sda36 bs=4096 skip={item["offset"]//4096} count={n//4096} 2>/dev/null | sha256sum'
    raw=read_required(d,cmd,timeout=1800).split()
    require(raw and raw[0].decode()==rec['prefix_sha256'],'设备前缀与原镜像不同；不重写已发出的范围')

def untouched(root,j):
    require(not ({STEP,'esp-write','temporary-boot'} & j.data['steps'].keys())
            and not any((root/p).exists() for p in ('payload-resume-progress.json','payload-resume-result.json',
                'output/installation.json','output/preparation.json','output/deployment.json','output/boot.json')),
            '已有后续写入、接续或日志预留记录，不能重复')
    if (root/'payload-write-progress.json').exists():
        rec=evidence(root,j);require(rec.get('prior_progress_sha256')==digest(root/'payload-write-progress.json'),
                                    '原资源写入进度变化或没有绑定证据，不能接续')
        if rec.get('upload_not_dispatched'):
            progress=load(root/'payload-write-progress.json')
            require(progress['phase']=='upload-started' and progress['boot_id']==rec['binding']['boot_id']
                    and progress['path']=='/dev/block/sda36' and progress['offset']==rec['source_offset']+rec['prefix_bytes']
                    and progress['bytes']==rec['chunk']['bytes'] and progress['sha256']==rec['chunk']['sha256'],
                    '原未发送上传的进度与接续边界不符')

def review(root,j,d):
    untouched(root,j);rec=evidence(root,j)
    d.expected_boot=rec['binding']['boot_id'];d.wait_recovery();deploy.assert_recovery(d,root)
    deploy.same_gpt(d,deploy.saved_gpt(root,'after'))
    require(deploy.boot_fingerprints(d)==load(root/'device/boot-fingerprints.json'),'Android 引导与原记录不同')
    require(digest(root/'transfer-chunk.bin')==rec['chunk']['sha256']
            and (rec['chunk']['offset']==rec['prefix_bytes'] if rec.get('upload_not_dispatched') else
                 rec['chunk']['offset']+rec['chunk']['bytes']==rec['prefix_bytes']),
            '原中断的最后暂存分块已变化')
    remote=query(d,'sha256sum /tmp/nabu-deploy/chunk.bin').split()
    require(remote and remote[0].decode()==rec.get('remote_chunk_sha256',rec['chunk']['sha256']),'Recovery 内存中的原分块已变化')
    # All original mutation tickets must have finished. No unknown old action is replayed.
    require(query(d,'set -e; for p in /tmp/nabu-usb-*; do test -d "$p" || continue; '
        'test -f "$p/done" || { echo UNKNOWN_ACTION; exit 71; }; test "$(cat "$p/done")" = 0 '
        '|| { echo FAILED_ACTION; exit 71; }; done; '
        'for p in /proc/[0-9]*/comm; do v=$(cat "$p" 2>/dev/null) || continue; '
        'case "$v" in dd|make_f2fs|mkfs.f2fs|sload_f2fs|mke2fs|e2fsdroid) echo ACTIVE_WRITER; exit 71;; esac; done; echo IDLE').strip()==b'IDLE',
        '原写入动作尚未确认结束')
    deploy.checks.assert_unclaimed(d,'sda35');deploy.checks.assert_unclaimed(d,'sda36')
    plan=load(root/'partition-plan.json')
    if backup_policy(root,plan['mode'],plan,j.data['steps'],j.data['serial']):
        deploy.checks.verify_saved_backup(root,j,plan)
    verify_prefix(d,root,rec);return rec

def recovered_payload(root,j):
    old=j.data['steps'].get('payload-write');row=j.data['steps'].get(STEP)
    if not row and (not old or old['status']=='done'):return False
    require(row and row['status']=='done','原资源写入未完成，禁止重做。请用「接续资源写入.cmd」核对已保存的中断证据。')
    result=row['result'];require(result==load(root/'payload-resume-result.json') and result['binding']==binding(root,j)
        and result['evidence_sha256']==digest(root/EVIDENCE) and result['status']=='installed-and-readback-verified'
        and result['installation_sha256']==digest(root/'output/installation.json')
        and result['preparation_sha256']==digest(root/'output/preparation.json'), '接续资源完成收据不匹配')
    return True

def run(root,j,d,prompt=input):
    rec=review(root,j,d)
    answer=prompt(f"已核对 {rec['source_name']} 前 {rec['prefix_bytes']//MIB} MiB 及之前完整系统窗口。输入 yes 从下一分块继续原 iPadOS 写入，保留已完成的 GPT 和格式化；回车取消：")
    require(answer.strip().lower()=='yes','未确认接续，没有写入')
    require(review(root,j,d)==rec,'确认后设备或中断证据发生变化')
    deploy.prepare_rebuild_esp(d,root,'after','payload-after-disconnect')
    def once():
        result=deploy.write_payloads(d,root,resume_prefix=rec)
        result.update(binding=rec['binding'],evidence_sha256=digest(root/EVIDENCE),
            installation_sha256=digest(root/'output/installation.json'),preparation_sha256=digest(root/'output/preparation.json'))
        save(root/'payload-resume-result.json',result);return result
    j.step(STEP,once,destructive=True);require(recovered_payload(root,j),'接续资源缺少完成收据')

def cli():
    import argparse
    ap=argparse.ArgumentParser();ap.add_argument('--session',type=Path);ap.add_argument('--check-only',action='store_true');args=ap.parse_args()
    root=(args.session or Path(input('原 nabu-work 工作目录：').strip().strip('"'))).resolve()
    require((root/'deployment-state.json').is_file(),'需要完整的原工作目录')
    from package_contract import check_saved
    check_saved(root)
    lock=root/'installer.lock'
    with lock.open('x') as owner:owner.write(str(os.getpid()))
    try:
        j=Journal(root);d=Transport(root,j.data['serial'])
        require(d.mode()=='recovery','资源接续要求保持原 Recovery，不自动重启')
        if args.check_only:
            rec=review(root,j,d);print(json.dumps(dict(binding=rec['binding'],verified_prefix_bytes=rec['prefix_bytes'],device_writes=0),ensure_ascii=False));return
        run(root,j,d)
    finally:lock.unlink()
    import main
    sys.argv=['main.py','start','--session',str(root),'--profile',j.data['profile_name']];main.main()

if __name__=='__main__':
    try:cli()
    except (OSError,RuntimeError,ValueError,KeyError,EOFError,KeyboardInterrupt) as e:
        print('已停止：'+str(e),file=sys.stderr);sys.exit(1)
