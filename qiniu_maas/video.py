"""Build native video requests and retrieve asynchronous jobs without resubmitting."""

import ipaddress
import json
import logging
import time
from urllib.parse import quote, urlsplit

from urllib3.util import Timeout

from .video_routes import (
    DASHSCOPE, MAGI, MAGI_MODEL, MINIMAX_MODELS, OPENAI_VIDEO, REMIX, SEEDANCE,
    SEEDANCE_MODELS, VIDEO_FAMILIES, VIDEO_ROUTES, WAN_TASKS,
)


_LOG = logging.getLogger(__name__)
_PENDING = {"QUEUED", "CREATING_ASSETS", "RUNNING", "IN_QUEUE", "IN_PROGRESS",
            "INITIALIZING", "PENDING", "DOWNLOADING", "UPLOADING", "PROCESSING"}
_DONE = {"SUCCEEDED", "COMPLETED"}
_FAILED = {"FAILED", "CANCELLED", "CANCELED", "EXPIRED", "UNKNOWN"}


def _apply_options(body, options):
    overlap = body.keys() & options.keys()
    if overlap:
        names = ", ".join(sorted(overlap))
        raise ValueError(f"Set {names} only once, using the widget or options_json. "
                         "Use Qiniu Video Submit for a complete native request.")
    return {**body, **options}


def media_urls(value):
    """Accept one URL per line or a JSON array, preserving order."""
    value = value.strip()
    if not value:
        return []
    if value.startswith("["):
        urls = json.loads(value)
        if not isinstance(urls, list) or any(not isinstance(url, str) or not url.strip() for url in urls):
            raise ValueError("Reference URLs must be a JSON array of nonempty strings.")
        return [url.strip() for url in urls]
    return [line.strip() for line in value.splitlines() if line.strip()]


def _seedance_media(kind, role, url):
    key = f"{kind}_url"
    return {"type": key, key: {"url": url}, "role": role}


def _validate_references(images, videos, audio, limits, audio_only=False):
    if not (images or videos or audio):
        raise ValueError("Connect at least one reference.")
    if audio and not (images or videos or audio_only):
        raise ValueError("This model requires an image or video with an audio reference.")
    counts = (len(images), len(videos), len(audio))
    if any(n > maximum for n, maximum in zip(counts, limits)) or sum(counts) > limits[3]:
        raise ValueError(f"This model accepts up to {limits[0]} images, {limits[1]} videos, "
                         f"{limits[2]} audio clips and {limits[3]} references in total.")


def seedance_request(model, mode, prompt, options, *, duration=0, resolution="", aspect_ratio="",
                     first="", last="", images=(), videos=(), audio=(), generate_audio="default"):
    if model not in SEEDANCE_MODELS:
        raise ValueError(f"Unknown Seedance model: {model}")
    is_25 = "-2-5-" in model
    content = [{"type": "text", "text": prompt}] if prompt.strip() else []
    if mode == "text-to-video":
        if not content:
            raise ValueError("Enter a text prompt.")
    elif mode == "image-to-video":
        if not first:
            raise ValueError("Seedance needs a first frame. Connect an IMAGE or provide first_frame_url.")
        content.append(_seedance_media("image", "first_frame", first))
        if last:
            content.append(_seedance_media("image", "last_frame", last))
        if is_25 and aspect_ratio not in ("", "adaptive"):
            raise ValueError("Seedance 2.5 first/last-frame generation requires adaptive aspect ratio.")
    elif mode == "reference-to-video":
        limits = (9, 3, 3, 12)
        if is_25:
            limits = (10, 5, 5, 20) if "flash" in model else (30, 10, 10, 50)
        _validate_references(images, videos, audio, limits, audio_only=is_25)
        for kind, urls in (("image", images), ("video", videos), ("audio", audio)):
            content.extend(_seedance_media(kind, f"reference_{kind}", url) for url in urls)
    else:
        raise ValueError(f"Unknown Seedance operation: {mode}")
    body = {"model": model, "content": content}
    if duration:
        if duration != -1 and not 4 <= duration <= (30 if is_25 else 15):
            raise ValueError("This Seedance model does not support the selected duration.")
        body["duration"] = duration
    if resolution:
        low_res = any(version in model for version in ("flash", "fast", "mini"))
        supported = ("480p", "720p") if low_res else ("480p", "720p", "1080p", "4k")
        if resolution not in supported:
            raise ValueError(f"This Seedance model supports {', '.join(supported)}.")
        body["resolution"] = resolution
    if aspect_ratio:
        body["ratio"] = aspect_ratio
    if generate_audio != "default":
        if generate_audio not in ("enabled", "disabled"):
            raise ValueError("Choose default, enabled, or disabled for generate_audio.")
        body["generate_audio"] = generate_audio == "enabled"
    return SEEDANCE, _apply_options(body, options)


