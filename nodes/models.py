import json

from ..qiniu_maas.client import QiniuClient
from ..qiniu_maas.options import parse_object


class QiniuModels:
    CATEGORY = "Qiniu Cloud/Models"
    DESCRIPTION = "List model IDs available through the selected Qiniu API."
    FUNCTION = "list_models"
    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("model_ids", "response_json")

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"endpoint": (["/v1/models", "/v2/market/models", "/bypass/openai/v1/models",
                                       "/bypass/anthropic/v1/models"],)},
            "optional": {"query_json": ("STRING", {"default": "{}", "multiline": True,
                          "tooltip": "Query parameters, e.g. limit and after_id on the Anthropic endpoint."})},
        }

    def list_models(self, endpoint, query_json="{}"):
        if endpoint not in self.INPUT_TYPES()["required"]["endpoint"][0]:
            raise ValueError("Unknown model-list endpoint")
        with QiniuClient.from_env().request("GET", endpoint, params=parse_object(query_json, "query_json")) as response:
            data = response.json()
        ids = [item["id"] for item in data.get("data", []) if isinstance(item, dict) and "id" in item]
        return "\n".join(ids), json.dumps(data, ensure_ascii=False)
