import base64
import io
import json
import wave
from unittest.mock import Mock

import torch
from requests import Response

from qiniu_comfy.nodes import audio, inference, models


def reply(data, mime="application/json"):
    result = Response()
    result.status_code = 200
    result.headers["Content-Type"] = mime
    result.raw = io.BytesIO(data if isinstance(data, bytes) else json.dumps(data).encode())
    return result


def gateway(monkeypatch, data, mime="application/json"):
    client = Mock()
    client.request.return_value = reply(data, mime)
    monkeypatch.setattr(audio.QiniuClient, "from_env", lambda: client)
    return client


def clip():
    return {"sample_rate": 16000, "waveform": torch.tensor([[[0.1, -0.1], [0.3, 0.2]]])}


def test_audio_multipart_arrays(monkeypatch):
    client = gateway(monkeypatch, {"text":"测试"})
    text, _ = audio.QiniuAudioTranscription().transcribe("asr", "multipart", audio=clip(),
                    options_json='{"timestamp_granularities":["word","segment"],"temperature":0}')
    args = client.request.call_args.kwargs
    assert text == "测试"
    assert ("timestamp_granularities","word") in args["data"]
    assert ("timestamp_granularities","segment") in args["data"]
    with wave.open(io.BytesIO(args["files"]["file"][1])) as wav:
        assert (wav.getnchannels(), wav.getframerate(), wav.getnframes()) == (2,16000,2)


def test_audio_binary_json_and_sse(monkeypatch):
    client = gateway(monkeypatch, b'data: {"type":"transcript.text.delta","delta":"a"}\r\n\r\n'
                                  b'data: {"type":"transcript.text.done","text":"ab"}\r\n\r\n',
                     "text/event-stream")
    text, events = audio.QiniuAudioTranscription().transcribe("asr","json",audio=clip(),stream=True)
    assert text == "ab" and len(json.loads(events)) == 2
    assert base64.b64decode(client.request.call_args.kwargs["json"]["input_audio"]["data"])[:4] == b"RIFF"


def test_tts_audio_roundtrip(monkeypatch):
    original = clip()
    data = audio._wav(original)
    client = gateway(monkeypatch, {"data":base64.b64encode(data).decode(), "reqid":"example"})
    output, raw = audio.QiniuTextToSpeech().synthesize("hello","voice-id",
                  options_json='{"audio":{"encoding":"wav","speed_ratio":1.1},"request":{"with_timestamp":1}}')
    assert torch.allclose(original["waveform"],output["waveform"],atol=0.0001)
    assert original["sample_rate"] == output["sample_rate"]
    assert json.loads(raw) == {"reqid":"example"}
    params = client.request.call_args.kwargs["json"]
    assert params["audio"]["voice_type"]=="voice-id" and params["request"]["with_timestamp"]==1


def test_model_listing_preserves_pagination(monkeypatch):
    client = gateway(monkeypatch, {"data":[{"id":"a"},{"id":"b"}],"has_more":True})
    ids, raw = models.QiniuModels().list_models("/bypass/anthropic/v1/models",'{"after_id":"z","limit":2}')
    assert ids == "a\nb" and json.loads(raw)["has_more"]
    assert client.request.call_args.kwargs["params"] == {"after_id":"z","limit":2}


def test_decision_native_parameters(monkeypatch):
    client = gateway(monkeypatch, {"results":[{"id":"accepted"}]})
    result, = inference.QiniuDecision().decide("/v1/systemone",'{"model":"example","questions":{"x":{"type":"choice"}}}')
    assert json.loads(result)["results"][0]["id"] == "accepted"
    assert client.request.call_args.kwargs["json"]["questions"]["x"]["type"] == "choice"
