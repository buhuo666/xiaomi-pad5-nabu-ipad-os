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

> **Note**: This repository is for technical research and publishes source code, patches, build tooling, and test documentation only. It does **not** distribute Apple IPSWs/DMGs, firmware, SDKs, Apple private keys/account credentials, flashable system images, or any copyable FairPlay key material. FairPlay-related work is limited to a research page-decryption patch and process notes; it requires legally obtained credentials and is not enabled by default. Independent community research — not affiliated with Apple, Xiaomi, or Qualcomm.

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
| **App Store** | ✅ Basic / 🚧 FairPlay research | Account sign-in & catalog browsing work; the FairPlay page-decryption patch and credential-import chain were verified on the experimental branch and are not enabled by default |
| **Apps** | ✅ Working | Safari web browsing, Bilibili video & fullscreen playback |
| **120Hz Pacing & Latency** | 🚧 In Progress | 120 FPS in light workloads; heavy-load frame pacing & touch latency under optimization |
| **2FA Login Code** | 🚧 In Progress | Receives APNs approval prompt; `akd` hook ready, 6-digit code generation in progress |
| **Camera ISP** | 🚧 Experimental | Native sensor & ISP pipeline under investigation |

---

## FairPlay and arm64e → arm64 Credential Migration (2026-12)

The experimental branch `fairplay-pager` validated an in-kernel FairPlay page pager and the feasibility of migrating arm64e credential material to arm64. **Not enabled in the default configuration**; the repository contains no accounts, credentials, or key material.

- **Kernel patch**: [`patches/8796/nabu-fairplay-pager.patch`](https://github.com/buhuo666/xiaomi-pad5-nabu-ipad-os/blob/fairplay-pager/patches/8796/nabu-fairplay-pager.patch) for `xnu-8796.121.2`: `/dev/hakios_fp`, a `text_crypter_create` hook, a 32-byte record per 4 KiB page, and fatal-page handling in `vm_apple_protect.c` (SIGBUS instead of an endless retry). CI workflow: [`.github/workflows/fairplay-pager.yml`](https://github.com/buhuo666/xiaomi-pad5-nabu-ipad-os/blob/fairplay-pager/.github/workflows/fairplay-pager.yml); artifact `mach.development.bcm2837` (17,278,368 B, SHA-256 `330b7882…`, clean NABUDYN2 base).
- **Userland**: [`userland/fpdec/redwood_fpdec.c`](https://github.com/buhuo666/xiaomi-pad5-nabu-ipad-os/blob/fairplay-pager/userland/fpdec/redwood_fpdec.c) (Wave 43), with `--kernel-register` and offline fallbacks (`--import` / `--bundle`).
- **Credential chain**: device e2e produces a 212-byte kbsync → VM Music 4-HWBP swap → server returns divbag/keybag → import **within the same e2e session** → typed SIDB → probe → 16-byte `credential.bin` → `--bundle` flips `cryptid 1→0`.
- **arm64e → arm64 (key point)**: the reference device is arm64e (with PAC); nabu is arm64 (no PAC). What migrates is **data** (`SC Info`/SIDB, `credential.bin`, divbag, keybag), not code; only `fairplayd`, `CoreFP.framework`, the probe, and `nabu_fpdec` need arm64 builds. The selector is `<DSID low 32 bits>:000000NN`; this run matched key index **8** (SIDB `root=8`, `records=7`, 2606 B), so the probe must enumerate 1–8; importing outside the kbsync capture session returns `-42052`.
- **Details**: [kernel build record](docs/fairplay/KERNEL-BUILD-20261212.md) · [arm64e credential migration](docs/fairplay/ARM64E-CREDENTIAL-TO-ARM64.md) · [credential-chain results](docs/fairplay/RESULTS-20261212-credential.md).

> The kernel artifact is a host compilation reference, **not a boot image**; boot packaging is handled by a separate flow. The repository never provides or requests Apple account credentials.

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
