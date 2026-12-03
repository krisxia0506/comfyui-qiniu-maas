"""Convert between ComfyUI image/mask tensors and image files."""

import base64
from io import BytesIO

import numpy as np
import torch
from PIL import Image, ImageOps, ImageSequence


def _png(pil_image):
    output = BytesIO()
    pil_image.save(output, format="PNG")
    return output.getvalue()


def encode_png(image, index=0):
    """Encode one frame of a ComfyUI [B,H,W,C] IMAGE as PNG bytes."""
    if image.ndim != 4 or image.shape[-1] not in (1, 3, 4) or image.shape[0] < 1:
        raise ValueError("IMAGE must have shape [batch, height, width, 1/3/4].")
    frame = image[index].detach().float().cpu().clamp(0, 1).mul(255).round().byte().numpy()
    if frame.shape[-1] == 1:
        frame = frame[..., 0]
    return _png(Image.fromarray(frame))


def encode_mask(mask, height, width):
    """OpenAI edits regenerate transparent pixels. A white ComfyUI mask selects them."""
    if mask.ndim == 3 and mask.shape[0] == 1:
        mask = mask[0]
    if tuple(mask.shape) != (height, width):
        raise ValueError("Connect one MASK with the same dimensions as the first input image.")
    alpha = (1 - mask.detach().float().cpu().clamp(0, 1)).mul(255).round().byte().numpy()
    rgba = Image.new("RGBA", (width, height))
    rgba.putalpha(Image.fromarray(alpha))
    return _png(rgba)


def png_data_uri(image, index):
    return data_uri(encode_png(image, index))


def data_uri(png):
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def decode_raster(data):
    """Return frame batches for RGB and inverted alpha, preserving animated outputs."""
    images = []
    masks = []
    with Image.open(BytesIO(data)) as source:
        for frame in ImageSequence.Iterator(source):
            frame = ImageOps.exif_transpose(frame)
            rgb = torch.from_numpy(np.array(frame.convert("RGB"))).float().div_(255)
            if "A" in frame.getbands() or "transparency" in frame.info:
                alpha = frame.convert("RGBA").getchannel("A")
                mask = torch.from_numpy(np.array(alpha)).float().div_(-255).add_(1)
            else:
                mask = rgb.new_zeros(1).expand(rgb.shape[:2])
            images.append(rgb)
            masks.append(mask)
    if len(images) == 1:
        return images[0].unsqueeze(0), masks[0].unsqueeze(0)
    return torch.stack(images), torch.stack(masks)
