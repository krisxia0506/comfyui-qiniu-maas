"""Parse UTF-8 server-sent events without losing multiline payloads or event IDs."""


def iter_sse_records(response):
    record = {}
    lines = []
    first_line = True
    # requests' default chunk size can hold up short incremental events.
    for raw in response.iter_lines(chunk_size=1):
        line = raw.decode("utf-8") if isinstance(raw, bytes) else raw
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


def iter_sse(response):
    for event in iter_sse_records(response):
        yield event["event"], event["data"]
