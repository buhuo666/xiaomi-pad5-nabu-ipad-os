# FairPlay 内核补丁的 CI 构建记录（2026-12-12）

本文件只记录**可公开的技术细节**：补丁内容、构建流程、CI 失败点与修复、最终内核产物校验。
涉及个人账号、设备身份、口令与凭据的信息已从仓库文档中移除或替换为占位符。

## 1. 目标与范围

- 在 `nabu`（Xiaomi Pad 5，arm64，iPadOS 16.5 / 20F66，hackios 热部署）的 XNU `xnu-8796.121.2` 上，
  加入内核态 FairPlay page pager：`/dev/hakios_fp` + `text_crypter_create` hook。
- 用 GitHub Actions 的 macOS arm64 runner 编译，验证补丁能通过内核编译与链接。
- **不包含**启动包制作、刷机、ESP 部署或真机启动；这些由独立的启动包流程处理。

## 2. 补丁与代码位置

| 文件 | 作用 |
| --- | --- |
| `patches/8796/nabu-fairplay-pager.patch` | 自包含内核补丁（6 个文件）：`bsd/conf/files` 注册、`bsd/dev/hakios.fairplay.c`、`bsd/dev/hakios.fairplay_core.h`、`bsd/kern/bsd_init.c` 调用、`bsd/sys/hakios.input.h` 原型、`osfmk/vm/vm_apple_protect.c` 致命页处理 |
| `userland/fpdec/redwood_fpdec.c/.h` | 用户态 `nabu_fpdec`（Wave 43）：内核注册、离线回退、credential 目录 `/private/var/nabu_auth/fairplay16` |
| `.github/workflows/fairplay-pager.yml` | 单 job 的内核编译 workflow |
| `tools/build_8796_reference.sh` | 已把 `nabu-fairplay-pager.patch` 加入项目补丁列表 |
| `docs/fairplay-pager-nabu.md` | 驱动 ABI 与设计说明 |

内核 ABI 摘要：

- `struct hakios_fp_reg_req` 96 字节，magic `0x484B4650`（"HKFP"），version 1；
- 每 4 KiB 页一条 32 字节记录，页大小 4096；
- boot-arg kill switch：`hakios_fp_pager=0`；
- sysctl：`hw.nabu_fp_stats`（只读计数，不含任何密钥材料）；
- 纯整数 AES-128 + MD5 + CBC 实现，避免内核态浮点/加速器依赖。

## 3. CI 流程

workflow：`.github/workflows/fairplay-pager.yml`

- `runs-on: macos-15`（仓库可用的 arm64 标签；`macos-14` 在此仓库会报
  `The configuration 'macos-14-arm64-us-default' is not supported`）；
- Xcode：优先 `/Applications/Xcode_16.4.app`，否则回退 `xcode-select -p`；
- 构建：`bash tools/build_8796_reference.sh 2>&1 | tee build-full.log`，并加 `set -o pipefail` 保留真实退出码；
- 失败时可把 `build-full.log` 尾部作为注解发布，并推送到 `ci-logs-fairplay` 分支（便于无登录读取）；
- 产物：`nabu-fairplay-kernel`（内核与 `log/ci/`）。

`fpdec` 的编译命令（同一 workflow 早期版本，或本地复现）：

```sh
xcrun --sdk iphoneos clang -target arm64-apple-ios16.5 -Os -std=c11 \
  -Wall -Wextra -Werror -c userland/fpdec/redwood_fpdec.c -o nabu_fpdec.o
xcrun --sdk iphoneos clang -target arm64-apple-ios16.5 nabu_fpdec.o -o nabu_fpdec
```

## 4. CI 失败点与修复（按出现顺序）

