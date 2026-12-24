# 实现路线 / Implementation Guide

本文概述如何在 **小米平板 5（`nabu`，Snapdragon 860 / SM8150 + Adreno 640）** 上完成 XNU 启动、硬件驱动适配与 iPadOS 16.5（20F66）用户态运行。

---

## 1. 启动与平台层（XNU + ADT）

- **内核基础**：基于 UniXNU 适配 SM8150 / `nabu` 平台，补齐中断控制器、定时器、时钟/电源管理与设备树（ADT）映射。
- **持久化存储**：挂载原生 APFS 系统卷与数据卷，支持系统设置、应用数据与运行日志的持久保存。
- **USB 与调试通道**：打通 USB 枚举与 AFC 文件传输，用于开发阶段的构建产物同步与日志回收。

---

## 2. 显示与触控

- **显示管线**：适配小米平板 5 120Hz 面板与 DPU 合成输出，支持正常进入 SpringBoard 桌面、系统设置与全屏视频播放。
- **触控输入**：原生多点触控驱动接入 IOKit HID 事件管线，覆盖桌面、设置与第三方应用的日常滑动与点击操作。

---

## 3. 双路线 GPU / Metal 驱动

为兼顾性能探索与生态兼容性，本项目并行维护两条 Adreno 640 Metal 驱动路线：

1. **HakiOS 原生路线（`gpu/hackios`）**
   - 直接将 Metal Shader（AIR）经 NIR / IR3 编译为 Adreno 640 PM4 命令流；
   - 集成进程内着色器缓存、离屏渲染目标 UBWC 压缩与低开销命令编码优化；
   - 当前默认基线在日常桌面与主流场景下可达 **80–90 FPS**，轻载可达 **120 FPS**，重载 120Hz 稳帧持续优化中。
2. **Metal → Vulkan → Turnip 路线（`gpu/m2vk`）**
   - 通过 `metal2vulkan` 桥接至 Mesa Turnip Vulkan 驱动；
   - 作为独立对照与兼容验证支线长期保留。

---

## 4. 无线网络（2.4GHz & 5GHz Wi-Fi）

- 适配板载无线芯片驱动与固件加载流程，接入 iPadOS 原生 Wi-Fi 扫描、关联与网络配置栈。
- **2.4GHz 与 5GHz Wi-Fi 均已实机正常工作**，支持完整 DHCP、DNS、TCP/HTTPS 联网及日常流媒体播放。

---

## 5. Apple ID、iCloud 与独立 APNs

小米平板 5 不具备 Apple Secure Enclave（SEP），原生 AuthKit / Keychain / APNs 会在无 SEP 环境下阻塞或报错。公共主线通过纯用户态兼容层解决：

- **本地 Anisette 守护进程（`nabu_anisetted`）**：基于开源 `apple-auth` 在 `127.0.0.1:6969` 提供离线 OTP 与 Machine ID，零外部服务器依赖。
- **Keychain ACL 映射**：将无 SEP 设备不支持的 `akpu` 保护类映射为 `cku`，修复 `akd` / `accountsd` 令牌落盘失败。
- **iCloud 与独立 APNs**：支持原生设置登录 iCloud、非 ADP iCloud 同步，以及基于本地 P12 身份的独立原生 APNs 推送（登录落盘后完全脱离主机独立运行）。
- **App Store**：支持账号登录与商店目录浏览（严格不包含 FairPlay DRM 解密）。
