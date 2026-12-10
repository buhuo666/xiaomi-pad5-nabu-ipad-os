# Xiaomi Pad 5 · nabu · iPadOS port research

[简体中文](README.md) · [Common Mainline & Dual GPU Branches](docs/COMMON-MAINLINE-AND-GPU-BRANCHES.md) · [Implementation](docs/IMPLEMENTATION.en.md) · [Engineering notes](docs/DEVELOPMENT-NOTES.en.md) · [Upstream credits](THIRD_PARTY.md) · [License](LICENSE)

Research on XNU, iPadOS userland compatibility and native hardware drivers for Xiaomi Pad 5 (nabu / Snapdragon 860, SM8150 family / Adreno 640). **This repository is for technical exchange: source, patches, tests and engineering experience. It does not distribute a complete OS or a ready-to-flash installer.**

Repository: <https://github.com/buhuo666/xiaomi-pad5-nabu-ipad-os>

This independent community project is not affiliated with or endorsed by Apple, Xiaomi or Qualcomm. Product names identify compatibility targets.

## Feature status

As of **December 10, 2026**, the following features have device-test evidence or user confirmation. ✅ means working within the stated scope. The repository follows a **Common Mainline (`main`, all non-GPU fixes) + Dual GPU Branches (`gpu/m2vk` and `gpu/hackios`, each built on top of the latest `main`)** model; see [Common Mainline & Dual GPU Branches](docs/COMMON-MAINLINE-AND-GPU-BRANCHES.md). Apple ID, non-ADP iCloud sync, standalone native APNs, and Store capability compatibility are adapted from [GIT-LINCC/nx789j-hakios-ios26](https://github.com/GIT-LINCC/nx789j-hakios-ios26) (**FairPlay DRM key extraction and binary decryption are strictly excluded**).

| Feature | Status | Confirmed working scope |
|---|---|---|
| System boot | ✅ Working | iPadOS 16.5 / 20F66 boots to the desktop; confirmed on device with 054 and `hackios084` |
| Desktop and Settings | ✅ Working | Desktop rendering, Settings and everyday interaction accepted by the user |
| Touch input | ✅ Working | Desktop and tested-app touch interaction accepted by the user |
| Native GPU / Metal rendering (dual routes) | ✅ Working in tested scenes | Two independent GPU branches built on `main`: `gpu/hackios` (`hackios084` 80–90 FPS baseline + 256-entry shader RAM cache) and `gpu/m2vk` (Metal→Vulkan→Turnip + kernel large-BO cache policy) |
| Apple ID / native Settings iCloud sign-in | ✅ Verified on device | `hackios084` completed `setup.icloud.com` HTTP 200 sign-in via `AAUIFollowUpExtension` + one-shot macOS `AAAbsintheSigner` NAC relay, then runs standalone after removing `nac_signer.conf` (credit: [nx789j-hakios-ios26](https://github.com/GIT-LINCC/nx789j-hakios-ios26)) |
| App Store sign-in & catalog browsing | ✅ Verified on device | `auth.itunes.apple.com/auth/v1/native/fast` HTTP 200 and `amp-api-edge.apps.apple.com` HTTP 200 catalog browsing & download staging verified; **FairPlay DRM binary decryption excluded** |
| Non-ADP iCloud sync & standalone APNs | ✅ Daemons live-loaded | `libnabu.icloud16`, `libnabu.apns16` (macOS 15 isolated `Apple iPhone Device CA` P12 kit), and `libnabu.compat16` verified loaded in `cdpd`/`cloudd`/`apsd`/`appstored` with zero crashes |
| Safari browsing | ✅ Working | The original test page loads, scrolls and renders dynamic content; three on-page captures completed on 054 |
| Bilibili playback | ✅ Working | Home, normal video playback and fullscreen accepted by the user on 054; not validation of every codec or hardware decoding |
| 2.4GHz Wi-Fi connectivity | ✅ Working on the tested network | The channel-6 control on 053 passed system resolution, DNS, TCP and echo checks |
| 5GHz Wi-Fi connectivity | ⚠️ Unresolved case | A channel-149 connection associated and obtained an IP, but DNS / TCP / ICMP failed; cause not established |
| USB connection and file transfer | ✅ Working | Device identification, system-information reads, and AFC upload/retrieval of experiment files completed |
| APFS data persistence | ✅ Working in tested workflows | Device records cover system/data volume mounting, saved experiment files and boot-log recovery |
| Desktop edit-button rendering | ✅ Fix confirmed | The user confirmed the black edit-button artifact was gone on 009; later builds retain the channel fixes |

Status applies to the stated device, build and scenarios. Other features are not marked as validated. Stable 120 distinct new frames/s and ≤8.33ms touch-to-display latency remain unvalidated; see the research status below and [validation results](docs/VALIDATION.md).

## What is published

- Platform, display, input, USB, storage, wireless and power overlays, with build/check tools.
- The earlier Metal→Vulkan/Turnip path and separate HakiOS Metal→AIR/NIR/IR3→PM4 experiment, documented as distinct paths.
- The actual source family used for 054 resource optimizations, plus a default-off 055 geometry-learning candidate. The latter has no original-page A/B validation yet.
- Source and offline tests for installer r3, including exact ADB byte transport and non-replayed action handling. Payloads are absent.
- Bilingual implementation steps, failures, measurement limits and upstream references.

**Not included:** Apple IPSWs/DMGs, kernelcaches, system frameworks/apps, dyld caches, SDKs, built DeviceTrees/ADTs, signing tickets, account/pairing records, calibration, vendor firmware, built kernels/libraries/images, raw logs, disassembly dumps or device backups. Open-source Apple XNU references and patches retain their licenses; open-source code is distinct from proprietary firmware. See [publication policy](docs/PUBLISHING.md).

## Research status as of December 6, 2026

| Area | Evidence | Limit |
|---|---|---|
| Boot/system | 16.5 / 20F66 desktop, persistence and touch on a development device; later donor iPad7,3 / j207ap | Earlier iPad7,11 / J171AP records are historical; no arbitrary-version support |
| 054 graphics | User accepted desktop, Settings, Bilibili home/video/fullscreen and touch; 11 native-library processes in a 232-process inventory | Loading differs from rendering/reuse hits; future apps are not all covered |
| Resources | Separate original-page trials improved acceptance with Private pooling, deferred retention and table-header initialization | Percentages from different trials cannot be added; tails did not improve uniformly |
| Performance | Three 20-second windows, 1,378,268 records, zero drops; 75.55 acceptances/s, P99 interval 58.33ms | Acceptance is not distinct new content; stable 120 new frames/s is unproven |
| 055 geometry | 384 isolated jobs, about 1.508 billion checked pixels; steady heavy GPU −11.94% | CPU about +7%, light GPU +2.06%; no original-page AB or adoption |
| Wireless | Native scan/association and traffic have device evidence; a 2.4GHz control passed | A channel-149 5GHz case obtained IP but no traffic; cause unresolved |
| Latency/input | Existing behavior retained; stage measurement tools available | ≤8.33ms request-to-pixel and optical touch latency remain unvalidated |

These are observations on a particular development device and build, not certification. See [validation](docs/VALIDATION.md).

## Layout and host checks

`patches/` holds platform overlays; `tools/` preparation/checking tools; `userland/` bridges and probes. `experiments/hakios/` is the native graphics experiment. `research/installer-r3/` is payload-free installer source. `reference/early-port/` preserves early work; `configs/` records pins; `docs/` explains implementation.

Python 3.11+ and a C++17 compiler are required. Publication checks run on Ubuntu 24.04 without a tablet, Apple SDK or firmware:

```sh
python3 scripts/audit_public_tree.py
python3 scripts/run_host_checks.py
```

Host models do not prove GPU pixels, boot success or touch latency. Full builds still need pinned upstreams and separately supplied SDK, OS and device inputs. This release does not promise a one-command bootable image. See [build prerequisites](docs/BUILD.md).

## Attribution and contribution

This work uses and studies UniXNU, HakiOS, UniXNU-nabu, SM8150 work, Mesa/Freedreno, metal2vulkan, XNU, Linux drivers, Project Aloha and other community projects. **It is not an independently written replacement for those projects.** [THIRD_PARTY.md](THIRD_PARTY.md) gives URLs, roles and pins.

Original contributions are MIT-licensed. Upstream files retain their own licenses and notices. “Technical exchange” describes the purpose and does not impose a non-commercial restriction. Read [CONTRIBUTING.md](CONTRIBUTING.md). Do not upload images, firmware, SDKs, credentials or private device records.
