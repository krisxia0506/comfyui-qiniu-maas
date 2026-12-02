from io import BytesIO

import pytest
from requests import Response

from qiniu_comfy.qiniu_maas.sse import iter_sse_records


@pytest.mark.parametrize("delimiter", [b"\n", b"\r", b"\r\n"])
@pytest.mark.parametrize("chunk_size", [1, 3, 64])
def test_fragmented_event_stream(delimiter, chunk_size):
    raw = delimiter.join(line.encode() for line in ["\ufeff:hello", "id: a", "retry: 500", "event: delta",
                          "data: 你", "data: 好", "", "data: [DONE]", ""])
    response = Response()
    response.raw = BytesIO(raw)
    assert list(iter_sse_records(response, chunk_size)) == [
        {"id": "a", "retry": "500", "event": "delta", "data": "你\n好"},
        {"event": "message", "data": "[DONE]"},
    ]
