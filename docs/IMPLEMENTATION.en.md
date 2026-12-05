# Implementation steps and contracts

[简体中文](IMPLEMENTATION.zh-CN.md) · [Home](../README.en.md)

This describes the implemented engineering path. Source from multiple stages is present; read its provenance and pins before use. Do not stack all historical patches onto arbitrary XNU versions.

## 1. Pin source and target

[sources.lock.json](../configs/sources.lock.json) records XNU, UniXNU, nabu, SM8150, DarwinBoot and Adreno references. Native graphics additionally pins HakiOS common `62e09f850f1f713192228cb9031da256033ede93`. Record component licenses and dependencies.

The target is ordinary arm64, XNU8796.121.2 and iPadOS16.5/20F66. The early donor was iPad7,11; later work uses iPad7,3/j207ap. Obtain permitted system/SDK inputs separately outside Git. Match system build, Mach-O UUID, symbols, structure sizes and calling ABI. A product-name change is not compatibility evidence.

## 2. Hardware description and boot handoff

UEFI/DarwinBoot hands memory, device descriptions and boot arguments to XNU. The nabu/SM8150 overlays connect CPU, GIC/interrupts, timers, UART, UFS and display. Keep physical addresses, SMMU IOVAs and user virtual addresses separate. Distinguish 16KiB VM allocations from 4KiB translation granules.

Use actual usable RAM banks and reserved-memory data. The development device had expanded RAM; copying its layout to a stock unit is invalid. Templates can be public, but device-specific ADT products, identities and calibration remain local. Calibrate RTC with paired device counter and host UTC samples, changing only the private ADT field; do not substitute a fixed date or Android wall clock.

See `reference/early-port/loader`, `patches/8796`, `patches/nabu-power` and `tools/make_nabu_adt.py`.

## 3. Storage and recoverable experiments

Read actual GPT, storage geometry, RAM, A/B slot and Android boot identity before planning. Use only the allocated region. Keep APFS OS/SystemOS/Data roles separate. Fresh installation and rebuild routes share layout and checks and preserve Android boundaries.

Each run has a separate log UUID: read the entire previous range, compare a device-side digest, clear and verify FREE, prepare/read back a new manifest, then issue one temporary boot. Preserve intents and receipts when a write/boot result is unknown; never replay automatically. `research/installer-r3/` contains the source but no deployable payloads.

## 4. Native services

- **USB:** separate DWC3/service bring-up from user transport. Verify enumeration, pairing/TLS, AFC bytes and application lifecycle separately. Pairing credentials are not published.
- **Wi-Fi:** power/clocks→PAS→SMP2P/GLINK/RMTFS/QMI→firmware ready→SNOC/CE/DMA→HTC/WMI→native scan/association/data. A QMI response proves neither firmware readiness nor working traffic.
- **Bluetooth:** separate firmware inputs and HCI service. Obtain persistent addresses from the actual target. Verify pairing, reconnect and real audio independently.
- **Display/input:** define DPU mapping, scanout dependencies, panel/backlight, power and HID contracts separately. Preserve multitouch, release, edges and pen behavior.
- **Audio/sensors:** connect native services after remote-processor readiness. Distinguish discovery, real PCM/SSC data and UI consumption.

Relevant code is in `patches/nabu-usb`, `nabu-wireless`, `nabu-ath10k`, `nabu-display`, `nabu-audio`, `nabu-sensors` and `userland/nabu`.

## 5. Establish graphics in stages

The earlier path is Metal→metal2vulkan→Turnip→NativeAdreno. The separate HakiOS path is Metal objects/encoders→AIR parsing→NIR→IR3→A640 PM4→NativeAdreno BO/IOVA/queues/fences→DPU. HakiOS userland still uses the existing kernel backend; this is not a wholesale kernel-stack port.

Validate CP copies/fills/fences, compute results, offscreen pixels/guards, attachments/MSAA/textures/blending, IOSurface lifetime, standard Metal factory discovery, compositor, representative apps, and finally original-page performance. Preserve actual artifact identities. Passing an earlier stage does not validate a later one.

The 054 source snapshot follows actual linked objects in `experiments/hakios/source-lineage.json`. Upstream protocols, layouts and eligibility checks remain. The CoreAnimation plugin consumes locally supplied system content; extracted Apple shaders/metallibs are absent from Git.

## 6. 054 resource contracts

The Private texture pool has explicit format/usage/layer/sample eligibility, a per-process limit of four entries/16MiB, 750ms idle expiry and pressure handling. Reuse requires matching owner/device, exclusive ownership and completion of every recorded GPU use. Aliases, pending or unrepresentable uses must not be reused.

Deferred retention allows pending resources to become reusable after completion; it does not relax completion checks. 054 tracks Private uses independently of WebKit process names. The older memoryless scope stays unchanged.

Drawing tables initialize the required first 1KiB; every subsequently read slot must be fully overwritten first. Compute and ordinary pieces remain fully zeroed. Poison tests, fallback switching, complete command digests and real pixels validate this contract.

## 7. Measurement and next work

055 adds the recognizable first quad's extent to the learning key, separating narrow and full-screen work with identical viewport/scissor. It removes no draws; unknown layouts retain the old class. It defaults off. See [validation](VALIDATION.md) for benefits and costs. Original-page AB, stage ownership, queue completion correlation, GPU preemption and independent-layer DPU composition remain separate work; this candidate implements neither of the last two.

Track request/content identity, CPU stages, submission, GPU completion, producer readiness, DPU acceptance and scan/optical endpoints. Do not add parallel GPU time to a main path that already waits for it. Report means, tails, maxima, budget violations and missed scans. Without optical endpoints, acceptance is not completed pixel display.
