# 音频工作流

**Qiniu List Voices** 输出可用音色 ID 和上游返回的完整列表。把其中一个 `voice_type` 填入 **Qiniu Text to Speech**，连接 ComfyUI 的 **Preview Audio** 试听。节点调用 `POST /v1/voice/tts`，把返回的 Base64 音频解码为原生 `AUDIO`。默认请求 MP3；如指定无文件头的 PCM，请填写供应商实际的 `pcm_sample_rate`。HTTP 合成按 `query` 工作。

```json
{
  "audio": {"speed_ratio": 1.1, "encoding": "mp3"},
  "request": {"text_type": "plain", "with_timestamp": 1}
}
```

**Qiniu Audio Transcription** 调用 `POST /v1/audio/transcriptions`，默认模型为 `qwen/qwen-audio-3.0-asr-flash`。把 **Load Audio** 接到 `audio` 后，选 `multipart` 上传 WAV 文件或选 `json` 发送 Base64。也可以直接在 JSON 模式提供完整 `input_audio.data` 和 `input_audio.format`。每次输入一个音频片段，保留采样率和声道数。

`language`、`response_format` 和 `stream` 有独立控件。可在 `options_json` 填写词表、时间戳粒度、说话人信息等原生参数；可用组合取决于模型。流式输出会等待服务端最终转写事件，并同时返回文本和事件数组。对于字幕格式，文本输出保留原始时间轴。

```json
{
  "response_format": "verbose_json",
  "timestamp_granularities": ["word", "segment"]
}
```

已有公网音频文件时，也可使用 **Qiniu Audio URL Transcription** 的 URL 输入。[URL 转写](tools.md)
