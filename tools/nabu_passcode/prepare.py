"""Prepare a reviewable driver diff. Never modify the installer or a source tree."""
from pathlib import Path
import argparse
import difflib
import hashlib
import urllib.request

BASE = "45df619a62a3257ca4ca944565e5bda0cc5396fd"
LOCK = "4403fa1eeb67b065ac232cf77dd3aac685e2713d"
SERVICE = "3ac2eebe16cdcb8672a0f7002a3ad2eaaa9f46ab"
DRIVER = "iokit/Kernel/MiniAppleKeyStore.cpp"
KERNEL = "58859c4baa323a79c5ae5eee371044d8a0c99841b30404d303a7a136f3c6908f"
BOOTSTRAP = "a3f3a6859e6f6ef587e9bfb3229712c17669c064fde678d0efae92abb40a47d6"


def get(cache, rev, path, filename, digest):
    source = cache / filename
    if not source.exists():
        url = f"https://raw.githubusercontent.com/Scion-Project/scion-kernel/{rev}/{path}"
        with urllib.request.urlopen(url, timeout=40) as response:
            data = response.read()
    else:
        data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected upstream file: {filename}")
    if not source.exists():
        source.write_bytes(data)
    return data.decode()


def adapt(source):
    # The pinned driver predates the optional replacement keybag. Drop its
    # destructive QEMU test, reset option and unrelated sysctl namespace.
    def cut(start, end, replacement=""):
        nonlocal source
        a = source.index(start)
        b = source.index(end, a)
        source = source[:a] + replacement + source[b:]

    cut(" * Escape hatch:", " * Lock states")
    cut("\tuint32_t reset = 0;", "\tint error[2]")
    cut('\tif (PE_parse_boot_argn("passcode_reset"', '\tif (gKS.record.hasPasscode) {', '''
    // A failed read must never look like a device without a passcode.
    if (gKS.newestSlot < 0 && error[0] == ENOENT && error[1] == ENOENT) {
        noPasscode(&gKS.record);
        return;
    }
    if (gKS.newestSlot < 0 || !gKS.kdfGood) {
        gKS.loaded = false;
        gKS.unlockedOnce = false;
        gKS.locked = true;
        return;
    }
''')
    source = source.replace('rw == UIO_READ ? ENOENT : EIO;      /* a short slot: never written */',
                            'EIO; /* an existing short file is not an absent file */')
    a = source.rindex("/*", 0, source.index("the self-test (QEMU)"))
    b = source.rindex("/*", 0, source.index("the service and its user client"))
    source = source[:a] + source[b:]
    source = source.replace("\t\tload();\n", """\t\tload();
        if (!gKS.loaded) {
            IOLockUnlock(gAKSLock);
            return kIOReturnIOError;
        }
""")
    if "passcode_reset" in source or "passcode_selftest" in source or "if (!gKS.loaded)" not in source:
        raise ValueError("incomplete adaptation")
    return source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("payloads", type=Path, nargs="?",
                        help="Optional ID001-r23 Payloads directory for baseline checks")
    parser.add_argument("cache", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    if args.payloads is None:
        print("Source-only mode. No device payloads checked.")
    else:
        for name, expected in (("kernel.macho", KERNEL), ("bootstrap-install.apfs", BOOTSTRAP)):
            with (args.payloads / name).open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                    raise ValueError(f"Not the verified ID001-r23 payload: {name}")
    args.cache.mkdir(parents=True, exist_ok=True)
    base = get(args.cache, BASE, "xnu/files/" + DRIVER, BASE + ".cpp",
               "e8e9efcd8db6027d88eefdb88b9fb9270a71798429c6008695568f9d23722bc5")
    updated = adapt(get(args.cache, LOCK, "xnu/files/" + DRIVER, LOCK + ".cpp",
                        "1c7aefdebd63f7172b40ad0e93c1abf0736bdc078cabdec605dc07a4ae3560e3"))
    for path, digest in (
        ("src/passcoded.m", "57a656ebc1a47f71f89f9744fac2474be99be4518954e32e369e2c330b1528fb"),
        ("src/scion_bootline.h", "43beb9a8c7ab1d222404a191b8bfe239cd592bec21d1212c1669c469961592e5"),
        ("src/passcoded.entitlements", "9b857844325a02f8299cf1f92c5391f24670b99a85a5984254c071758658bf71"),
        ("com.hakios.passcoded.plist", "ed15acf77c6f52695e04d118946ab0b5f5fdfeb9eed0078d902dac6052d48f0a"),
    ):
        get(args.cache, SERVICE, "userland/" + path, Path(path).name, digest)
    args.out.mkdir(parents=True, exist_ok=True)
    diff = difflib.unified_diff(base.splitlines(True), updated.splitlines(True),
                                "a/" + DRIVER, "b/" + DRIVER)
    (args.out / "scion-reference.patch").write_bytes("".join(diff).encode())
    (args.out / "MiniAppleKeyStore.cpp").write_bytes(updated.encode())
    print("Reference sources prepared. No flashable kernel was built.")


if __name__ == "__main__":
    main()
