# libmpv-r29 兼容层

以 libmpv-r29 发布清单对应的 [libmpv-scripts 源码](https://github.com/ales-drnz/libmpv-scripts/tree/3fbfc862975b740732bf57ede0199f110708f88d) 为参照。
`upstream.json` 固定来源、应用顺序和补丁摘要。构建不克隆上游脚本仓，也不依赖上游二进制。

- `ffmpeg-9.1.patch`：在 FFmpeg 9.1 上、现有 AC‑4 补丁之后应用。移植编解码器名称、滤镜参数及滤镜图、HLS/DASH 连续读取和跳段统计、MP4 edit list 修补。
  上游基于 FFmpeg 9.0.3；HTTP 重连失败处理已在 9.1 变更，本补丁只补充恢复 9.1 未恢复的响应状态，不覆盖其 range、chunk 或连接处理。
- `mpv.patch`：从同一上游提交提取 mpv 0.42.0 的运行时补丁，包含输出状态、预取、封面、PCM 输入、分析和 tap、自定义读失败事件字段、滤镜参数持久化及 gapless。
  保留原有桌面依赖和构建方式，不引入上游平台流水线、精简构建补丁、SMB 或 OpenSSL 专属补丁。这些不是当前桌面构建所承诺的功能。
- `pcm-tap-per-core.patch`：保留上游 `pcm-tap-frame` 的四个字段、类型和最大窗口，改为每个播放器 core 独立拥有采样环、锁及订阅状态。
  同一个 core 的多个 client 共享采样；不同 core 的样本互不可见。AO 只尝试加锁，不等待读取端。

版本后缀 `+r29` 是 Flutter 插件的加载门槛，不是兼容证明；用 `scripts/mpv/smoke.py --verify-r29` 验证实际动态库，
再通过 Flutter 的构建钩子用同一份库跑集成验证。
