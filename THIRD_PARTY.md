# 上游引用与许可证 / Upstream attribution and licenses

本项目是多个开源工程之上的移植、适配和实验工作。保留原版权、SPDX和许可文件；此表的链接不构成对第三方二进制的再分发许可。上游网页可能改名，构建应以记录的提交为准。

This is porting, adaptation and experimentation on existing open-source work. Original notices, SPDX identifiers and licenses remain. Links do not grant rights to redistribute third-party binaries. Use recorded commits rather than moving branch heads.

## 主要来源 / Main sources

| 项目 / Project | 地址 / URL | 用途 / Role |
|---|---|---|
| nx789j-hakios-ios26 | https://github.com/GIT-LINCC/nx789j-hakios-ios26 | Apple ID / 非 ADP iCloud 同步、独立原生 APNs 签发套件、一次性 macOS `AAAbsintheSigner` NAC 中继及 App Store 能力兼容参考（`9432f60..5f00cf1`，复核至 `0ced619`，MPL-2.0 / MIT，不含 FairPlay DRM 解密） / Apple ID, non-ADP iCloud sync, standalone native APNs minting kit, one-shot macOS NAC relay, and App Store capability compat reference (excluding FairPlay DRM decryption) |
| UniXNU | https://github.com/UniXNU/UniXNU | 模块架构、构建/平台组件 / modular architecture and platform integration |
| UniXNU-nabu | https://github.com/zzweiqing/UniXNU-nabu | nabu板级与硬件参考 / board and hardware references |
| SM8150 common | https://github.com/zzweiqing/UniXNU-sm8150-common | SoC描述与公共平台 / SoC descriptions and shared platform |
| HakiOS | https://github.com/oosexgang/hakios-xnu-kernel | XNU适配及原生Metal/AIR/PM4实现 / XNU and native Metal/AIR/PM4 |
| HakiOS wireless reference | https://github.com/HeliumStudio-Dev/hackios-xnu-kernel | 无线移植参考 / wireless port reference |
| darwin-redwood | https://github.com/vcvkk/darwin-redwood | HakiOS插件头部注明的早期Metal插件来源 / early plugin attribution retained in its source header |
| Apple open-source XNU | https://github.com/apple-oss-distributions/xnu | 内核源码基线与公开接口 / kernel baseline and public source contracts |
| Apple IOHIDFamily | https://github.com/apple-oss-distributions/IOHIDFamily | 历史HID源码/接口参考，保留APSL声明 / historical HID source and interfaces, APSL notices retained |
| NativeAdreno / A6xx | https://github.com/RigoLigoRLC/unixnu-adreno6xx | A640后端、GMU、电源与用户客户端 / GPU backend, GMU, power and user client |
| AdrenoMetal | https://github.com/RigoLigoRLC/unixnu-adrenometal | 原Metal前端和桥 / earlier frontend and bridge |
| ArmSmmu4K | https://github.com/RigoLigoRLC/unixnu-arm-smmu4k | SMMU映射参考 / SMMU mappings |
| AdrenoPM4 | https://github.com/UniXNU/AdrenoPM4 | 命令格式、寄存器接口 / command and register definitions |
| Mesa / Freedreno / Turnip | https://gitlab.freedesktop.org/mesa/mesa | NIR、IR3、A6xx和Vulkan路径 / compiler and Vulkan path |
| metal2vulkan | https://github.com/steelbrain/metal2vulkan | 原Metal→Vulkan运行时 / earlier translation runtime |
| Linux kernel | https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git | ath10k、Qualcomm和外围控制器参考 / wireless and controller reference |
| linux-xiaomi-nabu | https://github.com/SeimoDev/linux-xiaomi-nabu | 实际板级驱动参考 / board-specific Linux reference |
| Project Aloha | https://github.com/Project-Aloha/mu_aloha_platforms | UEFI平台参考 / UEFI platform reference |
| Project Mu BaseCore | https://github.com/microsoft/mu_basecore | UEFI构建与基础设施 / UEFI build infrastructure |
| apfsprogs | https://github.com/linux-apfs/apfsprogs | 主机APFS构造/检查工具 / host APFS formatting/checking |
| LLVM | https://github.com/llvm/llvm-project | Clang/LLVM IR、汇编与链接工具 / compiler, assembler and linker |
| libimobiledevice | https://github.com/libimobiledevice/libimobiledevice | USB服务协议参考与工具生态 / USB service protocols and tools |
| LZFSE | https://github.com/lzfse/lzfse | 压缩格式研究 / compression format tooling |
| Mbed TLS | https://github.com/Mbed-TLS/mbedtls | 无线相关密码学依赖 / wireless cryptographic dependency |
| TrollStore | https://github.com/opa334/TrollStore | 本地应用生命周期研究 / local application lifecycle reference |
| TrollStore fork | https://github.com/lansonsam/TrollStore-roothide | 历史应用安装适配基线 / historical installation adaptation |
| TrollApps | https://github.com/TheResonanceTeam/TrollApps | 应用管理界面参考 / application management reference |
| ChOma / ldid | https://github.com/opa334/ChOma · https://github.com/opa334/ldid | Mach-O/签名格式工具 / Mach-O and signature tooling |
| Theos | https://github.com/theos/theos · https://github.com/theos/headers | 用户态构建与头文件生态 / userland build/header ecosystem |

