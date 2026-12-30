#!/bin/sh
# Build only the userland half. No device access or installation.
set -eu
src=$(realpath "$1")
out=$(realpath -m "$2")
theos=${THEOS:-$HOME/hakios/.hakios/theos}
sdk="$theos/sdks/iPhoneOS16.5.sdk"
bin="$theos/toolchain/linux/iphone/bin"
export PATH="$bin:$PATH"
cd "$src"
sha256sum -c - <<'CHECK'
57a656ebc1a47f71f89f9744fac2474be99be4518954e32e369e2c330b1528fb  passcoded.m
43beb9a8c7ab1d222404a191b8bfe239cd592bec21d1212c1669c469961592e5  scion_bootline.h
9b857844325a02f8299cf1f92c5391f24670b99a85a5984254c071758658bf71  passcoded.entitlements
ed15acf77c6f52695e04d118946ab0b5f5fdfeb9eed0078d902dac6052d48f0a  com.hakios.passcoded.plist
CHECK
tmp=$(mktemp -d)
trap 'rm -f "$tmp/passcoded" "$tmp/entitlements.plist"; rmdir "$tmp"' EXIT
"$bin/clang" -target arm64-apple-ios16.5 -isysroot "$sdk" -O1 -fobjc-arc \
    -framework Foundation -framework IOKit -o "$tmp/passcoded" passcoded.m
"$bin/ldid" -Cadhoc -Spasscoded.entitlements "$tmp/passcoded"
"$bin/ldid" -e "$tmp/passcoded" > "$tmp/entitlements.plist"
python3 - "$tmp/entitlements.plist" <<'PY'
import plistlib, sys
with open(sys.argv[1], "rb") as f:
    if plistlib.load(f) != {"com.hakios.keystore.change": True}:
        sys.exit("unexpected entitlements")
PY
mkdir -p "$out/bin" "$out/LaunchDaemons"
install -m 755 "$tmp/passcoded" "$out/bin/passcoded"
install -m 644 com.hakios.passcoded.plist "$out/LaunchDaemons/"
