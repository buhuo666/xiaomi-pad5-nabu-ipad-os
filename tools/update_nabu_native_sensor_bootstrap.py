#!/usr/bin/env python3
"""Add the real-source HID owner and optional ALS bridge to a FastRPC bootstrap."""
import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys

from check_darwinboot_8796 import host_command, host_path
from package_nabu_userland import bootstrap_permissions

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src/hakios-8796/tools/apfs'))
from mkapfs import read_tree, Volume, Container


def native_readback(image, files, work, output, name):
    """Run the existing native reader for every expected file in one host process."""
    manifest=work/(name+'-manifest.json')
    manifest.write_text(json.dumps([{'path':path,'source':host_path(source)} for path,source in files],indent=2)+'\n')
    result_path=output/(name+'.json')
    script='''import json, pathlib, subprocess, sys
tool, image, manifest, destination = sys.argv[1:]
results = []
for item in json.loads(pathlib.Path(manifest).read_text()):
    result = subprocess.run([tool, 'cat', image, item['path']], capture_output=True, check=True)
    expected = pathlib.Path(item['source']).read_bytes()
    if result.stdout != expected:
        raise ValueError('Native APFS readback differs: ' + item['path'])
    results.append({'path':item['path'], 'bytes':len(expected), 'native_readback_equal':True})
pathlib.Path(destination).write_text(json.dumps(results,indent=2)+'\\n')
print('PASS:', len(results), 'native APFS file readbacks')
'''
    print(f'Checking {len(files)} native APFS file readbacks: {name}',flush=True)
    result=subprocess.run(host_command(['python3','-c',script,
        host_path(ROOT/'build/nabu-audio-apfs-reader/apfs-tool'),host_path(image),
        host_path(manifest),host_path(result_path)]),capture_output=True)
    (output/(name+'.log')).write_bytes(result.stdout+result.stderr)
    result.check_returncode()
    return json.loads(result_path.read_text())


def inject_libraries(configuration, process):
    libraries=[]
    for line in configuration.splitlines():
        fields=line.split()
        if len(fields)>1 and process in fields[1:]:
            libraries.extend(fields[0].split(':'))
    return libraries


