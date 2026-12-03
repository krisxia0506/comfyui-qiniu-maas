"""Video generation and task recovery for Qiniu MaaS."""

import json
import os
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from ..qiniu_maas.client import QiniuClient
from ..qiniu_maas.options import parse_object
from ..qiniu_maas.video import magi_text_request, media_urls, minimax_request, resume_hint, seedance_request
from ..qiniu_maas.video import submit_video, video_status, wait_video
from ..qiniu_maas.video_routes import MAGI, MAGI_MODEL, MINIMAX_MODELS, SEEDANCE, SEEDANCE_MODELS, VIDEO_ROUTES


_CATEGORY = "Qiniu Cloud/Video"
_RATIOS = ["21:9", "16:9", "4:3", "1:1", "3:4", "9:16"]
_JSON = ("STRING", {"default": "{}", "multiline": True})
_URL = ("STRING", {"default": ""})
_URLS = ("STRING", {"default": "", "multiline": True, "tooltip": "One URL per line or a JSON array."})
_FAMILY = ("STRING", {"default": SEEDANCE, "tooltip": "Connect task_family from Qiniu Video Submit."})
_ID = ("STRING", {"default": ""})


def _poll_inputs():
    return {
        "poll_interval": ("INT", {"default": 5, "min": 1, "max": 300}),
        "timeout": ("INT", {"default": 1800, "min": 1, "max": 172800,
                            "tooltip": "Maximum polling time in seconds. Resume by task ID after a timeout."}),
    }


def _json(value):
    return json.dumps(value, ensure_ascii=False)


def _image_uri(image, url, label):
    if image is None:
        url = url.strip()
        if url.startswith("["):
            urls = media_urls(url)
            if len(urls) != 1:
                raise ValueError(f"The {label} input requires exactly one URL.")
            return urls[0]
        return url
    if url.strip():
        raise ValueError(f"Connect an IMAGE or set the URL for {label}.")
    if image.shape[0] != 1:
        raise ValueError(f"Connect one {label} image. Reference-to-video accepts an IMAGE batch.")
    from ..qiniu_maas.image_io import png_data_uri

    return png_data_uri(image, 0)


def _wait_and_load(client, task_id, family, interval, timeout, result_index=0):
    import folder_paths
    from comfy.model_management import throw_exception_if_processing_interrupted
    from comfy_api.input_impl import VideoFromFile

    url, metadata = wait_video(client, task_id, family, interval=interval, timeout=timeout,
                               check_interrupt=throw_exception_if_processing_interrupted,
                               result_index=result_index)
    throw_exception_if_processing_interrupted()
    folder = Path(folder_paths.get_temp_directory())
    folder.mkdir(parents=True, exist_ok=True)
    ext = Path(urlsplit(url).path).suffix.lower()
    ext = ext if ext in (".mov", ".mp4", ".m4v", ".webm") else ".mp4"
    fd, filename = tempfile.mkstemp(prefix="qiniu-video-", suffix=ext, dir=folder)
    os.close(fd)
    keep = False
    try:
        client.download_to(url, filename)
        throw_exception_if_processing_interrupted()
        if not Path(filename).stat().st_size:
            raise RuntimeError("The downloaded video is empty.")
        video = VideoFromFile(filename)
        keep = True
        return video, task_id, _json(metadata)
    except Exception as exc:
        raise RuntimeError(f"{exc} {resume_hint(task_id, family)}") from exc
    finally:
        if not keep:
            Path(filename).unlink(missing_ok=True)


def _submit_and_load(path, body, poll_interval, timeout):
    client = QiniuClient.from_env()
    task_id, family, _ = submit_video(client, path, body)
    return _wait_and_load(client, task_id, family, poll_interval, timeout)


