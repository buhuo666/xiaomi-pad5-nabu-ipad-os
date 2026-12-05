"""Separate physical RAM selection from the independent on-disk storage layout."""
import json
from pathlib import Path
import re

GIB=1024**3
PROFILES={6:dict(ram_gib=6,primary_window_bytes=6*GIB,compression_limit_pages=262144),
          8:dict(ram_gib=8,primary_window_bytes=8*GIB,compression_limit_pages=262144),
          12:dict(ram_gib=12,primary_window_bytes=12*GIB,compression_limit_pages=524288)}


def classify_meminfo(content):
    match=re.search(r'^MemTotal:\s+(\d+)\s+kB\s*$',content,re.M)
    if not match:
        raise ValueError('Target MemTotal is missing; scan this tablet or select --ram-gib 6/8/12 explicitly.')
    value=int(match[1])*1024
    if 4*GIB<=value<=6*GIB:
        return 6,value
    if 6*GIB<value<=8*GIB:
        return 8,value
    if 9*GIB<=value<=12*GIB:
        return 12,value
    raise ValueError('MemTotal does not identify a supported 6/8/12 GiB model; verify the target RAM before selecting a profile.')


def resolve_profile(root,explicit=None,scan=None):
    root=Path(root)
    scan=Path(scan) if scan else root/'device/target'
    detected=None;observed=None;device=None
    if (scan/'meminfo.txt').is_file():
        detected,observed=classify_meminfo((scan/'meminfo.txt').read_text(encoding='utf-8'))
    if (scan/'inventory.json').is_file():
        inv=json.loads((scan/'inventory.json').read_text(encoding='utf-8'));device=inv['device_serial_sha256']
        if 'android_memtotal_bytes' in inv:
            v=inv['android_memtotal_bytes']
            if type(v) is not int or v%1024:raise ValueError('Invalid saved MemTotal')
            n,_=classify_meminfo(f'MemTotal: {v//1024} kB')
            if (detected is not None and detected!=n) or inv.get('ram_gib',n)!=n:raise ValueError('Conflicting saved RAM evidence')
            detected,observed=n,v
    selected=root/'configs/selected-memory.json'
    saved=json.loads(selected.read_text(encoding='utf-8')) if selected.is_file() else None
    nominal=explicit or (saved['ram_gib'] if saved else detected)
    if nominal not in PROFILES:
        raise ValueError('RAM profile is required. Scan the tablet or run select_nabu_memory.py --ram-gib 6, 8 or 12.')
    if detected is not None and nominal!=detected:
        raise ValueError('Selected RAM profile disagrees with this target scan; do not use the other tablet\'s profile.')
    if saved and saved.get('device_serial_sha256') and device and saved['device_serial_sha256']!=device:
        raise ValueError('Saved RAM profile belongs to another target.')
    return dict(PROFILES[nominal],source='explicit' if explicit else 'saved' if saved else 'target-scan',
        observed_android_memtotal_bytes=observed,device_serial_sha256=device,
        allocation_source='UEFI conventional-memory descriptors; acquired ranges only',
        usable_bytes_are_not_nominal=True)


def apply_profile(config,profile):
    import tomllib
    data=tomllib.loads(config)
    entry=next(x for x in data['entry'] if x['id']=='nabu8796')
    words=entry['args'].split()
    positions=[i for i,w in enumerate(words) if w.startswith('vm_compression_limit=')]
    if len(positions)!=1:
        raise ValueError('Expected one compression-limit setting in the REN322 template.')
    words[positions[0]]='vm_compression_limit='+str(profile['compression_limit_pages'])
    return config.replace(entry['args'],' '.join(words),1)
