#!/usr/bin/env python3
"""Package two small APFS bootstrap containers locally; system/Data partitions are not touched."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import stat
import struct
import subprocess
import sys
from nabu_service_policy import apply_service_policy
from build_nabu_setup_compat import sha256_lf
from nabu_metal_default import apply_to_root

ROOT=Path(__file__).resolve().parents[1]


def bootstrap_permissions(node, path=''):
    """Set the image's Unix metadata independently of Windows/WSL mount modes."""
    node.uid=node.gid=0
    if stat.S_ISDIR(node.mode):
        node.mode=stat.S_IFDIR|0o755
        for name,child in node.children.items():
            bootstrap_permissions(child,path+'/'+name)
    elif stat.S_ISREG(node.mode):
        executable=path.startswith('/sbin/') or (path.startswith('/lib/') and path.endswith('.dylib'))
        node.mode=stat.S_IFREG|(0o755 if executable else 0o644)


def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def qualified_setup_compat(directory):
    """Use the native build result reviewed when the artifact was downloaded."""
    library=directory/'libnabu.setup.dylib'
    build=json.loads((directory/'build-report.json').read_text())
    checks=json.loads((directory/'host-check.json').read_text())
    source_sha=build['source_sha256_lf']
    binary=build['binary']
    if source_sha != sha256_lf(ROOT/'userland/nabu/src/setup_compat.c'):
        raise ValueError('Setup library was built from a different source revision')
    if digest(library) != binary['sha256']:
        raise ValueError('Setup library bytes differ from the native build report')
    if checks.get('passed') is not True or checks.get('source_sha256_lf') != source_sha:
        raise ValueError('Setup host checks are missing, failed, or stale')
    migration_sha=sha256_lf(ROOT/'userland/nabu/src/setup_preferences_migration.h')
    if (build.get('setup_migration_header_sha256_lf') != migration_sha or
            checks.get('setup_migration_header_sha256_lf') != migration_sha or
            checks.get('setup_migration_cases') != 7):
        raise ValueError('Setup preference migration build or policy checks are stale')
    if checks.get('setup_policy_cases', 0) < 7 or not all(
            checks.get('setup_policy_checks', {}).values()):
        raise ValueError('Setup host checks do not validate the native PurpleBuddy policy')
    if build.get('native_setup_reason_interposed') is not False:
        raise ValueError('Native setup reason must remain owned by the original system flow')
    return library, {
        'library':'/redwood/lib/libnabu.setup.dylib', 'process':'SpringBoard',
        'required_bootarg':'nabu-setup-compat=1', 'host_tests_passed':True,
        'source_sha256_lf':source_sha, 'binary_sha256':binary['sha256'],
        'build_report_sha256':digest(directory/'build-report.json'),
        'host_check_sha256':digest(directory/'host-check.json'),
        'build_report':build, 'host_check':checks,
        'device_execution_validated':False,
    }


