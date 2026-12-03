import base64
import json
import sys
from io import BytesIO
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest
import requests
import torch
from PIL import Image

from qiniu_comfy.nodes import image as nodes
from qiniu_comfy.qiniu_maas.image_io import encode_png
from qiniu_comfy.qiniu_maas.image_queue import QUEUE_ROUTES


def api_response(value, *, sse=False):
    response = requests.Response()
    response.status_code = 200
    response.headers["Content-Type"] = "text/event-stream" if sse else "application/json"
    response.headers["X-Reqid"] = "test-request"
    response._content = value.encode() if sse else json.dumps(value).encode()
    response._content_consumed = True
    return response


@pytest.fixture
def client(monkeypatch):
    fake = Mock()
    monkeypatch.setattr(nodes.QiniuClient, "from_env", lambda: fake)
    return fake


@pytest.fixture
def mock_comfy(monkeypatch):
    management = ModuleType("comfy.model_management")
    management.throw_exception_if_processing_interrupted = lambda: None
    monkeypatch.setitem(sys.modules, "comfy", ModuleType("comfy"))
    monkeypatch.setitem(sys.modules, "comfy.model_management", management)
    api = ModuleType("comfy_api.latest")
    api.io = SimpleNamespace(SVG=SimpleNamespace(Type=lambda data: SimpleNamespace(data=data)))
    monkeypatch.setitem(sys.modules, "comfy_api", ModuleType("comfy_api"))
    monkeypatch.setitem(sys.modules, "comfy_api.latest", api)


def image_encoded(width=3, height=2, color=(4, 5, 6, 7)):
    buffer = BytesIO()
    Image.new("RGBA", (width, height), color).save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def assert_path(client, path):
    assert client.request.call_args.args == ("POST", path)
    return client.request.call_args.kwargs


def test_openai_generation_outputs_all_sizes_urls_masks_and_raw_usage(client):
    encoded = image_encoded()
    payload = {"data": [{"b64_json": encoded}, {"url": "https://cdn.example/result"}], "usage": {"total_tokens": 5}}
    client.request.return_value = api_response(payload)
    client.download.return_value = base64.b64decode(image_encoded(width=9))
    result = nodes.QiniuTextToImage().run("openai/gpt-image-2", "draw", quality="high",
                                         options_json='{"quality":"low","vendor":{"flag":false}}')
    kwargs = assert_path(client, "/bypass/openai/v1/images/generations")
    assert kwargs["json"] == {"model": "openai/gpt-image-2", "prompt": "draw", "quality": "low", "vendor": {"flag": False}}
    assert not kwargs["stream"]
    images, raw, urls, masks, vectors, reqid = result
    assert [list(item.shape) for item in images] == [[1, 2, 3, 3], [1, 2, 9, 3]]
    assert masks[0][0, 0, 0].item() == pytest.approx(1 - 7 / 255)
    assert json.loads(raw) == payload
    assert json.loads(urls) == ["https://cdn.example/result"]
    assert vectors == [] and reqid == "test-request"
    client.download.assert_called_once_with("https://cdn.example/result")


def test_edit_multipart_keeps_image_order_and_comfy_mask_semantics(client):
    image = torch.stack([torch.zeros(2, 3, 3), torch.ones(2, 3, 3)])
    mask = torch.tensor([[[1.0, 0, 0.5], [0, 0, 0]]])
    client.request.return_value = api_response({"data": [{"b64_json": image_encoded()}]})
    nodes.QiniuImageEdit().run("openai/gpt-image-2", "edit", image=image, mask=mask,
                               options_json='{"output_compression":0,"vendor_flag":false}')
    kwargs = assert_path(client, "/bypass/openai/v1/images/edits")
    assert kwargs["data"]["output_compression"] == "0"
    assert kwargs["data"]["vendor_flag"] == "false"
    assert "json" not in kwargs
    files = kwargs["files"]
    assert [field for field, file in files] == ["image[]", "image[]", "mask"]
    assert [Image.open(BytesIO(file[1])).getpixel((0, 0)) for _, file in files[:2]] == [(0, 0, 0), (255, 255, 255)]
    alpha = Image.open(BytesIO(files[2][1][1])).getchannel("A")
    assert [alpha.getpixel((x, 0)) for x in range(3)] == [0, 255, 128]


