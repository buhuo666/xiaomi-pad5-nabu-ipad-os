"""Native HakiOS promotion. The archived 054 tree is not a 145 build input."""
import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LIBRARY = 'libhackios001-metal.dylib'
TARGET = '/sbin/' + LIBRARY


def digest(data):
    return hashlib.sha256(data).hexdigest()


def default():
    branch = json.loads((ROOT / 'configs/gpu-branch.json').read_bytes())
    if branch['branch'] != 'gpu/hackios':
        raise ValueError('Expected the gpu/hackios branch configuration')
    selector = branch['metal_default_config']
    manifest = json.loads((ROOT / selector).read_bytes())
    if (manifest['route'] != 'hackios' or manifest['runtime_path'] != '/redwood' + TARGET
            or manifest['library'] != LIBRARY):
        raise ValueError('Not the native HakiOS Metal route')
    return manifest


def apply_to_root(entries, driver):
    """Replace the native payload in an unpacked 145 bootstrap, preserving metadata."""
    manifest = default()
    data = Path(driver).read_bytes()
    if len(data) != manifest['bytes'] or digest(data) != manifest['binary_sha256']:
        raise ValueError('Driver differs from the accepted build')
    metadata, old = entries[TARGET]
    if digest(old) not in (manifest['baseline_driver_sha256'], manifest['binary_sha256']):
        raise ValueError('Unknown native driver; refusing an implicit downgrade')
    entries[TARGET] = (metadata, data)
    return manifest['release']


def prepare(plugin, command, output):
    """Reproduce the exact tested translation units from the two pinned inputs."""
    manifest = default()
    files = {'HakiosMetalCA.m': plugin, 'command.cpp': command}
    generated = {}
    for name, path in files.items():
        item = manifest['sources'][name]
        raw = path.read_bytes().replace(b'\r\n', b'\n')
        if digest(raw) != item['before_sha256']:
            raise ValueError('Unexpected baseline: ' + name)
        content = raw.decode('utf-8')
        if name == 'HakiosMetalCA.m':
            start = content.index('static NSData *\nhm_glesir_to_air(id function, NSData *own)\n{')
            end = content.index('static NSData *\nhm_bitcode_for(', start)
            bridge = (ROOT / item['bridge']).read_text(encoding='utf-8')
            content = content[:start] + bridge.rstrip('\n') + '\n\n' + content[end:]
        else:
            # Do not release strong IOSurface references from a global destructor
            # after the transport cache's lock may already have been destroyed.
            declaration = 'std::vector<RecentSurface> gRecentSurfaces;'
            if content.count(declaration) != 1:
                raise ValueError('Unexpected surface cache declaration')
            content = content.replace(declaration, '[[clang::no_destroy]] ' + declaration)
        generated[name] = content.encode('utf-8')
        if digest(generated[name]) != item['after_sha256']:
            raise ValueError('Output differs from tested source: ' + name)
    output.mkdir(parents=True, exist_ok=False)
    for name, raw in generated.items():
        (output / name).write_bytes(raw)
    return manifest['release']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plugin', type=Path, help='145 HakiosMetalCA.m')
    parser.add_argument('command', type=Path, help='124 command.cpp as used by 145')
    parser.add_argument('output', type=Path, help='New output directory')
    args = parser.parse_args()
    print(prepare(args.plugin, args.command, args.output))
