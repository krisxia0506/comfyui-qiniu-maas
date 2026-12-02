import json
import sys
from types import SimpleNamespace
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


@pytest.fixture
def clock(monkeypatch):
    fake = SimpleNamespace(value=0)
    monkeypatch.setattr(tools, "time", SimpleNamespace(monotonic=lambda: fake.value,
                        sleep=lambda delay: setattr(fake, "value", fake.value + delay)))
    monkeypatch.setitem(sys.modules, "comfy.model_management", SimpleNamespace(
        throw_exception_if_processing_interrupted=lambda: None))
    return fake


def test_ocr_uses_url_and_fixed_ocr_model(client):
    value = {"id": "ocr-test", "text": "七牛图片"}
    client.request.return_value = reply(value)
    text, raw = tools.QiniuImageOCR().recognize("https://media.example/image.png")
    client.request.assert_called_once_with("POST", "/v1/images/ocr", json={"model": "ocr", "url": "https://media.example/image.png"})
    assert text == "七牛图片" and json.loads(raw) == value
    with pytest.raises(ValueError, match="HTTP"):
        tools.QiniuImageOCR().recognize("data:image/png;base64,aaa")
    assert client.request.call_count == 1


def test_file_import_all_fields_then_wait_reuses_one_qfile_id(client, clock):
    file_id = "qfile-account-123456-abc123"
    pending = {"id": file_id, "object": "file", "status": "pending", "expires_at": 123}
    ready = {**pending, "status": "ready", "content_type": "video/mp4", "file_size": 123456}
    client.request.side_effect = [reply(pending), reply({**pending, "status": "uploading"}), reply(ready)]
    source = "https://media.example/movie.mp4?signature=abc%2B123"
    imported = tools.QiniuGeminiFileImport().submit("gemini-test", source, 3600)
    status = tools.QiniuGeminiFileStatus().status(imported[0], timeout_seconds=10)
    assert imported[:2] == (file_id, "pending") and json.loads(imported[2]) == pending
    assert status[:2] == (file_id, "ready") and json.loads(status[2]) == ready
    calls = client.request.call_args_list
    assert calls[0].args == ("POST", "/v1/files")
    assert calls[0].kwargs["json"] == {"model": "gemini-test", "source_url": source, "expires_in": 3600}
    assert [c.args for c in calls[1:]] == [("GET", "/v1/files/" + file_id)] * 2
    assert [c.kwargs["timeout"].total for c in calls[1:]] == [10, 8]


def test_file_pending_snapshot_failure_and_timeout_do_not_resubmit(client, clock):
    file_id = "qfile-test"
    pending = {"id": file_id, "status": "pending"}
    failed = {"id": file_id, "status": "failed", "error": {"code": "file_adapter_sync_failed"}}
    node = tools.QiniuGeminiFileStatus()
    client.request.return_value = reply(pending)
    assert node.status(file_id, wait_until_ready=False)[1] == "pending"
    with pytest.raises(TimeoutError, match=file_id):
        node.status(file_id, timeout_seconds=1)
    client.request.return_value = reply(failed)
    assert json.loads(node.status(file_id, wait_until_ready=False)[2]) == failed
    with pytest.raises(RuntimeError, match="file_adapter_sync_failed"):
        node.status(file_id)
    with pytest.raises(ValueError, match="qfile"):
        node.status("qfile-../other")
    with pytest.raises(ValueError, match="expires_in"):
        tools.QiniuGeminiFileImport().submit("model", "https://media.example/a", 120)
    assert all(c.args[0] == "GET" for c in client.request.call_args_list)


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


@pytest.mark.parametrize("data", [{"result": {"text": "转写", "utterances": []}, "audio_info": {"duration": 25}}, "转写"])
def test_audio_url_asr_envelope_and_structured_parameters(client, data):
    value = {"reqid": "asr-test", "operation": "asr", "data": data}
    client.request.return_value = reply(value)
    opts = {"audio": {"codec": "opus", "rate": "16000"}, "request": {"model_name": "bigmodel", "show_utterances": True}}
    text, reqid, raw = tools.QiniuAudioURLTranscription().transcribe("https://media.example/speech.ogg", "ogg",
                                                                   options_json=json.dumps(opts))
    client.request.assert_called_once_with("POST", "/v1/voice/asr", json={
        "model": "asr", "audio": {"url": "https://media.example/speech.ogg", "format": "ogg", "codec": "opus", "rate": "16000"},
        "request": opts["request"]})
    assert text == "转写" and reqid == "asr-test" and json.loads(raw) == value
