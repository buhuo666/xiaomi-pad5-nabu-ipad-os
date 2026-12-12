<div align="center">

# Xiaomi Pad 5 (`nabu`) · iPadOS Port

**在小米平板 5（Snapdragon 860 / Adreno 640）上运行原生 XNU 与 iPadOS 16.5 的开源移植研究**

[![Device](https://img.shields.io/badge/Device-Xiaomi%20Pad%205%20(nabu)-orange.svg)](#硬件平台与架构)
[![SoC](https://img.shields.io/badge/SoC-Snapdragon%20860%20%2F%20Adreno%20640-blue.svg)](#硬件平台与架构)
[![OS](https://img.shields.io/badge/Target-iPadOS%2016.5%20(20F66)-black.svg)](#功能支持状态)
[![License](https://img.shields.io/badge/License-MIT%20%2F%20Upstream-green.svg)](#致谢与许可)

[English](README.en.md) · [分支架构](docs/COMMON-MAINLINE-AND-GPU-BRANCHES.md) · [实现路线](docs/IMPLEMENTATION.zh-CN.md) · [开发笔记](docs/DEVELOPMENT-NOTES.zh-CN.md) · [构建说明](docs/BUILD.md) · [上游致谢](THIRD_PARTY.md)

</div>

---

## 项目简介

本项目探索在 **小米平板 5（`nabu`，Qualcomm SM8150 / Snapdragon 860 + Adreno 640）** 上移植并运行 XNU 内核、原生硬件驱动以及 iPadOS 16.5（20F66）用户态环境。

> **声明**：本仓库仅用于开源技术研究与交流，提供源码、补丁、构建工具与测试脚本，**不包含** Apple IPSW/DMG、固件、SDK、密钥/凭据或可直接刷入的完整系统镜像，也不包含任何 FairPlay DRM 解密代码。本项目为独立社区研究，与 Apple、小米及 Qualcomm 无隶属关系。

---

## 功能支持状态

| 模块 | 状态 | 说明 |
|---|---|---|
| **系统启动与桌面** | ✅ 正常 | iPadOS 16.5（20F66）稳定进入 SpringBoard 桌面与系统设置 |
| **显示与触控** | ✅ 正常 | 原生显示输出与多点触控交互正常 |
| **GPU / Metal 渲染** | ✅ 双路线可用 | `gpu/hackios`（原生 Metal → IR3 → PM4，80–90 FPS 基线，120Hz 持续优化中）与 `gpu/m2vk`（Metal → Vulkan → Turnip） |
| **Wi-Fi（2.4GHz & 5GHz）** | ✅ 正常 | 2.4GHz 与 **5GHz** 均已正常工作（原生扫描、关联、DHCP、DNS 与 HTTPS 访问） |
| **USB 与数据持久化** | ✅ 正常 | APFS 系统卷/数据卷持久化挂载、USB 设备识别与 AFC 文件传输 |
| **Apple ID / iCloud** | ✅ 正常 | 支持原生设置登录 iCloud、非 ADP iCloud 同步及独立 APNs 推送（落盘后脱离虚拟机独立运行） |
| **App Store** | ✅ 基础可用 | 支持账号登录与目录浏览（不含 FairPlay DRM 加密应用解密） |
| **常用应用** | ✅ 正常 | Safari 网页浏览、B 站首页与全屏视频播放正常 |
| **120Hz 稳帧与低延迟** | 🚧 进行中 | 轻载可达 120 FPS，重载帧率与触控到显示延迟仍在持续优化 |
| **2FA 受信任设备验证码** | 🚧 进行中 | 已支持收到登录授权弹窗，`akd` 客户端 hook 已就绪，6 位验证码生成算法适配中 |
| **相机 ISP** | 🚧 实验中 | 原生传感器与 ISP 管线仍在研究中 |

---

## 仓库架构：公共主线 + 双 GPU 支线

为了避免图形驱动迭代与系统级修复互相干扰，仓库采用 **公共主线 + 双 GPU 支线** 结构（详见 [COMMON-MAINLINE-AND-GPU-BRANCHES.md](docs/COMMON-MAINLINE-AND-GPU-BRANCHES.md)）：

```text
main (公共主线：XNU / Wi-Fi / 触控 / USB / APFS / Apple ID / iCloud / APNs)
 ├── gpu/hackios   # HakiOS 原生 Metal -> AIR/NIR/IR3 -> PM4 驱动路线
 └── gpu/m2vk      # Metal -> Vulkan -> Turnip 驱动路线
```

- 除 GPU 驱动外的全部修复统一合入 `main`。
- 两条 GPU 支线独立维护，每次驱动更新均基于最新公共主线构建，未经过真机验收的实验改动不并入默认配置。

---

## 目录结构

| 目录 | 说明 |
|---|---|
| `patches/` | XNU、平台适配、原生硬件驱动与系统服务补丁 |
| `tools/` | 源码准备、构建、校验与分析工具 |
| `userland/` | 用户态兼容桥接、探针与主机单元测试 |
| `experiments/hakios/` | HakiOS 原生图形驱动实验源码 |
| `research/installer-r3/` | 安装器源码与离线回归测试（不含系统载荷） |
| `configs/` | 上游版本锁定与可公开配置 |
| `docs/` | 中英双语实现路线、构建条件、验证记录与发布规则 |
| `scripts/` | 公开树安全审计与主机侧验证脚本 |

---

## 快速开始（主机侧验证）

仅需 **Python 3.11+** 与 **C++17** 编译器（在 Ubuntu 24.04 / Linux 验证通过），无需平板、Apple SDK 或专有固件即可运行公开树审计与主机侧模型测试：

```bash
python3 scripts/audit_public_tree.py
python3 scripts/run_host_checks.py
```

完整系统构建需要自备合法的 SDK、系统供体与本机固件输入，详见 [docs/BUILD.md](docs/BUILD.md)。

---

## 致谢与许可

本项目建立在众多优秀开源社区工程之上，特别感谢 **UniXNU**、**HakiOS**、**UniXNU-nabu**、**Mesa / Freedreno**、**metal2vulkan**、**Project Aloha** 以及 [nx789j-hakios-ios26](https://github.com/GIT-LINCC/nx789j-hakios-ios26)（Apple ID / iCloud / APNs 兼容参考）。完整上游清单与版本信息见 [THIRD_PARTY.md](THIRD_PARTY.md)。

- 本项目原创代码采用 [MIT License](LICENSE) 开源；
- 引用的上游代码继续遵循各自的 MIT / BSD / GPL / APSL 许可证。
- 欢迎交流与贡献，提交前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)，切勿提交系统镜像、固件、SDK、私钥或个人设备数据。
