<div align="center">

# Xiaomi Pad 5 (`nabu`) · iPadOS Port

**Open-source XNU, native driver, and iPadOS 16.5 bring-up research for Xiaomi Pad 5 (Snapdragon 860 / Adreno 640)**

[![Device](https://img.shields.io/badge/Device-Xiaomi%20Pad%205%20(nabu)-orange.svg)](#architecture-common-mainline--dual-gpu-branches)
[![SoC](https://img.shields.io/badge/SoC-Snapdragon%20860%20%2F%20Adreno%20640-blue.svg)](#architecture-common-mainline--dual-gpu-branches)
[![OS](https://img.shields.io/badge/Target-iPadOS%2016.5%20(20F66)-black.svg)](#feature-status)
[![License](https://img.shields.io/badge/License-MIT%20%2F%20Upstream-green.svg)](#credits--license)

[简体中文](README.md) · [Branch Architecture](docs/COMMON-MAINLINE-AND-GPU-BRANCHES.md) · [Build Guide](docs/BUILD.md) · [Validation](docs/VALIDATION.md) · [Third Party](THIRD_PARTY.md)

</div>

---

## Overview

This repository documents and hosts open-source XNU patches, native hardware drivers, and userland compatibility research for running **iPadOS 16.5 (20F66)** on the **Xiaomi Pad 5 (`nabu`, Qualcomm SM8150 / Snapdragon 860 + Adreno 640)**.

> **Note**: This repository is for technical research and publishes source code, patches, build tooling, and host tests only. It does **not** distribute Apple IPSWs/DMGs, firmware, SDKs, credentials, flashable system images, or FairPlay DRM decryption code. Independent community research — not affiliated with Apple, Xiaomi, or Qualcomm.

---

## Feature Status

| Area | Status | Notes |
|---|---|---|
| **Boot & SpringBoard** | ✅ Working | Boots iPadOS 16.5 (20F66) to Home Screen & Settings |
| **Display & Touch** | ✅ Working | Native display output and multi-touch interaction |
| **GPU / Metal** | ✅ Dual-track | `gpu/hackios` (native Metal → IR3 → PM4, 80–90 FPS baseline) and `gpu/m2vk` (Metal → Vulkan → Turnip) |
| **Wi-Fi (2.4GHz & 5GHz)** | ✅ Working | Both 2.4GHz and **5GHz** Wi-Fi working (scan, association, DHCP, DNS, HTTPS) |
| **USB & APFS Storage** | ✅ Working | Persistent APFS System/Data volumes, USB enumeration & AFC file transfer |
| **Apple ID / iCloud** | ✅ Working | Native Settings iCloud sign-in, non-ADP iCloud sync, and standalone APNs |
| **App Store** | ✅ Basic | Account sign-in & catalog browsing (strictly excludes FairPlay DRM decryption) |
| **Apps** | ✅ Working | Safari web browsing, Bilibili video & fullscreen playback |
| **120Hz Pacing & Latency** | 🚧 In Progress | 120 FPS in light workloads; heavy-load frame pacing & touch latency under optimization |
| **2FA Login Code** | 🚧 In Progress | Receives APNs approval prompt; `akd` hook ready, 6-digit code generation in progress |
| **Camera ISP** | 🚧 Experimental | Native sensor & ISP pipeline under investigation |

---

## Architecture: Common Mainline + Dual GPU Branches

All non-GPU system fixes live on `main`, while the two GPU driver stacks are maintained as independent branches built on top of `main` (see [docs/COMMON-MAINLINE-AND-GPU-BRANCHES.md](docs/COMMON-MAINLINE-AND-GPU-BRANCHES.md)):

```text
main (XNU / Wi-Fi / Touch / USB / APFS / Apple ID / iCloud / APNs)
 ├── gpu/hackios   # HakiOS native Metal -> AIR/NIR/IR3 -> PM4
 └── gpu/m2vk      # Metal -> Vulkan -> Turnip
```

---

## Repository Layout

| Path | Purpose |
|---|---|
| `patches/` | XNU, platform, native driver, and system service overlays |
| `tools/` | Source preparation, build, audit, and analysis utilities |
| `userland/` | Userland compatibility bridges, probes, and host tests |
| `experiments/hakios/` | HakiOS native graphics driver source |
| `research/installer-r3/` | Installer source and offline regression tests (no payloads) |
| `configs/` | Pinned upstream versions and public configuration |
| `docs/` | Bilingual guides, build requirements, and validation notes |
| `scripts/` | Public-tree safety audit and host verification scripts |

---

## Quick Start (Host Checks)

Requires **Python 3.11+** and a **C++17** compiler (verified on Ubuntu 24.04). No tablet, Apple SDK, or proprietary firmware is needed:

```bash
python3 scripts/audit_public_tree.py
python3 scripts/run_host_checks.py
```

For full system builds using your own legally obtained SDK, donor OS, and device firmware, see [docs/BUILD.md](docs/BUILD.md).

---

## Credits & License

Built on top of community open-source projects including **UniXNU**, **HakiOS**, **UniXNU-nabu**, **Mesa / Freedreno**, **metal2vulkan**, **Project Aloha**, and [nx789j-hakios-ios26](https://github.com/GIT-LINCC/nx789j-hakios-ios26). See [THIRD_PARTY.md](THIRD_PARTY.md) for full attributions and pinned revisions.

Original code in this repository is licensed under the [MIT License](LICENSE); upstream files retain their respective licenses. Please read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a PR.
