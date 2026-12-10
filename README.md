# Xiaomi Pad 5 · nabu · iPadOS port research

[English](README.en.md) · [公共主线与双 GPU 支线](docs/COMMON-MAINLINE-AND-GPU-BRANCHES.md) · [实现步骤](docs/IMPLEMENTATION.zh-CN.md) · [问题与解决](docs/DEVELOPMENT-NOTES.zh-CN.md) · [上游致谢](THIRD_PARTY.md) · [许可证](LICENSE)

在小米平板 5（nabu / Snapdragon 860、SM8150 系列 / Adreno 640）上研究 XNU、iPadOS 用户态兼容和原生硬件驱动。**当前仓库用于技术交流，发布源码、补丁、测试方法和工程经验，不提供完整系统或可直接刷入的安装包。**

项目地址：<https://github.com/buhuo666/xiaomi-pad5-nabu-ipad-os>

本项目是独立社区研究，与 Apple、小米及 Qualcomm 无隶属或背书关系。iPadOS、Metal 等名称用于说明兼容目标。

## 功能状态表

截至 **2026-12-10**，以下功能已有开发样机实测或用户确认。✅ 表示在所列场景中功能正常；仓库现采用 **公共主线（`main`，全部非 GPU 修复）+ 双 GPU 支线（`gpu/m2vk` 与 `gpu/hackios`，每次更新均基于最新公共主线构建）**，详见[公共主线与双 GPU 支线架构](docs/COMMON-MAINLINE-AND-GPU-BRANCHES.md)。Apple ID / iCloud / 独立 APNs / 商店能力兼容参考自开源项目 [GIT-LINCC/nx789j-hakios-ios26](https://github.com/GIT-LINCC/nx789j-hakios-ios26)（严格排除 FairPlay DRM 密钥提取与二进制解密）。

| 功能 | 状态 | 已确认的可用范围 |
|---|---|---|
| 系统启动 | ✅ 正常 | iPadOS 16.5 / 20F66 可启动并进入桌面；054 与 `hackios084` 已实机确认 |
| 桌面与系统设置 | ✅ 正常 | 桌面显示、设置界面及日常交互获用户确认 |
| 触摸操作 | ✅ 正常 | 桌面与已测试应用的触摸交互获用户确认 |
| 原生 GPU / Metal 渲染（双路线） | ✅ 已验证场景正常 | `gpu/hackios`（`hackios084`：80–90 FPS 基线 + 256 项进程内着色器 RAM 缓存）与 `gpu/m2vk`（Metal→Vulkan→Turnip + 内核大 BO 缓存策略）两条支线独立维护 |
| Apple ID / 原生 iCloud 设置登录 | ✅ 实机通过 | `hackios084` 经 `AAUIFollowUpExtension` + 一次性 macOS `AAAbsintheSigner` NAC 中继完成 `setup.icloud.com` HTTP 200 登录，落盘后脱离虚拟机独立运行（参考 [nx789j-hakios-ios26](https://github.com/GIT-LINCC/nx789j-hakios-ios26)） |
| App Store 登录与目录浏览 | ✅ 实机通过 | `auth.itunes.apple.com/auth/v1/native/fast` HTTP 200、`amp-api-edge.apps.apple.com` HTTP 200 正常浏览与下载落盘；**不含 FairPlay DRM 加密应用解密** |
| 非 ADP iCloud 同步与独立 APNs | ✅ 守护进程实载就绪 | `libnabu.icloud16`、`libnabu.apns16`（macOS 15 隔离签发 `Apple iPhone Device CA` P12）、`libnabu.compat16` 均已在 `cdpd`/`cloudd`/`apsd`/`appstored` 实载无崩溃 |
| Safari 浏览网页 | ✅ 正常 | 原测试网页可加载、滚动和显示动态内容；054 已完成三段原页采集 |
| B 站播放 | ✅ 正常 | 054 首页、普通视频播放和全屏播放获用户确认；不等同于所有编码格式或硬件解码验收 |
| Wi-Fi 2.4GHz 联网 | ✅ 已验证网络正常 | 053 的 2.4GHz 信道 6 对照通过系统解析、DNS、TCP 与 echo 检查 |
| Wi-Fi 5GHz 联网 | ⚠️ 存在未解决个案 | 曾在信道 149 关联并取得 IP，但 DNS / TCP / ICMP 不通，尚未确认根因 |
| USB 连接与文件传输 | ✅ 正常 | 已完成设备识别、系统信息读取，以及 AFC 实验文件上传与回收 |
| APFS 数据持久化 | ✅ 已验证流程正常 | 系统卷 / 数据卷挂载、实验文件保存和启动日志回收已有实机记录 |
| 桌面编辑按钮显示 | ✅ 已修复并确认 | 009 用户确认编辑按钮黑块消失；后续保留相关通道修复 |

表中状态限定于对应设备、构建和测试场景。其他功能未列为已验收；稳定 120 新内容帧/秒及 ≤8.33ms 触控到显示延迟仍未验收，详见下方研究状态与[测试结果](docs/VALIDATION.md)。

## 发布范围

- XNU/平台适配、显示、触控、USB、存储、无线、电源等源码覆盖层及检查脚本。
- 早期 Metal→Vulkan/Turnip 路线，以及独立的 HakiOS Metal→AIR/NIR/IR3→PM4 路线。两条路线分别保留，不宣称已经统一替代。
- 054 资源复用与表头初始化源码快照、默认关闭的 055 几何学习候选；后者尚未完成原页对照。
- 安装器 r3 的源码与离线测试，包含 ADB 二进制传输和动作不重放修复；缺少系统/固件输入时不能直接部署。
- 中英双语实施路线、失败记录、测量边界及开源项目来源。

**未发布** Apple IPSW/DMG、kernelcache、系统框架/应用、dyld cache、SDK、DeviceTree/ADT 成品、签名票据、账户/配对材料、设备校准和厂商固件。也未发布编译后的内核、驱动库、镜像、旧日志、反汇编转储及设备备份。合法开源的 Apple XNU 源码引用/补丁及原许可证保留，不能与专有固件混为一谈。详见[发布规则](docs/PUBLISHING.md)。

## 截至 2026-12-06 的研究状态

| 项目 | 已有证据 | 边界 |
|---|---|---|
| 启动与系统 | 16.5 / 20F66 实机桌面、持久化及触控；后期用户态供体为 iPad7,3 / j207ap | 历史 iPad7,11 / J171AP 记录属于早期路线；不是任意版本支持 |
| 054 原生图形 | 用户确认桌面、设置、B站首页/视频/全屏及触摸正常；232 进程枚举中 11 个加载候选库 | 加载与实际绘制命中分开；不保证所有未来应用 |
| 资源优化 | 原页独立试验中 Private 池、延后保留、表头初始化曾分别改善接受率 | 不可把不同试验百分比相加；P99 未全面改善 |
| 原页性能 | 三个 20 秒窗口，1,378,268 记录、drop 0；75.55 次显示接受/秒，P99 58.33 ms | 接受不等于独立新内容 FPS；未达到稳定 120 新内容目标 |
| 055 几何分组 | 384 隔离作业、约 15.08 亿像素；稳定重作业 GPU −11.94% | CPU 增加约 7%，轻作业 GPU +2.06%；未做原页 AB，未采用 |
| 无线 | 原生扫描/关联和联网有实机记录；2.4GHz 对照通过 | 一次 5GHz 信道149连接有 IP 却无流量，根因未闭合 |
| 低延迟触控/显示 | 现有功能继续使用，逐段采集方法已建立 | 请求到目标像素 ≤8.33ms、光学触控延迟尚未验收 |

这些是特定开发样机与构建的结果，不是兼容性认证。状态证据摘要见[测试与结果](docs/VALIDATION.md)。

## 目录

| 路径 | 用途 |
|---|---|
| `patches/` | 平台和原生服务覆盖层、固定版本补丁 |
| `tools/` | 源码准备、构建、检查与分析工具；部分保留历史输入契约 |
| `userland/` | 自有用户态桥、探针与测试 |
| `experiments/hakios/` | 054 实际对象来源组成的原生图形源码，独立实验 |
| `research/installer-r3/` | 不含载荷的安装器源码与离线回归 |
| `reference/early-port/` | 早期 loader/XNU 补丁，供追溯，不作为当前默认 |
| `configs/` | 上游固定版本和可公开接口资料 |
| `docs/` | 中英双语路线、构建条件、问题和结果 |

## 从主机验证开始

Python 3.11+、C++17 编译器；Linux/Ubuntu 24.04 是本次发布验证环境。无需平板、Apple SDK 或固件：

```sh
python3 scripts/audit_public_tree.py
python3 scripts/run_host_checks.py
```

主机模型通过只证明对应模型/算法，不证明 GPU 像素、系统启动或触控。完整系统构建还需要固定上游、合法自备 SDK/系统和本机固件输入；本仓库没有一键重建整个可启动系统的保证。详见[构建说明](docs/BUILD.md)。

## 来源、许可与贡献

项目依赖并参考 UniXNU、HakiOS、UniXNU-nabu、SM8150 平台、Mesa/Freedreno、metal2vulkan、XNU、Linux 驱动、Project Aloha 和其他社区工程。**这些实现不是本项目从零独立完成的。** [THIRD_PARTY.md](THIRD_PARTY.md) 记录地址、用途和固定版本。

本项目原创内容按 MIT 发布；各上游文件继续适用自己的 MIT、BSD、GPL、APSL 等许可证，原作者与版权声明不变。“技术交流”说明仓库定位，不添加与这些许可证冲突的非商业限制。贡献前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)，不要提交系统镜像、固件、SDK、私钥或个人设备记录。
