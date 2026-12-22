# mpv-bundles

本配方提供均衡器滤镜，以及 **MP4 内的实验性 AC-4 解码**。不提供 AC-4 编码或裸流播放支持。
官方 FFmpeg 9.1 源码归档保持原样，校验摘要后在解包目录应用 AC-4 解码补丁；补丁随重建材料提供。

独立构建、验证和分发面向音乐播放的 libmpv。消费项目下载固定版本的 GitHub Release
资源即可使用，开发和打包过程不再要求编译 mpv／FFmpeg。

当前构建配方固定 mpv **0.42.0**、client API **2.6**、上游 FFmpeg **9.1**。
所有平台使用同一套源码锁和音频构建配方，包括 **DST 解码器**，用于播放 DST 压缩 DFF。

## 平台

| 下载目标 | 构建环境 | 音频输出 | 兼容基线 |
| --- | --- | --- | --- |
| `darwin/universal` | macOS，合并 amd64／arm64 | CoreAudio | macOS 11 |
| `windows/amd64` | 原生 MSYS2 CLANG64 | WASAPI | Windows amd64 |
| `windows/arm64` | 原生 MSYS2 CLANGARM64 | WASAPI | Windows arm64 |
| `linux/amd64` | 固定 Ubuntu 22.04 容器 | PulseAudio | glibc 2.35 |
| `linux/arm64` | 固定 Ubuntu 22.04 容器 | PulseAudio | glibc 2.35 |
| Android arm64-v8a／armeabi-v7a／x86_64 | NDK r28c 交叉编译 | AudioTrack／AAudio／OpenSL ES | API 24 |
| iOS arm64／模拟器 arm64 和 x86_64 | Xcode 交叉编译 | AudioUnit／AVFoundation | iOS 15.0 |

