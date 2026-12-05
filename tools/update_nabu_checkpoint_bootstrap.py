#!/usr/bin/env python3
"""Build a local checkpointd deadline candidate from a qualified bootstrap."""
import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import shutil
import stat
import subprocess
import sys

from check_darwinboot_8796 import host_command, host_path
from package_nabu_userland import bootstrap_permissions

ROOT=Path(__file__).resolve().parents[1]
LIBRARY='lib/libnabu.lockdown-timeout.dylib'
JOB='LaunchDaemons/com.apple.mobilecheckpoint.checkpointd.plist'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--baseline-tree',type=Path,required=True)
    parser.add_argument('--runtime',type=Path,required=True)
    parser.add_argument('--work',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--disable-gpu-profiling',action='store_true',
                        help='Disable optional GPU measurement output for an application-install trial')
    parser.add_argument('--atc-stack-sample',type=Path,
                        help='Add the bounded read-only ATC thread sampler for this diagnostic boot')
    args=parser.parse_args()
    build=json.loads((args.runtime/'build-report.json').read_text())
    tests=json.loads((args.runtime/'host-check.json').read_text())
    calls=[row for row in build['calls'] if row['process']=='checkpointd']
    assert [row['request_id'] for row in calls]==[1203,1202]
    assert tests['status']=='passed'
    assert not args.work.exists() and not args.output.exists(), 'Use new candidate directories'
    shutil.copytree(args.baseline_tree,args.work)
    args.output.mkdir(parents=True)
    root=args.work/'root'
    shutil.copyfile(args.runtime/'libnabu.lockdown-timeout.dylib',root/LIBRARY)
    injection=(root/'etc/inject.conf').read_text()
    old='/redwood/'+LIBRARY+' lockdownd\n'
    assert injection.count(old)==1
    targets=' checkpointd'
    if any(row['process']=='atc' for row in build['calls']):targets+=' atc'
    injection=injection.replace(old,old.rstrip()+targets+'\n')
    assert len(injection.encode())<512
    (root/'etc/inject.conf').write_bytes(injection.encode())
    original_job=plistlib.loads((root/JOB).read_bytes())
    job=dict(original_job)
    job['EnvironmentVariables']={**job.get('EnvironmentVariables',{}),'OS_ACTIVITY_DT_MODE':'YES'}
    (root/JOB).write_bytes(plistlib.dumps(job,fmt=plistlib.FMT_BINARY))
    changed=[LIBRARY,'etc/inject.conf',JOB]
    disabled=[]
    if args.disable_gpu_profiling:
        gpu_job='LaunchDaemons/com.apple.backboardd.plist'
        job=plistlib.loads((root/gpu_job).read_bytes())
        env=job['EnvironmentVariables']
        for key in ('NABU_METAL_ENCODE_PROFILE','NABU_METAL_COPY_PROFILE',
                    'MESA_GPU_TRACES','MESA_GPU_TRACEFILE','TU_GPU_TRACEPOINT'):
            if key in env:
                disabled.append(key)
                del env[key]
        (root/gpu_job).write_bytes(plistlib.dumps(job,fmt=plistlib.FMT_BINARY))
        changed.append(gpu_job)
    if args.atc_stack_sample:
        binary='sbin/lockdown-stack-sample'
        shutil.copyfile(args.atc_stack_sample/'lockdown-stack-sample',root/binary)
        sample_job='LaunchDaemons/org.nabu.atc-stack-sample.plist'
        (root/sample_job).write_bytes(plistlib.dumps({
            'Label':'org.nabu.atc-stack-sample',
            'ProgramArguments':['/redwood/'+binary,'atc'],
            'WatchPaths':['/private/var/mobile/Media/nabu-atc-stack.request'],
            'StandardOutPath':'/private/var/mobile/Media/nabu-atc-stack.txt',
            'StandardErrorPath':'/dev/console',
        },fmt=plistlib.FMT_BINARY))
        atc_job='LaunchDaemons/com.apple.atc.plist'
        job=plistlib.loads((root/atc_job).read_bytes())
        job['EnvironmentVariables']={**job.get('EnvironmentVariables',{}),'OS_ACTIVITY_DT_MODE':'YES'}
        (root/atc_job).write_bytes(plistlib.dumps(job,fmt=plistlib.FMT_BINARY))
        changed.extend((binary,sample_job,atc_job))
    if build.get('atc_cached_deadlines'):
        atc_job='LaunchDaemons/com.apple.atc.plist'
        job=plistlib.loads((root/atc_job).read_bytes())
        job.setdefault('EnvironmentVariables',{})['NABU_ATC_CACHE_TIMEOUT']='1'
        (root/atc_job).write_bytes(plistlib.dumps(job,fmt=plistlib.FMT_BINARY))
        if atc_job not in changed:changed.append(atc_job)

    sys.path.insert(0,str(ROOT/'src/hakios-8796/tools/apfs'))
    from mkapfs import read_tree,Volume,Container
    nodes=read_tree(str(root))
    bootstrap_permissions(nodes)
    if args.atc_stack_sample:
        nodes.children['sbin'].children['lockdown-stack-sample'].mode=stat.S_IFREG|0o755
    # Preserve the qualified baseline's native Metal bundle executable mode.
    nodes.children['metal-addons'].children['NativeAdrenoMetal.bundle'].children['NativeAdrenoMetal'].mode=stat.S_IFREG|0o755
    init=args.output/'NabuInit.apfs'
    volume=Volume(0,'NabuInit',nodes,False,1683900000*1000000000,None,[])
    container=Container([volume],256,init.name)
    container.layout()
    container.write(str(init))
    result=subprocess.run(host_command([host_path(ROOT/'build/apfsprogs/apfsck/apfsck'),
        '-c','-u','-w',host_path(init)]),capture_output=True)
    (args.output/'NabuInit-apfsck.log').write_bytes(result.stdout+result.stderr)
    result.check_returncode()
    for name in ('Boot.apfs','App.apfs'):
        shutil.copyfile(args.baseline/name,args.output/name)
    combined=args.output/'bootstrap.apfs'
    with combined.open('wb') as destination:
        for name in ('Boot.apfs','NabuInit.apfs','App.apfs'):
            with (args.output/name).open('rb') as source:
                shutil.copyfileobj(source,destination)
    readbacks=[]
    for relative in changed:
        result=subprocess.run(host_command([host_path(ROOT/'build/nabu-audio-apfs-reader/apfs-tool'),
            'cat',host_path(init),'/'+relative]),capture_output=True,check=True)
        assert result.stdout==(root/relative).read_bytes(),relative
        readbacks.append(dict(path=relative,bytes=len(result.stdout),native_readback_equal=True))
    report=json.loads((args.baseline/'bootstrap-report.json').read_text())
    report.update(bytes=combined.stat().st_size,sha256=hashlib.sha256(combined.read_bytes()).hexdigest(),
        device_execution_validated=False,stock_checkpoint_hwinfo_timeout_enabled=True)
    for item in report['containers']:
        if item['name']=='NabuInit.apfs':
            item.update(bytes=init.stat().st_size,sha256=hashlib.sha256(init.read_bytes()).hexdigest())
    report['checkpoint_deadline']=dict(baseline=str(args.baseline),baseline_tree=str(args.baseline_tree),
        build=build,host_tests=tests,readbacks=readbacks,apfsck_passed=True,
        first_query_timeout_seconds=55,original_daemon_preserved=True,kernel_rebuilt=False,
        changed_files=changed,disabled_gpu_profiling=disabled,
        installed=False,booted=False,runtime_verified=False,
        scope='Bound two original checkpointd FairPlay parameter RPCs; no authorization or decryption capability added')
    if args.atc_stack_sample:
        report['atc_stack_sample']=dict(build=json.loads((args.atc_stack_sample/'build-report.json').read_text()),
            process='atc',output='/private/var/mobile/Media/nabu-atc-stack.txt',
            trigger='/private/var/mobile/Media/nabu-atc-stack.request',device_executed=False)
    (args.output/'bootstrap-report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(result='assembled_not_run',bytes=report['bytes'],changed_files=len(readbacks),
                          apfsck_passed=True,native_readbacks_passed=True)))


if __name__=='__main__':
    main()
