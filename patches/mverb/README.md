# 本地 MVerb 音效构建

`HE_MPV_MVERB=1 python3 scripts/mpv/prepare.py` 可为桌面 libmpv 构建启用实时
`hemverb` 滤镜。它只改写构建目录内的 FFmpeg 滤镜列表，不给 mpv 新增源码补丁。
启用后 FFmpeg 版本后缀为 `-he-mverb-v1`，产物放在独立的 `prepared-mverb` 目录。
不设置变量时，仍按默认方式构建，不包含该滤镜。

`MVerb.h` 来自 Martin Eastwood 的 [MVerb](https://github.com/martineastwood/mverb/tree/9f9512e9d990fcf265e00fc7c2ee47ad20c8019f)，原文件不修改，使用 GPL-3.0-or-later。
`af_hemverb.c` 和 `hemverb_bridge.cpp` 同样使用 GPL-3.0-or-later。
启用该选项的 FFmpeg 和 mpv 按 GPL 构建，不是默认 LGPL 构建。
