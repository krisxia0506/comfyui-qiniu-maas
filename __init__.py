from .nodes import batch, image, text, tools, video
from .nodes.audio import QiniuAudioTranscription, QiniuTextToSpeech
from .nodes.inference import QiniuDecision, QiniuVoices
from .nodes.models import QiniuModels

NODE_CLASS_MAPPINGS = {
    **text.NODE_CLASS_MAPPINGS,
    **image.NODE_CLASS_MAPPINGS,
    **video.NODE_CLASS_MAPPINGS,
    **tools.NODE_CLASS_MAPPINGS,
    **batch.NODE_CLASS_MAPPINGS,
    "QiniuModels": QiniuModels,
    "QiniuDecision": QiniuDecision,
    "QiniuAudioTranscription": QiniuAudioTranscription,
    "QiniuTextToSpeech": QiniuTextToSpeech,
    "QiniuVoices": QiniuVoices,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    **text.NODE_DISPLAY_NAME_MAPPINGS,
    **image.NODE_DISPLAY_NAME_MAPPINGS,
    **video.NODE_DISPLAY_NAME_MAPPINGS,
    **tools.NODE_DISPLAY_NAME_MAPPINGS,
    **batch.NODE_DISPLAY_NAME_MAPPINGS,
    "QiniuModels": "Qiniu List Models",
    "QiniuDecision": "Qiniu Decisions",
    "QiniuAudioTranscription": "Qiniu Audio Transcription",
    "QiniuTextToSpeech": "Qiniu Text to Speech",
    "QiniuVoices": "Qiniu List Voices",
}

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
