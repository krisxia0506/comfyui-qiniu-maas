import base64


def prompt_content(protocol, prompt, image):
    """Encode a ComfyUI IMAGE batch in a single user turn for the selected protocol."""
    if image is None:
        return [{"text": prompt}] if protocol == "vertex" else prompt
    from .image_io import encode_png

    if image.ndim != 4 or image.shape[0] == 0:
        raise ValueError("Connect a nonempty ComfyUI IMAGE batch")
    parts = []
    if prompt:
        block = {"text": prompt}
        if protocol != "vertex":
            block["type"] = "input_text" if protocol == "responses" else "text"
        parts.append(block)
    for index in range(image.shape[0]):
        data = base64.b64encode(encode_png(image, index)).decode("ascii")
        if protocol == "chat":
            block = {"type": "image_url", "image_url": {"url": "data:image/png;base64," + data}}
        elif protocol == "messages":
            block = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}
        elif protocol == "responses":
            block = {"type": "input_image", "image_url": "data:image/png;base64," + data}
        elif protocol == "vertex":
            block = {"inlineData": {"mimeType": "image/png", "data": data}}
        else:
            block = {"type": "image", "mime_type": "image/png", "data": data}
        parts.append(block)
    return parts
