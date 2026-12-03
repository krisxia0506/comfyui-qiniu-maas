import json
import logging
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from qiniu_comfy.nodes import video as nodes
from qiniu_comfy.qiniu_maas import video as api
from qiniu_comfy.qiniu_maas.video_routes import (
    DASHSCOPE, MAGI, MINIMAX_MODELS, OPENAI_VIDEO, REMIX, SEEDANCE,
    SEEDANCE_MODELS, VIDEO_ROUTES, WAN_TASKS,
)


def response(value):
    result = requests.Response()
    result.status_code = 200
    result._content = json.dumps(value).encode()
    result._content_consumed = True
    return result


def replies(*values):
    client = Mock()
    client.request.side_effect = [response(value) for value in values]
    return client


def test_family_node_contract():
    assert len(nodes.NODE_CLASS_MAPPINGS) == 10
    assert nodes.NODE_CLASS_MAPPINGS.keys() == nodes.NODE_DISPLAY_NAME_MAPPINGS.keys()
    for cls in nodes.NODE_CLASS_MAPPINGS.values():
        assert cls.CATEGORY == "Qiniu Cloud/Video"
        assert callable(getattr(cls, cls.FUNCTION))
    ark = nodes.QiniuSeedanceFirstLastFrameToVideo.INPUT_TYPES()
    mini = nodes.QiniuMiniMaxFirstLastFrameToVideo.INPUT_TYPES()
    assert tuple(ark["required"]["model"][0]) == SEEDANCE_MODELS
    assert tuple(mini["required"]["model"][0]) == MINIMAX_MODELS
    assert "first_frame" in ark["optional"] and "first_frame" not in mini["optional"]
    assert "first_frame_url" in mini["optional"] and "aspect_ratio" not in mini["optional"]


def test_magi_storyboard_is_one_text_block_in_the_native_task(monkeypatch):
    client = replies({"id": "qvideo-moon"})
    monkeypatch.setattr(nodes.QiniuClient, "from_env", lambda: client)
    load = Mock(return_value=("video", "qvideo-moon", "{}"))
    monkeypatch.setattr(nodes, "_wait_and_load", load)
    script = '镜头一：“照亮一半。”\n镜头二：相机绕球移动。'
    output = nodes.QiniuMagiTextToVideo().generate(
        "sandai/magi-2", script, 8, "16:9", True, '{"enhance_prompt":false}', 7, 900)
    assert output == load.return_value
    client.request.assert_called_once_with("POST", MAGI, json={
        "model": "sandai/magi-2", "content": [{"type": "text", "text": script}],
        "ratio": "16:9", "resolution": "1080p", "duration": 8, "generate_audio": True,
        "enhance_prompt": False,
    }, headers={}, params=None)
    load.assert_called_once_with(client, "qvideo-moon", MAGI, 7, 900)


def test_seedance_frame_roles_and_full_native_fields():
    model = "bytedance/doubao-seedance-2-5-260628"
    options = {"output_format": "mov", "return_last_frame": True, "safety_identifier": "scene-1",
               "callback_url": "https://studio.example/callback"}
    path, body = api.seedance_request(model, "image-to-video", "", options, first="data:image/png;base64,AA==",
                                      last="asset://last", duration=7, resolution="720p", aspect_ratio="adaptive",
                                      generate_audio="disabled")
    assert path == SEEDANCE
    assert body == {
        **options, "model": model, "duration": 7, "resolution": "720p", "ratio": "adaptive", "generate_audio": False,
        "content": [
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}, "role": "first_frame"},
            {"type": "image_url", "image_url": {"url": "asset://last"}, "role": "last_frame"},
        ],
    }