def magi_text_request(model, prompt, duration, aspect_ratio, generate_audio, options):
    if model != MAGI_MODEL or not prompt.strip():
        raise ValueError("MAGI-2 text to video requires its model ID and a nonempty prompt.")
    if not 4 <= duration <= 30:
        raise ValueError("MAGI-2 supports 4–30 seconds.")
    return _apply_options({
        "model": model, "content": [{"type": "text", "text": prompt}],
        "resolution": "1080p", "ratio": aspect_ratio, "duration": duration,
        "generate_audio": generate_audio,
    }, options)


def _public_http_url(value):
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise ValueError("MiniMax requires public HTTP(S) media URLs accessible to the provider.")
    host = parts.hostname.rstrip(".").lower()
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if host == "localhost" or host.endswith((".localhost", ".local")) or (literal and not literal.is_global):
        raise ValueError("MiniMax needs a public media URL accessible outside the local network.")
    return value


def minimax_request(model, mode, prompt, options, *, duration=0, resolution="", aspect_ratio="",
                    first="", last="", images=(), videos=(), audio=(), prompt_expansion_mode=""):
    if model not in MINIMAX_MODELS or mode not in ("text-to-video", "image-to-video", "reference-to-video"):
        raise ValueError("Unknown MiniMax model or operation.")
    if not prompt.strip():
        raise ValueError("Enter a MiniMax prompt.")
    is_max = model == "minimax/h3-max"
    if not is_max and len(prompt.strip()) > 7000:
        raise ValueError("MiniMax H3 accepts prompts up to 7000 characters.")
    body = {"prompt": prompt}
    if mode == "image-to-video":
        if not (first or last):
            raise ValueError("MiniMax needs a first frame, a last frame, or both.")
        if first:
            body["image_url"] = _public_http_url(first)
        if last:
            body["end_image_url"] = _public_http_url(last)
        if aspect_ratio:
            raise ValueError("MiniMax image-to-video derives the aspect ratio from the frames.")
    elif mode == "reference-to-video":
        _validate_references(images, videos, audio, (9, 3, 3, 12 if is_max else 15))
        for key, urls in (("reference_image_urls", images), ("reference_video_urls", videos),
                          ("reference_audio_urls", audio)):
            if urls:
                body[key] = [_public_http_url(url) for url in urls]
    if aspect_ratio:
        if aspect_ratio == "adaptive" and mode == "text-to-video":
            raise ValueError("MiniMax text-to-video needs a fixed aspect ratio or the provider default.")
        body["aspect_ratio"] = aspect_ratio
    if duration:
        if not (5 if is_max else 4) <= duration <= 15:
            raise ValueError("MiniMax H3 supports 4–15 seconds; H3 Max supports 5–15 seconds.")
        body["duration"] = duration
    if resolution:
        allowed = ("480P", "768P") if is_max else ("768P", "2K")
        if resolution not in allowed:
            raise ValueError(f"{model} supports {', '.join(allowed)}.")
        body["resolution"] = resolution
    if prompt_expansion_mode:
        if not is_max:
            raise ValueError("prompt_expansion_mode is available on H3 Max.")
        body["prompt_expansion_mode"] = prompt_expansion_mode
    return f"/queue/{model}/{mode}", _apply_options(body, options)


def _id_segment(value):
    if (not isinstance(value, str) or not value.strip() or value in (".", "..")
            or any(ch in "/\\" or ord(ch) < 32 or ord(ch) == 127 for ch in value)):
        raise ValueError("Expected a video task ID as a single path component.")
    return quote(value, safe="")


def submit_video(client, operation, body, *, fal_webhook="", origin=False, source_task_id=""):
    if operation not in VIDEO_ROUTES:
        raise ValueError("Unknown video submit operation.")
    route = VIDEO_ROUTES[operation]
    if origin and not route.origin:
        raise ValueError("This route does not offer the origin video format.")
    if fal_webhook and not route.webhook:
        raise ValueError("This route does not accept the fal_webhook query parameter.")
    if operation == REMIX:
        operation = operation.replace("{id}", _id_segment(source_task_id))
    elif source_task_id:
        raise ValueError("source_task_id is only used for a video remix.")
    headers = {"X-Qiniu-Video-API-Format": "origin"} if origin else {}
    if operation == DASHSCOPE:
        headers["X-DashScope-Async"] = "enable"
    params = {"fal_webhook": fal_webhook} if fal_webhook else None
    with client.request("POST", operation, json=body, headers=headers, params=params) as response:
        result = response.json()
    if route.family.startswith("/queue/"):
        task_id = result.get("request_id")
    elif route.family == WAN_TASKS or route.family.startswith("/compat/vendors/mtree/"):
        task_id = result.get("output", {}).get("task_id")
    else:
        task_id = result.get("id")
    if not task_id:
        raise RuntimeError("The video submission returned no task ID. Check the MaaS task history "
                           "before submitting the request again.")
    _id_segment(task_id)
    _LOG.info("Qiniu video submitted. task_id=%s, task_family=%s", task_id, route.family)
    return task_id, route.family, result


