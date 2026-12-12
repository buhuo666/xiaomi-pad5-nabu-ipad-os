# nabu App Store / FairPlay 全流程总交接文档

- 生成时间：2026-12-12 00:45 (+08:00)
- 设备：Xiaomi Pad 5（`nabu`，iPad7,3 / J207AP / 20F66，arm64 SD855，hackios 热部署态，**禁止重放 boot**）
- 参考项目：https://github.com/GIT-LINCC/nx789j-hakios-ios26
  - 本机 clone：`D:\github-IOS\research-sources\nx789j-review-20261209`（main `e686fa5`）
- 工作目录：`D:\github-IOS\XIAOMI_PAD5-NABU\analysis\fairplay-store-port-20261210\`
- 构建目录：`D:\NabuBuild\fairplay-store-port-20261210\`
- 前序文档：
  - `HANDOFF-20261211.md`（第一阶段：参考复现 + 设备/VM 路线失败汇总）
  - `HANDOFF-20261212.md`（另一 Agent：进程内服务移植与模拟层修复）
  - `RESULTS-20261212-credential.md`（本轮：凭据链打通结果）
- 本文档：**从零到端到端跑通的完整过程 + 当前状态 + 后续路线**

---

## 0. 一句话结论

参考项目的两层 App Store/FairPlay 方案已在 nabu 上完整跑通：

1. **安装层**：App Store 下载 Variant B + `installd` 在 finalize 阶段调用 `nabu_fpdec` 解密 `cryptid=1` 页并 `ldid` 重签；
2. **凭据层**：设备 e2e 生成 kbsync → Intel macOS VM 的 Music 4-HWBP 替换 → 服务器返回设备会话绑定的 diversity bag/keybag → 设备同进程导入 → typed `SC Info.sidb` → `probe_arm64e` 解出 16 B `credential.bin`；
3. **已验证**：备用 Apple ID 的 credential 已成功解出，`nabu_fpdec` 解密 `Gugong.app`（观妙中国）后 `cryptid 1→0`，用户确认可正常启动。

主 Apple ID 的“一次性 kbsync 机会”已在 2026-12-10 21:21 消耗，主账号 credential 仍需单独重置授权后再取（见 §8）。

---

## 1. 背景：参考项目的两层方案

参考文档 `docs/fairplay_appstore_guide.md`：

**第一层（安装期）**
- `appstored` 下载 Variant B（去 thinning 头）的 App；
- `installd` 的 `-[MIInstallableBundle finalizeInstallationWithError:]` 在 80% 进度处被 `libredwood26_fp.dylib` 挂钩，同步调用 `redwood_fpdec`；
- 旧内核：离线改 Mach-O（`cryptid=0`）+ `ldid` 重签；
- 新内核（Wave 42/43）：只向 `/dev/hakios_fp` 注册页表，磁盘保持原厂密文，内核按 4 KB 页透明解密。

**第二层（凭据）**
- App Store 下发的 IPA 的 `__TEXT` 页用 Apple FairPlay 对称加密；
- 需要用户自己的 16 字节 `credential.bin = modelKey XOR 0x30`（按 `user_id:key_id` 选择器索引）；
- credential 来自个人 Apple ID 的 `SC Info.sidb`（`accountClassKey(en0)` 封装）；
- 取法：Intel macOS VM 的 `Music.app` 授权一次 → 硬断点把设备端 kbsync 换入 → 截获服务器返回的 diversity bag/keybag → 设备端同一 FairPlay 会话导入生成 typed SIDB → `unfairplay` 离线解出 credential。

**nabu 的差异**
- nabu 是 **arm64**（SD855，无 PAC/SEP），参考的 arm64e 中继产物不能直接执行，必须移植；
- 16.5 的 `fairplayd.A2` 是 SEP 薄代理，不能直接软件生成 SIDB，所以必须走“VM Music 换 kbsync + 设备端口 CoreFP 导入”的跨机中继。

---

## 2. 时间线（关键节点）

| 时间 | 事件 | 结果 |
| --- | --- | --- |
| 12-10 19:16 | App Store 安装 TestFlight（Variant B） | 第一层可用 |
| 12-10 21:21 | 旧 VM 首次 Music 授权 + 设备 228 B kbsync 换入 | **首次 SWAPPED**，捕获 divbag 200356 B / keybag 920 B；但导入失败 |
| 12-10 21:40 | 后续 4 次重授权 | 不再 SWAPPED（一次性机会消耗） |
| 12-11 19:00+ | 新 VM（SIP off）复现 | 主 ID 一直不触发 kbsync |
| 12-11 20:00+ | 设备 appstored `AMSKeybag`/`FairPlayService` 路线 | `-42052`（上下文不同） |
| 12-11 21:00+ | 设备 appstored 替换 kbsync | App Store 安装回退，服务器拒绝 |
| 12-11 21:57 | **换用备用 Apple ID** | 首次在新 VM 上稳定 SWAPPED |
| 12-12 00:00+ | 另一 Agent 修复进程内服务（IMPORT_ADDEND/SHA3/5 服务/SecTask） | `FPImportDiversityBag rc=0` |
| 12-12 00:27 | 同会话导入 + 购买后 keybag | `FPImportDiversityBag/Keybag rc=0`，typed SIDB 2337/2606 B |
| 12-12 00:30 | 备用 ID 下载 Gugong | SINF selector `<alt-selector>:00000008` |
| 12-12 00:32 | probe 扩展 key 1–8 并命中 | **credential.bin 16 B 解出** |
| 12-12 00:33 | `nabu_fpdec` 导入 + 解密 Gugong | `cryptid 1→0`，`pages_decrypted=1` |
| 12-12 00:36 | 用户手动启动 Gugong | **正常打开，端到端成功** |

---

## 3. 最终可用架构

```
┌─────────────────────────────┐         ┌──────────────────────────────┐
│ Xiaomi Pad 5 (nabu, arm64)   │         │ Intel macOS VM (15.8.3)      │
│                              │         │ SIP disabled, Music 1.5.6    │
│ e2e_wait                     │         │                              │
│  ├─ libinproc_fpd.dylib      │         │ vm_catch_swap.py             │
│  ├─ fairplayd_ios.bundle     │         │  4 HWBP on Music:            │
│  ├─ CoreFP.framework         │         │   antidbg / kbsync_ret /     │
│  ├─ storedownloadd_ios       │         │   divbag / keybag            │
│  └─ AMPLibraryAgent_ios      │         │                              │
│        │                     │         │                              │
│        │ 1) sd_kbsync(tx=2) ─┼── 212B ─┼─► 2) 替换 kbsync 缓冲         │
│        │    kb_tx2.bin       │         │                              │
│        │                     │         │ 3) 用户点“授权这台电脑”       │
│        │                     │◄─ 200KB ┼── 4) 服务器返回 divbag/keybag │
│        │ 5) 同进程导入       │  +2.6KB │                              │
│        │ FPImportDiversityBag│         │                              │
│        │ FPImportKeybag      │         │                              │
│        ▼                     │         │                              │
│  typed SC Info.sidb (2606B)  │         │                              │
│        │                     │         │                              │
│        ▼                     │         │                              │
│  probe_arm64e (WSL)          │         │                              │
│  credential.bin (16B)        │         │                              │
│        │                     │         │                              │
│        ▼                     │         │                              │
│  nabu_fpdec --import / --bundle / --resign                           │
│  cryptid 1→0, App 启动       │         │                              │
└─────────────────────────────┘         └──────────────────────────────┘
```

**核心约束：步骤 1 的 e2e 进程必须一直存活到步骤 5**，中途重启 e2e 会让 kbsync 会话密钥失效，导入返回 `-42052`。

---

## 4. 复现步骤（从零开始）

### 4.1 前置条件

**设备**
- hackios 热部署态（勿重启）；
- 平板打开「安装修复」App（helper 在线），`/var/mobile/Media/NabuInstallRepair/ready.json` 有 pid；
- `/private/var/nabu_auth/fp16/` 已部署：
  - `e2e_wait`、`libinproc_fpd.dylib`、`libfpstub_{cf,sd,amp,fpd}.dylib`
  - `CoreFP.framework/`（含 `Resources/CoreFP.icxs`）
  - `fairplayd_ios.bundle`（已打 `0xc88760 -> mov w8,#1` 补丁）
  - `storedownloadd_ios.bundle`、`AMPLibraryAgent_ios.bundle`
  - `nabu_fpdec`
