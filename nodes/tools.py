"""Modelink inference inputs and supporting tools with their public wire formats."""

import json
import re
import time
from urllib.parse import quote, urlsplit

from urllib3.util import Timeout

from ..qiniu_maas.client import QiniuClient
from ..qiniu_maas.options import parse_object


_URL = ("STRING", {"default": "", "dynamicPrompts": False})
_OPTIONS = ("STRING", {"default": "{}", "multiline": True, "dynamicPrompts": False})
_SEARCH_ROUTES = ("/v1/tools/search", "/v1/search/web")


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _url(value):
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None:
        raise ValueError("Enter an HTTP(S) source URL without embedded credentials.")
    return value


def _post(path, body):
    with QiniuClient.from_env().request("POST", path, json=body) as response:
        value = response.json()
    if not isinstance(value, dict):
        raise ValueError("Expected a Modelink JSON response object.")
    return value


class QiniuImageOCR:
    CATEGORY = "Qiniu Cloud/Image"
    FUNCTION = "recognize"
    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("text", "response_json")
    DESCRIPTION = "Recognize text from an accessible image URL using Qiniu OCR."

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"image_url": _URL}}

    def recognize(self, image_url):
        value = _post("/v1/images/ocr", {"model": "ocr", "url": _url(image_url)})
        return value["text"], _json(value)


class QiniuGeminiFileImport:
    CATEGORY = "Qiniu Cloud/Files"
    FUNCTION = "submit"
    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("file_id", "status", "response_json")
    DESCRIPTION = "Import a public source URL for Gemini file understanding."

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"model": ("STRING", {"default": "gemini-3.1-pro-preview"}), "source_url": _URL},
            "optional": {"expires_in": ("INT", {"default": 172800, "min": 3600, "max": 2592000})},
        }

    def submit(self, model, source_url, expires_in=172800):
        if not 3600 <= expires_in <= 2592000:
            raise ValueError("expires_in must be between 3600 and 2592000 seconds.")
        value = _post("/v1/files", {"model": model, "source_url": _url(source_url), "expires_in": expires_in})
        return value["id"], value["status"], _json(value)


class QiniuGeminiFileStatus:
    CATEGORY = "Qiniu Cloud/Files"
    FUNCTION = "status"
    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("file_id", "status", "response_json")
    DESCRIPTION = "Check an existing Gemini file or wait until its qfile reference is ready to use."

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"file_id": ("STRING", {"default": ""})},
            "optional": {"wait_until_ready": ("BOOLEAN", {"default": True}),
                         "timeout_seconds": ("INT", {"default": 600, "min": 1, "max": 86400})},
        }

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float("nan")

    def status(self, file_id, wait_until_ready=True, timeout_seconds=600):
        from comfy.model_management import throw_exception_if_processing_interrupted

        if not isinstance(file_id, str) or not re.fullmatch(r"qfile-[\w.@:-]+", file_id):
            raise ValueError("Connect a valid qfile ID from Qiniu Gemini File Import.")
        if timeout_seconds < 1:
            raise ValueError("File polling timeout must be positive.")
        client = QiniuClient.from_env()
        path = "/v1/files/" + quote(file_id, safe="")
        deadline = time.monotonic() + timeout_seconds
        while True:
            throw_exception_if_processing_interrupted()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Gemini file {file_id} is still processing. Check its status again.")
            bound = Timeout(total=remaining, connect=min(15, remaining), read=min(60, remaining))
            with client.request("GET", path, timeout=bound) as response:
                value = response.json()
            state = value["status"]
            if not wait_until_ready or state == "ready":
                return value["id"], state, _json(value)
            if state not in ("pending", "uploading"):
                reason = (value.get("error") or {}).get("code") or state
                raise RuntimeError(f"Gemini file {file_id} cannot be used: {reason}.")
            time.sleep(max(0, min(2, deadline - time.monotonic())))


class QiniuWebSearch:
    CATEGORY = "Qiniu Cloud/Tools"
    FUNCTION = "search"
    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("results_json", "response_json")
    DESCRIPTION = "Search the web using DeepSeek Search or the Modelink web search API."

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"query": ("STRING", {"default": "", "multiline": True, "dynamicPrompts": False})},
            "optional": {"endpoint": (list(_SEARCH_ROUTES),), "options_json": _OPTIONS},
        }

    def search(self, query, endpoint=_SEARCH_ROUTES[0], options_json="{}"):
        if endpoint not in _SEARCH_ROUTES:
            raise ValueError("Unknown search endpoint.")
        value = _post(endpoint, {"query": query, **parse_object(options_json, "options_json")})
        if endpoint == "/v1/search/web":
            if value.get("success") is not True:
                raise RuntimeError("Modelink web search returned an unsuccessful result.")
            results = (value.get("data") or {}).get("results") or []
        else:
            results = value["results"]
        return _json(results), _json(value)


class QiniuWebFetch:
    CATEGORY = "Qiniu Cloud/Tools"
    FUNCTION = "fetch"
    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("markdown", "title", "response_json")
    DESCRIPTION = "Fetch the Markdown body of a public web page with DeepSeek Fetch."

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"url": _URL}}

    def fetch(self, url):
        value = _post("/v1/tools/fetch", {"url": _url(url)})
        return value["content"], value["title"], _json(value)


class QiniuAudioURLTranscription:
    CATEGORY = "Qiniu Cloud/Audio"
    FUNCTION = "transcribe"
    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("text", "request_id", "response_json")
    DESCRIPTION = "Transcribe a hosted audio file using the Qiniu URL-based speech recognition API."

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"audio_url": _URL, "audio_format": (["wav", "mp3", "ogg", "raw"],)},
                "optional": {"model": ("STRING", {"default": "asr"}), "options_json": _OPTIONS}}

    def transcribe(self, audio_url, audio_format, model="asr", options_json="{}"):
        body = parse_object(options_json, "options_json")
        body.setdefault("model", model)
        body["audio"] = {"url": audio_url, "format": audio_format, **parse_object(body.get("audio"), "audio")}
        body["audio"]["url"] = _url(body["audio"]["url"])
        body.setdefault("request", {"model_name": "bigmodel"})
        value = _post("/v1/voice/asr", body)
        data = value["data"]
        # The gateway returns the native result object, or plain text for a non-JSON upstream response.
        if isinstance(data, str):
            text = data
        else:
            text = data["result"]["text"]
        return text, value["reqid"], _json(value)


NODE_CLASS_MAPPINGS = {cls.__name__: cls for cls in (
    QiniuImageOCR, QiniuGeminiFileImport, QiniuGeminiFileStatus,
    QiniuWebSearch, QiniuWebFetch, QiniuAudioURLTranscription,
)}
NODE_DISPLAY_NAME_MAPPINGS = {
    "QiniuImageOCR": "Qiniu Image OCR",
    "QiniuGeminiFileImport": "Qiniu Gemini File Import",
    "QiniuGeminiFileStatus": "Qiniu Gemini File Status",
    "QiniuWebSearch": "Qiniu Web Search",
    "QiniuWebFetch": "Qiniu Web Fetch",
    "QiniuAudioURLTranscription": "Qiniu Audio URL Transcription",
}