def test_seedance_reference_uses_order_and_role():
    images = ["https://media.example/1.png", "asset://image-2"]
    videos, audios = ["asset://video"], ["https://media.example/a.wav"]
    _, body = api.seedance_request(SEEDANCE_MODELS[0], "reference-to-video", "move", {},
                                   images=images, videos=videos, audio=audios)
    assert [r.get("role") for r in body["content"]] == [None, "reference_image", "reference_image",
                                                        "reference_video", "reference_audio"]
    assert [r["image_url"]["url"] for r in body["content"][1:3]] == images
    assert "duration" not in body and "resolution" not in body
    with pytest.raises(ValueError, match="audio reference"):
        api.seedance_request(SEEDANCE_MODELS[0], "reference-to-video", "", {}, audio=audios)
    _, body = api.seedance_request(SEEDANCE_MODELS[3], "reference-to-video", "", {}, audio=audios)
    assert body["content"][0]["role"] == "reference_audio"
    with pytest.raises(ValueError, match="in total"):
        api.seedance_request(SEEDANCE_MODELS[0], "reference-to-video", "", {}, images=images * 5)


def test_minimax_h3_and_max_fields_match_the_queue_contract():
    model = "minimax/h3-max"
    image, video, audio = "https://media.example/i.png", "https://media.example/v.mp4", "https://media.example/a.mp3"
    path, body = api.minimax_request(model, "reference-to-video", "Image 1 moves like Video 1", {"callback_url": image},
                                     images=[image], videos=[video], audio=[audio], duration=5, resolution="480P",
                                     aspect_ratio="adaptive", prompt_expansion_mode="quality")
    assert path == "/queue/minimax/h3-max/reference-to-video"
    assert body == {"prompt": "Image 1 moves like Video 1", "reference_image_urls": [image],
                    "reference_video_urls": [video], "reference_audio_urls": [audio], "duration": 5,
                    "resolution": "480P", "aspect_ratio": "adaptive", "prompt_expansion_mode": "quality",
                    "callback_url": image}
    _, frames = api.minimax_request("minimax/h3", "image-to-video", "turn", {}, last=image)
    assert frames == {"prompt": "turn", "end_image_url": image}
    _, text = api.minimax_request("minimax/h3", "text-to-video", "turn", {}, duration=4, resolution="768P")
    assert text == {"prompt": "turn", "duration": 4, "resolution": "768P"}


@pytest.mark.parametrize("builder,model,mode,fields", [
    (api.seedance_request, SEEDANCE_MODELS[1], "text-to-video", {"resolution": "1080p"}),
    (api.seedance_request, SEEDANCE_MODELS[0], "image-to-video", {"last": "https://media.example/f.png"}),
    (api.minimax_request, "minimax/h3", "image-to-video", {"first": "data:image/png;base64,AA=="}),
    (api.minimax_request, "minimax/h3", "image-to-video", {"first": "http://127.0.0.1:8188/frame.png"}),
    (api.minimax_request, "minimax/h3", "reference-to-video", {"audio": ["https://media.example/a.mp3"]}),
    (api.minimax_request, "minimax/h3-max", "reference-to-video", {
        "images": ["https://media.example/i.png"] * 9, "videos": ["https://media.example/v.mp4"] * 3,
        "audio": ["https://media.example/a.mp3"]}),
    (api.minimax_request, "minimax/h3-max", "text-to-video", {"duration": 4}),
    (api.minimax_request, "minimax/h3", "text-to-video", {"prompt_expansion_mode": "quality"}),
])
def test_model_limits_are_checked_before_submission(builder, model, mode, fields):
    with pytest.raises(ValueError):
        builder(model, mode, "move", {}, **fields)


def test_media_lists_and_explicit_field_conflict():
    assert api.media_urls('["https://a.example/2", "https://a.example/1"]') == ["https://a.example/2", "https://a.example/1"]
    assert api.media_urls("a\n\nb") == ["a", "b"]
    with pytest.raises(ValueError):
        api.media_urls('[null]')
    assert nodes._image_uri(None, '["https://img.example/one.png"]', "first frame") == "https://img.example/one.png"
    with pytest.raises(ValueError, match="exactly one"):
        nodes._image_uri(None, '["https://img.example/one.png","https://img.example/two.png"]', "last frame")
    with pytest.raises(ValueError, match="duration"):
        api.minimax_request("minimax/h3", "text-to-video", "move", {"duration": 8}, duration=4)


