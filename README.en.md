# Xiaomi Pad 5 · nabu · iPadOS port research

[简体中文](README.md) · [Implementation](docs/IMPLEMENTATION.en.md) · [Engineering notes](docs/DEVELOPMENT-NOTES.en.md) · [Upstream credits](THIRD_PARTY.md) · [License](LICENSE)

Research on XNU, iPadOS userland compatibility and native hardware drivers for Xiaomi Pad 5 (nabu / Snapdragon 860, SM8150 family / Adreno 640). **This repository is for technical exchange: source, patches, tests and engineering experience. It does not distribute a complete OS or a ready-to-flash installer.**

Repository: <https://github.com/buhuo666/xiaomi-pad5-nabu-ipad-os>

This independent community project is not affiliated with or endorsed by Apple, Xiaomi or Qualcomm. Product names identify compatibility targets.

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
