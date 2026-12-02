"""Submit and inspect Modelink's offline JSONL inference jobs."""

import ipaddress
import json
from urllib.parse import quote, urlsplit

from ..qiniu_maas.client import QiniuClient
from ..qiniu_maas.options import parse_object


_JOBS = "/v1/batchjob/inference"
_CATEGORY = "Qiniu Cloud/Batch"


def _request(method, path, **kwargs):
    client = QiniuClient.from_env()
    if urlsplit(client.base_url).hostname.rstrip(".") == "api.modelink.ai":
        raise ValueError("Batch inference is available on the mainland endpoint. Set QINIU_BASE_URL to https://api.qnaigc.com.")
    with client.request(method, path, **kwargs) as reply:
        raw = reply.content.decode("utf-8-sig")
    return json.loads(raw), raw


def _check_source_url(url):
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".").lower()
    if parts.scheme not in ("http", "https") or not host or parts.username is not None:
        raise ValueError("input_files_url must be a public HTTP(S) URL without embedded credentials.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if (address is not None and not address.is_global) or host == "localhost" or host.endswith((".localhost", ".local")):
        raise ValueError("input_files_url must be reachable from the public internet.")


class QiniuBatchSubmit:
    CATEGORY = _CATEGORY
    FUNCTION = "submit"
    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("batch_id", "response_json")
    DESCRIPTION = "Submit one public JSONL file for offline inference using the mainland Modelink endpoint."

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "name": ("STRING", {"default": ""}),
                "model": ("STRING", {"default": "gemini-2.5-pro"}),
                "input_files_url": ("STRING", {"default": "", "dynamicPrompts": False}),
            },
            "optional": {
                "description": ("STRING", {"default": "", "multiline": True, "dynamicPrompts": False}),
                "request_json": ("STRING", {"default": "{}", "multiline": True, "dynamicPrompts": False}),
            },
        }

    def submit(self, name, model, input_files_url, description="", request_json="{}"):
        body = {"name": name, "model": model, "input_files_url": input_files_url}
        if description:
            body["description"] = description
        body.update(parse_object(request_json, "request_json"))
        for key, maximum in (("name", 100), ("model", 100), ("input_files_url", 1000), ("description", 255)):
            value = body.get(key, "")
            if not isinstance(value, str) or len(value) > maximum or (key != "description" and not value.strip()):
                raise ValueError(f"Invalid batch {key}. Expected a string of at most {maximum} characters.")
        _check_source_url(body["input_files_url"])
        value, raw = _request("POST", _JOBS, json=body)
        if not isinstance(value, dict) or not isinstance(value.get("id"), str) or not value["id"]:
            raise RuntimeError("The batch submission returned no task ID. Check Qiniu Batch List before submitting again.")
        return value["id"], raw


class QiniuBatchStatus:
    CATEGORY = _CATEGORY
    FUNCTION = "status"
    RETURN_TYPES = ("STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("status", "status_message", "output_files_url", "response_json")
    DESCRIPTION = "Read the current batch status, progress, and signed result URL."

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"batch_id": ("STRING", {"default": ""})}}

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float("nan")

    def status(self, batch_id):
        if (not isinstance(batch_id, str) or not batch_id.startswith("bat-") or not batch_id[4:].strip()
                or not batch_id.isprintable() or "/" in batch_id or "\\" in batch_id):
            raise ValueError("Enter the bat- task ID returned by Qiniu Batch Submit.")
        value, raw = _request("GET", f"{_JOBS}/{quote(batch_id, safe='')}")
        return value["status"], value.get("status_message") or "", value.get("output_files_url") or "", raw


class QiniuBatchList:
    CATEGORY = _CATEGORY
    FUNCTION = "list_jobs"
    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("batch_ids_json", "response_json")
    DESCRIPTION = "Read one page of offline inference jobs belonging to the current account."

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "page": ("INT", {"default": 1, "min": 1, "max": 2147483647}),
            "page_size": ("INT", {"default": 100, "min": 1, "max": 100}),
        }}

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float("nan")

    def list_jobs(self, page=1, page_size=100):
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError("page must start at 1 and page_size must be between 1 and 100.")
        value, raw = _request("GET", "/v1/batchjob/inferences", params={"page": page, "page_size": page_size})
        if not isinstance(value, list):
            raise ValueError("Expected an array of batch jobs.")
        return json.dumps([item["id"] for item in value], ensure_ascii=False), raw


NODE_CLASS_MAPPINGS = {cls.__name__: cls for cls in (QiniuBatchSubmit, QiniuBatchStatus, QiniuBatchList)}
NODE_DISPLAY_NAME_MAPPINGS = {
    "QiniuBatchSubmit": "Qiniu Batch Submit",
    "QiniuBatchStatus": "Qiniu Batch Status",
    "QiniuBatchList": "Qiniu Batch List",
}
