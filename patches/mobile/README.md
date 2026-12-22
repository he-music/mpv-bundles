# 移动端平台补丁

以 [libmpv-r29 对应的 libmpv-scripts 提交](https://github.com/ales-drnz/libmpv-scripts/tree/3fbfc862975b740732bf57ede0199f110708f88d)
为来源，与桌面共享 [r29 兼容层](../r29/README.md)；上游补丁许可见 `../r29/LICENSE`。

- `android.patch`：移植 Android AudioTrack 修补、FFmpeg JNI 初始化和音频构建去除 libass 的支持。
- `ios.patch`：移植 iOS AudioUnit／AVFoundation 输出、平台兼容及去除 libass 的支持；iOS SDK 按真机或模拟器选择。
- `ffmpeg-android-tls.patch`：将上游 OpenSSL 内置 CA 支持适配到 FFmpeg 9.1。保留额外 CA 文件选项，构建时从原始 PEM 生成嵌入数据；不改变 TLS 验证设置。
- `cacert.pem`：r29 携带的 Mozilla 根证书集，来源与日期见 PEM 文件头，许可证见 `MPL-2.0.txt`。

源码、工具链下限和补丁摘要见 [mobile.lock.json](../../scripts/mpv/mobile.lock.json)。
