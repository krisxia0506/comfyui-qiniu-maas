"""Read native text responses without discarding fields needed by later nodes."""

import json

from .sse import iter_sse_records


def _blocks_text(content, types=("text",)):
    if isinstance(content, str):
        return content
    return "".join(
        (block.get("refusal") if block["type"] == "refusal" else block.get("text")) or ""
        for block in content or []
        if isinstance(block, dict) and block.get("type") in types
    )


def _first(items):
    return next((item for item in items or [] if item.get("index", 0) == 0), {})


def _chat_text(value):
    choice = _first(value.get("choices"))
    message = choice.get("message") or choice.get("delta") or {}
    return _blocks_text(message.get("content"), ("text", "output_text")) or message.get("refusal") or ""


def _response_text(value):
    return "".join(
        _blocks_text(item.get("content"), ("output_text", "refusal"))
        for item in value.get("output") or []
        if item.get("type") == "message"
    )


def _vertex_text(value):
    candidate = _first(value.get("candidates"))
    return "".join(
        part.get("text") or "" for part in (candidate.get("content") or {}).get("parts", [])
        if not part.get("thought")
    )


def _interaction_text(value):
    if "steps" in value:
        return "".join(
            _blocks_text(step.get("content"))
            for step in value["steps"] or []
            if step.get("type") == "model_output"
        )
    return _blocks_text(value.get("outputs"))


def _final_text(protocol, value):
    if protocol == "chat":
        return _chat_text(value)
    if protocol == "messages":
        return _blocks_text(value.get("content"))
    if protocol == "responses":
        return _response_text(value)
    if protocol == "vertex":
        return _vertex_text(value)
    return _interaction_text(value)


def _check_error(value, kind, request_id):
    error = value.get("error")
    if not (error or kind in ("error", "response.failed", "interaction.failed") or value.get("status") == "failed"):
        return
    if isinstance(error, dict):
        code = error.get("code") or error.get("type")
    else:
        code = None
    label = code or kind or "failed"
    raise RuntimeError(f"MaaS text request failed ({label}, request ID {request_id or 'unknown'})")


def _stream_result(protocol, response, request_id):
    events = []
    fragments = []
    response_id = ""
    final_text = ""
    finished = False
    for event in iter_sse_records(response):
        try:
            value = json.loads(event["data"])
        except json.JSONDecodeError:
            value = event["data"]
        events.append({**event, "data": value})
        if value == "[DONE]":
            finished = True
            break
        if not isinstance(value, dict):
            _check_error({}, event.get("event"), request_id)
            continue
        kind = value.get("type") or value.get("event_type") or event.get("event")
        envelope = value.get("response") or value.get("message") or value.get("interaction")
        if not isinstance(envelope, dict):
            envelope = {}
        _check_error(envelope, None, request_id)
        _check_error(value, kind, request_id)
        response_id = response_id or envelope.get("id") or value.get("id") or value.get("responseId") or value.get("interaction_id") or ""
        delta = value.get("delta") or {}
        if protocol == "chat":
            fragments.append(_chat_text(value))
            finished |= bool(_first(value.get("choices")).get("finish_reason"))
        elif protocol == "messages":
            if kind == "content_block_start":
                fragments.append(_blocks_text([value.get("content_block") or {}]))
            elif kind == "content_block_delta" and delta.get("type") == "text_delta":
                fragments.append(delta["text"])
            if kind == "message_stop":
                finished = True
                break
        elif protocol == "responses":
            if kind in ("response.output_text.delta", "response.refusal.delta"):
                fragments.append(value["delta"])
            if kind in ("response.completed", "response.incomplete"):
                final_text = _response_text(envelope)
                finished = True
                break
        elif protocol == "vertex":
            fragments.append(_vertex_text(value))
            finished |= bool(_first(value.get("candidates")).get("finishReason") or
                             (value.get("promptFeedback") or {}).get("blockReason"))
        else:
            if kind in ("step.delta", "content.delta") and delta.get("type") == "text":
                fragments.append(delta["text"])
            if kind == "interaction.completed":
                final_text = _interaction_text(envelope)
                finished = True
                break
    if not finished:
        raise RuntimeError(f"MaaS text stream ended before completion (request ID {request_id or 'unknown'})")
    return final_text or "".join(fragments), json.dumps(events, ensure_ascii=False), response_id


def read_text_response(protocol, response, stream):
    with response:
        request_id = (response.headers.get("http_x_reqid") or response.headers.get("X-Reqid")
                      or response.headers.get("X-Request-Id") or "")
        content_type = response.headers.get("Content-Type", "").lower()
        if "text/event-stream" in content_type or (stream and "json" not in content_type):
            return (*_stream_result(protocol, response, request_id), request_id)
        raw = response.content.decode("utf-8-sig")
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError(f"Expected a MaaS JSON response object (request ID {request_id or 'unknown'})")
        _check_error(value, value.get("type"), request_id)
        return _final_text(protocol, value), raw, value.get("id") or value.get("responseId") or "", request_id