- `kern.exec_inject` 的 appstored 条目保持干净（无 fpkb7/fprecon/fpcap）。

**VM**
- QEMU Intel macOS 15.8.3，SIP disabled（OpenCore `csr-active-config=0x087f`）；
- Music 1.5.6，登录要用的 Apple ID；
- SSH：`<vm-ssh-host>:<vm-ssh-port>`，用户 `<vm-user>`，密码 `<redacted>`；
- `/tmp/fpd_test/vm_catch_swap.py`（参考原版）。

**账号**
- 推荐用**备用 Apple ID**（未被消耗过 kbsync 机会）；
- 本次：`<alt-account>`，DSID `<alt-dsid>`，低 32 位 `<alt-selector>`；
- VM 的 Music 与设备 App Store 必须登录同一个 ID。

### 4.2 设备生成 kbsync（同会话起点）

```powershell
cd D:\github-IOS\XIAOMI_PAD5-NABU

# 启动 e2e（自动清理旧进程/旧日志；用备用 ID + VM 身份）
python analysis\fairplay-store-port-20261210\inject_fp16.py `
  analysis\fairplay-store-port-20261210\run-e2e-final.sh e2e-<label>

# 拉回 kbsync（212 B）
python analysis\fairplay-store-port-20261210\dev.py read `
  analysis\fairplay-store-port-20261210\device\kb_tx2_<label>.bin `
  /private/var/nabu_auth/fp16/arm64e_enroll/kb_tx2.bin
