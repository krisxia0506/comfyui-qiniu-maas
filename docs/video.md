# 在 ComfyUI 中使用七牛云生视频

在节点搜索框输入 `Qiniu MAGI-2`、`Qiniu Seedance` 或 `Qiniu MiniMax`，将节点的 `video` 接到 ComfyUI 自带的 **Save Video**。保存时可以保留生成视频的音轨。模型调用使用运行 ComfyUI 服务的环境变量 `QINIU_API_KEY`。

**Qiniu MAGI-2 Text to Video** 接受上游节点传入的分镜文本，使用 `sandai/magi-2` 生成 4–30 秒、1080p 的视频。在节点中勾选「生成声音」可生成对白和环境声。默认画幅为 16:9。[七牛 MAGI-2 接口](https://docs.modelink.ai/api/video-magi-2)

| 工作流 | Seedance 节点 | MiniMax 节点 |
| --- | --- | --- |
| 文生视频 | Qiniu Seedance Text to Video | Qiniu MiniMax H3 Text to Video |
| 图生视频或首尾帧过渡 | Qiniu Seedance First-Last-Frame to Video | Qiniu MiniMax H3 First-Last-Frame to Video |
| 多图、视频、音频参考 | Qiniu Seedance Reference to Video | Qiniu MiniMax H3 Reference to Video |

每个节点返回视频、`task_id` 和 `metadata_json`。元数据包含任务状态和供应商返回的成片地址，以及接口实际返回的用量、尾帧、种子等字段。临时成片保存在 ComfyUI 的临时目录，需长期保存时接 **Save Video**。

## 文生视频

例如用 **Qiniu Seedance Text to Video**，选择 `bytedance/doubao-seedance-2-0-mini-260615`，填入提示词“一艘纸船缓缓划过平静的水面”，设置 `duration=4`、`resolution=480p`。也可以用 **Qiniu MiniMax H3 Text to Video**，选择 `minimax/h3`、`duration=4`、`resolution=768P`，或 `minimax/h3-max`、`duration=5`、`resolution=480P`。运行生成节点会向所选模型提交付费任务。

| 模型选择 | 分辨率 | 时长 |
| --- | --- | --- |
| Doubao / Dreamina Seedance 2.0 标准版 | 480p、720p、1080p、4k | 4–15 秒或智能时长 |
| Doubao / Dreamina Seedance 2.0 Fast、Mini | 480p、720p | 4–15 秒或智能时长 |
| Doubao / Dreamina Seedance 2.5 标准版 | 480p、720p、1080p、4k | 4–30 秒或智能时长 |
| Doubao / Dreamina Seedance 2.5 Flash | 480p、720p | 4–30 秒或智能时长 |
| MiniMax H3 | 768P、2K | 4–15 秒 |
| MiniMax H3 Max | 480P、768P | 5–15 秒 |

`duration=0` 表示省略时长，Seedance 的 `-1` 表示请求智能时长。MiniMax H3 Max 可以通过 `prompt_expansion_mode` 选择 `disabled`、`balanced` 或 `quality`。客户端按模型家族保留参数名和分辨率大小写，最终可用模型取决于账户访问权限。[Seedance API](https://docs.modelink.ai/api/video-doubao-seedance-20) · [MiniMax H3 API](https://docs.modelink.ai/api/video-fal-minimax-h3) · [MiniMax H3 Max API](https://docs.modelink.ai/api/video-fal-minimax-h3-max)

## 首尾帧和参考素材

- **Seedance 首尾帧**。将 **Load Image** 的 `IMAGE` 接入 `first_frame`，需要指定结束画面时再接 `last_frame`。相应的 URL 输入可用于已有素材，单个帧位选择一种来源。Seedance 2.5 首尾帧画幅可留空或选 `adaptive`。
- **MiniMax 首尾帧**。使用供应商可读取的公网 HTTP(S) 素材 URL。可以只填 `first_frame_url`、只填 `last_frame_url` 或同时填入两帧。节点使用原生字段 `image_url` 和 `end_image_url` 提交。
- **七牛生图接视频**。生图接口返回公网图片地址时，可将生图节点的单张 `urls_json` 接到 `first_frame_url` 或 `last_frame_url`。批量返回的 `urls_json` 可直接接到参考生视频的 `reference_image_urls`。
- **多模态参考**。在 `reference_image_urls`、`reference_video_urls`、`reference_audio_urls` 中每行填一条 URL，也可以粘贴 JSON 字符串数组。保留列表顺序。Seedance 还接受 ComfyUI 的 `reference_images` 图片批次，按帧顺序排在同类 URL 素材之后。MiniMax 提示词可用 `Image 1`、`Video 1`、`Audio 1` 指代对应列表的第一项。

| 模型 | 图片、视频、音频最大数量 | 仅使用音频参考 |
| --- | --- | --- |
| Seedance 2.0 标准版 / Fast / Mini | 9 / 3 / 3，合计最多 12 | 需搭配图片或视频 |
| Seedance 2.5 标准版 | 30 / 10 / 10，合计最多 50 | 支持 |
| Seedance 2.5 Flash | 10 / 5 / 5，合计最多 20 | 支持 |
| MiniMax H3 | 9 / 3 / 3 | 需搭配图片或视频 |
| MiniMax H3 Max | 9 / 3 / 3，合计最多 12 | 需搭配图片或视频 |

## 调整原生参数

生成节点的 `options_json` 可补充原生请求字段。例如在 Seedance 2.5 填入以下内容，可指定 MOV 容器并请求尾帧。生成返回的 `metadata_json` 可用于提取尾帧地址。

```json
{
  "output_format": "mov",
  "return_last_frame": true
}
```

可以按模型契约传入 `draft`、`tools`、`callback_url`、`omni_reference_task_type`、`service_tier` 等字段。在小部件和 JSON 中重复设置一个字段时，节点会提示字段名。需要自行控制整个请求体或引用草稿任务时，使用 **Qiniu Video Submit**。

## 提交、查看状态和恢复

**Qiniu Video Submit** 接受所选 `operation` 的完整原生 JSON，提交后立即输出 `task_id`、`task_family` 和 `submission_json`。将前两个输出连接到 **Qiniu Video Result**，再连接 **Save Video**。如需先取任务编号，可以在提交节点后连接文本预览，稍后通过任务编号取回成片。

| 在 Submit 中选择的操作 | 请求路由示例 | Result 使用的 task_family |
| --- | --- | --- |
| Seedance 火山格式 | `/v3/contents/generations/tasks` | `/v3/contents/generations/tasks` |
| MiniMax H3 Max 图生视频 | `/queue/minimax/h3-max/image-to-video` | `/queue/minimax/h3-max` |
| Seedance FAL Flash | `/queue/bytedance/seedance-2.5/flash/text-to-video` | `/queue/bytedance/seedance-2.5` |
| OpenAI 风格视频（官方标记已弃用，供已有工作流兼容） | `/v1/videos` | `/v1/videos` |
| 通义万相 DashScope | `/dashscope/api/v1/services/aigc/video-generation/video-synthesis` | `/dashscope/api/v1/tasks` |

例如，将 Submit 的 `operation` 设为 `/queue/minimax/h3-max/text-to-video`，`request_json` 填为以下内容。

```json
{
  "prompt": "A small paper boat floats across a quiet pond.",
  "duration": 5,
  "resolution": "480P",
  "aspect_ratio": "16:9",
  "prompt_expansion_mode": "disabled"
}
```

原始提交还包括文档公布的 Seedance FAL 文生、图生、参考和 2.5 草稿转正，Veo、Vidu、Kling、Wan、Magi、Berry，以及 `/v1/videos` 和 Remix。Remix 所引用的任务 ID 放入 `source_task_id`。支持结果源格式的路由可勾选 `origin_format`，支持队列回调的路由可填 `fal_webhook`。[视频 API 文档](https://docs.modelink.ai/api/video-openai-style) · [Seedance 草稿转正](https://docs.modelink.ai/models-capabilities/seedance-draft) · [队列回调](https://docs.modelink.ai/api-endpoints/fal-webhook)

- **查看状态**。将同一组任务编号和家族输入 **Qiniu Video Task Status**，执行后返回当前状态和原始状态 JSON。
- **恢复生成结果**。生成节点提交后会在 ComfyUI 服务日志中记录 `task_id` 和 `task_family`。如等待超时、应用重启或手动中断，将这两个值复制到独立的 **Qiniu Video Result** 并运行。恢复节点只查询已有任务，已经完成的任务可以直接取回视频。
- **等待时限**。`poll_interval` 默认 5 秒，`timeout` 默认 1800 秒。中断本地轮询后，云端任务可能继续生成。重复运行生成或提交节点可能创建新任务。
- **多成片结果**。Berry 的任务查询返回 `output.video_url` 地址数组。OpenAI 风格视频使用带鉴权的 `GET /v1/videos/{id}` 获取 `task_result.videos`。在 **Qiniu Video Result** 中设置 `result_index` 可以按原顺序选择第几段成片，编号从 0 开始。节点从所选地址下载视频并保留完整原始响应。[Berry 视频 API](https://docs.modelink.ai/api/video-berry)
