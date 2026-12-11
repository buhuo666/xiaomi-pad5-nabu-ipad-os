import hashlib, json, plistlib, subprocess, sys
from pathlib import Path

H = Path(__file__).resolve().parent
R = H.parents[1]
B = Path('D:/NabuBuild/GPU389-akd2')
B.mkdir(exist_ok=True)
sys.path.insert(0, str(R / 'tools'))
from nabu_codesign import check_signature

def hp(p):
    return '/mnt/d' + p.resolve().as_posix()[2:]

sdk = R / 'build/nabu-app-store-store-03/sources/SDK/iPhoneOS16.5.sdk'
obj = B / 'nabu_akd16.o'
out = B / 'libnabu.anisette16.dylib'
ent = {
    'platform-application': True,
    'com.apple.private.security.no-container': True,
    'com.apple.private.security.no-sandbox': True,
}
ep = B / 'ent.plist'
ep.write_bytes(plistlib.dumps(ent))

cmds = [
    ['clang-18', '-target', 'arm64-apple-ios16.5', '-isysroot', hp(sdk), '-Os', '-Wall', '-Wextra', '-Werror', '-fobjc-arc', '-fblocks', '-c', hp(H / 'nabu_akd16.m'), '-o', hp(obj)],
    ['ld64.lld-18', '-arch', 'arm64', '-dylib', '-platform_version', 'ios', '16.5', '16.5', '-syslibroot', hp(sdk), '-install_name', '/private/var/nabu_auth/akd389b/libnabu.anisette16.dylib', '-adhoc_codesign', hp(obj), '-lSystem', '-lobjc', '-framework', 'Foundation', '-o', hp(out)],
    ['/mnt/d/NabuBuild/hackios031/ldid-bundle-adhoc', '-S' + hp(ep), '-Cadhoc', '-Iorg.nabu.anisette16.v2', hp(out)],
]
for i, c in enumerate(cmds):
    p = subprocess.run(['wsl', '-d', 'Ubuntu-24.04', '--', *c], capture_output=True)
    (B / f'{i}.log').write_bytes(p.stdout + p.stderr)
    if p.returncode:
        print(p.stderr.decode(errors='replace'))
        p.check_returncode()

report = dict(
    name='libnabu.anisette16.dylib',
    revision=3,
    path=str(out),
    bytes=out.stat().st_size,
    sha256=hashlib.sha256(out.read_bytes()).hexdigest(),
    signature=check_signature(out, ent),
    expected_hooks=26,
)
(H / 'akd-v2-build.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
print(json.dumps(report))
