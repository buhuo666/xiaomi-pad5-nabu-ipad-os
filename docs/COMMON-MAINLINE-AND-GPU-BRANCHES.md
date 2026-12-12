# 公共主线与双 GPU 支线架构

为了避免图形驱动的高频迭代与系统基础能力（内核、网络、触控、存储、账号服务）互相影响，仓库采用 **「一条公共主线 + 两条独立 GPU 支线」** 的协作架构。

---

## 1. 分支结构

```text
main (公共主线：所有非 GPU 修复)
 ├── gpu/hackios   # HakiOS 原生 Metal -> AIR/NIR/IR3 -> PM4 路线
 └── gpu/m2vk      # Metal -> Vulkan -> Turnip 路线
```

| 分支 | 定位 | 维护内容 |
|---|---|---|
| `main` | **公共主线（非 GPU）** | XNU 平台适配、显示/触控、Wi-Fi（2.4GHz & 5GHz）、USB/AFC、APFS 存储、传感器、Apple ID / iCloud / APNs / App Store 用户态兼容层与主机测试 |
| `gpu/hackios` | **HakiOS 原生 GPU 支线** | 始终基于最新 `main` 构建；使用 `hakios-metal` 将 Metal 直接编译到 Adreno 640 PM4，当前默认基线可达 80–90 FPS，轻载 120 FPS |
| `gpu/m2vk` | **Metal → Vulkan → Turnip 支线** | 始终基于最新 `main` 构建；通过 `metal2vulkan` + Mesa Turnip 运行，独立保留以便对比验证与兼容测试 |

**协作规则**：
- 除 GPU 驱动以外的所有修复统一合入 `main`。
- 两条 GPU 支线各自独立，每次更新前先同步最新 `main`；未经真机验收的实验性 GPU 优化不并入默认配置。

---

## 2. 公共主线账号与系统服务兼容层

位于 [`userland/common-mainline/`](../userland/common-mainline/)，配置清单在 [`configs/nabu-common-mainline.json`](../configs/nabu-common-mainline.json)，打包脚本为 [`tools/apply_common_auth_mainline.py`](../tools/apply_common_auth_mainline.py)。

该模块的设计参考了开源项目 [GIT-LINCC/nx789j-hakios-ios26](https://github.com/GIT-LINCC/nx789j-hakios-ios26)（保留原 MPL-2.0 / MIT 许可声明，见 [`LICENSES/MPL-2.0.txt`](../LICENSES/MPL-2.0.txt)）。

> **范围说明**：本模块仅实现非 DRM 的账号认证、iCloud 同步、独立 APNs 推送与商店能力兼容，**严格不包含**任何 FairPlay DRM 密钥提取、二进制解密工具、个人账号凭据或 P12 私钥。

| 组件 | 作用进程 | 功能说明 |
|---|---|---|
| `nabu_akd16.m` | `akd` | 桥接本地回环 Anisette 服务（`127.0.0.1:6969`），修复无 SEP 设备的 AuthKit 阻塞问题 |
| `nabu_keychain16.m` | `akd` / `accountsd` / Store / iCloud 进程 | 将无 SEP 设备不支持的 Keychain 保护类（`akpu`）映射为可用的 `cku` |
| `nabu_appleaccount16.m` | `Preferences` / `AAUIFollowUpExtension` / `accountsd` / `appleaccountd` | 补齐 iPadOS 16.5 AppleAccount Anisette 头；支持首次登录时通过可选 `nac_signer.conf` 中继完成签名，登录落盘后删除配置即可脱离主机独立运行 |
| `nabu_store16.m` | `AppStore` / `appstored` / `amsaccountsd` 等 | 补齐 `AMSAnisette` V1/V1.5 与匿名目录令牌回退，支持 App Store 登录与浏览 |
| `nabu_icloud16.m` | `cdpd` / `cloudd` | 支持非 ADP iCloud 同步，拦截非 SEP 交互式修复并对 `*.icloud-content.com` 禁用 HTTP/3 |
| `nabu_apns16.m` | `apsd` | 独立原生 APNs 推送：当存在 `0600` 权限的 `apns_identity.p12` 时内存加载身份，缺失时原生透传 |
| `nabu_compat16.m` | `AppStore` / `appstored` / `installd` | 可选的 MobileGestalt 能力声明兼容（不修改设备序列号、UDID、型号等硬件身份） |
| `nabu_anisetted_launch.m` | `/sbin/nabu_anisetted_launch` | 启动时自动读取本机 UDID 并写入状态文件，避免多设备冲突 |
| `apns-mint/` | macOS 15 辅助脚本 | 用于本地生成独立 APNs 身份与首次登录 NAC 中继的工具脚本（不含任何私钥或凭据） |
