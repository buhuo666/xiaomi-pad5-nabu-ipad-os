# In-kernel FairPlay pager (apple_protect_pager) for nabu

Ported from GIT-LINCC/nx789j-hakios-ios26 Wave 42/43 to `xnu-8796.121.2` (nabu).
The XNU hook API already exists in this tree (`osfmk/kern/page_decrypt.c`:
`text_crypter_create_hook_set()` / `pager_crypt_info`), so no osfmk hook patch is needed;
the work is the driver, its registration, the init call and the fatal-error fix.

## What was added

| Path | Purpose |
| --- | --- |
| `drivers/fairplay/hakios.fairplay.c` | `/dev/hakios_fp` driver; registers `hakios_fp_text_crypter_create` via `text_crypter_create_hook_set()` |
| `drivers/fairplay/hakios.fairplay_core.h` | pure-integer AES-128/MD5/CBC page crypto, registry, 96-byte UAPI, 80-byte stats |
| `drivers/fairplay/conf` | `standard bsd/dev/hakios.fairplay.c` (always built) |
| `drivers/map` | `fairplay bsd/dev/hakios.fairplay.c`, `fairplay bsd/dev/hakios.fairplay_core.h` |
| `drivers/input/hakios.input.c` | calls `hakios_fairplay_init()` at the end of `hakios_input_init()` |
| `xnu/files/bsd/sys/hakios.input.h` | prototype `void hakios_fairplay_init(void);` |
| `xnu/hakios-fairplay.patch` | `vm_apple_protect.c`: fatal page error returns `KERN_MEMORY_ERROR` (SIGBUS) instead of looping on `KERN_ABORTED` |
| `xnu/apply.sh` | applies `hakios-fairplay.patch` right after `hakios.patch` |
| `tools/drivers-check.py` | `fairplay` added to `SUBSYSTEMS` |

`tools/hakios-config.py kernel` regenerates `bsd/conf/files` and
`bsd/dev/hakios.drivers.h` from `drivers/*/conf`, so no static conf line is edited.

## How it works

1. `bsd_init` → `hakios_input_init()` → `hakios_fairplay_init()`:
   creates the root-only 0600 `/dev/hakios_fp` character device and, unless the boot-arg
   `hakios_fp_pager=0` is given, installs `hakios_fp_text_crypter_create` as the XNU
   `text_crypter_create` hook.
2. A `cryptid=1` Mach-O exec/mmap (`mach_loader.c`, `kern_mman.c`) calls
   `text_crypter_create(ci, "com.apple.unfree", &crypt_file_data)`; the hook resolves the
   filename to `(fsid, fileid, size)`, looks up a pre-registered entry and fills
   `ci->page_decrypt` / `ci->crypt_ops` with an opaque handle.
3. `apple_protect_pager_data_request()` faults a 4 KB page; the driver snapshots the entry
   under a shared rwlock, drops the lock, then runs lock-free, zero-allocation,
   pure-integer AES-128 + MD5 + AES-128-CBC decryption of that page and wipes the work keys.
   Unencrypted header pages (`[slice_offset, cryptfile_start)`) are copied verbatim.
4. On a fatal mismatch the page callback returns `KERN_MEMORY_ERROR`; with
   `xnu/hakios-fairplay.patch` the fault ends in SIGBUS instead of an infinite retry.
5. Userland registers pages through `HAKIOS_FP_IOC_REGISTER` with the 96-byte
   `struct hakios_fp_reg_req` (`magic "HKFP"`, `dev/ino/file_size/slice_offset/cryptoff/cryptsize`,
   pointer to `records`, one 32-byte record per 4 KB page) and can query
   `HAKIOS_FP_IOC_GET_STATS` / `hw.nabu_fp_stats`.
   ABI definitions: `drivers/fairplay/hakios.fairplay_core.h` lines ~61–330.

Disk contents never change: `cryptid=1`, Apple CMS chain, CodeDirectory and TeamIdentifier
stay intact; only RAM pages become clear.

## Validation done in this change

- `tools/drivers-check.py`: 51 files / 13 subsystems, all listed, all present, each built by one conf block.
- `tools/hakios-config.py defconfig defconfig` + `check`: 27 symbols, 6 characters of boot arguments.
- Full sequence on a scratch worktree of `xnu-8796.121.2`:
  `git apply hakios.patch` → `git apply hakios-fairplay.patch` → copy `xnu/files` →
  copy `drivers/map` files → `hakios-config.py kernel`: 25/25 drivers,
  `bsd/conf/files` contains `bsd/dev/hakios.fairplay.c standard`.

## Not done yet

- A full kernel compile in this environment (the tree needs Xcode/macOS or the
  Linux `xnu-deps` + theos SDK; not present here). Build with:
  `bash tools/build_8796_reference.sh` (CI macOS) or, on Linux with deps prepared,
  `cd src/hakios-8796 && bash xnu-build.sh -j8`.
- A new boot image and an on-device boot: the current tablet runs a hot-deployed
  userland state; deploying this kernel requires building a new boot package and a
  deliberate new boot (do not replay an old boot).
- Userland registration path in `nabu_fpdec` (detect `/dev/hakios_fp` and ioctl-register
  instead of rewriting the Mach-O + `ldid`). Until then `nabu_fpdec` keeps the working
  offline mode.

## Boot-time notes

- The hook is installed only at `hakios_fairplay_init()`; earlier text pages are not affected.
- If anything regresses, boot with `hakios_fp_pager=0` to keep the driver loaded but leave
  `text_crypter_create` alone.
- `/dev/hakios_fp` is root-only; userland registration must run as uid 0.