```

`run-e2e-final.sh` 关键参数：
```
FP_TX=2
FP_DSID=<alt-dsid>
FP_MAC_HEX=<vm-mac-hex>
FP_UUID=<vm-uuid>
FP_SERIAL=<vm-serial>
FP_FPSD_ROOT=/private/var/nabu_auth/fp16/arm64e_enroll
FP_SC_DIR=/private/var/nabu_auth/fp16/arm64e_enroll/SC Info
DYLD_INSERT_LIBRARIES=/private/var/nabu_auth/fp16/libinproc_fpd.dylib
```

### 4.3 VM 端替换抓包

1. 用户先在 Music 里「取消授权这台电脑」；
2. 上传 kbsync 到 VM：`/tmp/fpd_test/nx_kb_<label>.bin`；
3. 挂中继（参考 `vm_1220_relay.sh` 模板）：
```bash
sudo /usr/bin/python3 /tmp/fpd_test/vm_catch_swap.py \
  $(pgrep -x Music | head -1) \
  --kbsync /tmp/fpd_test/nx_kb_<label>.bin \
  --out-dir /tmp/fpd_test/captured_<label> --timeout 1200
```
   看到 `RUNNING (4 HWBPs active)`；
4. 用户在 Music 里点「账户」→「授权」→「授权这台电脑…」；
5. 日志应出现：
```
SWAPPED kbsync len=212 ok=True
HIT Music.divbag #1 len=200356
HIT Music.keybag #2 len=<约 2400–2700>
```

### 4.4 回灌设备（关键：必须在同一 e2e 会话内）

1. VM 端把两个包拷到 `/tmp/fpd_out/` 并 `chmod 644`，下载回主机；
2. 推入设备：
```powershell
python analysis\fairplay-store-port-20261210\dev.py put `
  analysis\fairplay-store-port-20261210\device\<div>.bin `
  /private/var/nabu_auth/fp16/arm64e_enroll/server_div.bin
