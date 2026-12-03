# Qiniu Cloud MaaS for ComfyUI

在 ComfyUI 画布中直接调用七牛云 MaaS。可以把模型生成的分镜提示词接给生图节点，把图片接给 Seedance 做成视频，或把视频接给 ComfyUI 的 **Save Video**。推理由七牛云执行，插件支持 CPU 模式。

## 安装

在 ComfyUI 的安装目录执行以下命令，使用运行 ComfyUI 的同一个 Python 环境。

```sh
git clone https://github.com/krisxia0506/comfyui-qiniu-maas.git custom_nodes/comfyui-qiniu-maas
python -m pip install -r custom_nodes/comfyui-qiniu-maas/requirements.txt
```

首次开发版对应本仓库的 [接入 PR](https://github.com/krisxia0506/comfyui-qiniu-maas/pull/1)。如默认分支尚未包含节点，在克隆后执行 `git -C custom_nodes/comfyui-qiniu-maas switch feat/qiniu-maas-nodes`，再安装依赖。

在启动 ComfyUI 的终端或服务中设置 `QINIU_API_KEY`，重启 ComfyUI。工作流只保存模型与生成参数。服务进程持有的密钥用于该实例用户发起的调用。

| 服务端环境变量 | 用途 |
| --- | --- |
| `QINIU_API_KEY` | 七牛云 MaaS API Key |
| `QINIU_BASE_URL` | 默认 `https://api.qnaigc.com`；海外接入点为 `https://api.modelink.ai`。填写完整 HTTPS 域名，路径由各节点选择。|

不同区域的可用模型和协议有所区别。用 **Qiniu List Models** 选 `/v2/market/models` 查询当前入口的模型广场，或用 Bypass 模型列表查看文本模型。模型目录中包含历史型号，选型时请检查 `retirement_at` 和供应商可用状态。[七牛接入说明](https://docs.modelink.ai/quickstart/overview)

## 使用节点

双击画布，搜索 `Qiniu`、`Seedance` 或 `MiniMax`。节点库中按 `Qiniu Cloud` 下的模态分组。切换 ComfyUI 界面语言为简体中文可查看中文节点名和端口名。

| 菜单 | 常用节点和接线 |
| --- | --- |
| Text | **Qiniu Chat Completions**、**Qiniu Anthropic Messages**、**Qiniu OpenAI Responses** 使用各自的 Bypass 协议；接 **Preview as Text** 查看回答。另有 Gemini Generate Content 和结构化决策。 |
| Image | **Qiniu OpenAI Image Generation** 生成图片；把 `images` 接到 **Qiniu OpenAI Image Edit** 的 `image`，再接 **Preview Image**。也可使用 Seedream、Gemini 或 FAL 图像任务队列。 |
| Video | **Qiniu Seedance** 和 **Qiniu MiniMax** 各有文生视频、首尾帧和参考素材三个节点。选择家族内的具体模型，输出 `VIDEO` 接 **Save Video**。 |
| Tools | **Qiniu Web Search** 检索资料，**Qiniu Web Fetch** 获取网页正文，可将结果接入文本节点。 |
| Models | **Qiniu List Models** 查询接入点可见的模型 ID。 |

画布上可直接调整常用参数。各协议的 `request_json` 或 `options_json` 接受原生字段，支持嵌套数组、工具定义、多轮上下文和模型新增的选项。字段覆盖顺序、请求头和返回值见各模态文档。MiniMax 视频的输入素材需要供应商可读取的 HTTP(S) 地址。Seedance 原生首尾帧节点可直接连接本地 `IMAGE`。

## 示例工作流

在 ComfyUI 的模板库中搜索 `qiniu-suite`，或将下表中的 JSON 下载后拖入画布。七个工作流可独立运行，覆盖全部 23 个七牛节点。点击运行会使用服务端密钥对应账号的额度。无需事先上传素材，MiniMax 示例使用供应商可读取的公开图片。

| 工作流 | 七牛节点 | 运行后可查看的结果 |
| --- | ---: | --- |
| [月相科普分镜与成片](example_workflows/qiniu-suite-text-storyboard.json) | 5 | GPT-6.2 Astra 核对 NASA 资料、整理提纲并编写两镜分镜。Seedance 2.5 标准版按分镜生成 8 秒、1080p 的横屏有声 MP4。 |
| [原生文本协议联调](example_workflows/qiniu-suite-text-protocols.json) | 8 | 分别检查 Chat、Gemini、Anthropic、Responses、Jev、网页工具与模型目录，在文本预览中查看结果。 |
| [商品主图与改色](example_workflows/qiniu-suite-image-product.json) | 3 | OpenAI 生成杯子主图并改色，Gemini 将它放入咖啡馆场景，分别保存三张图。 |
| [翠鸟插画与封面](example_workflows/qiniu-suite-image-editorial.json) | 3 | FAL 提交任务，结果节点取回插画，Seedream 依据插画重排封面。分别保存两张图。 |
| [Seedance 三种生成方式](example_workflows/qiniu-suite-video-seedance.json) | 3 | 文字生成视频，从成片提取首尾帧，再做首尾帧和参考图生成，共保存三段视频。 |
| [MiniMax 三种生成方式](example_workflows/qiniu-suite-video-minimax.json) | 3 | 使用 MiniMax H3 运行文本、首尾帧和参考素材三种输入，各保存一段视频。 |
| [视频任务提交、查询与取回](example_workflows/qiniu-suite-video-tasks.json) | 3 | 一次提交，将同一任务编号接到状态查询和结果节点，预览状态并保存一段视频。 |

首次使用时也可从单一操作开始。[文本对话](example_workflows/qiniu-text-chat.json) · [图像生成与编辑](example_workflows/qiniu-image-generate-and-edit.json) · [Seedance 文生视频](example_workflows/qiniu-seedance-mini-text-to-video.json) · [MiniMax 文生视频](example_workflows/qiniu-minimax-h3-text-to-video.json)

![ComfyUI 运行商品工作流后的画布，三个保存节点依次显示蓝釉杯、改色后的杯子和咖啡馆场景图](docs/images/suite-product.png)

## 接口与开发

覆盖表记录各路由的参数入口、模型限制、验证方式和已知差异。[接口覆盖](docs/coverage.md) · [文本](docs/text.md) · [图像](docs/image.md) · [视频](docs/video.md) · [网页工具](docs/tools.md)

`nodes/` 定义画布接口，`qiniu_maas/` 维护传输、媒体转换以及供应商响应解析，`locales/zh/` 提供中文翻译。开发环境使用 `python -m pytest -q` 运行离线测试；测试使用模拟网关和真实媒体张量，无需 API Key。
