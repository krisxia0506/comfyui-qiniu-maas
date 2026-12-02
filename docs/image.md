# 图像节点

在 ComfyUI 的 `Qiniu Cloud/Image` 分类添加 **Qiniu OpenAI Image Generation**，将 `images` 接到 **Save Image**。用模型 `openai/gpt-image-2` 输入提示词，选择 `size=1024x1024` 和 `quality=low`，即可从 OpenAI Images Bypass 发起一次生成。模型 ID 可直接输入，账号可访问的 ID 可用 **Qiniu List Models** 查询。

| 节点 | 适用工作流 | 默认接口 |
| --- | --- | --- |
| Qiniu OpenAI Image Generation | GPT Image 等 Images 协议模型文生图 | `POST /bypass/openai/v1/images/generations` |
| Qiniu OpenAI Image Edit | 单图、多参考图、局部重绘、标注图层 | `POST /bypass/openai/v1/images/edits` |
| Qiniu Gemini Image Generation & Edit | Gemini 文生图、图生图、多轮图文上下文 | `POST /bypass/vertex/v1/models/{model}:generateContent` |
| Qiniu ByteDance Seedream Image Generation & Edit | 豆包 / Dola Seedream 文生图、多图融合、图层拆分 | `POST /volcengine/v3/images/generations` |
| Qiniu FAL Image Submit | 向指定模型队列提交一次图像任务 | 所选 `POST /queue/…` |
| Qiniu Image Task Result | 使用已有任务 ID 获取状态和图片 | 所选队列的状态和结果路径，或 `GET /v1/images/tasks/{task_id}` |

## 图片、透明通道和原始响应

`images` 输出 ComfyUI 原生 RGB IMAGE 列表。每个文件保留自己的尺寸，动图的各帧放在同一个 IMAGE batch 中。`alpha_masks` 与光栅图片一一对应，透明像素为 1。需要带透明通道的 PNG 时，把对应图片和蒙版接进 **Join Image with Alpha**，再接 **Save Image**。请求 GPT Image 2.6 等模型生成 SVG 时，将 `svg` 接到 **Save SVG**。

`urls_json` 是上游返回的 HTTP(S) 下载地址数组。Base64 图片直接解码到 `images` 或 `svg`，此时 URL 数组可能为空。`response_json` 保留完整响应，包括原始图片引用或 Base64、模型用量和扩展字段。SSE 响应保存完整事件序列，光栅输出使用最终图片。流式请求完成后，结果进入下游节点。`request_id` 对应服务端响应头，可用于请求追踪。

## OpenAI Images

