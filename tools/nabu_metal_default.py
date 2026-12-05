"""Apply and verify the project's qualified default Metal library."""
import argparse,hashlib,json,plistlib,shutil,subprocess
from pathlib import Path
from check_darwinboot_8796 import host_command,host_path
from nabu_codesign import check_signature
ROOT=Path(__file__).resolve().parents[1]

def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def qualified_default():
    config=json.loads((ROOT/'configs/nabu-metal-default.json').read_text())
    directory=ROOT/config['artifact_directory'];library=directory/config['library']
    assert library.stat().st_size==config['bytes'] and sha(library)==config['binary_sha256'],'Project default Metal artifact is missing or stale'
    assert config['native_contract_device_verified'] and config['application_user_verified'],'Default Metal requires native and application verification'
    check_signature(library,plistlib.loads((directory/'entitlements.plist').read_bytes()))
    return config,library

def receipt(config):
    return {key:config[key] for key in ['release','artifact_directory','binary_sha256','bytes','runtime_path','verification']}

def apply_to_root(root):
    config,library=qualified_default();target=Path(root)/'sbin'/config['library'];target.parent.mkdir(parents=True,exist_ok=True)
    if not target.exists() or sha(target)!=config['binary_sha256']:shutil.copyfile(library,target)
    target.chmod(0o755);assert sha(target)==config['binary_sha256']
    return receipt(config)

def verify_bootstrap_default(bootstrap,report):
    config,_=qualified_default();record=report.get('metal_frontend_default')
    assert record==receipt(config),'Bootstrap must be rebuilt with tools/nabu_metal_default.py and the current project default Metal'
    part=next(c for c in report['containers'] if c['name']=='NabuInit.apfs')
    init=Path(bootstrap).with_name('NabuInit.apfs')
    assert init.stat().st_size==part['bytes'] and sha(init)==part['sha256'],'NabuInit container differs from its report'
    offset=sum(c['bytes'] for c in report['containers'][:report['containers'].index(part)])
    with Path(bootstrap).open('rb') as f:
        f.seek(offset);assert hashlib.sha256(f.read(part['bytes'])).hexdigest()==part['sha256'],'Combined bootstrap contains a different NabuInit'
    reader=ROOT/'build/nabu-audio-apfs-reader/apfs-tool'
    raw=subprocess.check_output(host_command([host_path(reader),'cat',host_path(init),'/sbin/'+config['library']]))
    assert hashlib.sha256(raw).hexdigest()==config['binary_sha256'],'Actual APFS Metal library is not the project default'
    return record

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path);p.add_argument('--check-root',type=Path);p.add_argument('--bootstrap',type=Path);a=p.parse_args()
    config,_=qualified_default()
    if a.root:result=apply_to_root(a.root)
    elif a.check_root:
        assert sha(a.check_root/'sbin'/config['library'])==config['binary_sha256'],'Root contains an old Metal frontend'
        result=receipt(config)
    elif a.bootstrap:result=verify_bootstrap_default(a.bootstrap,json.loads(a.bootstrap.with_name('bootstrap-report.json').read_text()))
    else:result=receipt(config)
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
