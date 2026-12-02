# 文件、OCR、搜索与 URL 语音识别

| ComfyUI 节点 | 接口 | 工作流输出 |
| --- | --- | --- |
| Qiniu Gemini File Import | `POST /v1/files` | 文件 ID、初始状态、完整响应 |
| Qiniu Gemini File Status | `GET /v1/files/{file_id}` | 同一文件 ID、当前状态、完整响应 |
| Qiniu Image OCR | `POST /v1/images/ocr` | 识别文本、完整响应 |
| Qiniu Web Search | `POST /v1/tools/search`、`POST /v1/search/web` | 搜索结果数组、完整响应 |
| Qiniu Web Fetch | `POST /v1/tools/fetch` | Markdown 正文、页面标题、完整响应 |
| Qiniu Audio URL Transcription | `POST /v1/voice/asr` | 识别文本、请求 ID、完整响应 |

## Gemini 大文件理解

使用 **Qiniu Gemini File Import** 提交七牛服务可从海外公网读取的 `source_url` 和目标 Gemini 模型 ID。私有 Kodo 文件可传入带有效期的签名 URL。公开接口支持最大 2 GB 的文件，`expires_in` 使用秒，范围为 3600～2592000，默认 172800。一次提交返回 `qfile-…` 引用及初始状态。[Modelink 文件接口](https://docs.modelink.ai/api/files)

将 `file_id` 接到 **Qiniu Gemini File Status**。默认等待 `ready` 后输出。关闭 `wait_until_ready` 可以立即查看 `pending`、`uploading`、`ready`、`failed` 或 `expired` 的状态响应。等待超时后可以用原文件 ID 继续查询。返回的 `response_json` 保留服务端提供的 MIME 类型、大小、时间戳和错误详情。

将就绪的 `file_id` 接到 **Qiniu Gemini Generate Content** 的同名输入，然后在提示词中说明需要模型从文件中提取什么。也可以在 `request_json` 中构造完整的文件理解请求。示例中请替换成工作流实际返回的 ID。

```json
{
  "contents": [
    {
      "role": "user",
      "parts": [
        {"fileData": {"fileUri": "qfile-12345-1770727746152401856-01d742", "mimeType": "video/mp4"}},
        {"text": "用三句话概括这段视频。"}
      ]
    }
  ]
}
```

## OCR 与语音识别

**Qiniu Image OCR** 接收一张可访问图片的 HTTP(S) URL，使用 `model=ocr`。把 `text` 输出接到后续的对话或摘要节点。**Qiniu Audio URL Transcription** 接收可访问的音频 URL，选择 `wav`、`mp3`、`ogg` 或 `raw`，默认模型为 `asr`。本地 ComfyUI AUDIO 输入可以使用 **Qiniu Audio Transcription**。

URL 语音接口的原生请求包含 `audio` 和 `request` 对象。`options_json` 支持覆盖其字段，例如 `{"audio":{"codec":"opus","rate":"16000"},"request":{"model_name":"bigmodel","show_utterances":true}}`。网关当前的火山语音适配器使用音频 URL、容器格式和固定的 `bigmodel` 请求。服务实际返回的 `audio_info`、`utterances` 或其他扩展数据保留在 `response_json` 中。

## 网页检索与正文提取

**Qiniu Web Search** 默认调用 DeepSeek Search。`query` 可以使用 `site:`、`lang:`、`after:` 等语法，`options_json` 可传 `count`、`need_content`、`ori_question` 和 `localization`。无匹配结果时 `results_json` 输出 `[]`。选择旧搜索接口 `/v1/search/web` 时，使用该协议的 `max_results`、`search_type`、`time_filter` 和 `site_filter`。两种协议均保留原生响应。[Modelink 搜索 API](https://docs.modelink.ai/api/deepseek-search)

**Qiniu Web Fetch** 调用 DeepSeek Fetch 提取单个 HTTP(S) 网页，将 `markdown` 输出接入摘要或翻译节点。目标网页需允许服务端读取。搜索与抓取的计费条件见服务方说明。[DeepSeek 搜索与抓取](https://docs.modelink.ai/models-capabilities/model-deepseek-search)
