# 公共主线与双 GPU 支线架构 / Common Mainline & Dual GPU Branches

> **参考项目与致谢 / Upstream Reference & Attribution**
>
> 本次非 GPU 公共主线中的 Apple ID / iCloud（非 ADP 同步）、独立原生 APNs 身份签发、一次性 macOS `AAAbsintheSigner` NAC 签名中继以及 App Store 能力兼容设计，主要参考并移植自开源项目：
> - **NX789J HakiOS iOS 26**：<https://github.com/GIT-LINCC/nx789j-hakios-ios26>（参考区间 `9432f60..5f00cf1`，复核至 `0ced619`；保留原文件 MPL-2.0 / MIT 许可声明，全文见 [LICENSES/MPL-2.0.txt](../LICENSES/MPL-2.0.txt)）
>
> **明确边界 / Scope Boundary**：本项目仅移植非 DRM 的账号认证、iCloud 同步、独立 APNs 与商店能力兼容组件，**严格不包含任何 FairPlay DRM 密钥提取、二进制解密工具、个人账号凭据或 P12 私钥**（`fairplay_drm_decryption_included: false`）。

---

## 1. 仓库分支结构 / Branch Architecture

为了避免 GPU 驱动试验与系统基础能力修复互相牵扯，仓库采用 **「一条公共主线 + 两条独立 GPU 支线」** 架构：

| 分支 / Branch | 定位 / Role | 包含内容 / Scope |
|---|---|---|
| `main` | **公共主线（非 GPU）** | 除 GPU 以外的全部平台、内核、存储、无线、音频、传感器、Apple ID / iCloud / APNs / App Store 公共兼容层源码与主机测试 |
| `gpu/m2vk` | **Metal → Vulkan → Turnip 支线** | 始终基于最新 `main` 构建；聚焦 Adreno 640 `metal2vulkan` + Turnip 路线、回调锁修复及内核 `NativeAdrenoMemory` 大 BO 保护缓存策略 |
| `gpu/hackios` | **HakiOS 原生 Metal/PM4 支线** | 始终基于最新 `main` 构建；聚焦 `hakios-metal`（AIR → NIR → IR3 → PM4）路线，保持 `hackios084`（`055`/`081` 80–90 FPS 基线 + 256 项进程内着色器 RAM 缓存） |

**规则**：每次更新任一条 GPU 支线前，均须先基于最新 `main` 公共主线合并或变基；未经实机验收的 GPU 实验优化不并入 GPU 默认配置。

---

## 2. 公共主线非 GPU 认证、iCloud、APNs 与商店兼容组件（`2026-12-10-auth-r10`）

源码位于 [userland/common-mainline/](../userland/common-mainline/)，规则契约位于 [configs/nabu-common-mainline.json](../configs/nabu-common-mainline.json)，打包叠加脚本位于 [tools/apply_common_auth_mainline.py](../tools/apply_common_auth_mainline.py)：

| 组件源码 | 目标进程 | 职责与 20F66 适配要点 |
|---|---|---|
| `nabu_akd16.m` (`akd-v2`) | `akd` | 20F66 AuthKit / Anisette 本地回环（`127.0.0.1:6969`）与 `_publicAPSToken` 防阻塞 |
| `nabu_keychain16.m` (`kc-v2`) | `akd`, `accountsd`, `appleaccountd`, 6 个 Store 进程, 7 个 iCloud 进程 | 非 SEP 设备 Keychain ACL 保护类映射（`akpu → cku`） |
| `nabu_appleaccount16.m` (`aa-r15`) | `Preferences`, `AAUIFollowUpExtension`, `accountsd`, `appleaccountd` | 20F66 AppleAccount Anisette 补齐 + 可选一次性 `AAAbsintheSigner` NAC 中继桥接（`nac_signer.conf` 存在时启用，登录落盘后删除即可完全脱离虚拟机独立运行） |
| `nabu_store16.m` (`store-v8`) | `AppStore`, `appstored`, `amsaccountsd`, `amsengagementd`, `storekitd`, `itunesstored`, `accountsd` | `AMSAnisette` V1+V1.5、`AMSAnisetteProvisionTask`、`/auth/v1/native/fast` 及匿名目录 `AMSMediaToken` 持久化回退 |
| `nabu_icloud16.m` (`icloud16-v1`) | `cdpd`, `cloudd` | 非 ADP iCloud 同步：`cdpd` 非 SEP 交互式修复拦截 + `cloudd` 对 `*.icloud-content.com` 禁用 HTTP/3 |
| `nabu_apns16.m` (`apns16-v1`) | `apsd` | 独立原生 APNs：动态 hook 20F66 `APS*` `_copyClientIdentityFromKeychain:`，仅在检测到严格 `0600` 权限的 `apns_identity.p12` 时内存 `SecPKCS12Import` 加载；缺失时 100% 原生透传 |
| `nabu_compat16.m` (`compat16-v1`) | `AppStore`, `appstored`, `installd`, `amsaccountsd` | 可开关的 MobileGestalt 高规格图形/性能能力兼容（绝不修改 `ProductType`/`UniqueDeviceID`/`SerialNumber` 等设备身份） |
| `nabu_anisetted_launch.m` | `/sbin/nabu_anisetted_launch` | 跨设备启动器：启动时读取本机 `AADeviceInfo.udid` 并自动写入 `/private/var/nabu_auth/adi/state.json`，避免不同设备 UDID 冲突 |
| `apns-mint/` | macOS 15 辅助工具 | 移植自 `nx789j-hakios-ios26` 的独立 APNs P12 隔离签发脚本、一次性 `macos_nac_relay` 及匿名目录令牌获取脚本（零私钥、零凭据） |

---

## 3. 2026-12-10 实机验证记录（`hackios084`，iPadOS 16.5 `20F66`）

- **App Store 账号登录与目录浏览**：`auth.itunes.apple.com/auth/v1/native/fast` 返回 `HTTP 200`；`amp-api-edge.apps.apple.com/v1/catalog/cn/apps/...` 返回 `HTTP 200`，原生商店目录与商品页正常加载，且支持下载落盘（不含 FairPlay DRM 加密二进制解密）。
- **原生「设置 → iCloud」Apple ID 登录**：经 20F66 实际登录扩展 `AAUIFollowUpExtension` + 一次性 macOS `macos_nac_relay` 签名后，`AALoginAccountRequest` `setup.icloud.com` 返回 `HTTP 200`（`AppleAccount Authenticated: YES`）、`AAUpdateProvisioningRequest` 返回 `HTTP 200`；登录完成后已移除 `nac_signer.conf` 并关闭中继，账号独立保留在平板端。
- **独立原生 APNs & iCloud / 商店守护进程**：通过 macOS 15 隔离签发获取 `Apple iPhone Device CA` 证书（`0600 mobile:mobile`），实机核验 `cdpd`、`cloudd`、`apsd`、`appstored`、`amsaccountsd`、`accountsd` 全部加载对应新 dylib 且无崩溃。
- **主机离线验证**：`userland/common-mainline/tests/test_nabu_common_auth_policy.c` 与 `patches/nabu-gpu/tests/kernel_backing_cache_test.cpp` 已接入 `scripts/run_host_checks.py`（Release 与 ASan/UBSan 双模式 `-Wall -Wextra -Werror` 通过）。