class _Generation:
    CATEGORY = _CATEGORY
    RETURN_TYPES = ("VIDEO", "STRING", "STRING")
    RETURN_NAMES = ("video", "task_id", "metadata_json")
    FUNCTION = "generate"

    @classmethod
    def INPUT_TYPES(cls):
        seedance = cls.MODELS == SEEDANCE_MODELS
        required = {
            "model": (list(cls.MODELS),),
            "prompt": ("STRING", {"default": "", "multiline": True}),
        }
        optional = {}
        if cls.MODE == "image-to-video":
            optional.update(first_frame_url=_URL, last_frame_url=_URL)
            if seedance:
                optional.update(first_frame=("IMAGE",), last_frame=("IMAGE",))
        if cls.MODE == "reference-to-video":
            optional.update(reference_image_urls=_URLS, reference_video_urls=_URLS, reference_audio_urls=_URLS)
            if seedance:
                optional["reference_images"] = ("IMAGE",)
        optional["duration"] = ("INT", {"default": 0, "min": -1 if seedance else 0, "max": 30 if seedance else 15,
                                       "tooltip": "Seconds. 0 leaves the provider default."})
        resolutions = ["480p", "720p", "1080p", "4k"] if seedance else ["768P", "480P", "2K"]
        optional["resolution"] = ([""] + resolutions,)
        if seedance or cls.MODE != "image-to-video":
            ratios = ["adaptive"] + _RATIOS if seedance or cls.MODE == "reference-to-video" else _RATIOS
            optional["aspect_ratio"] = ([""] + ratios,)
        if seedance:
            optional["generate_audio"] = (["default", "enabled", "disabled"],)
        else:
            optional["prompt_expansion_mode"] = (["", "disabled", "balanced", "quality"],
                                                 {"tooltip": "Only MiniMax H3 Max supports prompt expansion."})
        optional.update(options_json=_JSON, **_poll_inputs())
        return {"required": required, "optional": optional}

    def generate(self, model, prompt, duration=0, resolution="", aspect_ratio="", options_json="{}",
                 poll_interval=5, timeout=1800, first_frame=None, last_frame=None, first_frame_url="",
                 last_frame_url="", reference_images=None, reference_image_urls="", reference_video_urls="",
                 reference_audio_urls="", generate_audio="default", prompt_expansion_mode=""):
        common = {
            "duration": duration, "resolution": resolution, "aspect_ratio": aspect_ratio,
            "first": _image_uri(first_frame, first_frame_url, "first frame"),
            "last": _image_uri(last_frame, last_frame_url, "last frame"),
            "images": media_urls(reference_image_urls), "videos": media_urls(reference_video_urls),
            "audio": media_urls(reference_audio_urls),
        }
        options = parse_object(options_json, "options_json")
        if self.MODELS == SEEDANCE_MODELS:
            if reference_images is not None:
                from ..qiniu_maas.image_io import png_data_uri

                common["images"].extend(png_data_uri(reference_images, i) for i in range(reference_images.shape[0]))
            path, body = seedance_request(model, self.MODE, prompt, options, generate_audio=generate_audio, **common)
        else:
            path, body = minimax_request(model, self.MODE, prompt, options,
                                        prompt_expansion_mode=prompt_expansion_mode, **common)
        return _submit_and_load(path, body, poll_interval, timeout)


class QiniuMagiTextToVideo(_Generation):
    DESCRIPTION = "Generate a 1080p video with optional native audio using MAGI-2."

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "model": ([MAGI_MODEL],),
                "prompt": ("STRING", {"default": "", "multiline": True, "dynamicPrompts": False}),
                "duration": ("INT", {"default": 8, "min": 4, "max": 30}),
                "aspect_ratio": (_RATIOS, {"default": "16:9"}),
                "generate_audio": ("BOOLEAN", {"default": True}),
            },
            "optional": {"options_json": _JSON, **_poll_inputs()},
        }

    def generate(self, model, prompt, duration, aspect_ratio, generate_audio,
                 options_json="{}", poll_interval=5, timeout=1800):
        body = magi_text_request(model, prompt, duration, aspect_ratio, generate_audio,
                                 parse_object(options_json, "options_json"))
        return _submit_and_load(MAGI, body, poll_interval, timeout)


class QiniuSeedanceTextToVideo(_Generation):
    MODELS = SEEDANCE_MODELS
    MODE = "text-to-video"


