# 测量与结果 / Measurements and results

数据是开发阶段的汇总，不含私有原始日志；不能通过本源码仓库独立重放完整设备现场。主机发布检查的实际结果由CI和本地report记录。

These are development summaries, not private raw traces. The entire device session cannot be replayed from this repository. Host publication results are recorded by CI and local reports.

| 试验 / Trial | 结果 / Result | 限定 / Scope |
|---|---|---|
| 053 Private pool | 62.983→68.167 acceptances/s (+8.23%); Flush6.245→5.061ms | Same-session original page; tail not uniformly better |
| 053 deferred retention | 68.467→73.150/s (+6.84%); Flush5.243→4.182ms | First pool held on; do not add gains from different runs |
| 053 table header | 73.95→75.65/s (+2.30%); Build6.582→6.323ms | P99 50.026→58.312ms, a retained cost |
| 053 CPU scan | 75.200→75.500/s (+0.399%) | Ranges overlap; rejected, not included in054 |
| 054 default resources | 178,861,878 pixels;1,567,104 guard bytes | Isolated correctness, not global performance |
| 054 original page | 3×20s;75.8/75.8/75.05/s;1,378,268 records,drop0 | No control switch;1280×730,scroll100; not a053/054 causal comparison |
| 055 geometry isolated | 384 jobs;1,507,594,448 pixels;1,049,600 guards;faults/suspends0 | Authored workload, not captured page replay |
| 055 steady heavy | GPU8.541439→7.521989ms (−11.94%);CPU1.077311→1.153642ms (+7.09%) | Four processes/side;GPU process means separated |
| 055 steady light | GPU4.553730→4.647611ms (+2.06%);CPU+7.26% | Overlapping process ranges; no global adoption |

055全学习段重GPU平均−3.80%，P99却从9.053→9.139ms；稳定段结果不能替代全段。每进程40作业，前20含学习，后20为预定稳定段。8进程顺序ABBA/BAAB，所有样本保留。

Across the full055 learning sequence, heavy mean GPU improved3.80%, but P99 increased9.053→9.139ms. Steady results cannot replace full-run data. Each process ran40 jobs, first20 learning and last20 predefined steady work; eight processes usedABBA/BAAB.

## 054同轮显示路径 / Same-run054 display path

单位ms。最小/平均/最大；这些段属于显示接受支路，没有请求内容ID或光学端点。/ Units ms, min/mean/max. These are display-acceptance stages, without request/content identity or optical endpoints.

| 环节 / Stage | min | mean | max | P95 | P99 | 说明 / Meaning |
|---|---:|---:|---:|---:|---:|---|
| present→queue | .009 | .056 |10.710|.186|.452|接纳 / admission |
| queue→worker | .003 | .490 |15.346|4.279|7.328|排队/调度 / queue/scheduling |
| worker→producer ready | .000 |2.679|26.533|8.762|11.486|依赖等待 / dependency wait |
| ready→mapped | .174 |.335|4.378|.279|4.031|映射 / mapping |
| mapped→scan submit | .000 |.001|.029|.001|.005|提交 / submission |
| scan submit→accepted | .077 |4.470|8.390|7.172|8.044|扫描相位 / scan phase |
| present→accepted total |2.956|8.030|29.987|14.884|20.768|总计，勿重复相加 / total, do not sum twice |
| acceptance interval |8.108|13.227|74.977|33.330|58.329|吞吐节奏，不是延迟 / cadence, not request latency |
| output writer GPU |1.220|2.138|9.579|8.500|9.156|嵌套/并行，不追加到总计 / overlapping branch |
| request→CA→matching present |—|—|—|—|—|未测 / unmeasured |
| accepted→target pixel |—|—|—|—|—|未测 / unmeasured |
| touch→target pixel |—|—|—|—|—|未测 / unmeasured |

三窗>4/>5/>6扫描周期长间隔190/160/55。8.333ms附近抖动也计入严格超预算；面板120Hz、Safari请求(1,120,120)、rAF和网页显示FPS均不能替代独立新内容与物理延迟验收。

The three windows had190/160/55 intervals exceeding4/5/6 scan periods. Strict budget counts include jitter around8.333ms. Panel120Hz, Safari's requested range, rAF and page FPS cannot replace distinct-content or physical-latency validation.
