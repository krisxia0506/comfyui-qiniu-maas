import json
from unittest.mock import Mock

import pytest
import requests

from qiniu_comfy.nodes import tools


def reply(value):
    response = requests.Response()
    response.status_code = 200
    response._content = json.dumps(value).encode()
    response._content_consumed = True
    return response


@pytest.fixture
def client(monkeypatch):
    fake = Mock()
    monkeypatch.setattr(tools.QiniuClient, "from_env", lambda: fake)
    return fake


def test_deepseek_search_keeps_empty_result_and_native_fields(client):
    opts = {"count": 5, "ori_question": "谁发布了新模型", "need_content": False, "localization": "203.0.113.10"}
    value = {"results": [], "request_id": "test"}
    client.request.return_value = reply(value)
    items, raw = tools.QiniuWebSearch().search("site:example.com 模型", options_json=json.dumps(opts))
    client.request.assert_called_once_with("POST", "/v1/tools/search", json={"query": "site:example.com 模型", **opts})
    assert json.loads(items) == [] and json.loads(raw) == value


def test_legacy_search_extracts_its_nested_results(client):
    opts = {"max_results": 3, "search_type": "image", "time_filter": "week", "site_filter": ["example.com"]}
    rows = [{"title": "Image", "image": {"url": "https://example.com/r.png", "width": "640", "height": "360"}}]
    value = {"success": True, "data": {"total": 1, "results": rows, "request_id": "test"}}
    client.request.return_value = reply(value)
    rows_json, raw = tools.QiniuWebSearch().search("cats", endpoint="/v1/search/web", options_json=json.dumps(opts))
    client.request.assert_called_once_with("POST", "/v1/search/web", json={"query": "cats", **opts})
    assert json.loads(rows_json) == rows and json.loads(raw) == value


def test_fetch_preserves_markdown_and_rejects_embedded_credentials(client):
    value = {"content": "## 内容\n\n正文", "title": "标题"}
    client.request.return_value = reply(value)
    md, title, raw = tools.QiniuWebFetch().fetch("https://example.com/article")
    client.request.assert_called_once_with("POST", "/v1/tools/fetch", json={"url": "https://example.com/article"})
    assert (md, title, json.loads(raw)) == (value["content"], value["title"], value)
    with pytest.raises(ValueError, match="credentials"):
        tools.QiniuWebFetch().fetch("https://user:pass@example.com/article")
