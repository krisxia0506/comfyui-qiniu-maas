# 文本与多模态理解

在 ComfyUI 的 `Qiniu Cloud/Text` 分类添加节点，在 `model` 中填写七牛 MaaS 模型 ID，输入提示词后将 `text` 连接到文本显示或下游节点。要让模型读图，把 **Load Image** 的 `IMAGE` 输出连接到可选的 `image` 端口。整批图片会按原顺序进入同一轮对话。模型支持的输入类型和协议可在模型广场查询。[七牛 MaaS 模型广场](https://modelink.ai/models)

打开 `qiniu-text-chat.json` 示例可用 `deepseek/deepseek-v4.1-flash` 运行第一轮 Bypass Chat。OpenAI Responses 节点默认使用 `openai/gpt-5.4-nano`，Gemini Generate Content 节点默认使用 `gemini-3.5-flash-lite`。

| 工作流节点 ID | 适用工作流 | 调用入口 |
| --- | --- | --- |
| `QiniuChat` | 以 OpenAI Chat Completions 格式调用对话模型 | 默认 `POST /bypass/openai/v1/chat/completions`。需要 OpenAI Chat 原生渠道时选择 `/bypass/openai/v1beta/chat/completions` |
| `QiniuMessages` | Claude 多轮消息、缓存、工具调用与思考配置 | `POST /bypass/anthropic/v1/messages` |
| `QiniuResponses` | OpenAI 原生 Responses、工具结果回传、用响应 ID 继续下一轮 | `POST /bypass/openai/v1/responses` |
| `QiniuGeminiGenerateContent` | Gemini 原生多模态、结构化输出、函数调用 | `POST /bypass/vertex/{v1或v1beta}/models/{model}:generateContent`。流式调用使用 `:streamGenerateContent?alt=sse` |
| `QiniuGeminiInteractions` | Gemini Interactions、状态续接与工具步骤 | `POST /bypass/gemini/{v1或v1beta}/interactions` |

**原生参数。** 在可选的 `request_json` 中填写原生请求体的全部或部分顶层字段。每个字段整体替换对应控件生成的值，嵌套对象、数组、未知模型参数与工具定义按原样发送。Chat 和 Messages 用 `messages`，Responses 和 Interactions 用 `input`，Vertex 用 `contents`。显式填写这些字段时，它们也决定图片内容和多轮顺序。Vertex 的模型与传输模式由 URL 上的 `model` 和 `stream` 控件决定。[七牛原厂协议](https://docs.modelink.ai/api/chat-native) · [七牛兼容协议](https://docs.modelink.ai/api/chat-openai)

**节点输出。** `text` 给下游连接可见回答。Chat 和 Vertex 取第一个候选。纯工具调用的正文可为空，工具参数、结果、签名、推理块、其他候选和 usage 都在 `response_json`。普通调用返回原始响应 JSON。打开 `stream` 后，`response_json` 按接收顺序保留截至协议结束标记的 SSE 事件，每个事件包含 `event`、`data` 以及存在的 `id` 和 `retry`。Chat 会保留 `[DONE]` 前的用量事件。收到完整结果后，节点将文本交给下游。

**续接与排查。** `response_id` 是供应商响应标识。可把 Responses 的该端口连到下一次调用的 `previous_response_id`，或把 Interactions 的该端口连到 `previous_interaction_id`。模型及渠道需要支持保存和续接上下文。`request_id` 是七牛网关返回的请求标识，可用于查找调用记录。响应未提供标识时，相应端口为空。[请求 ID](https://docs.modelink.ai/troubleshooting-faq/request-id)

## 可复制的 request_json 示例

### Chat Completions

在 `prompt` 输入“用一个 JSON 对象给出今天的写作练习”。选用支持结构化输出的模型，并填写以下对象。需要完整对话历史时，再添加 `messages` 数组。

```json
{
  "response_format": {
    "type": "json_schema",
    "json_schema": {
      "name": "exercise",
      "strict": true,
      "schema": {
        "type": "object",
        "properties": {"topic": {"type": "string"}},
        "required": ["topic"],
        "additionalProperties": false
      }
    }
  }
}
```

### Anthropic Messages

这个对象同时设置系统指令、缓存标记、输出长度和工具定义。`anthropic_beta` 控件接受逗号分隔的 beta 标识。`anthropic_version` 决定发给七牛的版本请求头，默认 `2023-06-01`。当前网关向上游转发消息时使用 `2023-06-01`。

```json
{
  "system": [{"type": "text", "text": "你是天气助手。", "cache_control": {"type": "ephemeral"}}],
  "max_tokens": 256,
  "tools": [{
    "name": "get_weather",
    "description": "查询指定城市的天气",
    "input_schema": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}
  }]
}
```

### OpenAI Responses

填写 `previous_response_id` 后，下列对象可以回传上轮函数调用的结果。将 `call_id` 换成上轮 `response_json.output` 中实际返回的标识。

```json
{
  "input": [{"type": "function_call_output", "call_id": "call_example", "output": "{\"temperature_c\":22}"}],
  "max_output_tokens": 256
}
```

### Gemini Generate Content

在 `prompt` 中描述要提取的信息，将图片连到 `image`，并用 `generationConfig` 声明返回格式。

要分析已导入的文档或视频，可将 **Qiniu Gemini File Status** 返回的 `file_id` 接到本节点的同名端口。七牛会解析就绪的 `qfile-` 标识。它可以与提示词和图片批次一起发送。手写 `request_json.contents` 时，在相应位置填入 `{"fileData":{"fileUri":"qfile-…"}}`。

```json
{
  "generationConfig": {
    "responseMimeType": "application/json",
    "responseSchema": {
      "type": "OBJECT",
      "properties": {"caption": {"type": "STRING"}},
      "required": ["caption"]
    }
  }
}
```

### Gemini Interactions

独立一次性调用可以在请求体中填写 `{"store": false}`。需要保留对话时，按模型要求开启存储，再把返回的交互 ID 传给下一次创建操作。协议修订版可通过 `api_revision` 控件设置。普通响应保留 `steps`，流式响应保留工具、文本和用量事件。[Google Interactions](https://aistudio.google.com/docs/interactions-overview) · [流式事件](https://aistudio.google.com/docs/streaming)