def _task_path(task_id, family):
    if family not in VIDEO_FAMILIES:
        raise ValueError("Unknown video task family. Use the task_family returned by Qiniu Video Submit.")
    segment = _id_segment(task_id)
    if family.startswith("/queue/"):
        return f"{family}/requests/{segment}"
    return f"{family}/{segment}"


def _get_json(client, path, deadline=None):
    kwargs = {}
    if deadline is not None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Video polling reached its deadline.")
        kwargs["timeout"] = Timeout(total=remaining, connect=min(15, remaining), read=min(60, remaining))
    with client.request("GET", path, **kwargs) as response:
        return response.json()


def video_status(client, task_id, family, deadline=None):
    path = _task_path(task_id, family)
    if family.startswith("/queue/"):
        path += "/status"
    response = _get_json(client, path, deadline)
    if family == WAN_TASKS or family.startswith("/compat/vendors/mtree/"):
        status = response.get("output", {}).get("task_status")
    else:
        status = response.get("status")
    if not isinstance(status, str) or not status:
        raise RuntimeError(f"No video status returned for {task_id}.")
    return status, response


def _video_result(client, task_id, family, status, result_index, deadline):
    result = status
    if family.startswith("/queue/"):
        result = status.get("result") or {}
        if not (result.get("video") or {}).get("url"):
            result = _get_json(client, _task_path(task_id, family), deadline)
        urls = (result.get("video") or {}).get("url")
    elif family == OPENAI_VIDEO:
        videos = result.get("task_result", {}).get("videos", [])
        urls = [video.get("url") for video in videos]
    elif family in (SEEDANCE, MAGI):
        urls = result.get("content", {}).get("video_url")
    else:
        # DashScope returns one URL. Berry returns an ordered array in the same field.
        urls = result.get("output", {}).get("video_url")
    if isinstance(urls, str):
        urls = [urls]
    if not isinstance(urls, list) or not urls:
        raise RuntimeError("The completed task did not include a video URL.")
    if not 0 <= result_index < len(urls):
        raise ValueError(f"The completed task has {len(urls)} video(s); result_index={result_index}.")
    url = urls[result_index]
    if not isinstance(url, str) or not url:
        raise RuntimeError("The completed task did not include a video URL.")
    return url, result


def resume_hint(task_id, family):
    return f"Resume using Qiniu Video Result with task_id={task_id} and task_family={family}."


def _failure(status, raw, task_id):
    error = raw.get("error") or raw.get("detail") or raw.get("output") or {}
    if isinstance(error, list) and error:
        error = error[0]
    if isinstance(error, dict):
        detail = error.get("code") or error.get("type") or error.get("message") or error.get("msg")
    else:
        detail = error if isinstance(error, str) else ""
    suffix = f" ({str(detail)[:200]})" if detail else ""
    return RuntimeError(f"Video task {task_id} ended with {status}{suffix}.")


def wait_video(client, task_id, family, *, interval=5, timeout=1800, check_interrupt=lambda: None, result_index=0):
    if interval < 1 or timeout < 1:
        raise ValueError("The polling interval and timeout must be positive.")
    # Validate the path before using values from the workflow in a diagnostic.
    _task_path(task_id, family)
    hint = resume_hint(task_id, family)
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            check_interrupt()
            status, raw = video_status(client, task_id, family, deadline)
            state = status.upper()
            if state in _FAILED:
                raise _failure(status, raw, task_id)
            if state in _DONE:
                if family.startswith("/queue/") and raw.get("detail") and not raw.get("result"):
                    # Some fal-compatible routes express failure as COMPLETED + detail.
                    raise _failure("an error", raw, task_id)
                url, result = _video_result(client, task_id, family, raw, result_index, deadline)
                return url, {"task_id": task_id, "task_family": family, "status": raw, "result": result}
            if state not in _PENDING:
                raise RuntimeError(f"Unrecognized video task status: {status!r}.")
            wake = min(time.monotonic() + interval, deadline)
            while (remaining := wake - time.monotonic()) > 0:
                check_interrupt()
                time.sleep(min(remaining, 0.5))
        raise TimeoutError(f"Video task did not finish within {timeout} seconds.")
    except Exception as exc:
        raise RuntimeError(f"{exc} {hint}") from exc
    except BaseException:
        # Preserve ComfyUI interruption semantics and make the pending ID recoverable.
        _LOG.info("Qiniu video polling interrupted. %s", hint)
        raise
