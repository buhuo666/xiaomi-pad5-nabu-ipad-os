#!/usr/bin/env python3
"""Build nabu_fpdec (arm64 iOS 16.5) from the ported 16.5 source.

The source is the reference redwood_fpdec.c as already adapted for nabu in
artifacts/GPU389-test-r9/source/redwood_fpdec.c (paths under /private/var/nabu_auth,
tool name nabu_fpdec, default ldid /var/jb/usr/bin/ldid).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import plistlib
import subprocess
import sys

ROOT = Path('D:/github-IOS/XIAOMI_PAD5-NABU')
HERE = Path(__file__).resolve().parent
BUILD = Path('D:/NabuBuild/fairplay-store-port-20261210')
SRC = ROOT / 'userland/fpdec/redwood_fpdec.c'
SDK = ROOT / 'build/nabu-app-store-store-03/sources/SDK/iPhoneOS16.5.sdk'
LDID = Path('D:/NabuBuild/hackios031/ldid-bundle-adhoc')
OUT = BUILD / 'nabu_fpdec'
OBJ = BUILD / 'nabu_fpdec.o'


def wsl_path(p: Path) -> str:
    return '/mnt/d' + p.resolve().as_posix()[2:]


def run(cmd: list[str], label: str) -> None:
    full = ['wsl', '-d', 'Ubuntu-24.04', '--', 'bash', '-lc',
            'source ~/.nabu-env.sh; ' + ' '.join(cmd)]
    proc = subprocess.run(full, capture_output=True)
    (BUILD / (label + '.log')).write_bytes(proc.stdout + proc.stderr)
    if proc.returncode:
        sys.stderr.write((proc.stdout + proc.stderr).decode(errors='replace')[-6000:])
        proc.check_returncode()


def main() -> None:
    ent = {
        'platform-application': True,
        'com.apple.private.security.no-container': True,
        'com.apple.private.security.no-sandbox': True,
    }
    (BUILD / 'fpdec.entitlements.plist').write_bytes(plistlib.dumps(ent))
    run([
        'clang-18', '-target', 'arm64-apple-ios16.5', '-isysroot', wsl_path(SDK),
        '-Os', '-std=c11', '-Wall', '-Wextra', '-Werror', '-c',
        wsl_path(SRC), '-o', wsl_path(OBJ),
    ], 'fpdec-compile')
    run([
        'ld64.lld-18', '-arch', 'arm64', '-platform_version', 'ios', '16.5', '16.5',
        '-syslibroot', wsl_path(SDK), '-adhoc_codesign',
        wsl_path(OBJ), '-lSystem', '-o', wsl_path(OUT),
    ], 'fpdec-link')
    run([wsl_path(LDID), '-S' + wsl_path(BUILD / 'fpdec.entitlements.plist'),
         '-Cadhoc', '-Iorg.nabu.nabu_fpdec', wsl_path(OUT)], 'fpdec-sign')
    report = {
        'tool': str(OUT),
        'bytes': OUT.stat().st_size,
        'sha256': hashlib.sha256(OUT.read_bytes()).hexdigest(),
        'source': str(SRC),
        'source_sha256': hashlib.sha256(SRC.read_bytes()).hexdigest(),
    }
    (BUILD / 'fpdec-build.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report))


if __name__ == '__main__':
    main()
