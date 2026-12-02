"""Public Qiniu Modelink image contracts exposed as ComfyUI nodes."""

import base64
import json
from urllib.parse import quote

from ..qiniu_maas.client import QiniuClient
from ..qiniu_maas.image_io import data_uri, encode_mask, encode_png, png_data_uri
from ..qiniu_maas.image_queue import LEGACY_IMAGE_TASKS, QUEUE_ROUTES, get_task_result
from ..qiniu_maas.image_response import check_error, image_outputs, read_response, response_request_id
from ..qiniu_maas.options import parse_object


OPENAI_BYPASS = "OpenAI Images Bypass"
OPENAI_COMPATIBLE = "OpenAI Images Compatible"
VERTEX_BYPASS = "Gemini Vertex Bypass"
CHAT_COMPATIBLE = "OpenAI Chat Bypass"
JSON_INPUT = ("STRING", {"default": "{}", "multiline": True})
PROMPT = ("STRING", {"default": "", "multiline": True})


class _ImageNode:
    CATEGORY = "Qiniu Cloud/Image"
    FUNCTION = "run"
    RETURN_TYPES = ("IMAGE", "STRING", "STRING", "MASK", "SVG", "STRING")
    RETURN_NAMES = ("images", "response_json", "urls_json", "alpha_masks", "svg", "request_id")
    OUTPUT_IS_LIST = (True, False, False, True, True, False)


def _openai_inputs():
    return {
        "required": {"model": ("STRING", {"default": "openai/gpt-image-2"}), "prompt": PROMPT},
        "optional": {
            "protocol": ([OPENAI_BYPASS, OPENAI_COMPATIBLE],),
            "size": ("STRING", {"default": ""}),
            "quality": (["model default", "auto", "low", "medium", "high", "xhigh", "max"],),
            "output_format": (["model default", "png", "jpeg", "webp", "gif", "svg"],),
            "n": ("INT", {"default": 1, "min": 1, "max": 16}),
            "stream": ("BOOLEAN", {"default": False}),
            "options_json": JSON_INPUT,
        },
    }


def _openai_body(model, prompt, size, quality, output_format, n, stream, options_json):
    body = {"model": model, "prompt": prompt}
    if size:
        body["size"] = size
    if quality != "model default":
        body["quality"] = quality
    if output_format != "model default":
        body["output_format"] = output_format
    if n != 1:
        body["n"] = n
    if stream:
        body["stream"] = True
    body.update(parse_object(options_json))
    return body


def _openai_path(protocol, action):
    roots = {OPENAI_BYPASS: "/bypass/openai/v1/images", OPENAI_COMPATIBLE: "/v1/images"}
    return f"{roots[protocol]}/{action}"


def _post_images(path, **kwargs):
    client = QiniuClient.from_env()
    with client.request("POST", path, **kwargs) as response:
        payload = read_response(response, kwargs.get("stream", False))
        request_id = response_request_id(response)
    if path.startswith("/v1/images/") and payload.get("task_id") and not payload.get("data"):
        task_id = payload["task_id"]
        try:
            return get_task_result(client, task_id, LEGACY_IMAGE_TASKS, 600, 3, submission=payload)
        except Exception as exc:
            raise RuntimeError(f"Image task {task_id} ({LEGACY_IMAGE_TASKS}): {exc}") from exc
    return image_outputs(client, payload, request_id=request_id)


class QiniuTextToImage(_ImageNode):
    DESCRIPTION = "Generate images with OpenAI Images Bypass or the compatible Modelink endpoint."

    @classmethod
    def INPUT_TYPES(cls):
        return _openai_inputs()

    def run(self, model, prompt, protocol=OPENAI_BYPASS, size="", quality="model default",
            output_format="model default", n=1, stream=False, options_json="{}"):
        body = _openai_body(model, prompt, size, quality, output_format, n, stream, options_json)
        return _post_images(_openai_path(protocol, "generations"), json=body, stream=bool(body.get("stream")))


