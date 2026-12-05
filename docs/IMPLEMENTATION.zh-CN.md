# 实现步骤与接口

[English](IMPLEMENTATION.en.md) · [返回首页](../README.md)

这是已实施路线的工程说明。路径中存在不同阶段的源码，使用前必须读取文件来源和固定版本；不能把所有历史补丁顺序堆叠到任意 XNU。

## 1. 固定源码与运行目标

从 [sources.lock.json](../configs/sources.lock.json) 取得 XNU、UniXNU、nabu、SM8150、DarwinBoot、Adreno 等引用版本；原生图形另固定 HakiOS common 提交 `62e09f850f1f713192228cb9031da256033ede93`。记录每个组件的许可证和依赖。

本轮兼容目标为普通 arm64、XNU 8796.121.2 与 iPadOS16.5/20F66。早期供体为 iPad7,11，后期已切 iPad7,3/j207ap。系统内容和SDK必须自行合法取得，放在仓库外；系统 build、Mach-O UUID、符号、结构大小和调用 ABI 必须对应，不能仅改产品名冒充兼容。

## 2. 硬件描述与引导交接

UEFI/DarwinBoot向XNU交接内存、设备描述和启动参数；nabu/SM8150覆盖层接通CPU、GIC、中断、定时器、UART、UFS和显示。分别记录CPU物理地址、SMMU IOVA及用户态虚拟地址，不混用。区分16KiB VM分配粒度和4KiB底层映射粒度。

RAM必须以真实可用bank与reserved-memory为依据。历史样机为扩容设备，不能把当时的窗口和保留区直接复制给普通型号。ADT模板可以公开，含本机地址、校准和身份的成品留本地。RTC使用设备计数器与主机UTC成对样本校准；偏移只改私有ADT字段，不能以固定日期或Android墙钟替代。

相关目录：`reference/early-port/loader`、`patches/8796`、`patches/nabu-power`、`tools/make_nabu_adt.py`。

## 3. 存储与可恢复实验

安装工具先读取实际GPT、系统分区几何、RAM、当前A/B槽和Android启动身份，推导布局；仅使用用户分配的区域。APFS OS/SystemOS/Data的角色分开，避免把可写数据或bootstrap误当系统镜像。部署和重建共享布局/校验代码，所有模式保持Android区域边界。

每轮设备实验都使用独立日志UUID：完整读取旧日志范围→核对设备同范围摘要→清空并读回FREE→准备新清单→核对→仅一次临时启动。启动或写入结果未知时保存意图与收据，不自动重放。工具源码在`research/installer-r3/`；此发布没有镜像载荷，不能当安装包运行。

## 4. 原生硬件服务

- **USB：** DWC3/原生服务和用户态传输分层；服务枚举、配对/TLS、AFC读写和应用生命周期分别测试。公开代码不含配对证书。
- **Wi-Fi：** 供电/时钟→PAS→SMP2P/GLINK/RMTFS/QMI→固件ready→SNOC/CE/DMA→HTC/WMI→原生扫描/关联/数据。成功的QMI响应不等于网卡ready，更不等于互联网可达。
- **蓝牙：** 固件输入和HCI服务分开，地址来自目标设备持久存储；配对、开关重连和真实音频播放分别验收。
- **显示与输入：** DPU映射、scanout依赖、面板/背光、电源状态与触摸/HID分别建契约。保持多指、抬手、边缘和笔功能，不能只测试画面静止。
- **音频/传感器：** DSP/远端处理器就绪后才接原生服务；区分服务发现、真实PCM/SSC数据和UI消费。

对应源码在`patches/nabu-usb`、`nabu-wireless`、`nabu-ath10k`、`nabu-display`、`nabu-audio`、`nabu-sensors`与`userland/nabu`。

## 5. 图形通路分阶段建立

原路线为Metal→metal2vulkan→Turnip→NativeAdreno。独立HakiOS路线为Metal对象/编码器→AIR解析→NIR→IR3→A640 PM4→NativeAdreno BO/IOVA/队列/fence→DPU。HakiOS用户态仍复用现有内核后端；不能称整个内核图形栈都已移植。

按下列顺序扩大范围：CP复制/填充和fence→计算结果→离屏绘图和保护区→多附件/MSAA/纹理/混合→IOSurface共享与生命周期→标准Metal工厂发现→桌面合成器→代表应用→原网页性能。每一级保留实际产物身份，不能拿前一级成功代替后一级验收。

当前054源码根据实际链接对象拼合，见`experiments/hakios/source-lineage.json`。原上游协议、对象布局和资格检查仍保留；CoreAnimation插件使用本地系统提供的内容，仓库不提供提取出的Apple shader或metallib。

## 6. 054资源优化的具体契约

Private纹理池只接收规定格式、用途、层数和采样数的资源。每进程最多4项/16MiB，750ms空闲清退，并响应内存压力。归还时必须满足同owner、同设备、独占且所有已登记GPU使用完成；别名、未完成使用和无法完整表示的使用都不得复用。

延后保留让暂时pending资源有机会在完成后复用，不放宽完成判断。054给Private独立登记完成关系，取消对WebKit进程名的依赖；旧memoryless范围不随之扩大。

绘制表初始化仅清实际需要预置的前1KiB，其余被读槽必须先完整覆写；计算和普通piece仍全清。用毒化未读区、开关回退、完整命令摘要和真实像素验证，避免以“少清零”推断正确。

## 7. 下一步与测量

055只把可识别首个四边形的范围纳入学习key，区分相同viewport/scissor下的轻窄区和重全屏；不删绘制，未知布局走旧分类。当前默认关闭，隔离收益与代价见[验证摘要](VALIDATION.md)。原页同启动AB、阶段归属、队列完成关联、GPU抢占以及独立图层DPU合成仍是分开的工作；后两项没有被本次候选实现。

记录请求/内容身份、CPU阶段、提交、GPU完成、producer ready、DPU接受和扫描/光学端点。并行GPU支路不得再叠加到已含等待的主线。必须同时报告均值、P95/P99、最大值、超预算与漏扫描；没有光学端点时不能宣称画面已显示完毕。
