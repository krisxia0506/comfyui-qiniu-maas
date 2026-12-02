# 推理接口覆盖

节点依据七牛云 MaaS（Modelink）的公开接口定义与网关路由实现。ComfyUI 的原生媒体端口用于画布接线。需要直接使用供应商特有参数时，可以传入完整原生 JSON。模型列表、账号授权和供应商服务状态均随接入点变化。[公开接口概览](https://docs.modelink.ai/api-endpoints/overview) · [原厂协议入口](https://docs.modelink.ai/api-endpoints/native-protocol-bypass)

| 节点或节点组 | 接口范围 | 输入、输出和边界 |
| --- | --- | --- |
| Chat Completions | `POST /bypass/openai/{v1,v1beta}/chat/completions` | v1 使用网关 Chat 路由，v1beta 需要原生 OpenAI Chat 渠道。支持多轮、工具、图片和 SSE。 |
| Anthropic Messages | `POST /bypass/anthropic/v1/messages` | Anthropic 原生内容块、缓存控制、Beta 头和流式事件。 |
| OpenAI Responses | `POST /bypass/openai/v1/responses` | 原生 `input`、工具、推理配置及 `previous_response_id`。 |
| Gemini Generate Content、Interactions | `/bypass/vertex/{v1,v1beta}/models/…:{generateContent,streamGenerateContent}`，`/bypass/gemini/{v1,v1beta}/interactions` | 前者可接原生图像和已就绪的 Gemini 文件 ID；后者支持原生参数以及交互 ID，需已开通 Interactions 的模型渠道。 |
| Decisions | `POST /v1/decisions`、`/v1/systemone` | 使用各自的原生请求，返回全部结构化决策。 |
| OpenAI Image Generation、Edit | `/bypass/openai/v1/images/{generations,edits}`；兼容的 `/v1/images/{generations,edits}` | 原生 JSON、编辑文件、多图及蒙版、流式事件；返回独立分辨率的 ComfyUI 图像、透明度、URL、SVG 和元数据。 |
| Seedream、Gemini Image | `/volcengine/v3/images/generations`、Vertex Generate Content、OpenAI Chat Bypass | 模型原生图像配置；可从 ComfyUI 图片张量构造请求。 |
| FAL Image Submit、Image Task Result | 图像 OpenAPI 的 23 条 FAL 提交路径及对应状态/结果路由；兼容旧图像任务查询 | 提交返回任务 ID 和查询路径，结果节点可在后续工作流恢复并取得图像。 |
| Seedance、MiniMax | `/v3/contents/generations/tasks`、`/queue/minimax/{h3,h3-max}/…` | 按文生视频、首尾帧、参考素材拆分。Seedance 接受本地 `IMAGE`；MiniMax 的素材通过公网地址传入。输出原生 `VIDEO`。 |
| Video Submit、Task Status、Result | 通用视频、Seedance/Dreamina、MiniMax、Veo、Vidu、Kling、Wan、Magi、Berry | 原生提交节点按路由传请求，包含公开视频规范展开后的 147 个 POST 入口。各家族的状态查询、结果封装和错误分别解析；保留任务 ID 供恢复。 |
| Audio | `/v1/audio/transcriptions`、`/v1/voice/{list,tts,asr}` | 上传音频或传 Base64，支持原生转写参数与流式结果；另有公网 URL 转写、音色发现与 HTTP 语音合成。 |
| Files、OCR、Tools | `/v1/files`、`/v1/files/{file_id}`、`/v1/images/ocr`、`/v1/tools/{search,fetch}` 等 | Gemini 文件引用、图像文字识别、模型工具结果可继续接入推理节点。 |
| Batch Submit、Status、List | 大陆入口 `/v1/batchjob/inference`、`/v1/batchjob/inference/{id}`、`/v1/batchjob/inferences` | 提交公网 JSONL，按 ID 查看进度和结果地址，也支持分页。 |
| 模型发现 | `/v1/models`、`/v2/market/models` 及 OpenAI/Anthropic Bypass 模型列表 | 返回 ID 与完整原始响应；分页和筛选使用所选路由支持的查询参数。 |

这些节点面向 ComfyUI 推理工作流。控制台计费与账号管理、素材库管理、实时语音 WebSocket 会话等使用各自独立的接口。模型返回的成片 URL 可能过期，请在工作流中连接 **Save Video** 或 **Save Image** 保存结果。

## 命名依据

ComfyUI 的 OpenRouter 把文本和图像各归到一个入口；ByteDance Seedance 和 MiniMax H3 将文生、首尾帧和参考生成分别列出。七牛包在自有 `Qiniu Cloud` 菜单下使用同样的操作名称，视频家族的不同版本共用一个节点。显示名和中文翻译可以更新，工作流保存的类名独立维护。[ComfyUI OpenRouter](https://github.com/Comfy-Org/ComfyUI/blob/v0.47.0/comfy_api_nodes/nodes_openrouter.py) · [ComfyUI ByteDance](https://github.com/Comfy-Org/ComfyUI/blob/v0.47.0/comfy_api_nodes/nodes_bytedance.py) · [ComfyUI MiniMax](https://github.com/Comfy-Org/ComfyUI/blob/v0.47.0/comfy_api_nodes/nodes_minimax.py)