class QiniuImageEdit(_ImageNode):
    DESCRIPTION = "Edit one image or a batch with native file uploads, masks, or JSON image references."

    @classmethod
    def INPUT_TYPES(cls):
        inputs = _openai_inputs()
        inputs["optional"]["output_format"] = (["model default", "png", "jpeg", "webp", "gif"],)
        inputs["optional"].update({
            "image": ("IMAGE",), "mask": ("MASK",), "markup": ("IMAGE",),
            "encoding": (["auto", "json", "multipart"],),
        })
        return inputs

    def run(self, model, prompt, protocol=OPENAI_BYPASS, size="", quality="model default",
            output_format="model default", n=1, stream=False, options_json="{}",
            image=None, mask=None, markup=None, encoding="auto"):
        body = _openai_body(model, prompt, size, quality, output_format, n, stream, options_json)
        path = _openai_path(protocol, "edits")
        stream = bool(body.get("stream"))
        if encoding not in ("auto", "json", "multipart"):
            raise ValueError("Unknown image edit encoding.")
        if (mask is not None or "mask" in body) and (markup is not None or "markup" in body):
            raise ValueError("OpenAI image edits accept one of mask and markup.")
        if image is None:
            if encoding == "multipart":
                raise ValueError("Connect a ComfyUI IMAGE to upload multipart files.")
            if mask is not None or markup is not None:
                raise ValueError("Connect an IMAGE alongside the MASK or markup input.")
            if not (body.get("image") or body.get("images")):
                raise ValueError("Connect an IMAGE or provide image references in options_json.")
            return _post_images(path, json=body, stream=stream)
        if "image" in body or "images" in body:
            raise ValueError("Choose either the connected IMAGE batch or JSON image references.")
        if (mask is not None and "mask" in body) or (markup is not None and "markup" in body):
            raise ValueError("A connected edit input and options_json supply the same field.")
        if image.ndim != 4 or image.shape[0] < 1:
            raise ValueError("Connect a nonempty IMAGE batch.")
        if markup is not None and markup.shape[0] != 1:
            raise ValueError("Connect a single markup image.")
        mask_bytes = encode_mask(mask, image.shape[1], image.shape[2]) if mask is not None else None
        if encoding == "auto":
            # OpenAI-native file uploads and the public compatible JSON edit contract differ.
            encoding = "json" if protocol == OPENAI_COMPATIBLE or "mask" in body or "markup" in body else "multipart"
        if encoding == "json":
            refs = [{"image_url": png_data_uri(image, i)} for i in range(image.shape[0])]
            body["images" if protocol == OPENAI_COMPATIBLE else "image"] = refs
            if mask_bytes is not None:
                uri = data_uri(mask_bytes)
                body["mask"] = uri if protocol == OPENAI_COMPATIBLE else {"image_url": uri}
            if markup is not None:
                body["markup"] = png_data_uri(markup, 0)
            return _post_images(path, json=body, stream=stream)
        if "mask" in body or "markup" in body:
            raise ValueError("Use JSON encoding for mask/markup references, or connect a file input.")
        field = "image" if image.shape[0] == 1 else "image[]"
        files = [(field, (f"image-{i + 1}.png", encode_png(image, i), "image/png")) for i in range(image.shape[0])]
        if mask_bytes is not None:
            files.append(("mask", ("mask.png", mask_bytes, "image/png")))
        if markup is not None:
            files.append(("markup", ("markup.png", encode_png(markup), "image/png")))
        fields = {k: v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) for k, v in body.items()}
        return _post_images(path, data=fields, files=files, stream=stream)


class QiniuGeminiImage(_ImageNode):
    DESCRIPTION = "Generate or edit a batch using Gemini GenerateContent or Chat Completions."

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"model": ("STRING", {"default": "gemini-3.1-flash-image-preview"}), "prompt": PROMPT},
            "optional": {
                "protocol": ([VERTEX_BYPASS, CHAT_COMPATIBLE],), "image": ("IMAGE",),
                "stream": ("BOOLEAN", {"default": False}), "options_json": JSON_INPUT,
            },
        }

    def run(self, model, prompt, protocol=VERTEX_BYPASS, image=None, stream=False, options_json="{}"):
        options = parse_object(options_json)
        if protocol == CHAT_COMPATIBLE:
            if image is not None and "messages" in options:
                raise ValueError("Choose a connected IMAGE batch or supply the complete messages array.")
            content = [{"type": "text", "text": prompt}]
            if image is not None:
                content.extend({"type": "image_url", "image_url": {"url": png_data_uri(image, i)}}
                               for i in range(image.shape[0]))
            body = {"model": model, "messages": [{"role": "user", "content": content}], "stream": stream, **options}
            return _post_images("/bypass/openai/v1/chat/completions", json=body, stream=bool(body.get("stream")))
        if protocol != VERTEX_BYPASS:
            raise ValueError("Unknown Gemini image protocol.")
        model = model.strip()
        if not model or any(piece in ("", ".", "..") for piece in model.split("/")):
            raise ValueError("Invalid Gemini image model ID.")
        if image is not None and "contents" in options:
            raise ValueError("Choose a connected IMAGE batch or supply the complete contents array.")
        parts = [{"text": prompt}] if prompt else []
        if image is not None:
            for i in range(image.shape[0]):
                data = base64.b64encode(encode_png(image, i)).decode("ascii")
                parts.append({"inlineData": {"mimeType": "image/png", "data": data}})
        body = {"contents": [{"role": "user", "parts": parts}], **options}
        config = body.setdefault("generationConfig", {})
        if not isinstance(config, dict):
            raise ValueError("generationConfig must be a JSON object.")
        config.setdefault("responseModalities", ["TEXT", "IMAGE"])
        method = "streamGenerateContent" if stream else "generateContent"
        path = f"/bypass/vertex/v1/models/{quote(model, safe='/:')}:{method}"
        return _post_images(path, json=body, stream=stream, params={"alt": "sse"} if stream else None)


