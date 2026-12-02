"""Read native image responses without mistaking preview frames for final images."""

import base64
import binascii
import json
from io import BytesIO

from PIL import UnidentifiedImageError

from .image_io import decode_raster
from .sse import iter_sse_records


def check_error(payload):
    error = payload.get("error") or payload.get("detail")
    if error:
        if isinstance(error, dict):
            error = error.get("message") or error.get("msg") or error
        raise RuntimeError(f"Qiniu image request failed: {str(error)[:1000]}")


def read_response(response, stream=False):
    """Return the native JSON object, or all SSE event names and payloads in order."""
    content_type = response.headers.get("Content-Type", "").lower()
    if "text/event-stream" not in content_type and not (stream and "json" not in content_type):
        value = response.json()
        if not isinstance(value, dict):
            raise ValueError("Expected an image response JSON object.")
        check_error(value)
        return value
    events = []
    chat_or_vertex = False
    finished = False
    for record in iter_sse_records(response):
        name, data = record["event"], record["data"]
        if data == "[DONE]":
            events.append(record)
            finished = True
            break
        value = json.loads(data)
        if not isinstance(value, dict):
            raise ValueError("Expected an image SSE data object.")
        check_error(value)
        if name == "error" or value.get("type") == "error":
            raise RuntimeError(f"Qiniu image stream failed: {value.get('message', 'error')}")
        if "choices" in value or "candidates" in value:
            chat_or_vertex = True
            finished |= any(c.get("finish_reason") for c in value.get("choices", []))
            finished |= any(c.get("finishReason") for c in value.get("candidates", []))
        events.append({**record, "data": value})
    if chat_or_vertex and not finished:
        raise ValueError("The Gemini image stream ended before its terminal event.")
    return {"events": events}


def _image_items(value):
    """Yield (base64, URL, format) for the documented response fields."""
    for item in value.get("data") or []:
        check_error(item)
        yield item.get("b64_json"), item.get("url"), item.get("output_format", value.get("output_format"))
    for item in value.get("images") or []:  # FAL result
        yield None, item.get("url"), item.get("content_type")
    for candidate in value.get("candidates", []):  # Gemini GenerateContent
        for part in candidate.get("content", {}).get("parts", []):
            if part.get("thought"):
                continue
            blob = part.get("inlineData") or part.get("inline_data") or {}
            file_ref = part.get("fileData") or part.get("file_data") or {}
            mime = blob.get("mimeType") or blob.get("mime_type") or file_ref.get("mimeType") or file_ref.get("mime_type") or ""
            if mime.startswith("image/"):
                yield blob.get("data"), file_ref.get("fileUri") or file_ref.get("file_uri"), mime
    for choice in value.get("choices", []):  # Gemini through Chat Completions
        message = choice.get("message") or choice.get("delta") or {}
        for image in message.get("images") or []:
            yield None, image.get("image_url", {}).get("url"), None


def _final_items(payload):
    if "events" not in payload:
        yield from _image_items(payload)
        return
    for event in payload["events"]:
        value = event["data"]
        if not isinstance(value, dict):
            continue
        kind = value.get("type") or event["event"]
        if kind in ("image_generation.completed", "image_edit.completed"):
            yield value.get("b64_json"), value.get("url"), value.get("output_format")
        elif "candidates" in value or "choices" in value:
            yield from _image_items(value)


def _decode_base64(value):
    if value.startswith("data:"):
        header, separator, value = value.partition(",")
        if not separator or ";base64" not in header.lower():
            raise ValueError("Expected a base64 image data URI.")
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("The API returned invalid base64 image data.") from exc


def image_outputs(client, payload, metadata=None, request_id=""):
    """Each returned file has its own IMAGE batch, so independent dimensions are preserved."""
    images, masks, urls, vectors = [], [], [], []
    for encoded, url, fmt in _final_items(payload):
        if url and url.startswith(("https://", "http://")):
            urls.append(url)
        if encoded:
            content = _decode_base64(encoded)
        elif url and url.startswith("data:"):
            content = _decode_base64(url)
        elif url:
            content = client.download(url)
        else:
            raise ValueError("An image in the result has neither bytes nor a download URL.")
        header = content[:1024].lstrip().lower()
        if fmt in ("svg", "image/svg+xml") or (header.startswith(b"<") and b"<svg" in header):
            from comfy_api.latest import io

            vectors.append(io.SVG.Type([BytesIO(content)]))
        else:
            try:
                image, mask = decode_raster(content)
            except (UnidentifiedImageError, OSError) as exc:
                raise ValueError("An image in the result is not a supported raster file.") from exc
            images.append(image)
            masks.append(mask)
    if not images and not vectors:
        candidates = payload.get("candidates") or []
        reasons = [candidate["finishReason"] for candidate in candidates if candidate.get("finishReason")]
        blocked = payload.get("promptFeedback", {}).get("blockReason")
        detail = ", ".join(filter(None, [blocked, *reasons]))
        raise ValueError("The model returned no final image." + (f" Gemini: {detail}" if detail else ""))
    raw = json.dumps(payload if metadata is None else metadata, ensure_ascii=False, separators=(",", ":"))
    return images, raw, json.dumps(urls, ensure_ascii=False), masks, vectors, request_id


def response_request_id(response):
    return response.headers.get("http_x_reqid") or response.headers.get("X-Reqid") or response.headers.get("X-Request-Id") or ""