def test_edit_json_refs_and_validation_before_billing(client):
    options = {"images": [{"file_id": "file-ref"}, {"image_url": "https://cdn.example/ref"}],
               "markup": {"file_id": "markup-ref"}}
    client.request.return_value = api_response({"data": [{"b64_json": image_encoded()}]})
    nodes.QiniuImageEdit().run("model", "edit", protocol=nodes.OPENAI_COMPATIBLE, options_json=json.dumps(options))
    assert assert_path(client, "/v1/images/edits")["json"] == {"model": "model", "prompt": "edit", **options}
    with pytest.raises(ValueError, match="one of mask and markup"):
        nodes.QiniuImageEdit().run("model", "edit", options_json='{"image":"url","mask":"x","markup":"y"}')
    with pytest.raises(ValueError, match="same dimensions"):
        nodes.QiniuImageEdit().run("model", "edit", image=torch.zeros(1, 2, 3, 3), mask=torch.zeros(1, 3, 2))
    assert client.request.call_count == 1


def test_compatible_wired_batch_uses_json_images_references(client):
    client.request.return_value = api_response({"data": [{"b64_json": image_encoded()}]})
    node = nodes.QiniuImageEdit()
    image = torch.zeros(2, 2, 3, 3)
    node.run("minimax/minimax-h3-image", "edit", protocol=nodes.OPENAI_COMPATIBLE, image=image,
             options_json='{"area":"2K","aspect_ratio":"16:9"}')
    body = assert_path(client, "/v1/images/edits")["json"]
    assert set(body) == {"model", "prompt", "area", "aspect_ratio", "images"}
    assert len(body["images"]) == 2 and body["images"][0]["image_url"].startswith("data:image/png;base64,")
    node.run("openai/gpt-image-2", "edit", encoding="json", image=image, mask=torch.zeros(1, 2, 3))
    native = assert_path(client, "/bypass/openai/v1/images/edits")["json"]
    assert isinstance(native["image"], list) and native["mask"]["image_url"].startswith("data:image/png;base64,")


def test_openai_sse_takes_final_image_preserves_partials_and_rejects_interruption(client):
    final = {"type": "image_edit.completed", "b64_json": image_encoded(), "usage": {"total_tokens": 7}}
    partial = {"type": "image_edit.partial_image", "b64_json": "incomplete"}
    events = f"event: image_edit.partial_image\ndata: {json.dumps(partial)}\n\nevent: image_edit.completed\ndata: {json.dumps(final)}\n\n"
    client.request.return_value = api_response(events, sse=True)
    result = nodes.QiniuImageEdit().run("m", "p", stream=True, options_json='{"image":"url"}')
    assert client.request.call_args.kwargs["stream"]
    assert len(result[0]) == 1
    assert json.loads(result[1])["events"][0]["data"] == partial
    client.request.return_value = api_response(f"data: {json.dumps(partial)}\n\n", sse=True)
    with pytest.raises(ValueError, match="no final image"):
        nodes.QiniuTextToImage().run("m", "p", stream=True)
    client.request.return_value = api_response('event: error\ndata: {"error":{"message":"safety block"}}\n\n', sse=True)
    with pytest.raises(RuntimeError, match="safety block"):
        nodes.QiniuTextToImage().run("m", "p", stream=True)


def test_gemini_vertex_and_compatible_use_separate_protocols(client):
    encoded = image_encoded()
    vertex = {"candidates": [{"content": {"parts": [
        {"thought": True, "inlineData": {"mimeType": "image/png", "data": "draft"}},
        {"text": "final"}, {"inlineData": {"mimeType": "image/png", "data": encoded}}]}, "finishReason": "STOP"}]}
    client.request.return_value = api_response(vertex)
    node = nodes.QiniuGeminiImage()
    wire = torch.zeros(2, 2, 3, 3)
    options = {"generationConfig": {"imageConfig": {"aspectRatio": "3:2"}}, "tools": [{"googleSearch": {}}]}
    default_model = node.INPUT_TYPES()["required"]["model"][1]["default"]
    result = node.run(default_model, "change", image=wire, options_json=json.dumps(options))
    body = assert_path(client, "/bypass/vertex/v1/models/google/gemini-3.1-flash-image:generateContent")["json"]
    assert body["generationConfig"]["responseModalities"] == ["TEXT", "IMAGE"]
    assert body["generationConfig"]["imageConfig"] == {"aspectRatio": "3:2"}
    assert len(body["contents"][0]["parts"]) == 3
    assert len(result[0]) == 1 and json.loads(result[1]) == vertex
    delta = {"choices": [{"delta": {"images": [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + encoded}}]}}]}
    client.request.return_value = api_response("data: " + json.dumps(delta) + "\n\ndata: [DONE]\n\n", sse=True)
    result = node.run("gemini-test", "change", protocol=nodes.CHAT_COMPATIBLE, image=wire, stream=True,
                      options_json='{"image_config":{"image_size":"2K"}}')
    body = assert_path(client, "/bypass/openai/v1/chat/completions")["json"]
    assert body["image_config"] == {"image_size": "2K"}
    assert len(body["messages"][0]["content"]) == 3
    assert "contents" not in body and len(result[0]) == 1


