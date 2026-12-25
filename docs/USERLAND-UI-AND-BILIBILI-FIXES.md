# Userland UI, Auto-Brightness & App Store Bilibili Fixes

Three userland fixes verified on **Xiaomi Pad 5 (`nabu`, iPadOS 16.5 `20F66`, 1600×2560 16:10)** that are not yet included in `hackios146`:

---

## 1. Third-Party iPad App 4:3 Stretching Fix (`libnabu.classicfix.dylib`)

- **Source**: `userland/nabu/src/nabu_classicfix.m`
- **Problem**: Third-party iPad apps enter with top/bottom black bars (4:3 classic compatibility bounds) and then get forcefully stretched vertically to fill the 16:10 panel.
- **Fix**: Hooks UIKit/FrontBoard classic-mode and scene-bounds queries so third-party iPad apps render natively at full 16:10 (`1600×2560`) without letterboxing or vertical stretching.
- **Build & 4 KiB-page ad-hoc sign**:
  ```bash
  clang -target arm64-apple-ios16.5 -isysroot "$IOS_SDK" \
    -O2 -dynamiclib -fobjc-arc \
    -framework Foundation -framework UIKit -framework CoreGraphics \
    userland/nabu/src/nabu_classicfix.m -o libnabu.classicfix.dylib
  ldid -Cadhoc -S -Iorg.nabu.classicfix libnabu.classicfix.dylib
  ```
- **Injection (`inject.conf` / `kern.exec_inject`)**:
  Inject `/redwood/lib/libnabu.classicfix.dylib` into `SpringBoard` (and target third-party app processes as needed).

---

## 2. Auto-Brightness Lock/Wake Reset Fix (`libnabu.wakebright.dylib`)

- **Source**: `userland/nabu/src/nabu_wakebright.m`
- **Problem**: With Auto-Brightness enabled, waking the device after lock screen resets display brightness to a fixed fallback level.
- **Fix**: Preserves the user's / ambient-adapted brightness across lock/wake transitions in `backboardd` while keeping Auto-Brightness active.
- **Build & 4 KiB-page ad-hoc sign**:
  ```bash
  clang -target arm64-apple-ios16.5 -isysroot "$IOS_SDK" \
    -O2 -dynamiclib -fobjc-arc \
    -framework Foundation -framework CoreFoundation \
    userland/nabu/src/nabu_wakebright.m -o libnabu.wakebright.dylib
  ldid -Cadhoc -S -Iorg.nabu.wakebright libnabu.wakebright.dylib
  ```
- **Injection (`inject.conf` / `kern.exec_inject`)**:
  Inject `/redwood/lib/libnabu.wakebright.dylib` into `backboardd` **alongside** `/redwood/lib/bri.dylib` (do not remove `bri.dylib`):
  ```text
  /redwood/lib/bri.dylib:/redwood/lib/libnabu.wakebright.dylib backboardd
  ```

---

## 3. App Store Bilibili (`bili-universal`, 9.24.0+) Video Black-Screen Fix

- **Problem**: `hackios146` only applies `BiliBiliTweak.dylib` by replacing `Frameworks/BiliBiliTweak.dylib` inside old modified Bilibili `8.90.1` (`89001100`) bundles via `manifest.plist`. Unmodified App Store installs (e.g., **Bilibili `9.24.0+`**, executable name `bili-universal`, Bundle ID `tv.danmaku.bilianime`) do not bundle `Frameworks/BiliBiliTweak.dylib` and play video with a black screen.
- **Fix**: Place `BiliBiliTweak.dylib` in a sandbox-readable path (e.g., `/redwood/lib/BiliBiliTweak.dylib`) and add a `kern.exec_inject` (`inject.conf`) rule targeting `bili-universal`:
  ```text
  /redwood/lib/BiliBiliTweak.dylib bili-universal
  ```
  - Verified live on Xiaomi Pad 5 (`20F66`) with App Store Bilibili `9.24.0`: normal and fullscreen video playback render properly instead of black screen.
  - Note: Multiple `kern.exec_inject` rules are semicolon-separated (`;`), not newline-separated, when set via `sysctl`.
