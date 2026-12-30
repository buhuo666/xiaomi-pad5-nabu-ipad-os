# 小米平板 5 锁屏密码移植材料

**仅供源码集成，不能刷入。** 目标为 ID001-r23、hackios173、iPadOS 16.5 20F66。没有修改原始安装包、平板分区或钥匙串。当前没有匹配的内核构建树，不能确认实机密码会生效。

## 已验证的部分

- 向 `prepare.py` 提供原包的 Payloads 目录时，脚本会校验内核和 bootstrap 的 SHA-256。目标内核标记为 XNU 8796.121.2 dirty，包含 MiniAppleKeyStore。未在启动载荷中找到 Scion 的密码记录路径或服务名，这条线索不足以确定实机根因。
- [Scion 密码提交](https://github.com/Scion-Project/scion-kernel/commit/4403fa1eeb67b065ac232cf77dd3aac685e2713d) 提供软件锁屏功能。选用引入可选钥匙串迁移之前的版本，去掉重置参数和 QEMU 测试入口。读取两个记录均失败且非首次创建时返回错误。需要在实机确认上层遇到错误时仍然要求验证。
- `scion-reference.patch` 的基线为 Scion 的 `45df619a`，已在该基线上验证补丁应用结果和生成源码逐字节一致。不得直接覆盖 nabu 驱动。主机测试使用真实状态逻辑、模拟时钟与存储，覆盖普通锁定、立即锁定、锁定时拒绝保持解锁请求、错误密码、等待、改密、停用、重启和读写故障。
- [用户态服务](https://github.com/Scion-Project/scion-kernel/blob/3ac2eebe16cdcb8672a0f7002a3ad2eaaa9f46ab/userland/src/passcoded.m) 已用 iPhoneOS16.5 SDK 编译为 arm64 Mach-O，校验了 19 个签名代码页、权限与启动配置。跨版本的 XPC 和内核交互仍需联调。服务不能单独安装。

## 复现

在项目根目录使用 Ubuntu，依赖 Python 3.11+、g++、OpenSSL 开发头文件。首次运行从 Scion 下载指定提交的源码并校验摘要。主机测试无需系统镜像或 SDK。

```sh
out=private/passcode-test
python3 tools/nabu_passcode/prepare.py "$out/cache" "$out"
python3 tools/nabu_passcode/test_state.py "$out/MiniAppleKeyStore.cpp"
```

如需同时核对原包，在两个目录参数之前加上本地 Payloads 目录。编译用户态服务还需 Theos 及 iPhoneOS16.5 SDK，可用 THEOS 指定工具链根目录。

```sh
out=private/passcode-test
sh tools/nabu_passcode/build-service.sh "$out/cache" "$out/service"
python3 -c 'from pathlib import Path; from tools.nabu_codesign import check_signature; print(check_signature(Path("private/passcode-test/service/bin/passcoded"), {"com.hakios.keystore.change": True}))'
```

## 集成前缺少的材料

1. 需要生成 SHA-256 为 `58859c4baa323a79c5ae5eee371044d8a0c99841b30404d303a7a136f3c6908f` 的 kernel.macho 的 nabu 源码、补丁、配置及构建脚本。本地 27.2 的 XNU 12377 和本仓库早期 0038 补丁均不能替代。需要比对原驱动注册、钥匙串接口和实际锁定调用。
2. 需要 r23 的 bootstrap 重打包工具及启动服务配置。核对 /private/var 在首次访问前已挂载并持久化、服务路径存在、XPC 注册无冲突、只有授权客户端可修改密码。验证密码记录损坏、存储未挂载和服务异常时不会静默解除锁定。软件锁屏不提供硬件级数据加密。
3. 先对副本构建和验证。三个启动项共享文件，需独立测试载荷，保留原菜单和文件的离线备份。验证可以恢复原配套文件后才考虑部署。禁止使用会擦除 iPadOS 的重装流程。实机验收须包括设置、锁屏、错码拒绝、重启、改密、关闭和原有应用、文件、账号访问。测试结束后不能保留可绕过锁屏的旧入口。
