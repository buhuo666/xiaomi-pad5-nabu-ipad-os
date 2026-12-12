# Implementation Guide

This document summarizes how **iPadOS 16.5 (20F66)** is brought up on the **Xiaomi Pad 5 (`nabu`, Snapdragon 860 / SM8150 + Adreno 640)**.

---

## 1. Boot, XNU & Storage

- **Kernel & Platform**: UniXNU adapted for SM8150 / `nabu` (interrupts, timers, clocks, power, and ADT device-tree mappings).
- **APFS Persistence**: Native System and Data APFS volumes mounted for persistent settings, app state, and logs.
- **USB & AFC**: USB enumeration and AFC file transfer working for development deployment and log collection.

---

## 2. Display & Touch

- **Display**: Native DPU output driving the Xiaomi Pad 5 120Hz panel across SpringBoard, Settings, and fullscreen video playback.
- **Touch**: Multi-touch driver bridged into IOKit HID for responsive desktop and app interaction.

---

## 3. Dual-Track GPU / Metal Drivers

Two independent Adreno 640 graphics tracks are maintained on top of `main`:

1. **HakiOS Native Track (`gpu/hackios`)**: Compiles Metal AIR → NIR → IR3 → Adreno 640 PM4 directly. Achieves an **80–90 FPS** baseline (120 FPS in light workloads), with active optimization toward sustained 120Hz under heavy load.
2. **Metal → Vulkan → Turnip Track (`gpu/m2vk`)**: Bridges Metal calls through `metal2vulkan` to Mesa Turnip for cross-validation and compatibility testing.

---

## 4. Wireless Networking (2.4GHz & 5GHz Wi-Fi)

- Native Wi-Fi driver and firmware loading integrated with iPadOS scan, association, and networking stacks.
- **Both 2.4GHz and 5GHz Wi-Fi are working** on hardware (DHCP, DNS, TCP/HTTPS, and video streaming).

---

## 5. Apple ID, iCloud & Standalone APNs

Because `nabu` has no Apple Secure Enclave (SEP), the common mainline provides a clean userland compatibility layer:

- **On-device Anisette (`nabu_anisetted`)**: Built on MIT-licensed `apple-auth`, serving loopback OTP/MID on `127.0.0.1:6969` with zero external server dependency.
- **Keychain Protection Mapping**: Maps unsupported `akpu` protection classes to `cku` so `akd` and `accountsd` can persist tokens cleanly.
- **iCloud & Standalone APNs**: Native Settings iCloud sign-in, non-ADP iCloud sync, and standalone APNs push delivery (runs completely independently after initial sign-in).
- **App Store**: Account sign-in and catalog browsing (strictly excludes FairPlay DRM decryption).
