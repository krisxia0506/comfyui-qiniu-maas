from urllib.parse import quote

from ..qiniu_maas.client import QiniuClient
from ..qiniu_maas.options import parse_object
from ..qiniu_maas.text import read_text_response
from ..qiniu_maas.text_input import prompt_content


CHAT_PATHS = (
    "/bypass/openai/v1/chat/completions",
    "/bypass/openai/v1beta/chat/completions",
)
MESSAGES_PATH = "/bypass/anthropic/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
VERSIONS = ("v1", "v1beta")


def _user_messages(content, system=""):
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    if content:
        messages.append({"role": "user", "content": content})
    return messages


def _choose(value, choices):
    if value not in choices:
        raise ValueError(f"Choose one of {', '.join(choices)}")
    return value


def _post(protocol, path, body, stream, *, headers=None, params=None):
    if not isinstance(stream, bool):
        raise ValueError("stream must be a JSON boolean")
    response = QiniuClient.from_env().request(
        "POST", path, json=body, headers=headers, params=params, stream=stream
    )
    return read_text_response(protocol, response, stream)


class _TextNode:
    CATEGORY = "Qiniu Cloud/Text"
    FUNCTION = "generate"
    RETURN_TYPES = ("STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("text", "response_json", "response_id", "request_id")
    DEFAULT_MODEL = ""

    @classmethod
    def protocol_inputs(cls):
        return {}

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "model": ("STRING", {"default": cls.DEFAULT_MODEL, "tooltip": "MaaS model ID"}),
                "prompt": ("STRING", {"default": "", "multiline": True, "dynamicPrompts": False}),
            },
            "optional": {
                **cls.protocol_inputs(),
                "image": ("IMAGE", {"tooltip": "Optional image batch to include in the user turn"}),
                "system_prompt": ("STRING", {"default": "", "multiline": True, "dynamicPrompts": False}),
                "stream": ("BOOLEAN", {"default": False}),
                "request_json": ("STRING", {
                    "default": "{}", "multiline": True, "dynamicPrompts": False,
                    "tooltip": "Native JSON request fields. Each supplied field replaces the corresponding widget value.",
                }),
            },
        }


class QiniuChat(_TextNode):
    DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash"

    @classmethod
    def protocol_inputs(cls):
        return {"endpoint": (list(CHAT_PATHS),)}

    def generate(self, model, prompt, endpoint=CHAT_PATHS[0], system_prompt="", stream=False, request_json="{}", image=None):
        body = {"model": model, "stream": stream, **parse_object(request_json, "request_json")}
        if "messages" not in body:
            body["messages"] = _user_messages(prompt_content("chat", prompt, image), system_prompt)
        return _post("chat", _choose(endpoint, CHAT_PATHS), body, body["stream"])


class QiniuMessages(_TextNode):
    DEFAULT_MODEL = "claude-sonnet-4-6"

    @classmethod
    def protocol_inputs(cls):
        return {
            "anthropic_version": ("STRING", {"default": ANTHROPIC_VERSION, "tooltip": "Anthropic API version header"}),
            "max_tokens": ("INT", {"default": 1024, "min": 1, "max": 2147483647}),
            "anthropic_beta": ("STRING", {"default": "", "tooltip": "Comma-separated anthropic-beta values"}),
        }

    def generate(self, model, prompt, anthropic_version=ANTHROPIC_VERSION, max_tokens=1024, anthropic_beta="",
                 system_prompt="", stream=False, request_json="{}", image=None):
        body = {"model": model, "max_tokens": max_tokens, "stream": stream, **parse_object(request_json, "request_json")}
        if "messages" not in body:
            body["messages"] = _user_messages(prompt_content("messages", prompt, image))
        if system_prompt:
            body.setdefault("system", system_prompt)
        version = anthropic_version.strip()
        # Workflows from the preview used this widget position for an endpoint selector.
        if version in (MESSAGES_PATH, "/v1/messages"):
            version = ANTHROPIC_VERSION
        headers = {"anthropic-version": version or ANTHROPIC_VERSION}
        if anthropic_beta.strip():
            headers["anthropic-beta"] = anthropic_beta.strip()
        return _post("messages", MESSAGES_PATH, body, body["stream"], headers=headers)


