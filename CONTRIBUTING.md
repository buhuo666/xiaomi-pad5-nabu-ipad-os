# 贡献指南 / Contributing

欢迎通过 Issue 或 Pull Request 参与讨论与贡献！

## 提交 Issue / PR 建议

- **清晰描述环境**：注明设备型号、所在分支（`main` / `gpu/hackios` / `gpu/m2vk`）、复现步骤、预期结果与实际表现。
- **区分测试层级**：请明确说明改动是仅通过主机单元测试，还是已在小米平板 5 真机上实测。
- **保留开源许可**：引用或修改上游代码时，请保留原版权声明与 SPDX 标识，并在 [`THIRD_PARTY.md`](THIRD_PARTY.md) 中注明来源。

## 严禁提交的内容

请勿在 PR 或 Issue 中附带任何以下内容：
- Apple IPSW / DMG、系统二进制、框架、dyld cache、SDK
- 专有硬件固件或出厂校准分区
- FairPlay DRM 密钥提取或应用解密代码
- 个人 Apple ID、密码、Token、P12 私钥、设备序列号 / UDID / MAC 地址或原始设备日志转储

提交前请先在本地运行公开树安全审计与主机测试：

```bash
python3 scripts/audit_public_tree.py
python3 scripts/run_host_checks.py
```
