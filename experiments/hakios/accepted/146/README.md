# HakiOS 146: OpenGL ES camera preview

`gpu/hackios` selects this native Metal driver by default. Its base is the 145 camera and kernel build. The common `main` branch owns non-GPU changes, and `gpu/m2vk` has its own driver selection.

The GLES bridge runs scalar replacement and memory-to-register promotion on a verified clone of the module produced by GLVM. This removes temporary vector loads and stores before AIR reaches the GPU compiler. The bridge retains the original module for fallback; raw Metal AIR still takes its original path. The bounded recent-IOSurface cache also skips C++ static destruction, avoiding GPU reference release after the transport cache lock is destroyed. Runtime eviction and explicit cleanup still run as before.

On a Xiaomi Pad 5 under iPadOS 16.5, the 2844×1599 preview with 4× MSAA and vertical flip took 567.86 ms median with 145 and 6.43 ms with 146 in the standalone probe. Three full-frame pixel hashes match, and the candidate exited normally. In QQ, 302 preview commands completed in 15 seconds; the median gap dropped from 909.7 to 50.0 ms and median submission-to-completion time from 3645.6 to 8.8 ms. This measures command buffers, not displayed FPS. The user confirmed smooth preview. The test used a temporary QQ process; it did not boot another image.

The archived 054 source in the parent directory is not the 145 build. Pass the 145 plugin and the 124 command source actually linked into 145 to generate the two accepted translation units:

```sh
python3 tools/hackios_metal.py path/to/HakiosMetalCA.m path/to/command.cpp path/to/new-source-directory
```

The tool checks normalized input and output hashes. Compile with the original 145 commands, replace both objects in the 145 link, and sign with the native Metal entitlements. The [branch manifest](../../../../configs/hackios-metal-default.json) pins the signed payload that passed the tests. SDK, signed driver and APFS inputs stay outside this source tree.

With these inputs on the local Windows build host, the offline bootstrap command uses the branch default:

```text
python tools/package_hackios_default.py --workspace D:/github-IOS --driver D:/NabuBuild/hackios146-drv/ios/libhackios001-metal.dylib D:/NabuBuild/hackios146-bootstrap.zip
```

It verifies the original 145 inputs, driver hash and signature, checks the rebuilt APFS, and compares all 580 entries. Only `/sbin/libhackios001-metal.dylib` changes. The archive contains the bootstrap component and its validation receipt; it is not a boot command or a complete installer.