def test_vertex_stream_terminal_metadata_and_incomplete_gemini_rejection(client):
    initial = {"candidates": [{"content": {"parts": [{"inlineData": {"data": image_encoded(), "mimeType": "image/png"}}]}}]}
    final = {"candidates": [{"finishReason": "STOP"}], "usageMetadata": {"totalTokenCount": 12}}
    incomplete = "id: event-1\nretry: 5000\ndata: " + json.dumps(initial) + "\n\n"
    client.request.return_value = api_response(incomplete + "data: " + json.dumps(final) + "\n\n", sse=True)
    node = nodes.QiniuGeminiImage()
    images, raw, *_ = node.run("gemini-image", "draw", stream=True)
    kwargs = assert_path(client, "/bypass/vertex/v1/models/gemini-image:streamGenerateContent")
    assert kwargs["params"] == {"alt": "sse"} and len(images) == 1
    first, last = json.loads(raw)["events"]
    assert first["id"] == "event-1" and first["retry"] == "5000" and last["data"] == final
    client.request.return_value = api_response(incomplete, sse=True)
    with pytest.raises(ValueError, match="terminal event"):
        node.run("gemini-image", "draw", stream=True)


def test_seedream_layer_decomposition_and_vector_output(client, mock_comfy):
    client.request.return_value = api_response({"data": [{"b64_json": image_encoded(), "name": "Layer 1", "z_index": 1}]})
    output = nodes.QiniuSeedreamImage().run("bytedance/doubao-seedream-5.0-flash", "", image=torch.ones(1, 2, 3, 4),
                                           options_json='{"layer_decomposition":"auto","watermark":false}')
    body = assert_path(client, "/volcengine/v3/images/generations")["json"]
    assert body["image"].startswith("data:image/png;base64,") and body["watermark"] is False
    assert json.loads(output[1])["data"][0]["name"] == "Layer 1"
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'
    client.request.return_value = api_response({"data": [{"b64_json": base64.b64encode(svg).decode()}],
                                               "output_format": "svg", "svg_usage": {"total_tokens": 7}})
    output = nodes.QiniuTextToImage().run("openai/gpt-image-2.6-flare", "vector", output_format="svg")
    assert output[0] == [] and output[4][0].data[0].getvalue() == svg


def test_fal_submit_then_resume_uses_documented_shared_query_root(client, mock_comfy):
    route = "/queue/openai/gpt-image-2.6/sunburst/edit"
    root = "/queue/openai/gpt-image-2.6"
    task = "qimage-42"
    url = "https://cdn.example/result.png"
    submitted = {"request_id": task, "status_url": "https://unrelated.example/status"}
    status = {"status": "COMPLETED", "metrics": {"inference_time": 2}}
    client.request.side_effect = [api_response(submitted), api_response(status), api_response({"images": [{"url": url}]})]
    client.download.return_value = base64.b64decode(image_encoded())
    task_id, result_route, raw = nodes.QiniuImageQueueSubmit().run(route, "edit", '{"image_urls":["https://cdn.example/in"]}',
                                                                 fal_webhook="https://app.example/callback")
    assert (task_id, result_route) == (task, root) and json.loads(raw) == submitted
    output = nodes.QiniuImageTaskResult().run(task_id, result_route)
    assert [call.args for call in client.request.call_args_list] == [
        ("POST", route), ("GET", f"{root}/requests/{task}/status"), ("GET", f"{root}/requests/{task}")]
    assert json.loads(output[1])["status"] == status and json.loads(output[2]) == [url]
    assert len(QUEUE_ROUTES) == 23