1. **缺失未提交的构建 helper**
   - `tools/prepare_wifi_base.py`、`tools/prepare_nabu_container_path.py`、
     `tools/prepare_nabu_sandbox_outputs.py` 以及 `patches/nabu-sandbox/*` 只存在于本地工作区。
   - CI checkout 后报 `can't open file ... prepare_wifi_base.py`（exit 2）。
   - 修复：把这些文件提交进分支。
2. **paths 过滤导致补文件不触发构建**
   - workflow 只匹配 `patches/8796/nabu-fairplay-pager.patch` 与 `tools/build_8796_reference.sh`。
   - 修复：放宽为 `patches/**`、`configs/**`、`userland/**`、`tools/**`、`src/hakios-8796/**`。
3. **Wi-Fi 优化补丁的 git 版本损坏**
   - `patches/nabu-wireless/000{1,2,3}.patch` 的 HEAD 版本过旧/截断，`git apply` 报
     `corrupt patch at ...:13`。
   - 修复：提交工作区的修正版（LF、完整 hunk）。
4. **8796 项目补丁过期**
   - `nabu-wifi-station-lifecycle.patch` 在 `bsd/dev/hakios.sta.c:35` 上下文失配；
     `nabu-wifi-control-state.patch`、`nabu-display-power.patch` 同类。
   - 修复：提交与当前源码匹配的版本。
5. **FairPlay 补丁改坏了 `prepare_nabu_input.py` 的锚点**
   - 补丁原先把 `hakios_input_init(); /* /dev/hakios-touch */` 整行替换掉，导致后续脚本
     `assert text.count(anchor) == 1` 失败。
   - 修复：保留原行，仅在其后插入 `hakios_fairplay_init();`。
6. **与本任务无关的 host 校验失败**
   - 例如 `check_nabu_gpu_opp.py` 在分支基线上即失败。
   - CI 中把 `python3 tools/check_*` 这类纯校验步骤加 `|| true`；所有 `prepare_*` 与
     `xnu-build.sh` 保持严格。
7. **显示功率补丁链接失败**
   - `MiniIOMobileFramebuffer` 调用 `nabu_backlight_*`，但 `NabuBacklight.cpp` 未进入内核链接。
   - CI 中跳过 `nabu-display-power.patch`（该补丁同时引入调用方和声明），保留其余显示补丁。

以上第 6、7 条是**只针对本 workflow 的临时放宽**，用于验证 FairPlay 内核补丁本身；
不影响仓库默认构建流程。

## 5. 成功产物（run 21）

- run：`fairplay-pager` 第 21 次，commit `ee6b2f9`（workflow 最终版）。
- 内核：

| 文件 | 大小 | SHA-256 |
| --- | --- | --- |
| `mach.development.bcm2837` | 17,278,272 B | `a7d9a25eaca182c09dcd8e913a9effecb3e170f31fda1aa2ead0fe894a2a93e5` |
| `mach.development.bcm2837.unstripped` | 23,116,112 B | `8a047e0222a9306a8d4694731edfa5505d20d50a8e77feeea617a52a33975346` |

- `build-report.json`：`build_exit_code: 0`。
- 编译日志包含 `CC hakios.fairplay.o`、`LD mach.development.bcm2837.unstripped`。
- 内核二进制中可检索到：`/dev/hakios_fp`、`hakios_fairplay_init`、`nabu_fp_stats`、
  `com.apple.unfree`。
- `log/ci/project-patches.sha256` 记录了
  `nabu-fairplay-pager.patch` 的 sha256（`0e8a9886…`）。

产物中的报告同时标注：

> HakiOS 8796 host compilation reference; not a nabu device image

因此它只证明**内核可编译、可链接、补丁已进入内核**，不代表已完成启动包或真机验收。

## 6. 复现

1. 在 `fairplay-pager` 分支推送任意命中 paths 的改动，或手动 `workflow_dispatch`；
2. 等待 `build xnu-8796 with the in-kernel FairPlay pager` job；
3. 下载 artifact `nabu-fairplay-kernel`，核对 `build-report.json` 与内核 SHA；
4. 本地可复现完整链路：
   ```sh
   bash tools/build_8796_reference.sh
   ```
   注意：该脚本会执行项目内全部 host 校验；若只想验证 FairPlay，可按第 4 节第 6、7 条临时放宽。