def test_seedance_comfy_images_and_reference_batch(monkeypatch):
    import base64
    from io import BytesIO

    import torch
    from PIL import Image

    client = replies({"id": "qvideo-1"}, {"id": "qvideo-2"})
    monkeypatch.setattr(nodes.QiniuClient, "from_env", lambda: client)
    monkeypatch.setattr(nodes, "_wait_and_load", lambda client, task_id, *args: (task_id,))
    dark = torch.zeros((1, 4, 8, 3))
    light = torch.ones_like(dark)
    nodes.QiniuSeedanceFirstLastFrameToVideo().generate(SEEDANCE_MODELS[0], "", first_frame=dark, last_frame=light)
    frames = client.request.call_args.kwargs["json"]["content"]
    assert [v["role"] for v in frames] == ["first_frame", "last_frame"]
    def pixel(item):
        url = item["image_url"]["url"]
        assert url.startswith("data:image/png;base64,")
        with Image.open(BytesIO(base64.b64decode(url.split(",", 1)[1]))) as pic:
            assert pic.size == (8, 4)
            return pic.getpixel((0, 0))
    assert [pixel(v) for v in frames] == [(0, 0, 0), (255, 255, 255)]
    nodes.QiniuSeedanceReferenceToVideo().generate(SEEDANCE_MODELS[3], "morph", reference_image_urls="asset://scene",
                                                    reference_images=torch.cat([light, dark]))
    content = client.request.call_args.kwargs["json"]["content"]
    assert content[1]["image_url"]["url"] == "asset://scene"
    assert [pixel(v) for v in content[2:]] == [(255, 255, 255), (0, 0, 0)]
    with pytest.raises(ValueError, match="one first frame"):
        nodes.QiniuSeedanceFirstLastFrameToVideo().generate(SEEDANCE_MODELS[0], "", first_frame=torch.cat([light, dark]))
    assert client.request.call_count == 2


def test_raw_submit_transmits_full_body_and_headers():
    client = replies({"id": "cgt-1"})
    body = {"model": SEEDANCE_MODELS[3], "content": [{"type": "draft_task", "draft_task": {"id": "qvideo-draft"}}],
            "resolution": "4k", "output_format": "mov", "tools": [{"type": "web_search"}]}
    assert api.submit_video(client, SEEDANCE, body, origin=True)[:2] == ("cgt-1", SEEDANCE)
    client.request.assert_called_once_with("POST", SEEDANCE, json=body,
                                           headers={"X-Qiniu-Video-API-Format": "origin"}, params=None)
    client = replies({"request_id": "qvideo-2"})
    path = "/queue/byteplus/seedance-2.5/flash/reference-to-video"
    _, family, _ = api.submit_video(client, path, {"prompt": "move"}, fal_webhook="https://studio.example/h",
                                    origin=True)
    assert family == "/queue/byteplus/seedance-2.5"
    assert client.request.call_args.kwargs["params"] == {"fal_webhook": "https://studio.example/h"}
    client = replies({"id": "qvideo-3"})
    api.submit_video(client, REMIX, {"prompt": "fall"}, source_task_id="qvideo-2")
    assert client.request.call_args.args[1] == "/v1/videos/qvideo-2/remix"
    with pytest.raises(ValueError):
        api.submit_video(client, REMIX, {}, source_task_id="another/path")
    client.request.assert_called_once()