python analysis\fairplay-store-port-20261210\dev.py put `
  analysis\fairplay-store-port-20261210\device\<kb>.bin `
  /private/var/nabu_auth/fp16/arm64e_enroll/server_kb.bin
```
3. 写 `go.flag` 触发导入：
```powershell
python analysis\fairplay-store-port-20261210\inject_fp16.py `
  analysis\fairplay-store-port-20261210\dev-import-alt.sh imp-<label>
```
4. 期望日志：
```
[WAIT] FPImportDiversityBag len=200356 rc=0
[WAIT] FPImportKeybag     len=<kb>  rc=0
[WAIT] WRITTEN SC Info.sidb: <约 2300–2700> B
```

> 若 keybag 返回 `-42052`：几乎一定是 e2e 会话被重启过，必须从头再来一遍（不要试图复用旧包）。

### 4.5 probe 解 credential

```bash
# WSL 内（~/probe_arm64e 已编译；若丢失用 ~/unfairplay 重建）
~/probe_arm64e \
  --sinf /mnt/d/.../device/Gugong.sinf \
  --sidb /mnt/d/.../device/sidb_<label>.bin \
  --mac <vm-mac-hex> \
  --out /tmp/cred.bin
```

成功输出：
```
SINF selector: <alt-selector>:00000008
decode-sidb OK: regs=1 iters=284 digest=7cbeae44 root=8 records=7
PASS! selector=<alt-selector>:00000008 ds=current kid=8 rec=6 win=0
      mk_sha8=b5c1e8ef cred_sha8=<credential-sha-prefix>
```

注意：
- probe 原版只枚举 `key_id ∈ {1,2}`，备用 ID 的 SINF 是 **8**；
- 已在 `~/unfairplay/internal/recovery/probe_export.go` 改为 1–8；
- `--mac` 必须与生成 kbsync 的 MAC 一致（当前 `<vm-mac-hex>`）。

### 4.6 设备导入 credential 并解密

```bash
D=/private/var/nabu_auth/fp16
C=/private/var/nabu_auth/fairplay16
A=/var/containers/Bundle/Application/<UUID>/<App>.app

# 1) 导入（按 selector 命名存储）
$D/nabu_fpdec --import "$C/credential_alt.bin" --dir "$C" \
  --selector <alt-selector>:00000008 --json
# => {"status":"ok","format":"raw16","stored_name":"<alt-selector>_00000008.cred"}

# 2) 解密 + ldid 重签
$D/nabu_fpdec --bundle "$A" --cred-dir "$C" \
  --resign /var/jb/usr/bin/ldid --json
# => {"status":"ok","pages_decrypted":1,"errors":0}

# 3) 检查
$D/nabu_fpdec --inspect "$A/<EXE>" --json
# => cryptid:1 -> 0
```

---

## 5. 当前已验证结果（备用 Apple ID）

| 项 | 值 |
| --- | --- |
| credential | `device/credential_alt.bin`，16 B，sha256 `<credential-sha-prefix>216a7d89be1d38bd3d898d08bc050726afc927619983ca20562fd114` |
| credential 内容 | `<credential-bytes>` |
| 设备存储名 | `/private/var/nabu_auth/fairplay16/<alt-selector>_00000008.cred` |
| SIDB | `device/sidb_1232.bin`，2606 B，root=8 records=7 |
| keybag | `device/k1232_kb.bin`，2648 B（购买 Gugong 后） |
| divbag | `device/k1232_div.bin`，200356 B，sha256 `96f72dd5…` |
| 解密 App | `Gugong.app`（观妙中国，`com.google.SinoStella`） |
| 验证 | `cryptid 1→0`、`pages_decrypted=1`、用户确认可启动 |

