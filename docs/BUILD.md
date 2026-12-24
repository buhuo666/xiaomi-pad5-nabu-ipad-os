# 构建与验证说明 / Build & Verification Guide

本仓库面向开源研究与复现。你可以直接在本机运行**主机侧审计与单元测试**（无需平板、Apple SDK 或固件）；若要进行完整实机构建，则需自行准备合法的系统供体与硬件固件。

---

## 1. 主机侧快速验证（零专有依赖）

### 环境要求
- **操作系统**：Linux（推荐 Ubuntu 24.04）、macOS 或 Windows（PowerShell）
- **工具链**：Python 3.11+、支持 C++17 的编译器（`clang++` 或 `g++`）

### 运行命令

```bash
# 1. 公开树安全审计（检查是否误包含固件、密钥、个人数据等禁止发布内容）
python3 scripts/audit_public_tree.py

# 2. 主机侧逻辑与模型单元测试
python3 scripts/run_host_checks.py
```

> 说明：主机测试用于验证算法、协议与工具脚本的正确性，不能替代真机 GPU 渲染、启动或触控测试。

---

## 2. 完整实机构建前提条件

由于版权与许可限制，本仓库不分发 Apple 或厂商的专有文件。完整构建可启动镜像前，你需要自行合法获取并准备：

1. **固定版本的上游源码**：见 [`THIRD_PARTY.md`](../THIRD_PARTY.md) 与 [`configs/`](../configs/) 中的版本锁定信息（如 UniXNU、HakiOS、Mesa/Freedreno、apple-auth 等）。
2. **Apple 开发工具链与 SDK**：macOS + Xcode / `iPhoneOS16.5.sdk`（用于编译用户态动态库与系统工具）。
3. **iPadOS 16.5（20F66）用户态供体**：合法自备的系统文件与框架。
4. **小米平板 5（`nabu`）本机固件与设备树输入**：来自你自己的设备（Wi-Fi 固件、音频/传感器校准、分区表等）。

---

## 3. 常见构建入口

- **公共主线账号/服务组件叠加**：[`tools/apply_common_auth_mainline.py`](../tools/apply_common_auth_mainline.py)
- **GPU 驱动源码**：
  - HakiOS 路线：[`experiments/hakios/`](../experiments/hakios/)
  - Metal → Vulkan 路线：[`patches/nabu-metal/`](../patches/nabu-metal/) 与 [`patches/nabu-gpu/`](../patches/nabu-gpu/)
- **平台与内核补丁**：[`patches/`](../patches/)
