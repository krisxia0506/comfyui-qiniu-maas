import base64
import json
from io import BytesIO
from unittest.mock import Mock

import pytest
import requests

from qiniu_comfy.nodes import text as nodes
from qiniu_comfy.qiniu_maas.text import read_text_response


def response(payload, *, event_stream=False):
    if not isinstance(payload, str):
        payload = json.dumps(payload, ensure_ascii=False)
    result = requests.Response()
    result.status_code = 200
    result.headers.update({
        "Content-Type": "text/event-stream; charset=utf-8" if event_stream else "application/json",
        "Http_x_reqid": "trace-1",
    })
    result.raw = BytesIO(payload.encode())
    return result


@pytest.fixture
def send(monkeypatch):
    client = Mock()
    monkeypatch.setattr(nodes.QiniuClient, "from_env", lambda: client)
    return client.request


def event(data, name=None):
    if not isinstance(data, str):
        data = json.dumps(data, ensure_ascii=False)
    return (f"event: {name}\n" if name else "") + f"data: {data}\n\n"


def test_text_nodes_have_stable_ids_and_bypass_chat_default():
    assert set(nodes.NODE_CLASS_MAPPINGS) == set(nodes.NODE_DISPLAY_NAME_MAPPINGS) == {
        "QiniuChat", "QiniuMessages", "QiniuResponses", "QiniuGeminiGenerateContent", "QiniuGeminiInteractions",
    }
    for cls in nodes.NODE_CLASS_MAPPINGS.values():
        assert cls.CATEGORY == "Qiniu Cloud/Text"
        assert cls.RETURN_NAMES == ("text", "response_json", "response_id", "request_id")
        assert {"model", "prompt"} <= set(cls.INPUT_TYPES()["required"])
        assert {"request_json", "stream"} <= set(cls.INPUT_TYPES()["optional"])
    assert nodes.QiniuChat.INPUT_TYPES()["optional"]["endpoint"][0] == [
        "/bypass/openai/v1/chat/completions", "/bypass/openai/v1beta/chat/completions",
    ]
    assert "endpoint" not in nodes.QiniuMessages.INPUT_TYPES()["optional"]