---

## 6. 为什么之前一直失败（错误矩阵）

| 现象 | 根因 | 解决 |
| --- | --- | --- |
| `FPImportDiversityBag -42405` | 进程内 fairplayd 只注册 `com.apple.unfreed`，CoreFP 的 `com.apple.fpsd` 查找落到真实 daemon | 另一 Agent 修 `IMPORT_ADDEND`/SHA3/5 服务/SecTask |
| `FPImportKeybag -42052` | 抓包会话 ≠ 导入会话（e2e 重启过） | e2e 从生成 kbsync 到导入必须一直存活 |
| keybag 只有 2392 B、SIDB 无 class key | 抓包时备用 ID 还没有任何购买记录 | 先在设备下载一个免费 App，再重新抓 |
| probe `0 hits` | SINF key 位是 8，probe 只枚举 1/2 | 把 probe 枚举扩到 1–8 |
| 主 ID 不 SWAPPED | 12-10 21:21 一次性 kbsync 机会已消耗 | 见 §8 |
| App 安装回退“获取” | 替换了 appstored 的 kbsync，服务器拒绝 | 放弃该路线，走 VM 中继 |

---

## 7. 内核态方案（参考 Wave 42/43）与 nabu 的差距

参考的内核实现见：
- `patches/xnu-12377/added/bsd/dev/hakios_fairplay.c`
- `patches/xnu-12377/added/bsd/dev/HakiosFairPlayCore.h`
- `patches/xnu-12377/vm-apple-protect-decrypt-err.patch`

**机制摘要**
1. XNU 的 `apple_protect_pager` 在 fault `cryptid=1` 页时调用 `text_crypter_create()`；
2. 参考在 osfmk 里加了 `text_crypter_create_hook_set()`，由 `hakios_fairplay_init()` 注册回调；
3. 回调按 `id=="com.apple.unfree"` + `cd->filename` 的 `(fsid,fileid,slice)` 查 registry，填 `page_decrypt` 与 opaque handle；
4. 用户态 `redwood_fpdec` 检测 `/dev/hakios_fp`，root ioctl 注册每页 32 B 记录（AES-128+MD5+CBC）；
5. 热路径 0 分配、纯整数（`FP_ARITH=0`）、无锁快照，失败 `KERN_MEMORY_ERROR`（SIGBUS）；
6. 磁盘保持原厂密文、`cryptid=1`、Apple CMS/CodeDirectory/TeamID 完整，App 升级无需重处理。

**nabu 移植所需**
1. 在 nabu XNU（hackios，16.5 时代）的 `osfmk/vm/vm_apple_protect.c` 增加同样的 hook 点；
2. 把 `hakios_fairplay.c` + `HakiosFairPlayCore.h` 编入 `bsd/conf/files` 和 `redwood_input_init`（纯 C，无 PAC/SEP 依赖，arm64 可编译）；
3. 用户态 `nabu_fpdec` 增加 `/dev/hakios_fp` 检测分支，改为 ioctl 注册；
4. 需要新的内核构建与启动流程（当前热部署态下无法完成，**不要重放旧 boot**）。

在移植完成前，继续使用用户态 `nabu_fpdec`（改盘+ldid），已实测可用。

---

## 8. 主 Apple ID 的遗留问题

- 主账号：`<main-account>`，DSID `<main-dsid>`，低 32 位 `<main-selector>`；
- 12-10 21:21 已消耗该账号的一次性 kbsync 机会（之后所有授权都不再触发 `FPGenerateKBSync`，新建 VM/删 SC Info/换身份均无效）；
- 因此主账号 credential 目前拿不到，**无法解密主账号下载的 QQ/TestFlight 等 App**。

