"""Apply the promoted non-GPU Common Mainline auth bundle to an APFS entry map.

Both GPU branches (m2vk and hackios) call apply_common_auth(wanted, before)
when packaging a bootstrap-install.apfs so Apple ID and App Store sign-in
stay working identically on every GPU candidate.
"""
import hashlib
import json
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / 'configs/nabu-common-mainline.json'


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def apply_common_auth(wanted: dict, before: dict) -> dict:
    """Overlay verified non-GPU auth dylibs and /etc/inject.conf rules onto wanted.

    Returns a summary dict of added/updated paths and SHA256 hashes.
    """
    cfg = json.loads(CONFIG_PATH.read_bytes())
    assert cfg['mainline_role'] == 'non-gpu-common-mainline'
    assert not cfg.get('fairplay_drm_decryption_included', True)

    # Borrow file metadata template from an existing /lib/*.dylib entry.
    template_key = next(
        k for k in before if k.startswith('/lib/') and k.endswith('.dylib') and before[k][1] is not None
    )
    template_meta = list(before[template_key][0])
    template_meta[1] = stat.S_IFREG | 0o755

    added_lib_count = 0
    applied = []
    for entry in cfg['auth_libraries']:
        src = ROOT / entry['source_artifact']
        blob = src.read_bytes()
        assert _sha256(blob) == entry['sha256'], f"SHA256 mismatch for {entry['name']}"
        target = entry['target_apfs_path']
        if target not in wanted:
            added_lib_count += 1
        wanted[target] = (tuple(template_meta), blob)
        applied.append({'path': target, 'revision': entry['revision'], 'bytes': len(blob), 'sha256': entry['sha256']})

    if added_lib_count > 0 and '/lib' in wanted:
        lib_meta = list(wanted['/lib'][0])
        lib_meta[10] += added_lib_count
        wanted['/lib'] = (tuple(lib_meta), None)

    # Overlay auth daemon binary and LaunchDaemon plist (e.g. /sbin/nabu_anisetted + /LaunchDaemons/org.nabu.anisetted.plist).
    dir_added = {}
    for entry in cfg.get('auth_daemon', []):
        src = ROOT / entry['source_artifact']
        blob = src.read_bytes()
        assert _sha256(blob) == entry['sha256'], f"SHA256 mismatch for {entry['name']}"
        target = entry['target_apfs_path']
        parent = target.rsplit('/', 1)[0] or '/'
        mode_bits = int(entry.get('mode', '0755'), 8)
        meta = list(template_meta)
        meta[1] = stat.S_IFREG | mode_bits
        if target not in wanted:
            dir_added[parent] = dir_added.get(parent, 0) + 1
        wanted[target] = (tuple(meta), blob)
        applied.append({'path': target, 'revision': 'daemon', 'bytes': len(blob), 'sha256': entry['sha256']})

    for parent, delta in dir_added.items():
        if parent in wanted:
            pmeta = list(wanted[parent][0])
            pmeta[10] += delta
            wanted[parent] = (tuple(pmeta), None)

    # Update /etc/inject.conf idempotently: strip any legacy auth lines for these targets, append canonical block.
    conf_key = '/etc/inject.conf'
    assert conf_key in wanted and wanted[conf_key][1] is not None
    existing_lines = wanted[conf_key][1].decode('utf-8').splitlines()
    auth_markers = (
        'libnabu.anisette16.dylib',
        'libnabu.keychain16.dylib',
        'libnabu.appleaccount16.dylib',
        'libnabu.store16.dylib',
        'libnabu.icloud16.dylib',
        'libnabu.apns16.dylib',
        'libnabu.compat16.dylib',
    )
    filtered = [line for line in existing_lines if not any(m in line for m in auth_markers)]
    merged = '\n'.join(filtered + cfg['inject_conf_lines']) + '\n'
    wanted[conf_key] = (wanted[conf_key][0], merged.encode('utf-8'))

    return {
        'auth_bundle_version': cfg['auth_bundle_version'],
        'applied': applied,
        'added_lib_count': added_lib_count,
        'inject_conf_sha256': _sha256(merged.encode('utf-8')),
    }