def test_chat_normal_entry_point_preserves_native_fields_and_exact_json(send):
    tool = {"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}
    payload = {
        "model": "native", "messages": [{"role": "user", "content": [
            {"type": "text", "text": "图中是什么？"},
            {"type": "image_url", "image_url": {"url": "https://example.com/image.png"}},
        ]}], "tools": [tool], "tool_choice": "auto", "n": 2, "response_format": {"type": "json_object"},
        "stream": False, "vendor_extension": {"future": [1, 2]},
    }
    raw = json.dumps({
        "id": "chat-1", "choices": [
            {"index": 0, "message": {"content": '{"answer":"猫"}', "tool_calls": [{"id": "tc-1"}]}},
            {"index": 1, "message": {"content": "other"}},
        ], "usage": {"prompt_tokens": 4}, "vendor_extension": {"data": 1},
    }, ensure_ascii=False, indent=2)
    send.return_value = response(raw)
    assert nodes.QiniuChat().generate("unused", "unused", endpoint=nodes.CHAT_PATHS[1],
                                     stream=True, request_json=json.dumps(payload)) == (
        '{"answer":"猫"}', raw, "chat-1", "trace-1",
    )
    send.assert_called_once_with("POST", nodes.CHAT_PATHS[1], json=payload, params=None, headers=None, stream=False)


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_chat_stream_preserves_choice_indices_tools_usage_and_sse_id(newline, send):
    frames = [
        {"id": "chat-1", "choices": [{"index": 1, "delta": {"content": "other"}}]},
        {"choices": [{"index": 0, "delta": {"content": "一"}}]},
        {"choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "id": "tool-1"}]}}]},
        {"choices": [{"index": 0, "delta": {"content": "二"}, "finish_reason": "stop"}]},
        {"choices": [], "usage": {"completion_tokens": 3}},
    ]
    sse = "\ufeff: keepalive\nid: 9\nretry: 200\n" + "".join(event(item) for item in frames) + event("[DONE]")
    send.return_value = response(sse.replace("\n", newline), event_stream=True)
    text, raw, response_id, request_id = nodes.QiniuChat().generate("demo", "hello", system_prompt="system", stream=True)
    assert send.call_args.args == ("POST", "/bypass/openai/v1/chat/completions")
    assert send.call_args.kwargs["json"]["messages"] == [
        {"role": "system", "content": "system"}, {"role": "user", "content": "hello"},
    ]
    assert (text, response_id, request_id) == ("一二", "chat-1", "trace-1")
    records = json.loads(raw)
    assert records[0] == {"event": "message", "id": "9", "retry": "200", "data": frames[0]}
    assert [r["data"] for r in records] == [*frames, "[DONE]"]


def test_messages_native_blocks_beta_headers_and_max_tokens(send):
    content = [{"type": "text", "text": "OK"}, {"type": "tool_use", "name": "get_data", "input": {"a": 1}}]
    send.return_value = response({"id": "m-1", "content": content, "usage": {"input_tokens": 3}})
    body = {
        "system": [{"type": "text", "text": "cached", "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "url", "url": "https://example.com/image.png"}},
        ]}], "max_tokens": 321, "thinking": {"type": "adaptive"}, "output_config": {"effort": "high"},
    }
    text, raw, response_id, _ = nodes.QiniuMessages().generate(
        "claude-test", "", max_tokens=12, system_prompt="overridden", anthropic_beta="beta-a,beta-b",
        request_json=json.dumps(body),
    )
    assert send.call_args.args == ("POST", "/bypass/anthropic/v1/messages")
    assert send.call_args.kwargs["json"] == {"model": "claude-test", "stream": False, **body}
    assert send.call_args.kwargs["headers"] == {"anthropic-version": "2023-06-01", "anthropic-beta": "beta-a,beta-b"}
    assert (text, response_id) == ("OK", "m-1")
    assert json.loads(raw)["content"] == content


def test_messages_stream_text_across_blocks_without_thinking_or_tool_fragments(send):
    frames = [
        ("message_start", {"message": {"id": "m-2"}}),
        ("content_block_start", {"content_block": {"type": "text", "text": "你"}}),
        ("content_block_delta", {"delta": {"type": "thinking_delta", "thinking": "omit"}}),
        ("content_block_delta", {"delta": {"type": "input_json_delta", "partial_json": "{}"}}),
        ("content_block_delta", {"delta": {"type": "text_delta", "text": "好"}}),
        ("message_stop", {}),
    ]
    send.return_value = response("".join(event({"type": name, **body}, name) for name, body in frames), event_stream=True)
    text, raw, rid, _ = nodes.QiniuMessages().generate("claude", "test", stream=True)
    assert (text, rid) == ("你好", "m-2")
    assert [record["event"] for record in json.loads(raw)] == [name for name, _ in frames]


@pytest.mark.parametrize("widget,expected", [("/v1/messages", "2023-06-01"), ("2025-01-01", "2025-01-01")])
def test_messages_version_widget_always_calls_the_native_route(send, widget, expected):
    send.return_value = response({"id": "m", "content": []})
    nodes.QiniuMessages().generate("claude", "hi", anthropic_version=widget)
    assert send.call_args.args == ("POST", "/bypass/anthropic/v1/messages")
    assert send.call_args.kwargs["headers"] == {"anthropic-version": expected}


def test_responses_native_input_objects_state_and_tools(send):
    params = {"input": [{"type": "function_call_output", "call_id": "call-1", "output": "42"}],
              "tools": [{"type": "web_search"}], "reasoning": {"effort": "low"}, "text": {"format": {"type": "json_object"}}}
    result = {"id": "resp-2", "output": [
        {"type": "reasoning", "summary": []}, {"type": "function_call", "arguments": "{}"},
    ], "status": "completed", "usage": {}}
    send.return_value = response(result)
    text, raw, rid, _ = nodes.QiniuResponses().generate(
        "gpt", "", previous_response_id="resp-1", system_prompt="help", request_json=json.dumps(params),
    )
    assert send.call_args.args == ("POST", "/bypass/openai/v1/responses")
    assert send.call_args.kwargs["json"] == {
        "model": "gpt", "stream": False, "previous_response_id": "resp-1", "instructions": "help", **params,
    }
    assert (text, json.loads(raw), rid) == ("", result, "resp-2")


def test_responses_stream_uses_final_output_once(send):
    final = {"id": "resp-1", "output": [
        {"type": "message", "content": [{"type": "output_text", "text": "fine"}]},
    ]}
    frames = [{"type": "response.created", "response": {"id": "resp-1"}},
              {"type": "response.output_text.delta", "delta": "fine"},
              {"type": "response.output_text.done", "text": "fine"},
              {"type": "response.completed", "response": final}]
    send.return_value = response("".join(event(frame) for frame in frames), event_stream=True)
    text, raw, rid, _ = nodes.QiniuResponses().generate("gpt", "go", request_json='{"stream":true}')
    assert (text, rid, send.call_args.kwargs["stream"]) == ("fine", "resp-1", True)
    assert [record["data"] for record in json.loads(raw)] == frames


def test_multiline_sse_keeps_one_json_fragment_across_crlf_lines():
    sse = (
        "event: response.output_text.delta\r\nid: part-1\r\n"
        'data: {"type": "response.output_text.delta",\r\ndata: "delta": "好"}\r\n\r\n'
        'event: response.completed\r\ndata: {"response":{"id":"r1"}}\r\n\r\n'
    )
    text, raw, rid, _ = read_text_response("responses", response(sse, event_stream=True), True)
    assert (text, rid) == ("好", "r1")
    assert json.loads(raw)[0] == {
        "id": "part-1", "event": "response.output_text.delta", "data": {"type": "response.output_text.delta", "delta": "好"},
    }


@pytest.mark.parametrize("stream", [False, True])
def test_vertex_uses_path_mode_and_native_parts(stream, send):
    options = {"contents": [{"role": "user", "parts": [
        {"text": "describe this"}, {"fileData": {"fileUri": "gs://example/img.jpg", "mimeType": "image/jpeg"}},
    ]}], "generationConfig": {"responseMimeType": "application/json"}, "safetySettings": []}
    result = {"responseId": "vertex-1", "candidates": [{"content": {"parts": [
        {"text": "omit", "thought": True}, {"text": "visible"}, {"functionCall": {"name": "x"}},
    ]}, "finishReason": "STOP"}]}
    send.return_value = response(event(result) if stream else result, event_stream=stream)
    text, raw, rid, _ = nodes.QiniuGeminiGenerateContent().generate(
        "google/gemini:test", "unused", api_version="v1beta", stream=stream, system_prompt="system", request_json=json.dumps(options),
    )
    action = "streamGenerateContent" if stream else "generateContent"
    assert send.call_args.args == ("POST", f"/bypass/vertex/v1beta/models/google/gemini:test:{action}")
    assert send.call_args.kwargs["json"] == {"systemInstruction": {"parts": [{"text": "system"}]}, **options}
    assert send.call_args.kwargs["params"] == ({"alt": "sse"} if stream else None)
    assert (text, rid) == ("visible", "vertex-1")
    assert (json.loads(raw)[0]["data"] if stream else json.loads(raw)) == result


def test_interactions_step_text_and_previous_id(send):
    result = {"id": "interaction-2", "steps": [
        {"type": "thought", "summary": [{"type": "text", "text": "omit"}]},
        {"type": "model_output", "content": [{"type": "text", "text": "answer"}]},
    ]}
    send.return_value = response(result)
    text, raw, rid, _ = nodes.QiniuGeminiInteractions().generate(
        "gemini", "question", api_version="v1beta", previous_interaction_id="interaction-1",
        system_prompt="system", api_revision="2026-05-20", request_json='{"store":false,"tools":[{"type":"google_search"}]}',
    )
    assert send.call_args.args == ("POST", "/bypass/gemini/v1beta/interactions")
    assert send.call_args.kwargs["headers"] == {"Api-Revision": "2026-05-20"}
    assert send.call_args.kwargs["json"] == {
        "model": "gemini", "stream": False, "input": "question", "previous_interaction_id": "interaction-1",
        "system_instruction": "system", "store": False, "tools": [{"type": "google_search"}],
    }
    assert (text, json.loads(raw), rid) == ("answer", result, "interaction-2")


def test_interactions_stream_supports_steps_and_usage():
    frames = [{"event_type": "interaction.created", "interaction": {"id": "i1"}},
              {"event_type": "step.delta", "delta": {"type": "thought_summary", "text": "omit"}},
              {"event_type": "step.delta", "delta": {"type": "text", "text": "yes"}},
              {"event_type": "interaction.completed", "interaction": {"usage": {"total_tokens": 3}}}]
    result = read_text_response("interactions", response("".join(event(x) for x in frames), event_stream=True), True)
    assert (result[0], result[2]) == ("yes", "i1")
    assert [record["data"] for record in json.loads(result[1])] == frames


@pytest.mark.parametrize("cls,content_path,data_path", [
    (nodes.QiniuChat, ("messages", 0, "content"), ("image_url", "url")),
    (nodes.QiniuMessages, ("messages", 0, "content"), ("source", "data")),
    (nodes.QiniuResponses, ("input", 0, "content"), ("image_url",)),
    (nodes.QiniuGeminiGenerateContent, ("contents", 0, "parts"), ("inlineData", "data")),
    (nodes.QiniuGeminiInteractions, ("input",), ("data",)),
])
def test_image_batch_encodes_every_frame_for_the_native_protocol(cls, content_path, data_path, send):
    import torch
    from PIL import Image

    images = torch.stack([torch.zeros((2, 2, 3)), torch.ones((2, 2, 3))])
    send.return_value = response({})
    cls().generate("model", "describe", image=images)
    content = send.call_args.kwargs["json"]
    for part in content_path:
        content = content[part]
    assert [block.get("text") for block in content] == ["describe", None, None]
    pixels = []
    for block in content[1:]:
        data = block
        for part in data_path:
            data = data[part]
        if cls in (nodes.QiniuChat, nodes.QiniuResponses):
            assert data.startswith("data:image/png;base64,")
            data = data.split(",", 1)[1]
        with Image.open(BytesIO(base64.b64decode(data))) as pic:
            assert pic.format == "PNG"
            pixels.append(pic.getpixel((0, 0)))
    assert pixels == [(0, 0, 0), (255, 255, 255)]


def test_explicit_messages_take_precedence_over_image_and_prompt(send):
    send.return_value = response({})
    native_messages = [{"role": "user", "content": "manual"}]
    nodes.QiniuChat().generate("model", "unused", image=object(), request_json=json.dumps({"messages": native_messages}))
    assert send.call_args.kwargs["json"]["messages"] == native_messages


def test_vertex_qfile_appends_to_user_parts_and_native_contents_still_win(send):
    import torch

    send.return_value = response({})
    node = nodes.QiniuGeminiGenerateContent()
    node.generate("gemini", "describe", image=torch.zeros(1, 2, 2, 3), file_id="qfile-example")
    parts = send.call_args.kwargs["json"]["contents"][0]["parts"]
    assert [next(iter(part)) for part in parts] == ["text", "inlineData", "fileData"]
    assert parts[-1] == {"fileData": {"fileUri": "qfile-example"}}
    send.return_value = response({})
    node.generate("gemini", "", file_id="qfile-example")
    assert send.call_args.kwargs["json"]["contents"][0]["parts"] == [parts[-1]]
    send.return_value = response({})
    native = [{"role": "user", "parts": [{"text": "native"}]}]
    node.generate("gemini", "", file_id="qfile-ignored", request_json=json.dumps({"contents": native}))
    assert send.call_args.kwargs["json"]["contents"] == native
    assert node.INPUT_TYPES()["optional"]["file_id"][1]["forceInput"]


@pytest.mark.parametrize("kind,record,error", [
    ("chat", {"choices": [{"delta": {"content": "partial"}}]}, "ended before completion"),
    ("messages", {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}, "overloaded_error"),
    ("responses", {"type": "response.failed", "response": {"status": "failed", "error": {"code": "server_error"}}}, "server_error"),
])
def test_partial_and_failed_streams_are_not_reported_as_success(kind, record, error):
    with pytest.raises(RuntimeError, match=error):
        read_text_response(kind, response(event(record), event_stream=True), True)


@pytest.mark.parametrize("protocol,frames", [
    ("chat", [
        {"choices": [{"delta": {"content": "OK"}, "finish_reason": "stop"}]},
        {"choices": [], "usage": {"completion_tokens": 1}}, "[DONE]",
    ]),
    ("messages", [{"type": "message_stop"}]),
    ("responses", [{"type": "response.completed", "response": {"id": "r"}}]),
    ("responses", [{"type": "response.incomplete", "response": {"id": "r", "incomplete_details": {"reason": "max_output_tokens"}}}]),
    ("interactions", [{"event_type": "interaction.completed", "interaction": {"id": "i"}}]),
])
def test_terminal_event_closes_keepalive_connections_without_waiting_for_eof(protocol, frames):
    result = response("", event_stream=True)

    def chunks(chunk_size):
        for frame in frames:
            yield event(frame).encode("utf-8")
        raise AssertionError("Read past the terminal SSE event on a keepalive connection")

    result.iter_content = chunks
    _, raw, _, _ = read_text_response(protocol, result, True)
    assert [r["data"] for r in json.loads(raw)] == frames
    assert result.raw.closed


@pytest.mark.parametrize("cls,args,options", [
    (nodes.QiniuChat, ("m", "p"), {"request_json": "[]"}),
    (nodes.QiniuChat, ("m", "p"), {"request_json": '{"stream":"false"}'}),
    (nodes.QiniuChat, ("m", "p"), {"endpoint": "/other"}),
    (nodes.QiniuGeminiGenerateContent, ("../other", "p"), {}),
])
def test_invalid_inputs_fail_before_transport(cls, args, options, send):
    with pytest.raises(ValueError):
        cls().generate(*args, **options)
    send.assert_not_called()
