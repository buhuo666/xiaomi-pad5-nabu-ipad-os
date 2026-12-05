# 054 native graphics source / 原生图形源码

This independent experiment assembles the actual054 source family from its link records. `source-lineage.json` identifies the nineteen original object inputs. The HakiOS upstream is `oosexgang/hakios-xnu-kernel`, common commit `62e09f850f1f713192228cb9031da256033ede93`, component `components/metal/plugin`. Original MIT notices remain.

此目录按实际054链接对象来源组成，19个输入来源见清单。它包含A640适配、全使用完成追踪、Private池/延后保留与表头初始化；不是最早只验证CP的原型。旧Vulkan/Turnip路线在根patches目录单独保留。

`experiments/geometry/` contains the default-off055 key experiment. It does not modify the accepted054 source automatically. Host tests are run from the repository's scripts/run_host_checks.py. See the bilingual build and validation documents for external inputs and limits.

几何候选未自动合并到054。主机测试只验证其分类和状态契约；完整Metal、原页和光学验收彼此独立。系统metallib、SDK、Mesa构建档案、设备日志和固件均不在此目录。

Generated `tests/fixtures/*_bc.hpp` files correspond to authored `tools/kernels/*.ll`, recorded in `configs/generated-fixtures.json` at the repository root. They are reproducible test fixtures, not extracted Apple shaders. Preserve their SPDX and source when modifying them.
