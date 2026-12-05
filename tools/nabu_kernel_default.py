"""Resolve the exact device-tested default kernel and its accepted VM sources."""
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def qualified_default():
    config=json.loads((ROOT/'configs/nabu-kernel-default.json').read_text())
    assert config['device_verified'] and config['user_accepted']
    folder=ROOT/config['artifact_directory'];kernel=folder/config['kernel']
    assert kernel.stat().st_size==config['kernel_bytes'] and sha(kernel)==config['kernel_sha256'],'Default kernel artifact is missing or stale'
    assert sha(folder/config['object'])==config['object_sha256'],'Accepted VM object differs'
    assert sha(folder/config['prelink_report'])==config['prelink_report_sha256'],'Default kernel prelink metadata differs'
    manifest=json.loads((ROOT/config['source_manifest']).read_text())
    for name,digest in manifest.items():
        assert Path(name).name==name
        assert sha(ROOT/config['source_directory']/name)==digest,'Default VM overlay differs: '+name
    return config,kernel
if __name__=='__main__':
    config,kernel=qualified_default()
    print(json.dumps(dict(release=config['release'],kernel=str(kernel),sha256=config['kernel_sha256']),indent=2))
