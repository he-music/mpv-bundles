# AC-4 MP4 验证样本

本目录的双声道和 5.1 MP4 仅包含代码生成的五秒、48 kHz 正弦波，不包含歌曲或用户文件。
声道频率依次为 330、440、550、55、660、770 Hz，双声道取前两项；每声道幅度为 2,000（16-bit PCM）。
用 [实验编码器](https://code.ffmpeg.org/FFmpeg/FFmpeg/pulls/25444) 编码，选项

```sh
ffmpeg -i tone.wav -c:a ac4 -strict experimental -iframe_interval 2 -b:a 256k tone.mp4
```

CI 只用这些样本验证 MP4 内 AC-4 的解码、暂停、精确拖动、继续播放及切换，不附带实验编码器。
另用独立合成 PCM 测量 1 kHz 的均衡器增益，并保留 DST 回归。此验证不依赖裸 AC-4 解封装。
