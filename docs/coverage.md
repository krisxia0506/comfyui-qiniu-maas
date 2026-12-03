# 推理接口覆盖

节点依据七牛云 MaaS（Modelink）的公开接口定义与网关路由实现。ComfyUI 的原生媒体端口用于画布接线。需要直接使用供应商特有参数时，可以传入完整原生 JSON。模型列表、账号授权和供应商服务状态均随接入点变化。[公开接口概览](https://docs.modelink.ai/api-endpoints/overview) · [原厂协议入口](https://docs.modelink.ai/api-endpoints/native-protocol-bypass)

| 节点或节点组 | 接口范围 | 输入、输出和边界 |
| --- | --- | --- |
| Chat Completions | `POST /bypass/openai/{v1,v1beta}/chat/completions` | v1 使用网关 Chat 路由，v1beta 需要原生 OpenAI Chat 渠道。支持多轮、工具、图片和 SSE。 |
| Anthropic Messages | `POST /bypass/anthropic/v1/messages` | Anthropic 原生内容块、缓存控制、Beta 头和流式事件。 |
| OpenAI Responses | `POST /bypass/openai/v1/responses` | 原生 `input`、工具、推理配置及 `previous_response_id`。 |
| Gemini Generate Content | `/bypass/vertex/{v1,v1beta}/models/…:{generateContent,streamGenerateContent}` | 提示词可来自上游节点，支持图像、原生请求字段和流式响应。 |
| Decisions | `POST /v1/decisions`、`/v1/systemone` | 使用各自的原生请求，返回全部结构化决策。 |
| OpenAI Image Generation、Edit | `/bypass/openai/v1/images/{generations,edits}`；兼容的 `/v1/images/{generations,edits}` | 原生 JSON、编辑文件、多图及蒙版、流式事件；返回独立分辨率的 ComfyUI 图像、透明度、URL、SVG 和元数据。 |
| Seedream、Gemini Image | `/volcengine/v3/images/generations`、Vertex Generate Content、OpenAI Chat Bypass | 模型原生图像配置；可从 ComfyUI 图片张量构造请求。 |
| FAL Image Submit、Image Task Result | 图像 OpenAPI 的 23 条 FAL 提交路径及对应状态/结果路由；兼容旧图像任务查询 | 提交返回任务 ID 和查询路径，结果节点可在后续工作流恢复并取得图像。 |
| Seedance、MiniMax | `/v3/contents/generations/tasks`、`/queue/minimax/{h3,h3-max}/…` | 按文生视频、首尾帧、参考素材拆分。Seedance 接受本地 `IMAGE`；MiniMax 的素材通过公网地址传入。输出原生 `VIDEO`。 |
| MAGI-2 文生视频 | `/api/v3/contents/generations/tasks` | 接收上游分镜文本，按原生火山格式提交并查询同一任务，输出 1080p 视频、任务 ID 和元数据。 |
| Video Submit、Task Status、Result | 通用视频、Seedance/Dreamina、MiniMax、Veo、Vidu、Kling、Wan、Magi、Berry | 原生提交节点按路由传请求，包含公开视频规范展开后的 147 个 POST 入口。各家族的状态查询、结果封装和错误分别解析；保留任务 ID 供恢复。 |
| Web Search、Web Fetch | `/v1/tools/search`、`/v1/search/web`、`/v1/tools/fetch` | 查询返回搜索结果，抓取返回正文和标题，可接到下游文本节点。 |
| 模型发现 | `/v1/models`、`/v2/market/models` 及 OpenAI/Anthropic Bypass 模型列表 | 返回 ID 与完整原始响应；分页和筛选使用所选路由支持的查询参数。 |

模型返回的成片 URL 可能过期，请在工作流中连接 **Save Video** 或 **Save Image** 保存结果。

## 命名依据

ComfyUI 的 OpenRouter 把文本和图像各归到一个入口；ByteDance Seedance 和 MiniMax H3 将文生、首尾帧和参考生成分别列出。七牛包在自有 `Qiniu Cloud` 菜单下使用同样的操作名称，视频家族的不同版本共用一个节点。显示名和中文翻译可以更新，工作流保存的类名独立维护。[ComfyUI OpenRouter](https://github.com/Comfy-Org/ComfyUI/blob/v0.47.0/comfy_api_nodes/nodes_openrouter.py) · [ComfyUI ByteDance](https://github.com/Comfy-Org/ComfyUI/blob/v0.47.0/comfy_api_nodes/nodes_bytedance.py) · [ComfyUI MiniMax](https://github.com/Comfy-Org/ComfyUI/blob/v0.47.0/comfy_api_nodes/nodes_minimax.py)

## 工作流实测

2026-12-03 在 Linux、ComfyUI 0.47.0、Python 3.12 和 CPU 模式下，使用海外接入点 `https://api.modelink.ai` 运行以下六个模板。ComfyUI 前端将画布编译为执行图，服务端队列调用真实 MaaS。执行记录覆盖 23 个七牛节点。图像均已取回并解码，视频均已读取到最后一帧。

| 工作流 | 七牛节点数 | 实际输出 |
| --- | ---: | --- |
| [月相科普分镜与成片](../example_workflows/qiniu-suite-text-storyboard.json) | 9 | NASA 资料和决策结果进入两镜分镜，分镜文本直接驱动 Seedance Mini。保存节点输出 864 × 496 的 H.264 MP4，实测 8.10 秒、193 帧，包含 AAC 音轨。[画布与成片预览](images/moon-storyboard-video.jpg) |
| [商品主图与改色](../example_workflows/qiniu-suite-image-product.json) | 3 | OpenAI 生成蓝釉杯并改为陶土色，Gemini 将改色后的杯子放入咖啡馆。三张 PNG 均为 1024 × 1024。 |
| [翠鸟插画与封面](../example_workflows/qiniu-suite-image-editorial.json) | 3 | 通过队列的任务 ID 和结果路由取回 1024 × 1024 的插画，再由 Seedream 输出 2048 × 2048 的封面。 |
| [Seedance 三种生成方式](../example_workflows/qiniu-suite-video-seedance.json) | 3 | 文生视频的首、尾帧进入后续视频节点，三个分支均保存 H.264 成片。分辨率为 864 × 496，时长为 4.1 秒。 |
| [MiniMax 三种生成方式](../example_workflows/qiniu-suite-video-minimax.json) | 3 | H3 使用文字、首尾帧、参考图各生成一段 H.264 视频。分辨率为 1344 × 768、768 × 1056，时长为 4.46 秒。 |
| [视频任务生命周期](../example_workflows/qiniu-suite-video-tasks.json) | 3 | 提交、状态查询和结果节点共用同一任务 ID。最终取回 864 × 496 的 H.264 视频，时长为 4.1 秒。 |

使用已有视频任务编号再次查询并下载，两个文件解码后的逐帧 SHA-256 一致。

离线回归会检查节点注册表与模板覆盖是否一致，校验输入类型、连线和输出。实测使用模板中指定的模型及参数，其它型号的可用性取决于接入点和账号授权。
