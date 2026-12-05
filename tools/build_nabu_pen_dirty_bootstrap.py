#!/usr/bin/env python3
"""Assemble the combined 256 frontend, stylus bridge and dirty-page bootstrap."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import stat
import subprocess
import sys

from package_nabu_userland import bootstrap_permissions
from check_darwinboot_8796 import host_command, host_path
from nabu_metal_default import qualified_default, apply_to_root, sha as metal_sha

def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    metal_config,metal_library=qualified_default()
    for name in ('baseline', 'baseline-tree', 'stylus', 'dependency-root', 'work', 'output'):
        p.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    p.add_argument('--frontend',type=Path,default=metal_library.parent)
    a = p.parse_args()
    baseline = a.baseline.resolve()
    work = a.work.resolve()
    output = a.output.resolve()
    report = json.loads((baseline / 'bootstrap-report.json').read_text())
    shutil.copytree(a.baseline_tree.resolve(), work)
    output.mkdir(parents=True, exist_ok=False)
    root = work / 'root'
    assert metal_sha(a.frontend/'libnabu-metal-frontend.dylib')==metal_config['binary_sha256'],'Use the project default Metal frontend'
    frontend = root / 'sbin/libnabu-metal-frontend.dylib'
    stylus = root / 'lib/libnabu.stylus.dylib'
    shutil.copyfile(a.frontend.resolve() / 'libnabu-metal-frontend.dylib', frontend)
    report['metal_frontend_default']=apply_to_root(root)
    shutil.copyfile(a.stylus.resolve() / 'libnabu.stylus.dylib', stylus)
    frontend.chmod(stat.S_IFREG | 0o755)
    stylus.chmod(stat.S_IFREG | 0o755)
    config = root / 'etc/inject.conf'
    lines = [line for line in config.read_text().splitlines()
             if line.strip() and 'libnabu.ca-timer.dylib' not in line]
    stylus_line = '/redwood/lib/libnabu.stylus.dylib backboardd'
    if stylus_line not in lines:
        lines.append(stylus_line)
    config.write_text('\n'.join(lines) + '\n', newline='\n')
    sys.path.insert(0, str(a.dependency_root.resolve() / 'src/hakios-8796/tools/apfs'))
    from mkapfs import Container, Volume, read_tree
    nodes = read_tree(str(root))
    bootstrap_permissions(nodes)
    nodes.children['metal-addons'].children['NativeAdrenoMetal.bundle'].children['NativeAdrenoMetal'].mode = stat.S_IFREG | 0o755
    image = output / 'NabuInit.apfs'
    container = Container([Volume(0, 'NabuInit', nodes, False, 1683900000 * 1000000000, None, [])], 256, image.name)
    container.layout()
    container.write(str(image))
    apfsck = subprocess.run(host_command([host_path(a.dependency_root.resolve() / 'build/apfsprogs/apfsck/apfsck'), '-c', '-u', '-w', host_path(image)]), capture_output=True)
    (output / 'NabuInit-apfsck.log').write_bytes(apfsck.stdout + apfsck.stderr)
    apfsck.check_returncode()
    reader = a.dependency_root.resolve() / 'build/nabu-audio-apfs-reader/apfs-tool'
    for rel in ('/sbin/libnabu-metal-frontend.dylib', '/lib/libnabu.stylus.dylib', '/etc/inject.conf'):
        got = subprocess.run(host_command([host_path(reader), 'cat', host_path(image), rel]), capture_output=True, check=True).stdout
        assert got == (root / rel.lstrip('/')).read_bytes(), rel
    for name in ('Boot.apfs', 'App.apfs'):
        shutil.copyfile(baseline / name, output / name)
    combined = output / 'bootstrap.apfs'
    with combined.open('wb') as dst:
        for name in ('Boot.apfs', 'NabuInit.apfs', 'App.apfs'):
            with (output / name).open('rb') as src:
                shutil.copyfileobj(src, dst)
    assert combined.stat().st_size <= 256 * 1024 * 1024
    report.update(bytes=combined.stat().st_size, sha256=digest(combined), device_execution_validated=False,
                  stylus_bridge={'library':'/redwood/lib/libnabu.stylus.dylib','process':'backboardd',
                                 'source_build':str(a.stylus.resolve() / 'build-report.json'),
                                 'bytes':stylus.stat().st_size,'sha256':digest(stylus)},
                  dirty_pages_enabled=True, dirty_page_device='nabu-dirty',
                  copied_repair_256=dict(report.get('copied_repair_256', {}),
                      changed_files=['sbin/libnabu-metal-frontend.dylib','lib/libnabu.stylus.dylib','etc/inject.conf'],
                      kernel_rebuilt=True, dirty_pages_enabled=True, performance_tested=False))
    for item in report['containers']:
        if item['name'] == 'NabuInit.apfs':
            item.update(bytes=image.stat().st_size, sha256=digest(image))
        elif item['name'] == 'bootstrap.apfs':
            item.update(bytes=combined.stat().st_size, sha256=digest(combined))
    (output / 'bootstrap-report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'result':'assembled-not-run','bytes':combined.stat().st_size,
                      'stylus_sha256':digest(stylus),'dirty_pages_enabled':True}))

if __name__ == '__main__':
    main()
