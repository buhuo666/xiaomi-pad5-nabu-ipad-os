"""Compare saved preview146 probe runs, rejecting mismatched or incomplete trials."""
import argparse
import hashlib
import json
import math
import re
import statistics
from pathlib import Path

CASES = ['2844x1599 sc=4 layer=1 input=1920x1080',
         '2844x1599 sc=4 layer=1 input=544x960',
         '2844x1599 sc=1 layer=0 input=1920x1080']


def parse(folder, baseline=False):
    result = json.loads((folder / 'response.json').read_text(encoding='utf8'))['result']
    data = (folder / 'command.log').read_bytes()
    text = data.decode('utf8', errors='replace')
    driver = '/redwood/sbin/libhackios001-metal.dylib' if baseline else './libhackios001-metal.dylib'
    if ('DRIVER ' + driver + ' GL=Adreno' not in text or 'yInvert=1' not in text or
            'refused:' in text or 'FAIL ' in text or '\nPASS\n' not in text):
        raise ValueError('Missing render proof or failed probe: ' + folder.name)
    # The original 145 exit abort is reproducible after the last successful
    # readback. Retain its measurements, never mark that process successful.
    post_abort = ('mutex lock failed: Invalid argument' in text.partition('\nPASS\n')[2]
                  and result['exit_code'] == 134 and not result['signal'])
    if result['signal'] or result['exit_code'] or 'Abort trap' in text:
        if not (baseline and post_abort):
            raise RuntimeError('Abnormal process exit: ' + folder.name)
    samples = {}
    for block in text.split('\nCASE ')[1:]:
        key = block.splitlines()[0]
        if key not in CASES or key in samples:
            raise ValueError('Unexpected or duplicate case: ' + key)
        rows = re.findall(r'^FRAME (-?\d+) ([\d.]+) ([\d.]+)$', block, re.M)
        if len(rows) < 5 or [int(i) for i, _, _ in rows] != list(range(-2, len(rows) - 2)):
            raise ValueError('Incomplete samples: ' + key)
        timings = [float(t) for _, _, t in rows[2:]]
        if not all(math.isfinite(t) and t > 0 for t in timings):
            raise ValueError('Invalid elapsed time')
        pixels = re.findall(r'^PIXELS ([a-f0-9]{64}) ((?:[0-9, ]+))$', block, re.M)
        if len(pixels) != 1 or len(set(pixels[0][1].split())) != 4:
            raise ValueError('Invalid quadrants')
        samples[key] = dict(n=len(timings), median_ms=statistics.median(timings),
                            p95_ms=sorted(timings)[math.ceil(len(timings)*0.95)-1],
                            max_ms=max(timings), frame_sha256=pixels[0][0],
                            quadrants=pixels[0][1].split(), frames_ms=timings)
    if list(samples) != CASES:
        raise ValueError('Expected all three cases')
    return dict(run=folder.name, log_sha256=hashlib.sha256(data).hexdigest(),
                exit_code=result['exit_code'], signal=result['signal'],
                baseline_teardown_abort=post_abort, samples=samples)


def compare(base, candidate):
    a = parse(base, baseline=True)
    b = parse(candidate)
    speedup = {}
    for key in CASES:
        x, y = a['samples'][key], b['samples'][key]
        if (x['frame_sha256'], x['quadrants']) != (y['frame_sha256'], y['quadrants']):
            raise ValueError('Different output for ' + key)
        speedup[key] = round(x['median_ms'] / y['median_ms'], 2)
    return dict(baseline=a, candidate=b, median_speedup=speedup,
                metric='glClear through glFinish (ms); first two frames excluded; readback and present excluded',
                scope='Independent synthetic ES2 probe; not QQ FPS', full_readback_equal=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('candidate', type=Path)
    opts = parser.parse_args()
    print(json.dumps(compare(opts.baseline, opts.candidate), indent=2))