def test_failed_fal_terminal_and_legacy_compatible_task(client, mock_comfy):
    client.request.return_value = api_response({"status": "COMPLETED", "detail": [{"msg": "No image generated"}]})
    with pytest.raises(RuntimeError, match="No image generated"):
        nodes.QiniuImageTaskResult().run("qimage-44", "/queue/fal-ai/kling-image")
    submit = {"task_id": "chatimagegen-1-u", "status": "submitted"}
    terminal = {"task_id": submit["task_id"], "status": "succeed", "data": [{"b64_json": image_encoded()}]}
    client.request.side_effect = [api_response(submit), api_response(terminal)]
    output = nodes.QiniuTextToImage().run("kling", "draw", protocol=nodes.OPENAI_COMPATIBLE)
    assert client.request.call_args.args == ("GET", "/v1/images/tasks/chatimagegen-1-u")
    assert json.loads(output[1])["submission"] == submit
    with pytest.raises(ValueError, match="Invalid image task ID"):
        nodes.QiniuImageTaskResult().run("../other", "/queue/openai/gpt-image-2")


def test_async_timeout_is_resumable_and_performs_no_new_submit(client, monkeypatch, mock_comfy):
    from qiniu_comfy.qiniu_maas import image_queue

    client.request.return_value = api_response({"status": "IN_PROGRESS"})
    clock = SimpleNamespace(value=0.0)
    monkeypatch.setattr(image_queue, "time", SimpleNamespace(monotonic=lambda: clock.value,
                        sleep=lambda delay: setattr(clock, "value", clock.value + delay)))
    with pytest.raises(TimeoutError, match="qimage-company.user"):
        nodes.QiniuImageTaskResult().run("qimage-company.user", "/queue/fal-ai/kling-image", 1, 2)
    assert client.request.call_count == 1 and client.request.call_args.args[0] == "GET"
    assert client.request.call_args.kwargs["timeout"].total == 1 and clock.value == 1


def test_fal_result_get_uses_only_remaining_status_budget(client, monkeypatch, mock_comfy):
    from qiniu_comfy.qiniu_maas import image_queue

    clock = SimpleNamespace(value=0)
    monkeypatch.setattr(image_queue, "time", SimpleNamespace(monotonic=lambda: clock.value))

    def get(method, path, timeout):
        assert method == "GET"
        if path.endswith("/status"):
            assert timeout.total == 10
            clock.value = 7
            return api_response({"status": "COMPLETED"})
        assert timeout.total == 3 and timeout.connect_timeout == 3
        return api_response({"images": [{"url": "https://cdn.example/image.png"}]})

    client.request.side_effect = get
    client.download.return_value = base64.b64decode(image_encoded())
    result = nodes.QiniuImageTaskResult().run("qimage-test", "/queue/openai/gpt-image-2", timeout_seconds=10)
    assert len(result[0]) == 1


def test_gif_returns_frames_in_one_batch(client):
    frames = [Image.new("RGB", (3, 4), color) for color in ("black", "white")]
    buffer = BytesIO()
    frames[0].save(buffer, format="GIF", save_all=True, append_images=frames[1:], duration=100)
    client.request.return_value = api_response({"data": [{"b64_json": base64.b64encode(buffer.getvalue()).decode()}]})
    images, _, _, masks, *_ = nodes.QiniuTextToImage().run("openai/gpt-image-2.6-flare", "animate", output_format="gif")
    assert len(images) == 1 and images[0].shape == (2, 4, 3, 3)
    assert images[0][0].sum() == 0 and images[0][1].min() == 1
    assert masks[0].shape == (2, 4, 3) and masks[0].sum() == 0


def test_png_encoder_frame_preserves_alpha_and_input_precision():
    image = torch.tensor([[[[0., 1., 0.5, 0.25]]], [[[1., 0., 0., 1.]]]])
    assert Image.open(BytesIO(encode_png(image, 0))).getpixel((0, 0)) == (0, 255, 128, 64)
    assert Image.open(BytesIO(encode_png(image, 1))).getpixel((0, 0)) == (255, 0, 0, 255)
