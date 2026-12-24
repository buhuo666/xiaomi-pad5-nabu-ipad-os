# 公开仓库发布规范 / Publishing Policy

本仓库坚持开源合规原则，明确区分**可公开的原创/开源研究代码**与**严禁提交的专有/敏感材料**。

---

## 允许发布的内容

- 原创的内核、驱动、平台适配与用户态兼容层源码及补丁
- 构建脚本、自动化工具、主机侧单元测试与离线回归测试
- 中英双语技术文档、架构说明、排错笔记与实机验证总结
- 合法开源上游项目的引用、补丁与完整许可证声明（见 [`THIRD_PARTY.md`](../THIRD_PARTY.md)）

## 严禁提交的内容

- **Apple 专有文件**：IPSW / DMG、kernelcache、dyld shared cache、系统框架/应用二进制、Xcode / iPhoneOS SDK
- **硬件与厂商固件**：Wi-Fi / GPU / Modem / 传感器专有固件、成品 DeviceTree / ADT、设备出厂校准分区
- **DRM 相关内容**：任何 FairPlay DRM 密钥提取、解密工具或解密后的应用二进制
- **个人与敏感信息**：Apple ID、密码、Token、P12 私钥、设备序列号 / UDID / MAC 地址、配对记录、原始设备日志转储

提交代码或 PR 前，请务必运行：

```bash
python3 scripts/audit_public_tree.py
```
