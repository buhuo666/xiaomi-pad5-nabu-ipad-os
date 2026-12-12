# 2026-12-12 凭据链打通结果（备用 Apple ID）

## 结论

参考项目的完整链路已在 nabu 上首次跑通（备用 Apple ID `<alt-account>`）：

```
设备 e2e_wait 生成 tx=2 212 B kbsync
  -> VM Music 4-HWBP 替换 SWAPPED len=212
  -> 服务器返回 divbag 200356 B + keybag 2648 B
  -> 同一 e2e 会话内 FPImportDiversityBag rc=0 / FPImportKeybag rc=0
  -> typed SC Info.sidb 2606 B（probe 可解码）
  -> probe_arm64e 命中：selector=<alt-selector>:00000008 kid=8 rec=6 win=0
  -> credential.bin 16 B（sha256 <credential-sha-prefix>…，内容 <credential-bytes>）
  -> nabu_fpdec --import <alt-selector>:00000008
  -> nabu_fpdec --bundle Gugong.app --cred-dir ... --resign ldid
  -> cryptid 1 -> 0，pages_decrypted=1，ok=true
  -> 用户手动点开「观妙中国 / Wonders of CN」正常启动
```

## 关键条件（缺一不可）

1. **抓包会话 == 导入会话**：e2e 进程生成 kbsync 后必须一直存活，直到 `go.flag` 触发导入；中途重启 e2e 会导致 `FPImportKeybag -42052`。
2. **`FP_FPSD_ROOT=/private/var/nabu_auth/fp16/arm64e_enroll`**，且 `FP_SC_DIR=.../arm64e_enroll/SC Info`。
3. **VM 端 SWAPPED 必须在同一轮授权内完成**，且 Music 使用备用 ID 的“首次授权”（主 ID 的一次性机会已在 12-10 消耗）。
4. probe 的 `--mac` 必须等于生成 kbsync 时使用的 MAC：**<vm-mac-hex>**（VM en0）。
5. 备用 ID 的 SINF key 位是 **8**，probe 原始版本只枚举 1/2；已在 `~/unfairplay/internal/recovery/probe_export.go` 扩到 1–8。

## 产物

| 文件 | 位置 | 说明 |
| --- | --- | --- |
| credential.bin | `analysis/fairplay-store-port-20261210/device/credential_alt.bin` | 16 B，sha256 `<credential-sha256>`；arm64e→arm64 迁移细节见 [ARM64E-CREDENTIAL-TO-ARM64.md](ARM64E-CREDENTIAL-TO-ARM64.md) |
| typed SIDB | `device/sidb_1232.bin` | 2606 B，root=8 records=7 |
| keybag | `device/k1232_kb.bin` | 2648 B（购买 Gugong 后抓取） |
| divbag | `device/k1232_div.bin` | 200356 B，sha256 `<divbag-sha256>` |
| 设备凭据 | `/private/var/nabu_auth/fairplay16/<alt-selector>_00000008.cred` | 0600 |
| 已解密 App | `/var/containers/Bundle/Application/21C2895A-.../Gugong.app` | cryptid=0，可启动 |

## 主 Apple ID 的现状

主账号 `<main-account>`（DSID <main-dsid>）的 kbsync 一次性机会疑似已在 2026-12-10 21:21 消耗：之后所有授权都不再触发 `FPGenerateKBSync`（新建 VM、删 SC Info、换身份均无效）。因此主账号 credential 仍缺。

可尝试的思路（未验证）：
- 通过 iTunes（Windows/旧 Mac）对主账号执行 **Deauthorize All Computers**，再在全新 VM 上做“首次授权”，看是否重置服务器端 keybag 状态；
- 或向 Apple 支持申请重置授权；
- 若成功，按本文件同样流程（只需把 `FP_DSID` 换成 <main-dsid>、用主账号 SINF、probe 的 selector 会是 `<main-selector>:*`）。

## 设备清理建议

- 当前设备仍有残留 e2e 进程（曾为 PID 2012），可 `kill -9`；
- `kern.exec_inject` 中 appstored 条目保持干净（无 fpkb7/fprecon/fpcap）；
- `nabu_fpdec` 已解密 Gugong，保留可作演示；其余 App 未动。
