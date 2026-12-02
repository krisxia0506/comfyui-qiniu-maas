# 批量推理

在 **Qiniu Cloud/Batch** 分类中，使用 **Qiniu Batch Submit** 提交一个公网 JSONL 文件，使用 **Qiniu Batch Status** 获取进度和结果地址。**Qiniu Batch List** 可按页查找同一账户下之前创建的任务。

批量推理目前使用中国大陆接入点 `https://api.qnaigc.com`，这也是插件的默认 `QINIU_BASE_URL`。如果配置了官方海外域名 `https://api.modelink.ai`，节点会在发送请求前提示切换。即使选择 Claude 或 Gemini 模型，批量任务仍走大陆接入点。请从控制台选择当前账号具备批量权限的模型。[Modelink 批量推理指南](https://docs.modelink.ai/api-endpoints/batch-inference)

## 准备输入

将每个请求写成 JSONL 中独立的一行，分配唯一的 `custom_id`。单个文件上限为 100 MB，七牛服务需要能直接通过公开 URL 读取，带查询参数的签名 URL 可以原样填写。下面这行国内模型的输入使用 `body` 包裹 OpenAI 风格消息。

```jsonl
{"custom_id":"summary-01","body":{"messages":[{"role":"user","content":"总结这段采访。"}],"max_tokens":256}}
```

Claude 或 Gemini 模型的每行输入使用 `request` 包裹原生请求。下面这行使用 Gemini 的 `contents` 与 `generationConfig`。

```jsonl
{"custom_id":"summary-01","request":{"contents":[{"role":"user","parts":[{"text":"总结这段采访。"}]}],"generationConfig":{"maxOutputTokens":256}}}
```

## 提交与获取结果

| 节点 | 输入和输出 |
| --- | --- |
| Qiniu Batch Submit | 填写 `name`、`model` 和 `input_files_url`。可选 `description` 和 `request_json`，原始 JSON 中的同名字段覆盖控件值。输出 `batch_id` 和完整响应。 |
| Qiniu Batch Status | 连接或填写已保存的 `batch_id`。每次执行查询一次，输出 `status`、`status_message`、`output_files_url` 和完整响应。进度在原始 JSON 的 `request_progress` 中。 |
| Qiniu Batch List | 填写 `page` 和 `page_size`。第一页为 1，每页默认 100，最大 100。输出该页的任务 ID 数组和完整任务数组，无记录时两者均为 `[]`。 |

任务可能经历输入文件同步、排队、运行和结果文件同步。`Completed` 时打开 `output_files_url` 获取 JSONL，用 `custom_id` 将每条结果与输入对应。下载地址带临时凭证，通常有效 7 天。`Failed` 时可从 `status_message` 查看原因。若提交响应因网络中断而丢失，可先执行 **Qiniu Batch List** 按名称和创建时间找回任务 ID，再执行状态查询。[批量推理 API](https://docs.modelink.ai/api/batch-inference)