def test_opaque_task_id_survives_submit_recovery_and_remix():
    task = "qvideo-studio+dev@example.org-?a#%2F"
    segment = "qvideo-studio%2Bdev%40example.org-%3Fa%23%252F"
    client = replies({"request_id": task}, {"status": "COMPLETED"},
                     {"video": {"url": "https://example.com/result.mp4"}})
    returned, family, _ = api.submit_video(client, "/queue/minimax/h3/text-to-video", {"prompt": "test"})
    assert returned == task
    url, meta = api.wait_video(client, returned, family)
    assert url == "https://example.com/result.mp4" and meta["task_id"] == task
    assert [call.args for call in client.request.call_args_list[1:]] == [
        ("GET", f"{family}/requests/{segment}/status"), ("GET", f"{family}/requests/{segment}")]
    client = replies({"id": "qvideo-remix"}, {"status": "queued"})
    api.submit_video(client, REMIX, {"prompt": "remix"}, source_task_id=task)
    api.video_status(client, task, OPENAI_VIDEO)
    assert [call.args for call in client.request.call_args_list] == [
        ("POST", f"/v1/videos/{segment}/remix"), ("GET", f"/v1/videos/{segment}")]


@pytest.mark.parametrize("task", [None, "", " ", ".", "..", "../x", "a/b", "a\\b", "id\r", "\nid", "a\x00b"])
def test_task_id_rejects_non_segments_before_request(task):
    client = Mock()
    with pytest.raises(ValueError, match="single path component"):
        api.video_status(client, task, SEEDANCE)
    with pytest.raises(ValueError, match="single path component"):
        api.submit_video(client, REMIX, {"prompt": "remix"}, source_task_id=task)
    client.request.assert_not_called()


@pytest.mark.parametrize("operation,submit_body,status,expected_family", [
    (MAGI, {"id": "qvideo-x"}, {"status": "succeeded", "content": {"video_url": "https://cdn.example/a.mp4"}}, MAGI),
    (DASHSCOPE, {"output": {"task_id": "qvideo-x"}}, {"output": {"task_status": "SUCCEEDED",
                                                                  "video_url": "https://cdn.example/a.mp4"}}, WAN_TASKS),
    ("/compat/vendors/mtree/Berry1.0/v1/generation", {"output": {"task_id": "qvideo-x"}},
     {"output": {"task_status": "SUCCEEDED", "video_url": ["https://cdn.example/a.mp4"]}},
     "/compat/vendors/mtree/Berry1.0/v1/generation"),
])
def test_raw_native_jobs_use_correct_id_namespace_and_get(operation, submit_body, status, expected_family):
    client = replies(submit_body, status)
    task, family, raw = api.submit_video(client, operation, {"custom_field": True})
    assert (task, family, raw) == ("qvideo-x", expected_family, submit_body)
    if operation == DASHSCOPE:
        assert client.request.call_args.kwargs["headers"] == {"X-DashScope-Async": "enable"}
    url, meta = api.wait_video(client, task, family)
    assert url == "https://cdn.example/a.mp4" and meta["status"] == status
    assert client.request.call_args.args == ("GET", f"{expected_family}/qvideo-x")


def test_fal_status_and_result_are_separate_safe_gets():
    family = VIDEO_ROUTES["/queue/minimax/h3-max/text-to-video"].family
    status = {"status": "COMPLETED", "response_url": "https://foreign.example/do-not-use"}
    result = {"video": {"url": "https://media.example/clip.mp4"}, "usage": {"output_seconds": 5}}
    client = replies(status, result)
    assert api.wait_video(client, "qvideo-22", family) == (
        result["video"]["url"], {"task_id": "qvideo-22", "task_family": family, "status": status, "result": result})
    assert [c.args for c in client.request.call_args_list] == [
        ("GET", "/queue/minimax/h3-max/requests/qvideo-22/status"),
        ("GET", "/queue/minimax/h3-max/requests/qvideo-22"),
    ]
    client = replies({**status, "result": result})
    assert api.wait_video(client, "qvideo-22", family)[0] == result["video"]["url"]
    assert client.request.call_count == 1