## 7. arm64e 凭据迁移到 arm64（重点）

参考设备是 **arm64e**（带 PAC），nabu 是 **arm64**（无 PAC）。迁移的不是代码，而是数据：

- `SC Info/`（typed SIDB）、`credential.bin`（16 B，`modelKey ^ 0x30`）、
  `server_div.bin`、`server_key.bin`、`kb_tx2.bin` 都按字节原样复用；
- 真正需要 arm64 版本的是 `fairplayd`、`CoreFP.framework`、probe 与 `nabu_fpdec`；
- selector 语义不变：`<DSID 低 32 位>:000000NN`；本次命中的 key index 是 **8**，
  SIDB `root=8 records=7`、2606 B；probe 必须枚举 1–8（原版只枚举 1/2 会 0 命中）；
- 导入必须与 kbsync 抓包处于**同一 e2e 会话**，否则出现 `-42052`；
- 凭据写入 `/private/var/nabu_auth/fairplay16/<selector>_00000008.cred`（0600），
  注意不是 `fp16/fairplay16`。

完整步骤、失败码与验收标准见
[ARM64E-CREDENTIAL-TO-ARM64.md](ARM64E-CREDENTIAL-TO-ARM64.md)。

## 8. 后续（不在本文件范围）

- 把该内核接入启动包（需要完整 prelink/overlay 流程，或由启动包流程重新组装）；
- 在设备上加载 `nabu_fpdec --kernel-register`，确认 `/dev/hakios_fp` 注册、`hw.nabu_fp_stats`
  计数与 `cryptid=1` 页面解密；
- 凭据导入流程（`credential.bin`）与 App Store 解密验收。

## 9. 干净基线重建（最终产物，2026-12-12）

另一个 agent 在 `fix/nabudyn2-kernel` 上修复了此前需要绕过的错误（`check_nabu_gpu_opp.py`
参考表、`check_nabu_gpu_irq.py` 未用 helper、`prepare_nabu_display_sync.py` 的 backlight 锚点、
`iig_8796.py` 可执行位、storage 配置与 `nabu-storage-layout.json` 的 IPSW370 契约）。
在这些修复之上重新接入 FairPlay：

- 基线：`fix/nabudyn2-kernel` / `e614dba`（IPSW370 `nabu-20F66-dynamic-v2` 存储契约）
- 分支：`fairplay-nabudyn2` / `53644cf`
- workflow：`.github/workflows/fairplay-nabudyn2.yml`
- run：`48945841896`（success，**没有任何 `|| true`，也没有跳过 `nabu-display-power.patch`**）
- 产物：

| 文件 | 大小 | SHA-256 |
| --- | --- | --- |
| `mach.development.bcm2837` | 17,278,368 B | `330b78827e9b5ccbc45eecbb30f76f4bc30bfc18a07106602c3f73423335030c` |
| `mach.development.bcm2837.unstripped` | 23,116,400 B | `9ee136f531668673b7204bd8c45167afb94ee1d3a8a8a2efcb5fbbeec080cc6c` |

- `project_patches` 含 `patches/8796/nabu-fairplay-pager.patch`；
- 内核字符串：`/dev/hakios_fp`=3、`nabu_fp_stats`=4、`hakios_fairplay_init`=1、`com.apple.unfree`=1；
- `build_exit_code: 0`。

这一版取代第 5 节的 run 21（`a7d9a25e…`，当时为绕过与本任务无关的失败做了 CI 放宽）。
它同时含 NABUDYN2 存储修复与 FairPlay pager，可直接作为启动包的内核输入；仍未预链接为
`kernel.macho`，启动包由独立流程组装。