def add_brightness(root, directory):
    build=json.loads((directory/'build-report.json').read_text())
    if build['result']!='signed_not_run' or build['target']!='arm64-apple-ios16.5' or not build['host_tests_passed']:
        raise ValueError('Expected the signed ALS bridge with passing real-CF host tests')
    library='/redwood/lib/libnabu.sensor-brightness.dylib'
    binary=directory/build['binary']['file']
    target=root/'lib/libnabu.sensor-brightness.dylib'
    shutil.copyfile(binary,target)

    # launchd filters DYLD_ job variables. The existing kernel injection path
    # in hakios.patch exec_inject_env is what actually loads input/Hall after
    # nabu-metal-wait-exec execs the original backboardd.
    configuration=root/'etc/inject.conf'
    original=configuration.read_bytes()
    inherited=inject_libraries(original.decode(), 'backboardd')
    updated=original
    if library not in inherited:
        updated += (b'' if updated.endswith(b'\n') else b'\n') + (library+' backboardd\n').encode()
    payload=updated.rstrip(b'\n ').replace(b'\n',b';')+b'\0'
    if len(payload)>=512:
        raise ValueError('ALS injection configuration exceeds the actual 512-byte kern.exec_inject buffer')
    configuration.write_bytes(updated)

    job_path=root/'LaunchDaemons/com.apple.backboardd.plist'
    before=plistlib.loads(job_path.read_bytes())
    job=plistlib.loads(job_path.read_bytes())
    environment=job.setdefault('EnvironmentVariables',{})
    existing=environment.get('DYLD_INSERT_LIBRARIES','')
    libraries=existing.split(':') if existing else []
    for item in [*inherited,library]:
        if item not in libraries:libraries.append(item)
    environment['DYLD_INSERT_LIBRARIES']=':'.join(libraries)
    job_path.write_bytes(plistlib.dumps(job,fmt=plistlib.FMT_BINARY))
    if {k:v for k,v in before.items() if k!='EnvironmentVariables'} != {k:v for k,v in job.items() if k!='EnvironmentVariables'}:
        raise ValueError('Backboardd program/arguments or other job fields changed')
    if any(job['EnvironmentVariables'].get(k)!=v for k,v in before.get('EnvironmentVariables',{}).items() if k!='DYLD_INSERT_LIBRARIES'):
        raise ValueError('An existing backboardd environment value changed')
    if not configuration.read_bytes().startswith(original):
        raise ValueError('An existing kernel injection rule changed')
    return {
        'source':str(directory.resolve()),'build_report':build,'library':library,
        'required_boot_argument':'nabu-sensor-brightness=1','backboardd_before':before,'backboardd_after':job,
        'original_job_fields_preserved':True,'existing_dyld_libraries':existing,
        'inherited_kernel_libraries':inherited,'dyld_libraries':libraries,
        'kernel_injection_config_bytes':len(updated),'kernel_injection_payload_bytes':len(payload),
        'original_injection_rules_preserved':True,'corebrightness_runtime_verified':False,
        'automatic_brightness_verified':False,
    }, [('/lib/libnabu.sensor-brightness.dylib',binary),
        ('/LaunchDaemons/com.apple.backboardd.plist',job_path),('/etc/inject.conf',configuration)]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--baseline-tree',type=Path,required=True,
                        help='Retained tree containing the baseline NabuInit root directory')
    parser.add_argument('--daemon',type=Path,required=True,help='Reviewed daemon build directory')
    parser.add_argument('--brightness',type=Path,help='Reviewed ALS brightness bridge build directory')
    parser.add_argument('--axes',required=True,help='Explicit candidate signed axis permutation, e.g. 1,2,3')
    parser.add_argument('--work',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    axes=[int(value) for value in args.axes.split(',')]
    if len(axes)!=3 or sorted(abs(value) for value in axes)!=[1,2,3]:
        parser.error('--axes must be a signed permutation of 1,2,3')
    build=json.loads((args.daemon/'build-report.json').read_text())
    if build['result']!='signed_not_run' or build['target']!='arm64-apple-ios16.5' or build['source_abi_version']!=1:
        raise ValueError('Expected the signed iOS16.5 NabuSensorSource ABI1 daemon')
    if build['entitlements']!={'com.apple.private.hid.client.event-dispatch':True}:
        raise ValueError('Daemon profile differs from the original 20F66 virtual-service gate')
    report=json.loads((args.baseline/'bootstrap-report.json').read_text())
    if report['fastrpc_archive']['missing_soc0_files']:
        raise ValueError('Use the complete original FastRPC archive')
    args.work.mkdir(parents=True,exist_ok=False)
    args.output.mkdir(parents=True,exist_ok=False)
    baseline_files=[('/'+path.relative_to(args.baseline_tree/'root').as_posix(),path)
        for path in sorted((args.baseline_tree/'root').rglob('*')) if path.is_file()]
    baseline_readbacks=native_readback(args.baseline/'NabuInit.apfs',baseline_files,args.work,args.output,'baseline-native-readbacks')
    shutil.copytree(args.baseline_tree/'root',args.work/'root')
    binary=args.daemon/build['binary']['file']
    shutil.copyfile(binary,args.work/'root/sbin/nabu-sensor-daemon')
    label='org.nabu.sensor-daemon'
    arguments=['/redwood/sbin/nabu-sensor-daemon','--axes',','.join(str(value) for value in axes)]
    job={'Label':label,'ProgramArguments':arguments,'RunAtLoad':True,'UserName':'root',
         'StandardOutPath':'/dev/console','StandardErrorPath':'/dev/console'}
    job_path=args.work/'root/LaunchDaemons'/f'{label}.plist'
    job_path.write_bytes(plistlib.dumps(job,fmt=plistlib.FMT_BINARY))
    changed=[('/sbin/nabu-sensor-daemon',binary),(f'/LaunchDaemons/{label}.plist',job_path)]
    brightness=None
    if args.brightness:
        brightness,brightness_files=add_brightness(args.work/'root',args.brightness)
        changed.extend(brightness_files)
    changed_paths={path for path,source in changed}
    preserved=[]
    for path,source in baseline_files:
        if path in changed_paths:continue
        copied=args.work/'root'/path.lstrip('/')
        if copied.read_bytes()!=source.read_bytes():raise ValueError('Retained file changed: '+path)
        preserved.append(path)

    nodes=read_tree(str(args.work/'root'));bootstrap_permissions(nodes)
    init=args.output/'NabuInit.apfs'
    volume=Volume(0,'NabuInit',nodes,False,1683900000*1000000000,None,[])
    container=Container([volume],256,init.name);container.layout();container.write(str(init))
    checked=subprocess.run(host_command([host_path(ROOT/'build/apfsprogs/apfsck/apfsck'),
        '-c','-u','-w',host_path(init)]),capture_output=True)
    (args.output/'NabuInit-apfsck.log').write_bytes(checked.stdout+checked.stderr)
    checked.check_returncode()
    expected=[('/'+path.relative_to(args.work/'root').as_posix(),path)
        for path in sorted((args.work/'root').rglob('*')) if path.is_file()]
    all_readbacks=native_readback(init,expected,args.work,args.output,'native-readbacks')
    readbacks=[item for item in all_readbacks if item['path'] in changed_paths]
    preserved_containers=[]
    for name in ('Boot.apfs','App.apfs'):
        shutil.copyfile(args.baseline/name,args.output/name)
        if (args.baseline/name).read_bytes()!=(args.output/name).read_bytes():raise ValueError('Preserved container differs: '+name)
        preserved_containers.append({'name':name,'bytes':(args.output/name).stat().st_size,'byte_equal':True})
    combined=args.output/'bootstrap.apfs'
    with combined.open('wb') as output:
        for name in ('Boot.apfs','NabuInit.apfs','App.apfs'):
            with (args.output/name).open('rb') as source:shutil.copyfileobj(source,output)
    if combined.stat().st_size>256*1024*1024:raise ValueError('Bootstrap exceeds image budget')
    report.update(bytes=combined.stat().st_size,sha256=hashlib.sha256(combined.read_bytes()).hexdigest(),
                  device_execution_validated=False,deployed=False)
    report['jobs']=len(list((args.work/'root/LaunchDaemons').glob('*.plist')))
    for item in report['containers']:
        if item['name']=='NabuInit.apfs':
            item.update(bytes=init.stat().st_size,sha256=hashlib.sha256(init.read_bytes()).hexdigest())
    report['native_sensor_owner']={
        'source':str(args.daemon.resolve()),'build_report':build,'job':job,
        'baseline':str(args.baseline.resolve()),'baseline_tree':str(args.baseline_tree.resolve()),
        'axes':axes,'axes_six_face_verified':False,'native_readbacks':readbacks,
        'baseline_native_readback_files':len(baseline_readbacks),'native_readback_files':len(all_readbacks),
        'preserved_files':preserved,'preserved_file_count':len(preserved),
        'preserved_containers':preserved_containers,
        'native_kernel_required':'nabu-slpi=4 with a device-supported nabu-ssc-clock domain',
        'requires_real_source':True,'hid_authority_runtime_verified':False,
        'coremotion_verified':False,'rotation_verified':False,'automatic_brightness_verified':False}
    if brightness:report['native_sensor_brightness']=brightness
    report['filesystem_check']='NabuInit apfsck, complete baseline/root native file readbacks, retained file comparisons and Boot/App byte comparisons passed'
    (args.output/'bootstrap-report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'bootstrap':str(combined.resolve()),'bytes':combined.stat().st_size,
        'native_readbacks':readbacks,'native_readback_files':len(all_readbacks),
        'preserved_file_count':len(preserved),'preserved_containers':preserved_containers,
        'brightness_required_boot_argument':brightness['required_boot_argument'] if brightness else None,
        'axes_candidate':axes,'device_execution':False},indent=2))


if __name__=='__main__':main()