def test_openai_output_video_index():
    value = {"status": "completed", "task_result": {"videos": [{"url": "https://a.example/1.mov"},
                                                               {"url": "https://a.example/2.mov"}]}}
    assert api.wait_video(replies(value), "id1", OPENAI_VIDEO, result_index=1)[0] == "https://a.example/2.mov"
    with pytest.raises(RuntimeError, match="result_index=2"):
        api.wait_video(replies(value), "id1", OPENAI_VIDEO, result_index=2)


def test_berry_response_preserves_order_and_usage():
    family = "/compat/vendors/mtree/Berry1.0/v1/generation"
    # Public BerryTask success example. Multi-output jobs use the same URL array.
    raw = {
        "code": "200", "message": "Success", "request_id": "example-request-id",
        "output": {"task_id": "example-task-id", "task_status": "SUCCEEDED",
                   "video_url": ["https://example.com/result.mp4"]},
        "usage": {"duration": 5, "input_video_duration": 0, "output_video_duration": 5, "resolution": "1080P"},
    }
    url, meta = api.wait_video(replies(raw), "example-task-id", family)
    assert url == "https://example.com/result.mp4" and meta["result"] == raw
    raw["output"]["video_url"].append("https://example.com/result-2.mp4")
    assert api.wait_video(replies(raw), "example-task-id", family, result_index=1)[0].endswith("/result-2.mp4")
    for index in (-1, 2):
        with pytest.raises(RuntimeError, match=f"result_index={index}"):
            api.wait_video(replies(raw), "example-task-id", family, result_index=index)
    raw["output"]["video_url"] = []
    with pytest.raises(RuntimeError, match="did not include a video URL"):
        api.wait_video(replies(raw), "example-task-id", family)


@pytest.mark.parametrize("family,extra", [
    ("/queue/alibaba/wan-3.0", {"usage": {"input_seconds": 0, "output_seconds": 2, "billing_seconds": 2}}),
    ("/queue/fal-ai/vidu", {"cover_image": {"url": "https://example.com/cover.jpeg"}, "seed": 41}),
    ("/queue/kling/v4", {"usage": {"input_duration": 0.0, "output_duration": 5.041}}),
    ("/queue/fal-ai/kling-video", {}),
    ("/queue/fal-ai/veo3.1", {}),
])
def test_queue_video_response_keeps_provider_fields(family, extra):
    result = {"video": {"url": "https://example.com/generated.mp4", "content_type": "video/mp4"}, **extra}
    client = replies({"status": "COMPLETED", "request_id": "qvideo-example", "result": result})
    url, meta = api.wait_video(client, "qvideo-example", family)
    assert url == result["video"]["url"] and meta["result"] == result


def test_queue_completed_status_with_no_url_uses_result_endpoint():
    family = "/queue/fal-ai/veo3.1"
    client = replies({"status": "COMPLETED", "result": {"video": {"content_type": "video/mp4"}}},
                     {"video": {"url": "https://example.com/generated.mp4"}})
    assert api.wait_video(client, "qvideo-example", family)[0] == "https://example.com/generated.mp4"
    assert [call.args for call in client.request.call_args_list] == [
        ("GET", f"{family}/requests/qvideo-example/status"), ("GET", f"{family}/requests/qvideo-example")]


