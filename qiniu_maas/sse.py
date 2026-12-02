"""Parse UTF-8 server-sent events without losing multiline payloads or event IDs."""


import re


_LINE_BREAK = re.compile(br"\r\n|[\r\n]")


def _lines(response, chunk_size):
    parts = []
    ended_cr = False
    for chunk in response.iter_content(chunk_size=chunk_size):
        if not chunk:
            continue
        start = int(ended_cr and chunk.startswith(b"\n"))
        ended_cr = chunk.endswith(b"\r")
        for split in _LINE_BREAK.finditer(chunk, start):
            parts.append(chunk[start:split.start()])
            yield b"".join(parts).decode("utf-8")
            parts.clear()
            start = split.end()
        if start < len(chunk):
            parts.append(chunk[start:])
    if parts:
        yield b"".join(parts).decode("utf-8")


def iter_sse_records(response, chunk_size=16384):
    record = {}
    lines = []
    first_line = True
    for line in _lines(response, chunk_size):
        if first_line:
            line = line.removeprefix("\ufeff")
            first_line = False
        if line == "":
            if lines:
                yield {"event": "message", **record, "data": "\n".join(lines)}
            record, lines = {}, []
            continue
        field, sep, value = line.partition(":")
        if not sep:
            value = ""
        if value.startswith(" "):
            value = value[1:]
        if field == "data":
            lines.append(value)
        elif field == "event" and value:
            record["event"] = value
        elif field == "id" and "\x00" not in value:
            record["id"] = value
        elif field == "retry" and value.isascii() and value.isdigit():
            record["retry"] = value
    if lines:
        yield {"event": "message", **record, "data": "\n".join(lines)}


def iter_sse(response, chunk_size=16384):
    for event in iter_sse_records(response, chunk_size):
        yield event["event"], event["data"]
