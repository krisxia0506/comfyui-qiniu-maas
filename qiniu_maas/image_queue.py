"""FAL image submission routes and their documented status/result route families."""

import re
import time
from urllib.parse import quote

from urllib3.util import Timeout

from .client import QiniuAPIError
from .image_response import check_error, image_outputs, response_request_id


LEGACY_IMAGE_TASKS = "/v1/images/tasks"
QUEUE_ROUTES = {
    "/queue/fal-ai/kling-image/o1": "/queue/fal-ai/kling-image",
    "/queue/fal-ai/kling-image/o3/text-to-image": "/queue/fal-ai/kling-image",
    "/queue/fal-ai/kling-image/o3/image-to-image": "/queue/fal-ai/kling-image",
    "/queue/kling/v4/text-to-image": "/queue/kling/v4/text-to-image",
    "/queue/kling/v4/image-to-image": "/queue/kling/v4/image-to-image",
    "/queue/openai/gpt-image-2": "/queue/openai/gpt-image-2",
    "/queue/openai/gpt-image-2/edit": "/queue/openai/gpt-image-2",
    "/queue/openai/gpt-image-2.5/flare/text-to-image": "/queue/openai/gpt-image-2.5",
    "/queue/openai/gpt-image-2.5/flare/edit": "/queue/openai/gpt-image-2.5",
    "/queue/openai/gpt-image-2.5/sunburst/text-to-image": "/queue/openai/gpt-image-2.5",
    "/queue/openai/gpt-image-2.5/sunburst/edit": "/queue/openai/gpt-image-2.5",
    "/queue/openai/gpt-image-2.6/flare/text-to-image": "/queue/openai/gpt-image-2.6",
    "/queue/openai/gpt-image-2.6/flare/edit": "/queue/openai/gpt-image-2.6",
    "/queue/openai/gpt-image-2.6/sunburst/text-to-image": "/queue/openai/gpt-image-2.6",
    "/queue/openai/gpt-image-2.6/sunburst/edit": "/queue/openai/gpt-image-2.6",
    "/queue/google/nano-banana-2-lite": "/queue/google/nano-banana-2-lite",
    "/queue/google/nano-banana-2-lite/edit": "/queue/google/nano-banana-2-lite",
    "/queue/google/nano-banana-2.1": "/queue/google/nano-banana-2.1",
    "/queue/google/nano-banana-2.1/edit": "/queue/google/nano-banana-2.1",
    "/queue/fal-ai/gemini-3-pro-image-preview": "/queue/fal-ai/gemini-3-pro-image-preview",
    "/queue/fal-ai/gemini-3-pro-image-preview/edit": "/queue/fal-ai/gemini-3-pro-image-preview",
    "/queue/fal-ai/gemini-3.1-flash-image-preview": "/queue/fal-ai/gemini-3.1-flash-image-preview",
    "/queue/fal-ai/gemini-3.1-flash-image-preview/edit": "/queue/fal-ai/gemini-3.1-flash-image-preview",
}


def get_task_result(client, task_id, result_route, timeout_seconds, poll_interval_seconds, submission=None):
    if not isinstance(task_id, str) or task_id in (".", "..") or not re.fullmatch(r"[\w.@:-]+", task_id):
        raise ValueError("Invalid image task ID.")
    legacy = result_route == LEGACY_IMAGE_TASKS
    if not legacy and result_route not in QUEUE_ROUTES.values():
        raise ValueError("Unknown image result_route. Connect the value from Qiniu FAL Image Submit.")
    if timeout_seconds < 1 or poll_interval_seconds < 1:
        raise ValueError("Image polling timeout and interval must be positive.")
    encoded_id = quote(task_id, safe="")
    path = f"{result_route}/{encoded_id}" if legacy else f"{result_route}/requests/{encoded_id}"
    status_path = path if legacy else path + "/status"
    deadline = time.monotonic() + timeout_seconds
    # ComfyUI can interrupt polling; the already-submitted remote task is still resumable.
    from comfy.model_management import throw_exception_if_processing_interrupted

    def fetch(route):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"Image task {task_id} reached its polling deadline. Resume using result_route {result_route}.")
        bound = Timeout(total=remaining, connect=min(15, remaining), read=min(60, remaining))
        try:
            with client.request("GET", route, timeout=bound) as response:
                return response.json(), response_request_id(response)
        except QiniuAPIError as exc:
            raise RuntimeError(f"{exc}. Resume image task {task_id} using result_route {result_route}.") from exc

    while True:
        throw_exception_if_processing_interrupted()
        status, request_id = fetch(status_path)
        state = status.get("status")
        if state in ("COMPLETED", "succeed"):
            check_error(status)
            if legacy:
                result = status
            else:
                result = status.get("result")
                if result is None:
                    result, result_request_id = fetch(path)
                    request_id = result_request_id or request_id
                check_error(result)
            metadata = {"task_id": task_id, "status": status}
            if not legacy and status.get("result") is None:
                metadata["result"] = result
            if submission is not None:
                metadata["submission"] = submission
            try:
                return image_outputs(client, result, metadata, request_id)
            except (QiniuAPIError, OSError, ValueError) as exc:
                raise RuntimeError(f"{exc}. Resume image task {task_id} using result_route {result_route}.") from exc
        if state not in ("IN_QUEUE", "IN_PROGRESS", "submitted", "processing", "syncing"):
            check_error(status)
            message = status.get("status_message") or state or "missing status"
            raise RuntimeError(f"Qiniu image task {task_id} failed: {message}")
        wake = min(time.monotonic() + poll_interval_seconds, deadline)
        while (remaining := wake - time.monotonic()) > 0:
            throw_exception_if_processing_interrupted()
            time.sleep(min(0.5, remaining))
