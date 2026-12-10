# Nabu Standalone APNs Identity Minting Kit (macOS 15)

Upstream source: `GIT-LINCC/nx789j-hakios-ios26` (`5f00cf1`, MPL-2.0):
- `mint_macos_apns_identity.sh`
- `macos_apns_mint.m`

> **Security**: Never commit `apns_identity.p12` or `apns_identity.pass` to git or bundle them into public boot packages. Each device should use its own locally minted P12 identity.

## 1. Mint P12 on macOS 15 (VM or Mac)

Copy `mint_macos_apns_identity.sh` and `macos_apns_mint.m` to macOS 15, then run:

```bash
chmod +x mint_macos_apns_identity.sh
./mint_macos_apns_identity.sh --out-dir "$HOME/.local/share/nabu-apns"
```

(If you set a custom passphrase during minting, also record it in `apns_identity.pass`; if empty passphrase, no `.pass` file is needed.)

## 2. Install on Xiaomi Pad 5 (`nabu`, iPadOS 16.5 `20F66`)

Place the minted `apns_identity.p12` (and optional `apns_identity.pass`) at one of the two supported paths with strict `0600` permissions (owned by `mobile:mobile` or `root:wheel` readable by `apsd` — note `libnabu.apns16.dylib` rejects any file with group/other permission bits set):

1. `/private/var/nabu_auth/apns_identity.p12` (preferred)
2. `/private/var/mobile/Library/ApplePushService/apns_identity.p12` (fallback)

Optional passphrase file:
- `/private/var/nabu_auth/apns_identity.pass` (`0600`)
- `/private/var/mobile/Library/ApplePushService/apns_identity.pass` (`0600`)

Then restart `apsd`:

```sh
chmod 600 /private/var/nabu_auth/apns_identity.p12
killall -9 apsd
```

## 3. Toggle / Passthrough Behavior

- When `apns_identity.p12` is **absent**, `libnabu.apns16.dylib` stays 100% native passthrough (zero modification to `apsd`).
- To disable the hook without removing the P12 file, write `0` to `/private/var/nabu_auth/apns_enable`.
