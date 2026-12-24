# arm64e 凭据迁移到 arm64（nabu）——技术说明

本文说明参考设备（NX789J，arm64e，带 PAC）上生成的 FairPlay 凭据材料，如何原样迁移到
nabu（Xiaomi Pad 5，arm64，无 PAC）并在 arm64 用户态下完成导入、probe 与解密验收。
所有账号、DSID、selector、MAC、serial 与凭据字节均已脱敏为占位符。

## 1. 迁移的到底是什么

在参考设备上，完整链路最终落在 `arm64e_enroll/` 目录里。需要迁移的是**数据文件**，不是
arm64e 的代码：

| 文件/目录 | 作用 | 是否与 CPU 架构相关 |
| --- | --- | --- |
| `SC Info/`（含 `SC Info.sidb`） | typed SIDB，FairPlay 的 key 记录（root / records） | 否，opaque blob |
| `credential.bin` | 16 B，`modelKey ^ 0x30` 派生的设备凭据 | 否，纯字节 |
| `server_div.bin` | 导入用的 diversity bag | 否 |
| `server_key.bin` | 导入用的 keybag | 否 |
| `kb_tx2.bin` | 设备端 e2e 生成的 212 B kbsync（tx=2） | 否，仅用于同一次会话 |

真正与 arm64e 相关的是**代码**：

- 参考机的 `fairplayd` / `CoreFP.framework` / probe 导出工具是 arm64e slice；
- nabu 需要对应的 **arm64** slice（或重新编译 arm64 版本），但处理的仍是同一份 SIDB /
  credential 字节。

因此“arm64e 凭证转 arm64”不是格式转换，而是：

1. 把 arm64e 设备上生成的 SIDB / credential / divbag / keybag **按字节原样**拷到 nabu；
2. 在 nabu 上运行 **arm64** 的 `fairplayd`、`nabu_fpdec` 与 probe；
3. 用相同的 selector（DSID 低位 + key index）和相同的 MAC 语义去匹配这些记录。

## 2. 目录与路径

nabu 上的固定布局：

```
/private/var/nabu_auth/fairplay16/
  arm64e_enroll/
    SC Info/                <- FP_SC_DIR
    credential.bin          <- 16 B
    server_div.bin
    server_key.bin
    kb_tx2.bin
  <selector>_00000008.cred  <- nabu_fpdec 导入后的设备凭据（0600）
```

- `FP_FPSD_ROOT=/private/var/nabu_auth/fairplay16/arm64e_enroll`
- `FP_SC_DIR=/private/var/nabu_auth/fairplay16/arm64e_enroll/SC Info`

注意：**不要**把目录写成 `fp16/fairplay16`，`nabu_fpdec --import` 会报 `io_error`。

## 3. selector、key index 与 SIDB 结构

arm64e 参考机上，SIDB 的 selector 由 **DSID 低 32 位**与 **key index** 组成：

```
<selector-hex>:000000NN
```

- 主账号与备用账号的 selector 不同；
- 本次打通的备用账号使用的 key index 是 **8**，不是 1 或 2；
- 对应 SIDB：root=8、records=7、总大小 2606 B；
- probe 原始版本只枚举 key 1/2，会得到 0 命中；扩展到 **1–8** 后命中
  `selector=<alt-selector>:00000008 kid=8 rec=6 win=0`。

也就是说，arm64e 材料迁到 arm64 后，**key index 的语义不变**；需要改的是 probe 的枚举范围
和凭据文件名里的 index。

## 4. credential.bin 的生成规则

`credential.bin` 是 16 B，按 `modelKey ^ 0x30` 逐字节派生（`modelKey` 来自 SIDB/设备模型记录）。
它与 CPU 架构无关：arm64e 与 arm64 上同一份 modelKey 会得到同一份 16 B 凭据。

迁移时可以直接拷贝 16 B，也可以在 arm64 上按同样规则重新派生：

```
credential[i] = modelKey[i] ^ 0x30,  i = 0..15
```

校验：sha256 只用于完整性核对，**不要把凭据字节或 sha256 提交到仓库**。

## 5. 导入流程（必须在同一 e2e 会话内）

arm64e 与 arm64 的导入流程相同，关键是“抓包会话 == 导入会话”：

```
设备 e2e_wait 生成 tx=2 212 B kbsync
  -> VM Music 4-HWBP 替换（SWAPPED len=212）
  -> 服务器返回 divbag 200356 B + keybag 2648 B
  -> 同一 e2e 会话内：
       FPImportDiversityBag rc=0
       FPImportKeybag      rc=0
  -> typed SC Info.sidb 2606 B
  -> probe 命中 key 8
  -> credential.bin 16 B
```

失败语义：

| 返回 | 含义 | 处理 |
| --- | --- | --- |
| `-42405` / `-42408` | 导入路径/参数或会话不匹配 | 确认同一 e2e 进程、SIDB 路径正确 |
| `-42052` | 会话过期或 keybag 非本次购买态 | 保持 e2e 存活；先下载一个免费 App 刷新 keybag |
| `probe 0 命中` | key index 未覆盖 | 枚举 1–8，优先看 8 |
| `--import io_error` | 目录写错 | 用 `/private/var/nabu_auth/fairplay16` |

## 6. arm64 侧的二进制对应关系

| 组件 | arm64e 参考 | nabu（arm64） |
| --- | --- | --- |
| `fairplayd` | arm64e bundle | arm64 bundle（补丁 `0xc88760 -> mov w8,#1`） |
| `CoreFP.framework` | arm64e | arm64 slice / 同版本资源 |
| probe 导出工具 | arm64e | 重新编为 `arm64-apple-ios16.5` |
| `nabu_fpdec` | — | `arm64-apple-ios16.5` |

数据文件（SIDB、credential、divbag、keybag）**不区分架构**，直接复用。

## 7. 验收

1. `probe` 输出命中 `kid=8`，且 SIDB `root=8 records=7`；
2. `nabu_fpdec --import <selector>:00000008` 成功写入 `.cred`（0600）；
3. `nabu_fpdec --bundle <app> --cred-dir ... --resign ldid`：
   - `cryptid 1 -> 0`
   - `pages_decrypted=1`
   - `ok=true`
4. 用户实际点开 App 能正常启动。

## 8. 脱敏与提交规则

- 仓库中只保留占位符：`<alt-account>`、`<alt-dsid>`、`<alt-selector>`、`<vm-mac-hex>`、
  `<credential-bytes>`、`<credential-sha256>`；
- **不要**提交 `credential.bin`、`SC Info`、`server_div.bin`、`server_key.bin`、`kb_tx2.bin`；
- 文档中的路径与 ABI 可以保留，个人身份与密钥材料必须移除。