Linux 的基线只描述这些库，不代表消费应用整体的系统要求。各平台是否已正式提供，以
[Releases](https://github.com/he-music/mpv-bundles/releases) 中实际发布的资源为准。

## 下载契约

版本格式为 `v<mpv版本>-<产物修订号>`，例如 `v0.42.0-2`。从修订 2 起，运行库和材料拆分交付：

- `libmpv-<系统>-<架构>-<版本>.tar.gz`：仅原生运行库、必要动态依赖、许可证与包内校验清单，根目录 `mpv/`。
- `libmpv-materials-<版本>.tar.gz`：一份共享材料包，根目录 `materials/`。源码归档和相同重建脚本去重，各目标保存配置、工具链和链接证据；省略冗长日志。
- `manifest.json`：schema 2，固定五份运行归档和材料归档的 URL、大小及摘要。每目标的 `runtimeFiles` 和 `licenseFiles` 直接固定安装文件的字节摘要，支持安装目录不含清单时离线校验。
- `SHA256SUMS`：六份归档与顶层清单共七项，不自引用。

消费方只下载目标运行归档。应用的 `mpv` 目录只安装 `runtimeFiles` 中的动态库；`licenseFiles` 归入应用统一的第三方许可目录。包内 manifest、源码、构建配置和重建脚本不复制进应用。

`licenses/SOURCE-MATERIALS.json` 给出同版本材料包的固定 URL、SHA256、大小和来源，必要许可与对应源码关系保留。材料包的 manifest 记录逐文件摘要，以及各目标原始清单、源码和重建入口的映射。原始源码归档字节保持不变；不携带整个系统 SDK、编译器、对象缓存或私有音频。

v0.42.0-1 是历史完整归档，运行库及材料一起保存。可用固定的来源清单 SHA256，将已经通过五平台原生测试的完整产物重组为精简版本，所有运行库字节保持不变。新版本记录原核心配方摘要与来源，打包方法另行保存，不把重组当成重新编译。

macOS universal 的两个架构配置与原生验证证据保留在材料包；跨架构编译成功不等于在该架构执行了测试。

## 配方范围

原生兼容层以 `mpv_audio_kit 0.8.4` 的 `libmpv-r29` 为基线，和现有 FFmpeg 9.1 AC‑4 解码器一起构建。
补丁、上游提交和适配范围见 [patches/r29](patches/r29/README.md)。桌面和移动端共享源码锁、
AC-4 补丁和按 core 隔离的 PCM tap。移动端只额外叠加平台音频输出、交叉编译及 Android TLS 所需的补丁。

这是音频解码用的 libmpv，不带 mpv 命令行程序。关闭视频解码器、GPU 输出、硬件解码和非必需自动依赖；桌面保留 libass／libplacebo，移动端不构建 libass。DSD 经 FFmpeg 解码供音频输出使用，不承诺原生 DSD／DoP 直通。

### 主要构建参数

| 层 | 生效参数／设置 | 用途 |
| --- | --- | --- |
| 通用编译 | `-O2 -fPIC`；Meson `--buildtype=release` | 优化并生成可链接至动态库的代码 |
| 依赖解析 | `--wrap-mode=nodownload -Dauto_features=disabled`；私有 prefix 的 pkgconf `--static` | 不自动下载／探测额外系统媒体库 |
| mpv 产物 | `--default-library=shared -Dlibmpv=true -Dcplayer=false` | 仅交付动态 libmpv，不构建 mpv CLI |
| mpv 功能 | `-Dgpl=false -Dbuild-date=false -Dgl=disabled -Dmanpage-build=disabled` | 禁用 GPL 可选项、构建日期、OpenGL 和 manpage |
| Lua | `-Dlua=lua52`，静态 Lua 5.2.4 | 注册现有客户端初始化选项；不是自动开启脚本 |
| 平台输出 | macOS `-Dcoreaudio=enabled`；Windows `-Dwasapi=enabled -Dwin32-threads=enabled`；Linux `-Dpulse=enabled` | CoreAudio／WASAPI／PulseAudio |
| FFmpeg 链接 | `--enable-static --disable-shared --enable-pic` | FFmpeg 静态链接到 libmpv |
| FFmpeg 范围 | `--disable-autodetect --disable-gpl --disable-nonfree --disable-programs --disable-doc --disable-debug` | 固定依赖与许可范围，不附带 ffmpeg/ffprobe 程序 |
| FFmpeg 媒体功能 | `--disable-avdevice --disable-encoders --disable-muxers` | 只做文件／流的音频解码，不提供采集、编码或封装输出 |
| FFmpeg 加速 | `--disable-hwaccels --disable-videotoolbox --disable-audiotoolbox --disable-x86asm --disable-v4l2-m2m --disable-vaapi --disable-vdpau --disable-vulkan` | 关闭本配方未使用的硬件／视频能力 |
| macOS 体积优化 | FFmpeg `--enable-small --enable-lto=thin`；mpv `-Os`、ThinLTO，且仅在 libmpv 最终链接时使用 `-dead_strip` 和公开 API 导出列表 | 保持 client API、动态库装载和签名流程；不外推至 Windows/Linux |
| 裁剪 | FFmpeg 禁用 debug；Windows/Linux 对产物 `--strip-unneeded`；不使用 UPX | 去掉不需要的调试信息 |

FFmpeg 启用可用的上游 demuxer，但 decoder、协议和滤镜仍有白名单。实际完整命令、Meson options、FFmpeg `config.h/config_components.h/config.mak` 及目标工具链信息保存在对应材料包；运行包不携带它们。

### 音频容器与常见扩展名

下表为常用容器与音频 decoder 示例，不等于所有变种都已逐一用真实文件验收。扩展名只是示例，最终取决于文件内容和编码；音频轨可位于多种容器中。

| 常见文件 | 容器 demuxer | 主要已启用解码器／说明 |
| --- | --- | --- |
| `.wav` | `wav` | PCM、ADPCM 系列 |
| `.aif`、`.aiff` | `aiff` | PCM、容器可承载的已启用音频编码 |
| `.flac` | `flac` | `flac` |
| `.mp1`、`.mp2`、`.mp3` | `mp3` | MP1／MP2／MP3，包括对应 float 实现 |
| `.aac`（ADTS） | `aac` | AAC；裸 LOAS/LATM 不在此承诺内 |
| `.m4a`、`.m4b`、`.mp4` 的音频轨 | `mov` | AAC、ALAC 等已启用编码；不提供视频解码 |
| `.ogg`、`.oga`、`.opus` | `ogg` | Vorbis、Opus、FLAC、Speex 等 |
| `.mka`、`.webm`、`.mkv` 的音频轨 | `matroska` | Opus、Vorbis、FLAC、AAC 等；不提供视频解码 |
| `.wma`、`.asf` | `asf` | WMA v1/v2、WMA Pro、Lossless、Voice |
| `.ape` | `ape` | Monkey's Audio `ape` |
| `.wv` | `wv` | WavPack `wavpack` |
| `.tta` | `tta` | True Audio `tta` |
| `.tak` | `tak` | `tak` |
| `.mpc` | `mpc`、`mpc8` | Musepack `mpc7`、`mpc8` |
| `.amr` | `amr` | AMR-NB、AMR-WB |
| `.ac3`、`.eac3`、`.dts` | `ac3`、`eac3`、`dts` | AC-3、E-AC-3、DTS（`dca`） |
| `.dsf` | `dsf` | 原始 DSD，`dsd_lsbf_planar` 等 DSD decoder |
| `.dff`（DSDIFF） | **`iff`** | 原始 DSD 与压缩 **DST**；分别使用 DSD decoder 和 **`dst`** |

完整 decoder 与滤镜请求见 [`scripts/mpv/build.py`](scripts/mpv/build.py)；decoder 保留原配方有效条目，并纳入参考白名单中适用的上游实现（如 `atrac9`；`pcm*`、`adpcm*` 已覆盖的项不重复列出）。仅启用满足配置依赖和 LGPL 许可范围的组件。能识别容器并不意味着有对应音频 decoder，也不意味着可以播放视频或 SACD ISO。

### 协议、音频滤镜与使用方设置

- 通用协议白名单为 `file,http,httpproxy,tcp,udp,data,pipe,async,cache,crypto,subfile,rtp`，启用 HLS demuxer。macOS 另用系统 Secure Transport（保留 FFmpeg 默认证书验证）启用 `https,tls`，以 SDK 的系统 libxml2 启用 DASH。Windows/Linux 本配方未启用 TLS/HTTPS 或 DASH；HLS 仅能使用该平台实际启用的协议，不能据此推断 HTTPS 流可用。
- 音频滤镜保留格式转换、重采样、倍速、音量等能力，并加入 `equalizer`、`anequalizer`、`alimiter` 等白名单项；不包含完整视频或频谱滤镜集。
- Lua 5.2 保留 `load-scripts`、`osc`、`ytdl` 等选项的兼容性。HE-Music 初始化使用 `config=no`、`load-scripts=no`、`osc=no`、`ytdl=no`，关闭配置与脚本自动加载。
- 网络资源入口、播放设备、字幕／歌词界面及权限控制由使用方负责；库的协议白名单不能代替应用权限边界。

### 历史发行验证范围

- 原始 v1 的五目标原生 CI：WAV、DSF、原始 DFF 的加载、进度、暂停、seek、继续、停止，以及 DST 包内原始帧的 decoder 入口，均使用 `ao=null`。v2 库字节与 v1 相同，重组只改变分发范围。
- 本机 macOS arm64：正式运行库和 HE-Music 包内库通过真实 DST 算术压缩 DFF 的只读控制回归；合成 DST 原始帧不能替代这一分支。
- HE-Music 生产网关另外验证了 WAV／DSF／原始 DFF／WebM-Opus 的 `ao=null` race 回归。
- APE 等其余表中格式是配置层面的支持，没有逐种真实样本通过声明；未验证的压缩变种、设备直通或真实声卡效果不外推。

## 本机构建

需要 Python 3.10+、C/C++ 编译器和 make；macOS 还需 Xcode 命令行工具。
Windows 必须使用与目标匹配的 MSYS2 CLANG64／CLANGARM64 原生 Python 和工具链，
并通过 MSYS2 安装 Ninja。Linux 在工作流指定的 Ubuntu 22.04 镜像内构建。

CI 先从固定源码快照 `sources-v0.42.0-r2` 预填缓存，再用 `--fetch-only` 从源码锁指定的上游补齐缺失归档（该历史快照不含 FFmpeg 9.1）。下载和离线编译都会核对 SHA256；快照不含播放器二进制。
macOS 默认使用 `xcrun` 选出的 SDK；可设置 `SDKROOT` 明确选择 Xcode macOS SDK，尤其在命令行工具与 Xcode 链接器版本不匹配时。

```sh
python3 -m venv build/tools
. build/tools/bin/activate
python -m pip install -r requirements-build.txt
python scripts/mpv/prepare.py --target darwin/universal
python scripts/mpv/prepare.py --check --offline --target darwin/universal
python scripts/release.py package --target darwin/universal --version v0.42.0-1
```

`--fetch-only` 只下载并校验源码；`--offline` 禁止下载缺失源码；`--force` 强制重建。
构建缓存位于 `build/mpv-cache/`，发布资源位于 `dist/`，二进制不进入 Git。

## 验证

```sh
python -m pip install -r requirements-test.txt
python -m unittest discover -s tests -v
python -m compileall -q scripts tests
python scripts/mpv/smoke.py --resources build/mpv-cache/prepared/darwin-universal/mpv
```

烟雾测试使用 `ao=null`，验证 client API、生产初始化选项，以及合成 WAV／DSF／原始
DFF 的加载、进度、暂停、跳转、继续、停止和实例销毁。它不证明真实声卡的听感或设备切换。

加上 `--verify-r29` 会检查动态库的 PCM 输入导出，并行用两个 core 播放 440 Hz 和 1760 Hz，
读取各自的 `pcm-tap-frame`，验证不串样、销毁其中一个不影响另一个。CI 同时验证均衡器和两份 AC‑4 样本。

CI 另运行 `scripts/validate_dst.py`，自动生成 DST 容器中的原始帧并实际调用 `dst`
解码器，验证播放控制，将证据写入 `dst-frame-validation.json`。这一用例不覆盖 DST 的算术
压缩分支；报告明确记录该范围，也不需要上传私有音频。

额外验证本地 DST 压缩 DFF：

```sh
python scripts/mpv/smoke.py \
  --resources build/mpv-cache/prepared/darwin-universal/mpv \
  --dst-sample /absolute/path/to/compressed.dff \
  --output build/dst-validation.json
```

该参数要求解码器确实为 `dst`，只读样本且不将文件名或音频写入发布包。未提供样本时，
报告会明确标记 DST 样本回归未执行；构建仍强制检查 FFmpeg 的 `CONFIG_DST_DECODER=1`。

## 发布

推送版本标签，或手动启动原生构建工作流并勾选 `create_release`，会在五个桌面目标和六个移动切片验证通过后，
将桌面运行包及共享材料、移动端动态库及对应源码放入同一个草稿 Release。桌面 `manifest.json` 和 `SHA256SUMS` 不变；
移动端文件另由 `mobile-manifest.json` 记录摘要、大小和来源提交。
首次验收新基线以未使用的产物修订号手动运行，保持 `create_release=false`，先检查 CI artifacts，
再用 Android/iOS 应用验证实际播放。移动端切片的架构、依赖、导出、Android 16 KiB 对齐及 iOS 平台版本检查均不替代运行测试。

仅调整桌面打包范围时可启动 `Repackage verified libmpv bundles`：提供固定完整来源版本、来源 manifest SHA256 和新的产物修订号。该工作流只重组桌面资源，不纳入移动端，不执行归档中的二进制，也不把重组报告为新的平台编译或运行测试。正式发布前应回读校验全部归档、材料映射和二进制字节。

Windows 运行库由 `windows-runtimes.lock.json` 固定实际 DLL、包版本和许可证摘要，保存最终
LLD map 及实际链接 archive／object 的摘要和包归属。包内提供 libiconv 完整源码、完整
MinGW 源树和匹配的 MSYS2 配方与补丁；保守覆盖可能使用的 LGPL headers/runtime。
CI 安装与该锁配套的 MSYS2 Clang 工具和运行库，并校验官方软件包签名；不会用滚动更新后的版本跳过溯源检查。
材料或输入校验不完整会阻止生成发行清单。配方修改必须提升修订号，保持已发布资源不可变。

第三方代码的具体许可及重新分发材料见 [LICENSES.md](LICENSES.md)。

### 在 Flutter 中验证移动端产物

Android（API 24+）提供 `libmpv_android-arm64-v8a.so`、`libmpv_android-armeabi-v7a.so`、
`libmpv_android-x86_64.so`；iOS 15.0+ 提供 `libmpv_ios.xcframework.zip`，包含 arm64 真机和
arm64／x86_64 模拟器切片。对应源码、许可证及重建配方在 `libmpv-mobile-sources.tar.gz`。

取同一次构建的 `mobile-release` artifact，核对 `mobile-manifest.json` 中的 SHA-256，
再在使用 `mpv_audio_kit 0.8.4` 的 Flutter 应用中设置本地目录（不要解包 iOS zip）：

```yaml
hooks:
  user_defines:
    mpv_audio_kit:
      libmpv: /absolute/path/to/mobile-release
```

此目录只包含移动端资源，验证时只用于 Android/iOS 构建；不要把该路径作为桌面构建的全局覆盖。
它不会改变插件默认下载地址。升级 `mpv_audio_kit` 前需重新验证其私有 ABI。
