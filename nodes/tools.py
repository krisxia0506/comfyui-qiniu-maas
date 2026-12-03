"""Web search and page extraction using the Modelink APIs."""

import json
from urllib.parse import urlsplit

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


NODE_CLASS_MAPPINGS = {
    "QiniuWebSearch": QiniuWebSearch,
    "QiniuWebFetch": QiniuWebFetch,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "QiniuWebSearch": "Qiniu Web Search",
    "QiniuWebFetch": "Qiniu Web Fetch",
}