## 固定版本 / Recorded pins

完整内核/平台引用在[配置锁](configs/sources.lock.json)，组件gitlink在[组件清单](configs/unixnu-gitlinks.json)。这些是历史构建输入记录，不表示所有组件都已完成对应版本的设备验收。

Kernel/platform pins are in the source lock and component gitlink list. A pin records an input, not device validation of every component.

| 组件 / Component | 固定版本 / Pin |
|---|---|
| HakiOS native graphics | `62e09f850f1f713192228cb9031da256033ede93`, `components/metal/plugin` |
| nx789j-hakios-ios26 | `9432f60..5f00cf1` (reviewed through `0ced619`) |
| UniXNU-nabu | `54b4f98457f8e9e232cc0a077c20d08d0b2f0ac9` |
| SM8150 | `f363dcda920101a99e440ce3e8b68849122a3c0a` |
| XNU8796 | `c54f35ca767986246321eb901baf8f5ff7923f6a` |
| A6xx | `83a0453e981567a30cecd6486bdb8b3b33d64683` |
| metal2vulkan | `624bab3918de5b978e1101517abca2b4fa426565` |
| Mesa native experiment | `25.0.7` plus included AIR/Freedreno source patches |
| apfsprogs | `1bd1c1c2140d13d1b6d2e03379316572bee70aa3` |

## 许可范围 / License scope

- 本项目原创脚本、文档与新增代码按根MIT许可。/ Original project scripts, documents and additions use the root MIT license.
- `userland/common-mainline/apns-mint/` 中移植自 `GIT-LINCC/nx789j-hakios-ios26` 的脚本与工具保留其 MPL-2.0 许可（见 `LICENSES/MPL-2.0.txt`）。/ Scripts and helpers ported from `GIT-LINCC/nx789j-hakios-ios26` under `userland/common-mainline/apns-mint/` retain MPL-2.0 (see `LICENSES/MPL-2.0.txt`).
- `experiments/hakios` 基于HakiOS，保留其MIT作者声明；Mesa AIR文件保留各自声明。/ The HakiOS snapshot retains its MIT author notice; AIR/Mesa files retain their own notices.
- A6xx GMU/电源等GPL-2.0-only文件保留Qualcomm声明和GPL文本；其他GPU整合文件按文件SPDX。/ GPL-2.0-only A6xx code retains Qualcomm notices and GPL text; other integration files follow their SPDX.
- USB/平台部分使用BSD-2-Clause-Patent；历史XNU/HID补丁含APSL-2.0内容，不能由根MIT覆盖。/ Some platform/USB code is BSD-2-Clause-Patent; historical XNU/HID patches contain APSL-2.0 material, not relicensed by the root MIT.
- 原Metal桥各自LICENSE保留。上游源码获取和链接组合仍需遵守各自条款。/ Earlier frontend license files remain; fetching and linking upstreams remains subject to their terms.

[LICENSES](LICENSES/)收录本次涉及的主要许可全文；最具体的文件声明与对应上游条款优先。没有明确授权的专有输入不在此次发布范围。

[LICENSES](LICENSES/) contains the principal applicable texts. File-specific notices and relevant upstream terms take precedence. Proprietary inputs without redistribution permission are excluded.

## Scion 锁屏密码研究工具

`tools/nabu_passcode` 从 [Scion-Project/scion-kernel](https://github.com/Scion-Project/scion-kernel) 获取固定版本的 [MiniAppleKeyStore 基线](https://github.com/Scion-Project/scion-kernel/tree/45df619a62a3257ca4ca944565e5bda0cc5396fd)、[密码实现](https://github.com/Scion-Project/scion-kernel/commit/4403fa1eeb67b065ac232cf77dd3aac685e2713d) 和 [用户态服务](https://github.com/Scion-Project/scion-kernel/tree/3ac2eebe16cdcb8672a0f7002a3ad2eaaa9f46ab/userland)。下载的源码及生成物保存在本地，遵循对应上游许可。