class QiniuSeedreamImage(_ImageNode):
    DESCRIPTION = "Generate, edit, or decompose images with the Volcengine image generation API."

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"model": ("STRING", {"default": "bytedance/doubao-seedream-5.0-pro"}), "prompt": PROMPT},
            "optional": {"image": ("IMAGE",), "options_json": JSON_INPUT},
        }

    def run(self, model, prompt, image=None, options_json="{}"):
        body = {"model": model, "prompt": prompt, **parse_object(options_json)}
        if image is not None:
            if "image" in body:
                raise ValueError("Choose a connected IMAGE batch or supply image in options_json.")
            refs = [png_data_uri(image, i) for i in range(image.shape[0])]
            body["image"] = refs[0] if len(refs) == 1 else refs
        return _post_images("/volcengine/v3/images/generations", json=body)


class QiniuImageQueueSubmit:
    DESCRIPTION = "Submit one FAL image job and return its task ID for polling or later retrieval."
    CATEGORY = _ImageNode.CATEGORY
    FUNCTION = "run"
    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("task_id", "result_route", "response_json")

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"endpoint": (list(QUEUE_ROUTES),), "prompt": PROMPT},
            "optional": {"options_json": JSON_INPUT, "fal_webhook": ("STRING", {"default": ""})},
        }

    def run(self, endpoint, prompt, options_json="{}", fal_webhook=""):
        if endpoint not in QUEUE_ROUTES:
            raise ValueError("Unknown FAL image submission route.")
        body = {"prompt": prompt, **parse_object(options_json)}
        params = {"fal_webhook": fal_webhook} if fal_webhook else None
        with QiniuClient.from_env().request("POST", endpoint, json=body, params=params) as response:
            result = response.json()
        check_error(result)
        if not result.get("request_id"):
            raise ValueError("FAL image submission did not return a request_id.")
        return result["request_id"], QUEUE_ROUTES[endpoint], json.dumps(result, ensure_ascii=False)


class QiniuImageTaskResult(_ImageNode):
    DESCRIPTION = "Wait for an existing FAL or compatible image task and download its final images."

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "task_id": ("STRING", {"default": ""}),
                "result_route": ("STRING", {"default": "/queue/openai/gpt-image-2"}),
            },
            "optional": {
                "timeout_seconds": ("INT", {"default": 600, "min": 1, "max": 86400}),
                "poll_interval_seconds": ("INT", {"default": 3, "min": 1, "max": 60}),
            },
        }

    def run(self, task_id, result_route, timeout_seconds=600, poll_interval_seconds=3):
        return get_task_result(QiniuClient.from_env(), task_id, result_route, timeout_seconds, poll_interval_seconds)


NODE_CLASS_MAPPINGS = {
    "QiniuTextToImage": QiniuTextToImage,
    "QiniuImageEdit": QiniuImageEdit,
    "QiniuGeminiImage": QiniuGeminiImage,
    "QiniuSeedreamImage": QiniuSeedreamImage,
    "QiniuImageQueueSubmit": QiniuImageQueueSubmit,
    "QiniuImageTaskResult": QiniuImageTaskResult,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "QiniuTextToImage": "Qiniu OpenAI Image Generation",
    "QiniuImageEdit": "Qiniu OpenAI Image Edit",
    "QiniuGeminiImage": "Qiniu Gemini Image Generation & Edit",
    "QiniuSeedreamImage": "Qiniu ByteDance Seedream Image Generation & Edit",
    "QiniuImageQueueSubmit": "Qiniu FAL Image Submit",
    "QiniuImageTaskResult": "Qiniu Image Task Result",
}
