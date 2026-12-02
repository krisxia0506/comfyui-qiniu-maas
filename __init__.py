from .nodes.models import QiniuModels

NODE_CLASS_MAPPINGS = {"QiniuModels": QiniuModels}
NODE_DISPLAY_NAME_MAPPINGS = {"QiniuModels": "Qiniu List Models"}

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
