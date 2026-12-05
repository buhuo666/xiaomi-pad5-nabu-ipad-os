# 发布边界 / Publication boundary

发布内容是源码、补丁、合成测试和经整理的技术说明。Apple专有系统/固件、SDK、第三方厂商固件及本机校准不在Git、Release或Actions输出中提供。原始系统材料与设备恢复备份保留在开发者私有目录，不因整理开源仓库而销毁。

Published material consists of source, patches, synthetic tests and curated notes. Proprietary Apple system/firmware, SDKs, vendor firmware and device calibration are not distributed through Git, Releases or Actions. Local system inputs and recovery backups remain private and are not destroyed by publication cleanup.

清理包括当前树和历史引用；旧分析分支曾含ELF、动态库压缩包、EFI与测试资产归档，仅删除最新树不足以清理可达历史。历史备份留本地，公开引用需清除这些路径。旧Actions构建产物亦需清理，后续CI只运行无固件主机检查。

Cleanup covers both the current tree and reachable history. Older analysis branches contained ELF files, compressed libraries, EFI output and asset archives; deleting only the latest tree is insufficient. History backups remain local while public refs are sanitized. Old Actions payloads are also cleaned; future CI runs firmware-free host checks only.

GitHub缓存、已下载副本、fork及服务端不可见引用不由本项目控制，不能声称历史文件从整个互联网消失。需要处理缓存时按GitHub官方敏感数据移除流程联系支持。

GitHub caches, downloaded copies, forks and hidden server refs are outside this project's control. Cleanup is not proof that every historical copy vanished from the internet. Cached references may require GitHub support under its documented removal process.

Apple开源XNU/HID的许可证、接口和补丁与固件不同，合法源码保留原APSL/BSD等声明。自写LLVM IR生成的测试数组有源码来源清单；不允许借C数组、Base64或压缩方式隐藏专有内容。

Open-source XNU/HID licenses, interfaces and patches are distinct from firmware and retain their original terms. Authored LLVM IR test arrays have a source manifest. C arrays, Base64 and compression must not be used to hide proprietary content.
