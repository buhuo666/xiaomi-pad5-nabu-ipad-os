# 开发与排错笔记 / Development Notes

本文记录移植过程中遇到的典型工程问题、根因定位与解决方法，供后续开发者参考。

---

## 1. 无 SEP 设备的 Apple ID / iCloud 登录失败

- **现象**：在系统设置登录 Apple ID 时，`accountsd` 报 Keychain ACL 错误（`-25330` / `-25293`），导致 `akd` 无法保存认证令牌；`setup.icloud.com` 登录请求返回 HTTP 400。
- **根因**：
  1. 无 SEP 设备不支持 `akpu` Keychain 保护类；
  2. iPadOS 16.5 的实际登录流程由 `AAUIFollowUpExtension` 发起，且首次登录需要 `AAAbsintheSigner` NAC 签名。
- **解决**：
  1. 在 `nabu_keychain16` 中将 `akpu` 映射为 `cku`，并覆盖 `akd` / `accountsd` / Store / iCloud 相关进程；
  2. 在 `nabu_appleaccount16` 中补齐 `AAUIFollowUpExtension` 注入与可选一次性 NAC 中继，登录成功落盘后删除中继配置即可脱离主机独立运行。

---

## 2. 5GHz Wi-Fi 曾出现有 IP 无流量问题（已解决）

- **现象**：早期版本中 2.4GHz 联网正常，但 5GHz 信道关联并拿到 DHCP IP 后，DNS / TCP / ICMP 均无响应。
- **现状**：经过无线驱动与管理帧/加密路径修复后，**5GHz Wi-Fi 已恢复正常**，与 2.4GHz 一样可稳定上网与播放流媒体。

---

## 3. GPU 异步命令编码与 DPU 同步问题

- **现象**：在尝试开启后台线程异步编码 Metal 命令缓冲时，系统曾卡在开机苹果 Logo 处。
- **根因**：`[commandBuffer commit]` 在后台线程尚未把命令提交给内核前就提前返回，导致 DPU 交换帧时持续拿到 `fence = 0`，最终触发等待超时。
- **解决**：改造 `commit` 路径，在返回前先无锁排空后台编码队列并同步提交内核以获取真实 `fence`，彻底消除卡 Logo 问题。

---

## 4. 结构体 ABI 变更引发的跨目标文件崩溃

- **现象**：局部优化 GPU 传输层并仅重编部分 `.o` 文件后，`backboardd` 帧缓冲分配失败导致无法进入桌面。
- **根因**：头文件修改改变了 `sizeof(NabuTransport)`，但依赖它的 `nabu_iokit.o` 未同步重编，造成内存布局错位。
- **解决**：涉及共享头文件布局变更时，强制同步重编所有依赖目标文件，并在主机侧通过 ASan/UBSan 回归测试后再上真机。

---

## 5. 2FA 受信任设备 6 位验证码（进行中）

- **现象**：iPadOS 已能通过独立 APNs 收到其他设备的登录授权弹窗，但点击「允许」后无法生成 6 位验证码。
- **根因**：`akd` 的 `+[AKAppleIDCodeGenerator generateLoginCode:]` 会调用原生 `CoreADI` 的 `ADIGenerateOTPCode`，在无 SEP 设备上返回 `nil`。
- **进展**：已完成 `akd` 客户端侧 hook（见 `akd-2fa-login-code-hook` 分支），后续需在服务端补齐 `ADIGenerateOTPCode` 算法。
