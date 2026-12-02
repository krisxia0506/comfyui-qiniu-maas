import base64
import io
import json
import wave

import av
import numpy as np
import torch

from ..qiniu_maas.client import QiniuClient
from ..qiniu_maas.options import parse_object
from ..qiniu_maas.sse import iter_sse


def _wav(audio):
    samples = audio["waveform"]
    if samples.ndim != 3 or samples.shape[0] != 1 or not samples.shape[-1]:
        raise ValueError("Connect one non-empty ComfyUI AUDIO clip (batch, channels, samples)")
    pcm = (samples[0].detach().cpu().float().clamp(-1, 1).T * 32767).round().numpy().astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setnchannels(pcm.shape[1])
        out.setsampwidth(2)
        out.setframerate(int(audio["sample_rate"]))
        out.writeframes(pcm.tobytes())
    return buf.getvalue()


def _decode(data, encoding, pcm_sample_rate):
    if encoding.lower() in {"pcm", "raw", "pcm_s16le"}:
        pcm = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
        return {"waveform": torch.from_numpy(pcm).reshape(1, 1, -1), "sample_rate": pcm_sample_rate}
    with av.open(io.BytesIO(data)) as source:
        audio = source.streams.audio[0]
        resampler = av.AudioResampler(format="fltp", layout=audio.layout, rate=audio.rate)
        frames = [out.to_ndarray() for frame in source.decode(audio) for out in resampler.resample(frame)]
        frames.extend(out.to_ndarray() for out in resampler.resample(None))
        if not frames:
            raise ValueError("Qiniu returned an empty audio stream")
        return {"waveform": torch.from_numpy(np.concatenate(frames, axis=1)).unsqueeze(0), "sample_rate": audio.rate}


_JSON = ("STRING", {"default": "{}", "multiline": True, "dynamicPrompts": False})


def _multipart(body):
    fields = []
    for name, value in body.items():
        values = value if isinstance(value, list) else [value]
        for item in values:
            fields.append((name, item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)))
    return fields


class QiniuAudioTranscription:
    CATEGORY = "Qiniu Cloud/Audio"
    FUNCTION = "transcribe"
    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("text", "response_json")
    DESCRIPTION = "Transcribe a ComfyUI AUDIO clip. Supports Qiniu JSON and multipart requests."

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"model": ("STRING", {"default": "qwen/qwen-audio-3.0-asr-flash"}),
                         "transport": (["multipart", "json"],)},
            "optional": {"audio": ("AUDIO",), "language": ("STRING", {"default": ""}),
                         "response_format": (["json", "verbose_json", "text", "srt", "vtt", "diarized_json"],),
                         "stream": ("BOOLEAN", {"default": False}), "options_json": _JSON},
        }

    def transcribe(self, model, transport, audio=None, language="", response_format="json", stream=False,
                   options_json="{}"):
        body = {"model": model, "response_format": response_format, "stream": stream}
        if language:
            body["language"] = language
        body.update(parse_object(options_json, "options_json"))
        stream = body["stream"]
        if isinstance(stream, str):
            stream = stream.lower() in {"true", "1"}
        if transport == "multipart":
            if audio is None or "file" in body or "input_audio" in body:
                raise ValueError("For multipart, connect an AUDIO clip to supply the file.")
            args = {"files": {"file": ("audio.wav", _wav(audio), "audio/wav")}, "data": _multipart(body)}
        elif transport == "json":
            if audio is not None and "input_audio" in body:
                raise ValueError("Supply one audio source using AUDIO or options_json.input_audio.")
            if audio is not None:
                body["input_audio"] = {"data": base64.b64encode(_wav(audio)).decode("ascii"), "format": "wav"}
            if not body.get("input_audio"):
                raise ValueError("Connect AUDIO or supply options_json.input_audio.")
            args = {"json": body}
        else:
            raise ValueError("Unknown transcription transport")
        with QiniuClient.from_env().request("POST", "/v1/audio/transcriptions", stream=stream, **args) as reply:
            content_type = reply.headers.get("Content-Type", "").lower()
            if "text/event-stream" in content_type:
                events, final = [], None
                for _, data in iter_sse(reply):
                    if data == "[DONE]":
                        break
                    event = json.loads(data)
                    events.append(event)
                    if event.get("type") == "error" or "error" in event:
                        raise RuntimeError(f"Transcription failed: {event.get('error')}")
                    if event.get("type") == "transcript.text.done":
                        final = event["text"]
                if final is None:
                    raise RuntimeError("Transcription stream ended before transcript.text.done")
                return final, json.dumps(events, ensure_ascii=False)
            if "json" in content_type:
                result = reply.json()
                return result["text"], json.dumps(result, ensure_ascii=False)
            return reply.content.decode("utf-8-sig"), json.dumps(reply.content.decode("utf-8-sig"), ensure_ascii=False)


class QiniuTextToSpeech:
    CATEGORY = "Qiniu Cloud/Audio"
    FUNCTION = "synthesize"
    RETURN_TYPES = ("AUDIO", "STRING")
    RETURN_NAMES = ("audio", "metadata_json")
    DESCRIPTION = "Synthesize an audio clip using a Qiniu voice ID. Connect the output to Preview Audio."

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"text": ("STRING", {"default": "", "multiline": True, "dynamicPrompts": False}),
                         "voice_type": ("STRING", {"default": "qiniu_zh_female_tmjxxy"})},
            "optional": {"options_json": _JSON, "pcm_sample_rate": ("INT", {"default": 24000, "min": 8000,
                         "max": 192000, "tooltip": "Sample rate for headerless PCM output only."})},
        }

    def synthesize(self, text, voice_type, options_json="{}", pcm_sample_rate=24000):
        extra = parse_object(options_json, "options_json")
        body = dict(extra)
        body["audio"] = {"voice_type": voice_type, "encoding": "mp3", **parse_object(extra.get("audio"), "audio")}
        body["request"] = {"text": text, "operation": "query", **parse_object(extra.get("request"), "request")}
        with QiniuClient.from_env().request("POST", "/v1/voice/tts", json=body) as reply:
            result = reply.json()
        data = base64.b64decode(result.pop("data"), validate=True)
        return _decode(data, body["audio"]["encoding"], pcm_sample_rate), json.dumps(result, ensure_ascii=False)
