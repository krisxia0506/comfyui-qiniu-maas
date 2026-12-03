from .nodes import image, text, tools, video
from .nodes.inference import QiniuDecision
from .nodes.models import QiniuModels

NODE_CLASS_MAPPINGS = {
    **text.NODE_CLASS_MAPPINGS,
    **image.NODE_CLASS_MAPPINGS,
    **video.NODE_CLASS_MAPPINGS,
    **tools.NODE_CLASS_MAPPINGS,
    "QiniuModels": QiniuModels,
    "QiniuDecision": QiniuDecision,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    **text.NODE_DISPLAY_NAME_MAPPINGS,
    **image.NODE_DISPLAY_NAME_MAPPINGS,
    **video.NODE_DISPLAY_NAME_MAPPINGS,
    **tools.NODE_DISPLAY_NAME_MAPPINGS,
    "QiniuModels": "Qiniu List Models",
    "QiniuDecision": "Qiniu Decisions",
}

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