可尝试的下一步（未验证）：
1. 用 iTunes（Windows/旧 Mac）或 Apple 支持对主账号执行 **Deauthorize All Computers**；
2. 在全新 VM（安装时不要登录 Apple ID）上，只在 Music 里首次登录主账号并授权；
3. 若重新出现 `SWAPPED`，把 `FP_DSID` 换成 `<main-dsid>`、用主账号 SINF（selector 应为 `<main-selector>:*`）重跑 §4.2–4.6；
4. 若仍不触发，基本可判定该账号的 keybag 已在 Apple 服务器端固化，只能换账号或等 Apple 侧重置。

---

## 9. 关键文件索引

### 9.1 源码/脚本（`analysis\fairplay-store-port-20261210\`）

| 文件 | 用途 |
| --- | --- |
| `libinproc_fpd.c` | 进程内 fairplayd 的 IOKit/XPC/bootstrap/路径替身（核心） |
| `nabufixups.c` | arm64 chained fixups 应用器（含 `IMPORT_ADDEND`） |
| `fpstub_apply.c` | 每镜像 stub（含 SHA3 软模拟） |
| `e2e_wait.c` | 设备端 in-process harness |
| `build_fpe2e.py` / `build_fpstub3.py` / `build_e2e_wait.py` | 编译脚本 |
| `run-e2e-final.sh` | 启动 e2e（当前参数） |
| `vm_exec.py` | VM SSH 执行/上传/下载 |
| `vm_1220_relay.sh` / `vm_1232_relay.sh` | VM 中继启动模板 |
| `vm_capture_only.py` | 只抓包不替换的对照 |
| `dev.py` / `inject_fp16.py` / `helper_cleanup.py` | 设备操作 |
| `dev-import-alt.sh` / `dev-gugong-final.sh` / `dev-cred-retry.sh` | 导入/解密辅助 |
| `nabu_fpkb7.m` / `nabu_fpcap.m` / `nabu_fprecon.m` | appstored 侧工具（已弃用，保留） |

### 9.2 构建产物（`D:\NabuBuild\fairplay-store-port-20261210\`）

