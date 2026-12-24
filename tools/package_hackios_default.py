"""Build the accepted native Metal bootstrap offline, without editing any trial."""
import argparse
import json
import plistlib
import sys
import tempfile
import zipfile
from pathlib import Path

from hackios_metal import TARGET, apply_to_root, default, digest


def package(workspace, driver_path, destination):
    if destination.exists():
        raise FileExistsError(destination)
    hakios = workspace / 'HACKIOS-NABU'
    system = workspace / 'XIAOMI_PAD5-NABU'
    sys.path[:0] = [str(system / 'tools'), str(hakios / 'analysis/hackios145'),
                    str(hakios / 'analysis/hackios030')]
    import build_candidate as builder
    from nabu_codesign import check_signature

    config = default()
    base = hakios / 'artifacts' / (config['baseline_release'] + '-camera-air-gpu')
    baseline = json.loads((base / 'validation.json').read_bytes())
    source = (base / 'bootstrap-install.apfs').read_bytes()
    if (not baseline['passed'] or baseline['trial'] != config['baseline_release']
            or digest(source) != config['baseline_bootstrap_sha256']
            or digest((base / 'kernel.macho').read_bytes()) != config['baseline_kernel_sha256']):
        raise ValueError('Unexpected base bootstrap or kernel')
    images = builder.images
    prefix, volume, suffix = images.segments(source)
    before, ids = images.inspect(volume)
    if len(before) != 580 or digest(before[TARGET][1]) != config['baseline_driver_sha256']:
        raise ValueError('Unexpected baseline content')
    wanted = dict(before)
    if apply_to_root(wanted, driver_path) != config['release']:
        raise ValueError('Default selection changed during packaging')
    entitlements = plistlib.loads((hakios / 'artifacts/hackios001-render/entitlements.plist').read_bytes())
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix='metal-repack-') as tmp:
        temp = Path(tmp)
        driver = temp / config['library']
        driver.write_bytes(wanted[TARGET][1])
        check_signature(driver, entitlements)
        builder.H = temp
        packed = prefix + builder.build_volume(wanted, temp) + suffix
        head, rebuilt, tail = images.segments(packed)
        after, ids_after = images.inspect(rebuilt)
        changes = sorted(k for k in before if before[k] != after.get(k))
        if (head != prefix or tail != suffix or changes != [TARGET] or after != wanted
                or ids != ids_after or before[TARGET][0] != after[TARGET][0]):
            raise ValueError('APFS round-trip or metadata mismatch')
        result = dict(release=config['release'], base_trial=config['baseline_release'],
                      kernel_sha256=config['baseline_kernel_sha256'],
                      baseline_bootstrap_sha256=digest(source), bootstrap_sha256=digest(packed),
                      bootstrap_bytes=len(packed), driver_sha256=digest(after[TARGET][1]),
                      driver_bytes=len(after[TARGET][1]), changed_paths=changes, entries=len(after),
                      signature_checked=True, apfsck_passed=True, full_readback=True,
                      package_type='offline bootstrap component only', device_operations=False)
        files = {'bootstrap-install.apfs': packed,
                 'validation.json': (json.dumps(result,indent=2)+'\n').encode()}
        archive = temp / 'bootstrap.zip'
        with zipfile.ZipFile(archive, 'x', zipfile.ZIP_DEFLATED, compresslevel=5) as z:
            for name, data in files.items():
                z.writestr(name, data)
        with zipfile.ZipFile(archive) as z:
            if set(z.namelist()) != set(files) or any(z.read(k) != data for k,data in files.items()):
                raise ValueError('Archive readback mismatch')
        result['archive_sha256'] = digest(archive.read_bytes())
        result['archive_bytes'] = archive.stat().st_size
        archive.rename(destination)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='New component zip on D:')
    parser.add_argument('--workspace', type=Path, required=True,
                        help='Root of the local HACKIOS-NABU and XIAOMI_PAD5-NABU builds')
    parser.add_argument('--driver', type=Path, required=True, help='Signed native driver for this default')
    args = parser.parse_args()
    if args.output.resolve().drive.upper() != 'D:' or args.output.suffix.lower() != '.zip':
        parser.error('Expected a new .zip under D:')
    print(json.dumps(package(args.workspace.resolve(), args.driver.resolve(), args.output.resolve()), indent=2))