class QiniuResponses(_TextNode):
    DEFAULT_MODEL = "openai/gpt-5.4-nano"

    @classmethod
    def protocol_inputs(cls):
        return {"previous_response_id": ("STRING", {"default": ""})}

    def generate(self, model, prompt, previous_response_id="", system_prompt="", stream=False, request_json="{}", image=None):
        body = {"model": model, "stream": stream, **parse_object(request_json, "request_json")}
        if "input" not in body and (prompt or image is not None):
            content = prompt_content("responses", prompt, image)
            body["input"] = [{"role": "user", "content": content}] if image is not None else content
        if system_prompt:
            body.setdefault("instructions", system_prompt)
        if previous_response_id:
            body.setdefault("previous_response_id", previous_response_id)
        return _post("responses", "/bypass/openai/v1/responses", body, body["stream"])


class QiniuGeminiGenerateContent(_TextNode):
    DEFAULT_MODEL = "gemini-3.5-flash-lite"

    @classmethod
    def protocol_inputs(cls):
        return {"api_version": (list(VERSIONS),)}

    @classmethod
    def INPUT_TYPES(cls):
        inputs = super().INPUT_TYPES()
        inputs["optional"]["file_id"] = ("STRING", {
            "forceInput": True, "default": "", "tooltip": "Connect a ready file ID from Qiniu Gemini File Status",
        })
        return inputs

    def generate(self, model, prompt, api_version=VERSIONS[0], system_prompt="", stream=False,
                 request_json="{}", image=None, file_id=""):
        model_id = model.strip().removeprefix("models/")
        if any(segment in ("", ".", "..") for segment in model_id.split("/")) or any(c in model_id for c in "?#%\\"):
            raise ValueError("Enter a MaaS Gemini model ID")
        version = _choose(api_version, VERSIONS)
        action = "streamGenerateContent" if stream else "generateContent"
        path = f"/bypass/vertex/{version}/models/{quote(model_id, safe='/:')}:{action}"
        body = parse_object(request_json, "request_json")
        if "contents" not in body:
            parts = prompt_content("vertex", prompt, image)
            if file_id.strip():
                if not prompt and image is None:
                    parts = []
                parts.append({"fileData": {"fileUri": file_id.strip()}})
            body["contents"] = [{"role": "user", "parts": parts}]
        if system_prompt:
            body.setdefault("systemInstruction", {"parts": [{"text": system_prompt}]})
        return _post("vertex", path, body, stream, params={"alt": "sse"} if stream else None)


class QiniuGeminiInteractions(_TextNode):
    DEFAULT_MODEL = "gemini-3.5-flash"

    @classmethod
    def protocol_inputs(cls):
        return {
            "api_version": (list(VERSIONS),),
            "api_revision": ("STRING", {"default": "", "tooltip": "Optional Google Interactions Api-Revision header"}),
            "previous_interaction_id": ("STRING", {"default": ""}),
        }

    def generate(self, model, prompt, api_version=VERSIONS[0], previous_interaction_id="",
                 system_prompt="", stream=False, request_json="{}", image=None, api_revision=""):
        version = _choose(api_version, VERSIONS)
        body = {"model": model, "stream": stream, **parse_object(request_json, "request_json")}
        if "input" not in body:
            body["input"] = prompt_content("interactions", prompt, image)
        if system_prompt:
            body.setdefault("system_instruction", system_prompt)
        if previous_interaction_id:
            body.setdefault("previous_interaction_id", previous_interaction_id)
        headers = {"Api-Revision": api_revision.strip()} if api_revision.strip() else None
        return _post("interactions", f"/bypass/gemini/{version}/interactions", body, body["stream"], headers=headers)


NODE_CLASS_MAPPINGS = {
    cls.__name__: cls for cls in (
        QiniuChat, QiniuMessages, QiniuResponses, QiniuGeminiGenerateContent, QiniuGeminiInteractions
    )
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "QiniuChat": "Qiniu Chat Completions",
    "QiniuMessages": "Qiniu Anthropic Messages",
    "QiniuResponses": "Qiniu OpenAI Responses",
    "QiniuGeminiGenerateContent": "Qiniu Gemini Generate Content",
    "QiniuGeminiInteractions": "Qiniu Gemini Interactions",
}