def qualified_input_bridge(directory):
    library = directory/'libnabu.input.dylib'
    build = json.loads((directory/'build-report.json').read_text())
    return library, {'library': '/redwood/lib/libnabu.input.dylib', 'process': 'backboardd',
                     'required_bootarg': 'nabu-input=1', 'binary_sha256': build['binary']['sha256'],
                     'source_sha256_lf': build['source_sha256_lf'], 'build_report': build}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--programs',type=Path,required=True)
    ap.add_argument('--inputs',type=Path,required=True)
    ap.add_argument('--work',type=Path,required=True)
    ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--apfsck',type=Path,required=True)
    ap.add_argument('--setup-compat',type=Path,
                    help='Explicit qualified source-built setup library directory, including host-check.json')
    ap.add_argument('--input-bridge', type=Path, help='Source-built backboardd input library directory')
    ap.add_argument('--power-trace', type=Path, help='Read-only IOKit/IOPS timing diagnostic executable')
    ap.add_argument('--capability-scan', type=Path, help='One-shot MobileGestalt/IOKit diagnostic executable')
    ap.add_argument('--experience-compat', type=Path, help='Nabu display keyboard and bundled wallpaper adapter')
    ap.add_argument('--lockdown-probe', type=Path, help='Enable stock lockdownd and a one-shot local query probe')
    ap.add_argument('--lockdown-stack-sample', type=Path, help='Read-only thread sampler for a stalled stock lockdownd')
    ap.add_argument('--lockdown-timeout', type=Path, help='Bound original FairPlay HWInfo send/receive waits in stock lockdownd')
    ap.add_argument('--checkpoint-timeout', action='store_true', help='Also apply the qualified HWInfo deadline library to stock checkpointd')
    ap.add_argument('--atc-timeout', action='store_true', help='Also bound the two verified AirFair initialization RPCs in stock atc')
    ap.add_argument('--fairplay-trace', type=Path, help='Transparent call observer for stock fairplayd.A2 startup')
    ap.add_argument('--local-activation', type=Path, help='Source-built local NSXPC activation state provider')
    ap.add_argument('--system-service-probe', type=Path, help='Local filesystem/LaunchServices inventory and paired-host repair diagnostic')
    ap.add_argument('--app-cryptex', type=Path, help='Original 20F66 App APFS container appended to the RAM bootstrap')
    a=ap.parse_args();assert sys.platform!='win32','Run image assembly in WSL for Unix metadata'
    setup_library,setup_report=qualified_setup_compat(a.setup_compat) if a.setup_compat else (None,None)
    input_library,input_report=qualified_input_bridge(a.input_bridge) if a.input_bridge else (None,None)
    assert not a.work.exists() and not a.output.exists()
    a.work.mkdir(parents=True);a.output.mkdir(parents=True)
    source=ROOT/'src/hakios-8796';build=json.loads((a.programs/'build-report.json').read_text())
    assert bool(a.app_cryptex) == (build.get('app_cryptex_container') == 2)
    inp=json.loads((a.inputs/'inputs.json').read_text());assert (inp['build'],inp['product'])==('20F66','iPad7,11')
    boot=a.work/'boot';root=a.work/'root'
    for rel in ('sbin','redwood','dev','flash','Cryptexes/OS','Cryptexes/App'):(boot/rel).mkdir(parents=True,exist_ok=True)
    for rel in ('sbin','etc','LaunchDaemons','var','empty','xpc','hal','lib'):(root/rel).mkdir(parents=True,exist_ok=True)
    shutil.copy2(a.programs/'stage0',boot/'sbin/launchd');(boot/'sbin/launchd').chmod(0o755)
    shutil.copy2(a.programs/'init',root/'sbin/init');(root/'sbin/init').chmod(0o755)
    jobs=json.loads((ROOT/'userland/nabu/jobs.json').read_text())
    boot_labels=list(jobs['run_at_boot'])
    if a.lockdown_probe: boot_labels.append('com.apple.mobile.lockdown')
    for label in boot_labels:
        assert (a.inputs/'rootfs/System/Library/LaunchDaemons'/(label+'.plist')).is_file(),label
    script=(source/'userland/mkjobs.py').read_text()
    assert script.count("DENY = ('watchdog'")==1
    extra=''.join(repr(x)+', ' for x in jobs['additional_deny'])
    script=script.replace("DENY = ('watchdog'","DENY = ("+extra+"'watchdog'",1)
    mkjobs=a.work/'mkjobs.py';mkjobs.write_text(script)
    if a.app_cryptex:
        # Presence comes from the supplied cryptex listing, not extracted binaries.
        app_listing = a.app_cryptex.with_suffix('.slt')
        app_paths = {line[len('Path = '):].strip() for line in app_listing.open(errors='replace')
                     if line.startswith('Path = ')}
        marker = 'def present(program):\n'
        script=script.replace(marker, marker+
            '    if program.startswith("/System/Cryptexes/App/"):\n'+
            '        return program[len("/System/Cryptexes/App/"):] in '+repr(sorted(app_paths))+'\n', 1)
        mkjobs.write_text(script)
    env=dict(os.environ,ALLOW='lockdown' if a.lockdown_probe else '',OSLOG='com.apple.backboardd com.apple.SpringBoard'+(' com.apple.mobile.lockdown' if a.lockdown_probe else ''))
    with (a.output/'jobs.log').open('w') as log:
        subprocess.run([sys.executable,str(mkjobs),'--rest','--root-volume',str(a.inputs/'rootfs.slt'),
            str(a.inputs/'rootfs'),str(root/'LaunchDaemons'),*boot_labels],env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
    for p in (root/'LaunchDaemons').glob('*.plist'):
        assert not any(x in p.name for x in jobs['additional_deny'])
        plistlib.loads(p.read_bytes())
    # Restore individual observed dependencies, retaining only their Mach triggers.
    for label in jobs.get('on_demand_allow', []):
        path = a.inputs/'rootfs/System/Library/LaunchDaemons'/(label+'.plist')
        job = plistlib.loads(path.read_bytes())
        assert job['Label'] == label and job.get('MachServices')
        assert not any(word in label for word in jobs['additional_deny'])
        for key in ('RunAtLoad', 'KeepAlive', 'StartInterval', 'StartCalendarInterval',
                    'WatchPaths', 'QueueDirectories', 'StartOnMount', 'LaunchEvents'):
            job.pop(key, None)
        job['StandardErrorPath'] = '/dev/console'
        job.setdefault('EnvironmentVariables', {})['OS_ACTIVITY_DT_MODE'] = 'YES'
        (root/'LaunchDaemons'/(label+'.plist')).write_bytes(plistlib.dumps(job, fmt=plistlib.FMT_BINARY))
    service_restoration = apply_service_policy(a.inputs, root/'LaunchDaemons', jobs)
    for label,overrides in jobs.get('environment_overrides',{}).items():
        assert label in jobs['run_at_boot'] and isinstance(overrides,dict)
        assert all(isinstance(k,str) and isinstance(v,str) and k and '=' not in k and
                   '\0' not in k+v for k,v in overrides.items())
        path=root/'LaunchDaemons'/(label+'.plist')
        job=plistlib.loads(path.read_bytes())
        job.setdefault('EnvironmentVariables',{}).update(overrides)
        path.write_bytes(plistlib.dumps(job,fmt=plistlib.FMT_BINARY))
    if a.power_trace:
        shutil.copy2(a.power_trace, root/'sbin/power-trace')
        job = {'Label': 'org.nabu.power-trace', 'Program': '/redwood/sbin/power-trace',
               'RunAtLoad': True, 'UserName': 'root',
               'StandardOutPath': '/dev/console', 'StandardErrorPath': '/dev/console'}
        (root/'LaunchDaemons/org.nabu.power-trace.plist').write_bytes(plistlib.dumps(job,fmt=plistlib.FMT_BINARY))
    if a.capability_scan:
        shutil.copy2(a.capability_scan, root/'sbin/capability-scan')
        job = {'Label': 'org.nabu.capability-scan', 'Program': '/redwood/sbin/capability-scan',
               'RunAtLoad': True, 'UserName': 'root',
               'StandardOutPath': '/dev/console', 'StandardErrorPath': '/dev/console'}
        (root/'LaunchDaemons/org.nabu.capability-scan.plist').write_bytes(plistlib.dumps(job,fmt=plistlib.FMT_BINARY))
    if a.lockdown_probe:
        shutil.copy2(a.lockdown_probe, root/'sbin/lockdown-probe')
        job={'Label':'org.nabu.lockdown-probe','Program':'/redwood/sbin/lockdown-probe',
             'RunAtLoad':True,'UserName':'root','StandardOutPath':'/dev/console','StandardErrorPath':'/dev/console'}
        (root/'LaunchDaemons/org.nabu.lockdown-probe.plist').write_bytes(plistlib.dumps(job,fmt=plistlib.FMT_BINARY))
    if a.lockdown_stack_sample:
        assert a.lockdown_probe, 'The sampler requires stock lockdownd to be enabled'
        shutil.copy2(a.lockdown_stack_sample, root/'sbin/lockdown-stack-sample')
        job={'Label':'org.nabu.lockdown-stack-sample','Program':'/redwood/sbin/lockdown-stack-sample',
             'RunAtLoad':True,'UserName':'root','StandardOutPath':'/dev/console','StandardErrorPath':'/dev/console'}
        (root/'LaunchDaemons/org.nabu.lockdown-stack-sample.plist').write_bytes(plistlib.dumps(job,fmt=plistlib.FMT_BINARY))
    if a.fairplay_trace:
        shutil.copy2(a.fairplay_trace,root/'lib/libnabu.fairplay-trace.dylib')
    if a.lockdown_timeout:
        assert a.lockdown_probe, 'The HWInfo deadline requires stock lockdownd'
        shutil.copy2(a.lockdown_timeout,root/'lib/libnabu.lockdown-timeout.dylib')
    if a.checkpoint_timeout:
        assert a.lockdown_timeout, '--checkpoint-timeout requires --lockdown-timeout'
        timeout_build=json.loads((a.lockdown_timeout.parent/'build-report.json').read_text())
        checkpoint_calls=[row for row in timeout_build['calls'] if row.get('process')=='checkpointd']
        assert [(row['request_id'],row['original_caller']) for row in checkpoint_calls]==[
            (1203,'0x1000036d8'),(1202,'0x100003524')], 'Build a library with checkpointd deadlines first'
        checkpoint_job=root/'LaunchDaemons/com.apple.mobilecheckpoint.checkpointd.plist'
        job=plistlib.loads(checkpoint_job.read_bytes())
        job.setdefault('EnvironmentVariables', {})['OS_ACTIVITY_DT_MODE']='YES'
        checkpoint_job.write_bytes(plistlib.dumps(job,fmt=plistlib.FMT_BINARY))
    if a.atc_timeout:
        assert a.lockdown_timeout, '--atc-timeout requires --lockdown-timeout'
        timeout_build=json.loads((a.lockdown_timeout.parent/'build-report.json').read_text())
        atc_calls=[row for row in timeout_build['calls'] if row.get('process')=='atc']
        assert [(row['request_id'],row['original_caller']) for row in atc_calls]==[
            (1203,'0x462c'),(1200,'0x4098')], 'Build a library with AirFair deadlines first'
        if timeout_build.get('atc_cached_deadlines'):
            atc_job=root/'LaunchDaemons/com.apple.atc.plist'
            job=plistlib.loads(atc_job.read_bytes())
            job.setdefault('EnvironmentVariables',{})['NABU_ATC_CACHE_TIMEOUT']='1'
            atc_job.write_bytes(plistlib.dumps(job,fmt=plistlib.FMT_BINARY))
    if a.local_activation:
        shutil.copy2(a.local_activation,root/'sbin/local-activation')
        job={'Label':'org.nabu.local-activation','Program':'/redwood/sbin/local-activation',
             'MachServices':{'com.apple.mobileactivationd':True},
             'RunAtLoad':True,'UserName':'root','StandardOutPath':'/dev/console',
             'StandardErrorPath':'/dev/console'}
        (root/'LaunchDaemons/org.nabu.local-activation.plist').write_bytes(
            plistlib.dumps(job,fmt=plistlib.FMT_BINARY))
    if a.system_service_probe:
        shutil.copy2(a.system_service_probe, root/'sbin/system-service-probe')
        job = {'Label': 'org.nabu.system-service-probe', 'Program': '/redwood/sbin/system-service-probe',
               'RunAtLoad': True, 'UserName': 'mobile',
               'StandardOutPath': '/dev/console', 'StandardErrorPath': '/dev/console'}
        (root/'LaunchDaemons/org.nabu.system-service-probe.plist').write_bytes(plistlib.dumps(job, fmt=plistlib.FMT_BINARY))
        prefix = 'Path = private/var/staged_system_apps/'
        staged = sorted({line.strip()[len(prefix):].split('/')[0]
                         for line in (a.inputs/'rootfs.slt').open(errors='replace')
                         if line.startswith(prefix) and line.strip().endswith('.app/Info.plist')
                         and line.strip()[len(prefix):].count('/') == 1})
        (root/'etc/staged-apps.plist').write_bytes(plistlib.dumps(staged, fmt=plistlib.FMT_BINARY))
    for name in ('extensions.plist','extensions.plist.sig'):
        p=a.inputs/'rootfs/System/Library/xpc'/name
        if p.exists():shutil.copy2(p,root/'xpc'/name)
    skeleton=subprocess.check_output([sys.executable,str(source/'sysimage/mkvarskel.py'),str(a.inputs/'rootfs.slt')]).decode()
    skeleton=skeleton.replace('l\t/usr/share/zoneinfo\t/private/var/db/timezone/zoneinfo',
        'l\t/usr/share/zoneinfo.default\t/private/var/db/timezone/zoneinfo')
    skeleton=skeleton.replace('l\t/var/db/timezone/zoneinfo/US/Pacific\t/private/var/db/timezone/localtime',
        'l\t/var/db/timezone/zoneinfo/Asia/Shanghai\t/private/var/db/timezone/localtime')
    # Copy tracked public seed files only, never ignored local keys or state.
    tracked=subprocess.check_output(['git','-C',str(source),'ls-files','userland/var'],text=True).splitlines()
    for rel in tracked:
        assert not (source/rel).is_symlink(), 'Seed sources must be tracked regular files'
        p=Path(rel).relative_to('userland/var');dst=root/'var'/p;dst.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(source/rel,dst)
    own=ROOT/'userland/nabu/var/mobile/Library/Preferences/com.apple.purplebuddy.plist'
    dest=root/'var/mobile/Library/Preferences/com.apple.purplebuddy.plist';dest.parent.mkdir(parents=True,exist_ok=True)
    prefs=plistlib.loads(dest.read_bytes()) if dest.exists() else {}
    prefs.update(plistlib.loads(own.read_bytes()));dest.write_bytes(plistlib.dumps(prefs))
    purplebuddy_label='com.apple.purplebuddy.budd'
    purplebuddy_path=root/'LaunchDaemons'/(purplebuddy_label+'.plist')
    purplebuddy_job=plistlib.loads(purplebuddy_path.read_bytes()) if purplebuddy_path.exists() else {}
    setup_assistant_policy={
        'job_label':purplebuddy_label,
        'job_present':purplebuddy_path.is_file(),
        'job_enabled':purplebuddy_job.get('Disabled') is not True,
        'mach_services':sorted(purplebuddy_job.get('MachServices',{})),
        'on_demand':purplebuddy_label in jobs.get('on_demand_allow',[]),
        'setup_done_seed':prefs.get('SetupDone'),
        'force_no_buddy_seed':prefs.get('ForceNoBuddy'),
        'native_setup_reason_interposed':False,
        'completion_markers_seeded':False,
    }
    if not (setup_assistant_policy['job_present'] and setup_assistant_policy['job_enabled']
            and setup_assistant_policy['on_demand'] and setup_assistant_policy['mach_services']
            and setup_assistant_policy['setup_done_seed'] is False
            and setup_assistant_policy['force_no_buddy_seed'] is False):
        raise ValueError(f'Invalid native Setup Assistant package policy: {setup_assistant_policy}')
    if any(key in prefs for key in ('SetupFinishedAllSteps','ActivationStateAcknowledged')):
        raise ValueError('Setup completion must be written by the native system flow')
    for p in sorted((root/'var').rglob('*')):
        if not p.is_file():continue
        rel=p.relative_to(root/'var').as_posix();owner=501 if rel.startswith('mobile/') else 0
        skeleton+=f'f\t644\t{owner}\t{owner}\t/private/var/{rel}\t/var/{rel}\n'
    skeleton+='d\t700\t501\t501\t/private/var/mobile/tmp\n'
    assert len(skeleton.encode())<16383 and skeleton.count('d\t')>50
    (root/'etc/var.skel').write_text(skeleton)
    injection=''
    if setup_library:
        target=root/'lib/libnabu.setup.dylib'
        shutil.copy2(setup_library,target);target.chmod(0o755)
        injection=setup_report['library']+' '+setup_report['process']+'\n'
    if input_library:
        target=root/'lib/libnabu.input.dylib'
        shutil.copy2(input_library,target);target.chmod(0o755)
        injection+=input_report['library']+' '+input_report['process']+'\n'
    if a.fairplay_trace:
        injection+='/redwood/lib/libnabu.fairplay-trace.dylib fairplayd.A2\n'
    if a.lockdown_timeout:
        injection+='/redwood/lib/libnabu.lockdown-timeout.dylib lockdownd'+(' checkpointd' if a.checkpoint_timeout else '')+(' atc' if a.atc_timeout else '')+'\n'
    if a.experience_compat:
        target = root/'lib/libnabu.experience.dylib'
        shutil.copy2(a.experience_compat, target)
        target.chmod(0o755)
        injection += ('/redwood/lib/libnabu.experience.dylib SpringBoard Preferences Spotlight MobileNotes '
                      'Reminders MobileSafari PaperBoard PosterBoard LegacyPoster LocalTest '
                      '\n')
        assert len(injection.encode()) < 512, 'kern.exec_inject has a 512-byte buffer'
    (root/'etc/inject.conf').write_bytes(injection.encode('utf-8'))
    (root/'etc/rc').write_text('exec /sbin/launchd.darwin\n')
    (root/'etc/motd').write_text('Darwin 20F66 on nabu; nabu-data=1 selects persistent APFS Data\n')
    metal_default=apply_to_root(root)
    images=[]
    sys.path.insert(0,str(source/'tools/apfs'))
    from mkapfs import read_tree,Volume,Container
    for label,tree in [('Boot',boot),('NabuInit',root)]:
        image=a.output/(label+'.apfs')
        nodes=read_tree(str(tree))
        bootstrap_permissions(nodes)
        volume=Volume(0,label,nodes,False,1683900000*1000000000,None,[])
        container=Container([volume],256,image.name)
        container.layout()
        container.write(str(image))
        run=subprocess.run([str(a.apfsck),'-c','-u','-w',str(image)],capture_output=True,check=True)
        (a.output/(label+'-apfsck.log')).write_bytes(run.stdout+run.stderr)
        with image.open('rb') as f:header=f.read(4096)
        assert header[32:36]==b'NXSB' and struct.unpack_from('<IQ',header,36)==(4096,image.stat().st_size//4096)
        images.append(image)
    if a.app_cryptex:
        image = a.output/'App.apfs'
        shutil.copy2(a.app_cryptex, image)
        with image.open('rb') as stream: header = stream.read(4096)
        assert header[32:36] == b'NXSB' and struct.unpack_from('<IQ', header, 36) == (4096, image.stat().st_size//4096)
        images.append(image)
    target=a.output/'bootstrap.apfs'
    with target.open('wb') as dest:
        for p in images:
            with p.open('rb') as src:shutil.copyfileobj(src,dest)
    assert target.stat().st_size<=256*1024*1024
    report={'bytes':target.stat().st_size,'sha256':digest(target),'containers':[{'name':p.name,'bytes':p.stat().st_size,'sha256':digest(p)} for p in images],
            'metal_frontend_default':metal_default,
            'source_programs':build,'input_metadata_sha256':digest(a.inputs/'inputs.json'),
            'jobs':len(list((root/'LaunchDaemons').glob('*.plist'))),
            'unix_metadata':{'owner':'root:wheel','directories':'0755','data_files':'0644','programs_and_libraries':'0755'},
            'jobs_policy_sha256':digest(ROOT/'userland/nabu/jobs.json'),
            'environment_overrides':jobs.get('environment_overrides',{}),
            'on_demand_allow': jobs.get('on_demand_allow', []),
            'service_restoration': service_restoration,
            'system_service_probe_enabled': a.system_service_probe is not None,
            'display_experience_compatibility_enabled': a.experience_compat is not None,
            'app_cryptex': ({'bootstrap_container': 2, 'mount': '/private/preboot/Cryptexes/App',
                             'source': str(a.app_cryptex)} if a.app_cryptex else None),
            'data_mode':'persistent APFS with nabu-data=1; RAM otherwise',
            'persistent_data_supported':True,'setup_assistant_skipped_in_seed':False,
            'setup_assistant_policy':setup_assistant_policy,
            'private_address_injections_enabled':setup_report is not None or input_report is not None,
            'input_bridge':input_report, 'power_trace_enabled': a.power_trace is not None,
            'capability_scan_enabled': a.capability_scan is not None,
            'stock_lockdown_probe_enabled': a.lockdown_probe is not None,
            'stock_lockdown_stack_sample_enabled': a.lockdown_stack_sample is not None,
            'stock_lockdown_hwinfo_timeout_enabled': a.lockdown_timeout is not None,
            'stock_checkpoint_hwinfo_timeout_enabled': a.checkpoint_timeout,
            'stock_atc_hwinfo_timeout_enabled': a.atc_timeout,
            'fairplay_trace_enabled': a.fairplay_trace is not None,
            'local_activation': ({'mode':'NabuLocalCompatibility',
                'program':'/redwood/sbin/local-activation',
                'required_bootarg':'nabu-local-activation=1',
                'apple_server_validated':False} if a.local_activation else None),
            'setup_compat':setup_report,'device_execution_validated':False,
            'filesystem_check':'apfsck -c -u -w passed for generated Boot and NabuInit containers; supplied App container geometry checked when present',
            'scope':'Local bootstrap image; source-built programs, supplied 20F66 metadata and optional original App cryptex; no device writes'}
    (a.output/'bootstrap-report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))


if __name__=='__main__':main()
