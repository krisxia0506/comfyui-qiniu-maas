"""FAL image submission routes and their documented status/result route families."""

import re
import time
from urllib.parse import quote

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

    while True:
        throw_exception_if_processing_interrupted()
        with client.request("GET", status_path) as response:
            status = response.json()
            request_id = response_request_id(response)
        state = status.get("status")
        if state in ("COMPLETED", "succeed"):
            check_error(status)
            if legacy:
                result = status
            else:
                result = status.get("result")
                if result is None:
                    with client.request("GET", path) as response:
                        result = response.json()
                        request_id = response_request_id(response) or request_id
                check_error(result)
            metadata = {"task_id": task_id, "status": status}
            if not legacy and status.get("result") is None:
                metadata["result"] = result
            if submission is not None:
                metadata["submission"] = submission
            return image_outputs(client, result, metadata, request_id)
        if state not in ("IN_QUEUE", "IN_PROGRESS", "submitted", "processing", "syncing"):
            check_error(status)
            message = status.get("status_message") or state or "missing status"
            raise RuntimeError(f"Qiniu image task {task_id} failed: {message}")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"Image task {task_id} is still running. Resume using result_route {result_route}.")
        time.sleep(min(poll_interval_seconds, remaining))
