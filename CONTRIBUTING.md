# 贡献 / Contributing

请用 Issue 或 PR 描述硬件、源码提交、构建条件、复现动作、期望与实际结果。保留失败，区分主机检查、隔离GPU验证、原生窗口与用户观察。性能改动同时报告P95/P99、最大值、超预算/漏扫描、样本数和场景匹配条件。

Report hardware, source revision, inputs, reproduction, expectations and observations. Keep failures and distinguish host checks, GPU validation, native traces and user feedback. Performance changes need tails, maxima, budget/missed-scan counts, denominators and matched scenes.

不要提交系统镜像/二进制、SDK、固件、提取的私有shader、日志转储、设备序号/MAC、配对记录、密钥或签名票据。测试使用合成数据；自写shader的生成头必须有同仓库源码与生成方法。

Do not submit OS images/binaries, SDKs, firmware, extracted proprietary shaders, raw dumps, serial/MAC values, pairing records, keys or signing tickets. Use synthetic tests. Generated shader headers require bundled authored source and regeneration instructions.

保留版权和SPDX，记录来源、固定提交和改动。不把未知授权文件改标MIT。原创贡献按根LICENSE，衍生内容遵循上游条款。提交前运行主机检查；硬件未测请说明。

Preserve notices and SPDX; record source, pin and modifications. Do not mark unknown third-party material MIT. Original contributions follow the root license; derivatives follow upstream terms. Run host checks and state hardware testing gaps.