- `libinproc_fpd.dylib`（最新，另一 Agent 修复版）
- `e2e_wait`
- `libfpstub_{cf,sd,amp,fpd}.dylib`
- `arm64e_slices\fairplayd_ios.bundle`（打补丁版）
- `arm64e_slices\CoreFP_ios.dylib`、`storedownloadd_ios.bundle`、`AMPLibraryAgent_ios.bundle`
- `arm64e_slices\CoreFP.icxs`
- `libnabu.store16fp.dylib`、`libnabu.fp16.dylib`、`nabu_fpdec`
- `captured\`（12-10 首次成功的 920 B keybag 等）

### 9.3 设备路径

- `/private/var/nabu_auth/fp16/` — e2e 与移植框架
- `/private/var/nabu_auth/fp16/arm64e_enroll/` — kb/div/kb 包与 `SC Info/`
- `/private/var/nabu_auth/fp16/arm64e_enroll/SC Info/SC Info.sidb` — typed SIDB
- `/private/var/nabu_auth/fairplay16/` — 已导入 credential（`<alt-selector>_00000008.cred`）
- `/private/var/tmp/nabu-inproc.log` — libinproc trace
- `/private/var/tmp/e2e_wait.log` — e2e 日志
- `/var/mobile/Media/NabuInstallRepair/ready.json` — helper 状态

### 9.4 VM 路径

- `/tmp/fpd_test/vm_catch_swap.py` — 参考原版中继
- `/tmp/fpd_test/nx_kb_*.bin` — 各次 kbsync
- `/tmp/fpd_test/captured_*/` — 捕获包
- `/tmp/vm_slices/` — arm64e 切片（CoreFP/fairplayd/storedownloadd/AMPLibraryAgent/CoreFP.icxs）
- VM 身份：MAC `<vm-mac>`，UUID `<vm-uuid>`，serial `<vm-serial>`

---

## 9.5 内核态集成（2026-12-12 01:00）

已把参考 Wave 42/43 的内核 FairPlay pager 移植进 nabu 的 `xnu-8796.121.2` 源码树：

| 改动 | 位置 |
| --- | --- |
| 驱动 + 纯 C 核心 | `src/hakios-8796/drivers/fairplay/hakios.fairplay.c`、`hakios.fairplay_core.h` |
| 构建注册 | `drivers/fairplay/conf`、`drivers/map`（`fairplay` 子系统） |
| 初始化 | `drivers/input/hakios.input.c` 末尾调用 `hakios_fairplay_init()`；原型在 `xnu/files/bsd/sys/hakios.input.h` |
| 错误页补丁 | `xnu/hakios-fairplay.patch`（`vm_apple_protect.c`：`KERN_MEMORY_ERROR` 而非 `KERN_ABORTED` 重试） |
| 补丁应用 | `xnu/apply.sh` 在 `hakios.patch` 之后应用上述补丁 |
| 工具注册 | `tools/drivers-check.py` 的 `SUBSYSTEMS` 增加 `fairplay` |
| 文档 | `src/hakios-8796/docs/fairplay-pager.md` |

已验证：
- `tools/drivers-check.py` 通过（51 files / 13 subsystems）；
- `tools/hakios-config.py defconfig defconfig` + `check` 通过；
- 在 `xnu-8796.121.2` 的临时 worktree 上完整走通 `hakios.patch` → `hakios-fairplay.patch` → 复制 `xnu/files` + `drivers/map` → `hakios-config.py kernel`，生成的 `bsd/conf/files` 含 `bsd/dev/hakios.fairplay.c standard`，25/25 驱动。

尚未完成：
- 本机没有 macOS/Xcode 或 Linux `xnu-deps`+theos SDK，**未做完整内核编译**；需要 `bash tools/build_8796_reference.sh`（CI macOS）或准备好依赖后 `bash src/hakios-8796/xnu-build.sh -j8`。
- **未生成/部署新 boot 镜像**；当前平板是热部署态，部署新内核需要新 boot 包并有意重启（禁止重放旧 boot）。
- `nabu_fpdec` 尚未加入 `/dev/hakios_fp` 注册分支（目前仍走离线改盘 + `ldid`，已验证可用）。

## 10. 约束与红线

1. 只操作 **D 盘**；不要往 C/F 写项目文件。
2. **禁止 `git push`**；credential、SIDB、keybag、P12 等不得进入公开仓库。
3. **禁止重放 boot**；设备当前为热部署态。
4. `kern.exec_inject` 的 appstored 条目必须保持干净（无 fpkb7/fprecon/fpcap），否则 App Store 下载会被拒绝。
5. 每次设备操作使用唯一 label，避免 helper 请求重发。
6. VM 不要设置系统级 `DYLD_INSERT_LIBRARIES`（曾导致 sshd 无法启动）。
7. 备用 Apple ID 仅用于验证链路；主账号需要单独的“重置授权”流程。
8. e2e 进程只保活约 1 小时（`go.flag` 轮询），超时需重来整个抓包周期。

---

## 11. 交接检查清单

- [ ] 设备「安装修复」App 已打开，helper 在线
- [ ] `/private/var/nabu_auth/fp16/` 下 e2e 框架完整（含 `CoreFP.icxs`）
- [ ] `libinproc_fpd.dylib` 为最新修复版
- [ ] VM <vm-ssh-port> 可 SSH，SIP disabled，Music 已登录目标 Apple ID
- [ ] `/tmp/fpd_test/vm_catch_swap.py` 存在
- [ ] 目标 Apple ID 处于“未授权这台电脑”状态
- [ ] probe 的 key 枚举已含 8（备用 ID）
- [ ] `fairplay16/` 中有对应 selector 的 `.cred`
- [ ] 已准备一个该账号下载的 App 用于验证解密