两个 OpenAI 节点默认选择 **OpenAI Images Bypass**。选择 **OpenAI Images Compatible** 可调用 `/v1/images/generations` 或 `/v1/images/edits`。MiniMax H3 Image 的同步接口使用 Compatible，模型 ID 为 `minimax/minimax-h3-image` 或 `minimax/minimax-h3-image-highspeed`。SenseNova U 系列支持兼容和 Bypass 接口。[OpenAI Images Bypass](https://docs.modelink.ai/api/image-openai-native) · [Images 兼容接口](https://docs.modelink.ai/api/image-openai-gpt-image-2) · [MiniMax H3 Image](https://docs.modelink.ai/models-capabilities/model-minimax-h3-image) · [SenseNova U](https://docs.modelink.ai/models-capabilities/model-sensenova)

`options_json` 使用所选接口的原始请求字段，可覆盖同名控件值。例如需要 GPT Image 输出透明 WebP 时，可填写以下对象。具体支持的质量档、格式和数量以所选模型为准。

```json
{"background":"transparent","output_format":"webp","output_compression":80,"n":2}
```

编辑节点的 `image` 接受 `Load Image` 或 IMAGE batch。多图按 batch 顺序上传。连接 `mask` 可编辑选中区域，蒙版应与第一张图同尺寸。支持 markup 的模型可以改接单张 `markup` 标注图。`mask` 与 `markup` 互斥。

- Bypass 模式使用 multipart 文件上传。一张参考图使用 `image`，多张使用重复的 `image[]`。兼容模式默认提交 JSON，输入编码为 `images[].image_url` data URI。可以用 `encoding` 显式指定 JSON 或 multipart。
- 已有 URL 或文件引用时，直接在 `options_json` 填写所选协议的原生 JSON。`image`、`images`、`mask` 和 `markup` 的引用格式取决于模型。例如 Bypass 编辑可使用 `{"image":[{"image_url":"https://example.com/source.png"}]}`。
- `stream` 可配合 `partial_images` 请求 Images SSE，节点会从 `image_generation.completed` 或 `image_edit.completed` 提取结果。只有部分预览或上游返回错误时，节点显示失败。
- 网关扩展字段 `aigc_metadata` 使用兼容接口。动画的 `frame_count`、`frame_duration_ms`，以及 SVG 的 `svg.model` 可以通过原始 JSON 指定。[AIGC 元数据](https://docs.modelink.ai/models-capabilities/image-aigc-metadata)

## Gemini 与 Seedream

Gemini 默认按 Vertex 格式组装 `contents[].parts`，连接的图片使用 `inlineData`。需要多轮编辑、思考签名或工具时，直接传原始 `contents`、`generationConfig`、`tools` 等字段。例如 `{"generationConfig":{"imageConfig":{"aspectRatio":"16:9","imageSize":"2K"}}}`。启用 `stream` 后调用 `streamGenerateContent?alt=sse`。选择 **OpenAI Chat Bypass** 将改用 `/bypass/openai/v1/chat/completions`，原始参数应使用该路由的 `messages`、`image_config` 等字段。图像节点期待模型返回图片，图文模型的纯聊天工作流可使用 Text 分类的节点。[Gemini 原厂协议](https://docs.modelink.ai/api/chat-native) · [Gemini Chat 生图](https://docs.modelink.ai/api/image-openai-gemini-chat)

Seedream 使用火山协议。`image` 接受单图或多图 batch，也可以在 `options_json` 中以 `image` 传入 URL 字符串或数组。提示词、`size`、`watermark`、`response_format`、`optimize_prompt_options`、`layer_decomposition` 和 `layer_decomposition_options` 均按火山协议提交。分层结果保持响应顺序，`z_index`、`name`、`bounding_box` 等信息在 `response_json` 中。[火山生图接口](https://docs.modelink.ai/api/image-volcengine)

## 异步 FAL 图像队列

将 **Qiniu FAL Image Submit** 的 `task_id` 和 `result_route` 两条线分别接到 **Qiniu Image Task Result** 的同名输入，再将结果节点的 `images` 接到 **Save Image**。提交节点从下拉框选择实际 API 路径，`options_json` 接受该路径的原始请求字段。编辑路径使用所选接口接受的 `image_urls` 等引用。可在 `fal_webhook` 填写 HTTPS 回调地址。[FAL Webhook](https://docs.modelink.ai/api-endpoints/fal-webhook)

| 模型队列 | 提交操作 |
| --- | --- |
| Kling Image O1、O3、V4 | O1 生图、O3 / V4 文生图和图生图 |
| OpenAI GPT Image 2 | 文生图、编辑 |
| OpenAI GPT Image 2.5、2.6 | 各版本的 Flare / Sunburst 文生图、编辑 |
| Gemini 3 Pro、3.1 Flash Image Preview | 文生图、编辑 |
| Nano Banana 2 Lite、2.1 | 文生图、编辑 |

例如选择 `/queue/openai/gpt-image-2/edit`，输入提示词，并在 `options_json` 中填写 `{"image_urls":["https://example.com/source.png"],"quality":"low"}`。结果节点默认每 3 秒查看一次状态，最多等待 600 秒获取终态和结果响应，随后下载图片。已有任务可用原 `task_id` 和 `result_route` 继续获取。Kling V4 使用各操作自己的查询根路径，GPT Image 2.5 / 2.6 的各档位共享同版本的查询根路径。提交节点会返回相应的路径。[Kling V4](https://docs.modelink.ai/api/image-fal-kling-image-40) · [GPT Image 2.6 FAL](https://docs.modelink.ai/api/image-fal-gpt-image-26-flare) · [Nano Banana 2.1 FAL](https://docs.modelink.ai/api/image-fal-nano-banana-21)
