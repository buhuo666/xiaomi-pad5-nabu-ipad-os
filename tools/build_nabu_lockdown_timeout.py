#!/usr/bin/env python3
"""Build scoped send/receive deadlines for stock 20F66 Lockdown/checkpointd HWInfo."""
import argparse
import json
from pathlib import Path
import subprocess
from check_darwinboot_8796 import host_command, host_path

ROOT=Path(__file__).resolve().parents[1]


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--cached-atc-timeouts',action='store_true',help='Include opt-in private-COW deadlines for the two observed cached ATC libraries')
    ap.add_argument('--atc-keybag-probe',action='store_true',help='Observe the actual Keybag client and untouched original prepare results in atc')
    ap.add_argument('--refresh-checkpoint-cache',action='store_true',help='Retire the observed incomplete Checkpoint.plist once, retaining it as the i4-13 backup')
    a=ap.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    symbols=['mach_msg','__error','vsnprintf','write','syslog','getprogname',
             '_dyld_image_count','_dyld_get_image_vmaddr_slide','_dyld_get_image_name']
    if a.cached_atc_timeouts:
        symbols+=['getenv','getpagesize','mach_task_self_','vm_region_64','vm_region_recurse_64','vm_protect',
                  'mach_port_deallocate','sys_icache_invalidate','open','close','getpid']
    if a.atc_keybag_probe:
        symbols+=['dlsym','dladdr','pthread_create','pthread_detach','sleep','lseek','open','close','getpid']
    if a.refresh_checkpoint_cache:
        symbols+=['open','close','rename','snprintf']
    symbols=list(dict.fromkeys(symbols))
    stub=a.output/'libSystem.tbd'
    stub.write_text('--- !tapi-tbd\ntbd-version: 4\ntargets: [ arm64-ios ]\n'
        'install-name: /usr/lib/libSystem.B.dylib\nexports:\n'
        '  - targets: [ arm64-ios ]\n    symbols: [ dyld_stub_binder, '
        +', '.join('_'+x for x in symbols)+' ]\n...\n',newline='\n')
    source=ROOT/'userland/nabu/src/lockdown_fairplay_timeout.c'
    obj=a.output/'lockdown_fairplay_timeout.o';binary=a.output/'libnabu.lockdown-timeout.dylib'
    subprocess.run(host_command(['clang-18','-target','arm64-apple-ios16.5','-std=c11','-Os',
        '-ffreestanding','-fno-stack-protector','-fno-builtin','-Wall','-Wextra','-Werror',
        *(['-DNABU_CHECKPOINT_CACHE_REFRESH=1'] if a.refresh_checkpoint_cache else []),
        '-c',host_path(source),'-o',host_path(obj)]),check=True)
    objects=[obj]
    if a.cached_atc_timeouts:
        cache_object=a.output/'atc_cached_timeouts.o'
        subprocess.run(host_command(['clang-18','-target','arm64-apple-ios16.5','-std=c11','-Os',
            '-ffreestanding','-fno-stack-protector','-fno-builtin','-Wall','-Wextra','-Werror',
            '-c',host_path(ROOT/'userland/nabu/src/atc_cached_timeouts.c'),'-o',host_path(cache_object)]),check=True)
        objects.append(cache_object)
    if a.atc_keybag_probe:
        probe_object=a.output/'atc_keybag_probe.o'
        subprocess.run(host_command(['clang-18','-target','arm64-apple-ios16.5','-std=c11','-Os',
            '-ffreestanding','-fno-stack-protector','-fno-builtin','-Wall','-Wextra','-Werror',
            '-c',host_path(ROOT/'userland/nabu/src/atc_keybag_probe.c'),'-o',host_path(probe_object)]),check=True)
        objects.append(probe_object)
    if a.refresh_checkpoint_cache:
        refresh_object=a.output/'checkpoint_cache_refresh.o'
        subprocess.run(host_command(['clang-18','-target','arm64-apple-ios16.5','-std=c11','-Os',
            '-ffreestanding','-fno-stack-protector','-fno-builtin','-Wall','-Wextra','-Werror',
            '-c',host_path(ROOT/'userland/nabu/src/checkpoint_cache_refresh.c'),'-o',host_path(refresh_object)]),check=True)
        objects.append(refresh_object)
    subprocess.run(host_command(['ld64.lld-18','-arch','arm64','-platform_version','ios','16.5','16.5',
        '-dylib','-install_name','/redwood/lib/libnabu.lockdown-timeout.dylib','-adhoc_codesign',
        '-o',host_path(binary),*[host_path(x) for x in objects],host_path(stub)]),check=True)
    report={'binary':str(binary),'target':'arm64-ios16.5',
        'calls':[{'process':'lockdownd','original_caller':'0x10002bdd8','request_id':1203,'send_bytes':24,'receive_bytes':60},
                 {'process':'lockdownd','original_caller':'0x10002b844','request_id':1200,'send_bytes':64,'receive_bytes':220},
                 {'process':'checkpointd','original_caller':'0x1000036d8','request_id':1203,'send_bytes':24,'receive_bytes':60},
                 {'process':'checkpointd','original_caller':'0x100003524','request_id':1202,'send_bytes':84,'receive_bytes':80},
                 {'process':'atc','image':'/System/Library/SyncBundles/AirFair.syncBundle/AirFair','original_caller':'0x462c','request_id':1203,'send_bytes':24,'receive_bytes':60},
                 {'process':'atc','image':'/System/Library/SyncBundles/AirFair.syncBundle/AirFair','original_caller':'0x4098','request_id':1200,'send_bytes':64,'receive_bytes':220}],
        'send_timeout_ms':{'lockdownd':30000,'checkpointd':5000,'atc':5000},
        'receive_timeout_ms':{'lockdownd':30000,'checkpointd':5000,'atc':5000},
        'target_processes':['/usr/libexec/lockdownd','/usr/libexec/checkpointd','/usr/libexec/atc'],'original_return_preserved':True,
        'scope':'Only matching original HWInfo send/receive waits; no generated replies or authentication bypass',
        'atc_cached_deadlines':a.cached_atc_timeouts,
        'atc_keybag_probe':a.atc_keybag_probe,
        'checkpoint_cache_refresh':a.refresh_checkpoint_cache,
        'checkpoint_refresh_trigger':'original Lockdown HWInfo1200 transport returned0; one preserved cache backup' if a.refresh_checkpoint_cache else None,
        'runtime_verified':False}
    (a.output/'build-report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
