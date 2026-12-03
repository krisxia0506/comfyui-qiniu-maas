# 网页搜索与抓取

| ComfyUI 节点 | 接口 | 工作流输出 |
| --- | --- | --- |
| Qiniu Web Search | `POST /v1/tools/search`、`POST /v1/search/web` | 搜索结果数组、完整响应 |
| Qiniu Web Fetch | `POST /v1/tools/fetch` | Markdown 正文、页面标题、完整响应 |

**Qiniu Web Search** 默认调用 DeepSeek Search。`query` 可以使用 `site:`、`lang:`、`after:` 等语法，`options_json` 可传 `count`、`need_content`、`ori_question` 和 `localization`。无匹配结果时 `results_json` 输出 `[]`。选择旧搜索接口 `/v1/search/web` 时，使用该协议的 `max_results`、`search_type`、`time_filter` 和 `site_filter`。两种协议均保留原生响应。[Modelink 搜索 API](https://docs.modelink.ai/api/deepseek-search)

**Qiniu Web Fetch** 调用 DeepSeek Fetch 提取单个 HTTP(S) 网页，将 `markdown` 输出接入摘要或翻译节点。目标网页需允许服务端读取。搜索与抓取的计费条件见服务方说明。[DeepSeek 搜索与抓取](https://docs.modelink.ai/models-capabilities/model-deepseek-search)
