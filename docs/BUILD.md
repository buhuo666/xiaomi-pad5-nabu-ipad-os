# 构建与主机验证 / Build and host validation

本发布是源码研究快照。部分历史工具保留开发树输入契约；不得把它们直接当成通用安装命令。下面的主机入口只读源码并运行合成测试，不调用ADB或写设备。

This is a source research snapshot. Some historical tools retain development-tree input contracts and are not generic installation commands. The host entry point below reads source and runs synthetic tests; it does not invoke ADB or write a device.

## 可直接运行 / Directly runnable

Ubuntu24.04、Python3.11+、clang++或g++（C++17）。可选Clang18用于与开发环境一致的消毒器检查。

Ubuntu24.04, Python3.11+, and clang++ or g++ with C++17. Clang18 can reproduce the development sanitizer environment.

```sh
python3 scripts/audit_public_tree.py
python3 scripts/run_host_checks.py
# Include address/undefined-behavior sanitizers:
python3 scripts/run_host_checks.py --sanitize
```

检查覆盖：Private全部使用完成/碰撞/并发登记、quad分类/学习模型、几何开关并发、r3 ADB CRLF/二进制精确传输与动作不重发。源代码解析和发布边界扫描也运行。输出在忽略的build/，全部样本保留。

Checks cover all-use completion/collision/concurrency, quad classification/learning models, geometry state concurrency, and r3 CRLF/exact-byte/non-replay transport. Source syntax and publication boundaries are also checked. Results stay under ignored build/.

## 完整构建需要的外部输入 / Inputs for full builds

1. 根据配置锁取得上游源码并保留许可证。/ Fetch pinned upstream source and retain licenses.
2. 自备合法可用的Apple SDK和匹配系统，置于Git外。/ Supply permitted SDK and matching system inputs outside Git.
3. 从目标本机取得固件、持久身份、校准与真实存储/内存布局，不跨设备复制。/ Obtain target-specific firmware, identity, calibration and geometry; never copy another device's calibration.
4. 构建固定XNU/loader及选定平台覆盖层，逐项核对最终对象、链接和ABI。/ Build fixed XNU/loader with selected overlays; check actual objects, links and ABI.
5. HakiOS实验需Mesa25.0.7、tools/mesa里的AIR与Darwin补丁，先编译AIR/NIR/IR3档案，再编译native core和插件。Mesa与SDK生成文件没有打包。/ Build the experiment's AIR/NIR/IR3 archives with Mesa25.0.7 and included patches, then native core/plugin. Generated Mesa/SDK inputs are absent.
6. 自写shader的*_bc.hpp有同仓库LLVM IR，工具为llvm-as及bc-header.py；这些是可重建测试夹具，非系统shader提取物。/ Generated bitcode headers have bundled authored LLVM IR and can be rebuilt using llvm-as and bc-header.py; they are not extracted system shaders.
7. 单独验证离屏GPU与guard、系统工厂、IOSurface、应用，再进入新日志UUID的单次设备启动。/ Separately validate pixels/guards, factory, IOSurface and apps before a one-shot boot with a new log UUID.

`experiments/hakios/Makefile.legacy`仅保留上游/早期构建结构，不能声称完整054镜像可直接make得到。当前发布验证入口为scripts/run_host_checks.py；完整Apple平台链接未在干净公开仓库中重建，因此明确不宣称可重现完整系统。

`Makefile.legacy` preserves the earlier build structure, not a verified single-command054 image build. The tested public entry point is scripts/run_host_checks.py. A full Apple-platform link has not been rebuilt from this clean public checkout; full-system reproducibility is not claimed.