@pytest.mark.parametrize("family,value,match", [
    (SEEDANCE, {"status": "failed", "error": {"code": "CannotGenerate"}}, "CannotGenerate"),
    (SEEDANCE, {"status": "cancelled"}, "cancelled"),
    (SEEDANCE, {"status": "expired"}, "expired"),
    ("/queue/minimax/h3", {"status": "FAILED", "detail": [{"type": "unsupported"}]}, "unsupported"),
    ("/queue/bytedance/seedance-2.0", {"status": "COMPLETED", "detail": [{"type": "failed-job"}]}, "failed-job"),
    ("/compat/vendors/mtree/Berry1.0/v1/generation", {
        "code": "upstream_error", "message": "Generation failed", "request_id": "request-example",
        "output": {"task_id": "qvideo-33", "task_status": "FAILED", "code": "upstream_error",
                   "message": "Generation failed"}}, "upstream_error"),
    (WAN_TASKS, {"output": {"task_id": "qvideo-33", "task_status": "FAILED", "code": "TaskFailed",
                            "message": "Video generation failed"}}, "TaskFailed"),
    (WAN_TASKS, {"output": {"task_id": "qvideo-33", "task_status": "UNKNOWN"}}, "UNKNOWN"),
    (MAGI, {"status": "failed", "error": {"code": "InputSensitiveContentDetected"}}, "InputSensitiveContentDetected"),
    ("/queue/alibaba/wan-3.0", {"status": "COMPLETED", "detail": {"loc": ["body"], "msg": "Generation failed",
                                                                  "type": "InvalidParameter"}}, "InvalidParameter"),
    ("/queue/kling/v4", {"status": "COMPLETED", "detail": {"loc": ["body"], "msg": "Video generation failed",
                                                          "type": "upstream_error"}}, "upstream_error"),
])
def test_failed_task_keeps_recovery_handle_without_resubmission(family, value, match):
    client = replies(value)
    with pytest.raises(RuntimeError, match=match) as err:
        api.wait_video(client, "qvideo-33", family)
    assert "qvideo-33" in str(err.value) and family in str(err.value)
    assert client.request.call_count == 1 and client.request.call_args.args[0] == "GET"


def test_deadline_and_interrupt_preserve_task(monkeypatch, caplog):
    now = [0.0]
    def advance(seconds):
        now[0] += seconds
    monkeypatch.setattr(api, "time", SimpleNamespace(monotonic=lambda: now[0], sleep=advance))
    client = replies({"status": "creating_assets"}, {"status": "running"})
    with pytest.raises(RuntimeError, match="qvideo-99"):
        api.wait_video(client, "qvideo-99", SEEDANCE, interval=1, timeout=2)
    assert client.request.call_count == 2
    assert all(c.args[0] == "GET" for c in client.request.call_args_list)
    assert [c.kwargs["timeout"].total for c in client.request.call_args_list] == [2, 1]
    class Interrupt(BaseException):
        pass
    def stop():
        raise Interrupt
    with caplog.at_level(logging.INFO), pytest.raises(Interrupt):
        api.wait_video(client, "qvideo-99", SEEDANCE, check_interrupt=stop)
    assert "qvideo-99" in caplog.text


def test_node_download_preserves_video_and_audio_in_native_file(monkeypatch, tmp_path):
    class FakeVideoFromFile:
        def __init__(self, path):
            self.path = Path(path)
    monkeypatch.setitem(sys.modules, "folder_paths", SimpleNamespace(get_temp_directory=lambda: str(tmp_path)))
    monkeypatch.setitem(sys.modules, "comfy.model_management", SimpleNamespace(
        throw_exception_if_processing_interrupted=lambda: None))
    monkeypatch.setitem(sys.modules, "comfy_api.input_impl", SimpleNamespace(VideoFromFile=FakeVideoFromFile))
    client = replies({"id": "qvideo-a"}, {"status": "succeeded", "content": {
        "video_url": "https://cdn.example/with-audio.mov"}})
    client.download_to.side_effect = lambda url, path: Path(path).write_bytes(b"unchanged original file")
    monkeypatch.setattr(nodes.QiniuClient, "from_env", lambda: client)
    video, task, raw = nodes.QiniuSeedanceTextToVideo().generate(SEEDANCE_MODELS[3], "move", duration=4)
    assert isinstance(video, FakeVideoFromFile) and video.path.suffix == ".mov"
    assert video.path.read_bytes() == b"unchanged original file"
    assert task == "qvideo-a" and json.loads(raw)["result"]["content"]["video_url"].endswith(".mov")
    assert [c.args[0] for c in client.request.call_args_list] == ["POST", "GET"]
