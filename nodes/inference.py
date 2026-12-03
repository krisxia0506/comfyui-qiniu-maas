"""Structured decisions using native MaaS request bodies."""
import json

from ..qiniu_maas.client import QiniuClient
from ..qiniu_maas.options import parse_object


class QiniuDecision:
    CATEGORY = "Qiniu Cloud/Text"
    FUNCTION = "decide"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("response_json",)
    DESCRIPTION = "Evaluate structured decisions using a native request containing input/state and tasks/questions."

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"endpoint": (["/v1/decisions", "/v1/systemone"],),
                             "request_json": ("STRING", {"multiline": True, "default": "{}", "dynamicPrompts": False})}}

    def decide(self, endpoint, request_json):
        if endpoint not in self.INPUT_TYPES()["required"]["endpoint"][0]:
            raise ValueError("Unknown decision endpoint")
        with QiniuClient.from_env().request("POST", endpoint, json=parse_object(request_json, "request_json")) as response:
            return (json.dumps(response.json(), ensure_ascii=False),)
