import json
import math
from unittest.mock import Mock

import pytest
import requests

from qiniu_comfy.nodes import batch


def reply(value):
    response = requests.Response()
    response.status_code = 200
    response._content = json.dumps(value, ensure_ascii=False).encode("utf-8")
    response._content_consumed = True
    return response


@pytest.fixture
def client(monkeypatch):
    fake = Mock(base_url="https://api.qnaigc.com")
    monkeypatch.setattr(batch.QiniuClient, "from_env", lambda: fake)
    return fake


def test_submit_preserves_signed_url_unicode_and_native_overrides(client):
    native = {"name": "批量摘要", "model": "deepseek-v3", "description": "离线运行",
              "input_files_url": "https://media.example/inputs?token=a%2Bb%2F2%3D",
              "additional_options": {"enabled": False}}
    submitted = {"id": "bat-123456789-42", "additional_info": {"accepted": True}}
    client.request.return_value = reply(submitted)
    task_id, raw = batch.QiniuBatchSubmit().submit("sample", "gemini-2.5-pro", "", request_json=json.dumps(native))
    client.request.assert_called_once_with("POST", "/v1/batchjob/inference", json=native)
    assert task_id == submitted["id"] and json.loads(raw) == submitted


@pytest.mark.parametrize("args", [
    ("", "model", "https://media.example/input.jsonl"), ("name", "", "https://media.example/input.jsonl"),
    ("name", "model", ""), ("name", "model", "file:///tmp/input.jsonl"),
    ("name", "model", "http://localhost:8000/data"), ("name", "model", "http://127.0.0.1/file"),
    ("name", "model", "https://user:password@example.com/file"),
])
def test_invalid_batch_inputs_never_create_a_job(client, args):
    with pytest.raises(ValueError):
        batch.QiniuBatchSubmit().submit(*args)
    client.request.assert_not_called()


def test_missing_submission_id_does_not_retry(client):
    client.request.return_value = reply({})
    with pytest.raises(RuntimeError, match="Batch List"):
        batch.QiniuBatchSubmit().submit("Task", "gemini-2.5-pro", "https://media.example/input")
    assert client.request.call_count == 1


@pytest.mark.parametrize(("state", "url"), [
    ("SyncingInputFile", ""), ("Failed", ""), ("Completed", "https://download.example/out.jsonl?e=1&token=a%2B2x"),
])
def test_status_passes_through_all_states_progress_and_signed_result(client, state, url):
    task_id = "bat-123456-example@company.com"
    value = {"id": task_id, "status": state, "status_message": "状态说明", "output_files_url": url,
             "request_progress": {"total_request_counts": 10, "completed_request_counts": 7, "failed_request_counts": 0}}
    client.request.return_value = reply(value)
    status, message, output, raw = batch.QiniuBatchStatus().status(task_id)
    client.request.assert_called_once_with("GET", "/v1/batchjob/inference/bat-123456-example%40company.com")
    assert (status, message, output, json.loads(raw)) == (state, "状态说明", url, value)
    assert math.isnan(batch.QiniuBatchStatus.IS_CHANGED())


@pytest.mark.parametrize("jobs", [[], [{"id": "bat-1", "output_files_url": "", "status": "Running"}]])
def test_list_is_a_bare_array_with_server_pagination(client, jobs):
    client.request.return_value = reply(jobs)
    ids, raw = batch.QiniuBatchList().list_jobs(2, 10)
    client.request.assert_called_once_with("GET", "/v1/batchjob/inferences", params={"page": 2, "page_size": 10})
    assert json.loads(ids) == [job["id"] for job in jobs] and json.loads(raw) == jobs
    assert math.isnan(batch.QiniuBatchList.IS_CHANGED())


def test_invalid_status_id_pagination_and_overseas_origin(client):
    with pytest.raises(ValueError, match="bat-"):
        batch.QiniuBatchStatus().status("bat-../unexpected")
    for page, size in ((0, 10), (1, 0), (1, 101)):
        with pytest.raises(ValueError, match="page"):
            batch.QiniuBatchList().list_jobs(page, size)
    client.base_url = "https://api.modelink.ai"
    with pytest.raises(ValueError, match="mainland"):
        batch.QiniuBatchSubmit().submit("Task", "deepseek-v3", "https://media.example/input")
    with pytest.raises(ValueError, match="mainland"):
        batch.QiniuBatchStatus().status("bat-x")
    with pytest.raises(ValueError, match="mainland"):
        batch.QiniuBatchList().list_jobs()
    client.request.assert_not_called()