class QiniuSeedanceFirstLastFrameToVideo(_Generation):
    MODELS = SEEDANCE_MODELS
    MODE = "image-to-video"


class QiniuSeedanceReferenceToVideo(_Generation):
    MODELS = SEEDANCE_MODELS
    MODE = "reference-to-video"


class QiniuMiniMaxTextToVideo(_Generation):
    MODELS = MINIMAX_MODELS
    MODE = "text-to-video"


class QiniuMiniMaxFirstLastFrameToVideo(_Generation):
    MODELS = MINIMAX_MODELS
    MODE = "image-to-video"


class QiniuMiniMaxReferenceToVideo(_Generation):
    MODELS = MINIMAX_MODELS
    MODE = "reference-to-video"


class QiniuVideoSubmit:
    CATEGORY = _CATEGORY
    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("task_id", "task_family", "submission_json")
    FUNCTION = "submit"

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"operation": (list(VIDEO_ROUTES),), "request_json": _JSON},
            "optional": {"fal_webhook": _URL, "origin_format": ("BOOLEAN", {"default": False}),
                         "source_task_id": _ID},
        }

    def submit(self, operation, request_json, fal_webhook="", origin_format=False, source_task_id=""):
        client = QiniuClient.from_env()
        task_id, family, raw = submit_video(client, operation, parse_object(request_json, "request_json"),
                                            fal_webhook=fal_webhook, origin=origin_format,
                                            source_task_id=source_task_id)
        return task_id, family, _json(raw)


class QiniuVideoTaskStatus:
    CATEGORY = _CATEGORY
    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("status", "metadata_json")
    FUNCTION = "status"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"task_id": _ID, "task_family": _FAMILY}}

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        # A task's status changes independently of its ComfyUI widget values.
        return float("nan")

    def status(self, task_id, task_family):
        status, raw = video_status(QiniuClient.from_env(), task_id, task_family.strip())
        return status, _json(raw)


class QiniuVideoResult:
    CATEGORY = _CATEGORY
    RETURN_TYPES = ("VIDEO", "STRING", "STRING")
    RETURN_NAMES = ("video", "task_id", "metadata_json")
    FUNCTION = "result"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"task_id": _ID, "task_family": _FAMILY}, "optional": {
            "result_index": ("INT", {"default": 0, "min": 0,
                                     "tooltip": "Select an item when the provider returns multiple videos."}),
            **_poll_inputs(),
        }}

    def result(self, task_id, task_family, result_index=0, poll_interval=5, timeout=1800):
        return _wait_and_load(QiniuClient.from_env(), task_id, task_family.strip(),
                              poll_interval, timeout, result_index)


NODE_CLASS_MAPPINGS = {cls.__name__: cls for cls in (
    QiniuSeedanceTextToVideo, QiniuSeedanceFirstLastFrameToVideo, QiniuSeedanceReferenceToVideo,
    QiniuMiniMaxTextToVideo, QiniuMiniMaxFirstLastFrameToVideo, QiniuMiniMaxReferenceToVideo,
    QiniuMagiTextToVideo, QiniuVideoSubmit, QiniuVideoTaskStatus, QiniuVideoResult,
)}

NODE_DISPLAY_NAME_MAPPINGS = {
    "QiniuMagiTextToVideo": "Qiniu MAGI-2 Text to Video",
    "QiniuSeedanceTextToVideo": "Qiniu Seedance Text to Video",
    "QiniuSeedanceFirstLastFrameToVideo": "Qiniu Seedance First-Last-Frame to Video",
    "QiniuSeedanceReferenceToVideo": "Qiniu Seedance Reference to Video",
    "QiniuMiniMaxTextToVideo": "Qiniu MiniMax H3 Text to Video",
    "QiniuMiniMaxFirstLastFrameToVideo": "Qiniu MiniMax H3 First-Last-Frame to Video",
    "QiniuMiniMaxReferenceToVideo": "Qiniu MiniMax H3 Reference to Video",
    "QiniuVideoSubmit": "Qiniu Video Submit",
    "QiniuVideoTaskStatus": "Qiniu Video Task Status",
    "QiniuVideoResult": "Qiniu Video Result",
}
