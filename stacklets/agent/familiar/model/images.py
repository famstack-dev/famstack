"""Photos for the model: shrunk to what it needs, as data URLs.

A family member sends a photo to a room and asks Stacky to put it on the
shopping list. An example is Marge's handwritten shopping note. The bot
sends the photo with the message as a data URL, because the model must
see it:

    url = as_data_url(photo)   # "data:image/jpeg;base64,/9j/4AAQ..."
    message = {"role": "user", "content": [
        {"type": "text", "text": "Stacky, put this on the shopping list"},
        {"type": "image_url", "image_url": {"url": url}},
    ]}

Why the photo is made smaller: a phone photo has twelve megapixels. A
vision model reads it in patches. A photo at full size is about 15,000
tokens. The local AI engine must read them all before it answers. The long side is
cut to 1280 pixels, because that keeps a handwritten list legible. The
photo goes as JPEG.

Worked example: Marge's phone sends a 4032 x 3024 photo, taken with the
phone held upright (EXIF orientation 6). `as_data_url` turns it upright
and sends 960 x 1280 pixels as JPEG at quality 85.

This module does not keep the photo and does not read its metadata
beyond the orientation.
"""

from __future__ import annotations

import base64
import io

from PIL import Image, ImageOps

__all__ = ["JPEG_QUALITY", "LONG_SIDE", "as_data_url"]

# The long side the model gets: a handwritten list stays legible.
LONG_SIDE = 1280
JPEG_QUALITY = 85


def as_data_url(data: bytes) -> str:
    """The picture in `data`, upright, at most LONG_SIDE pixels on its long side.

    `data` is the file as the phone sent it, in any format Pillow reads.
    The result is a `data:image/jpeg;base64,` URL. A smaller picture keeps
    its size. A file that is not a picture raises `PIL.UnidentifiedImageError`.

    >>> from PIL import Image
    >>> photo = io.BytesIO()
    >>> Image.new("RGB", (4032, 3024), "white").save(photo, format="PNG")
    >>> url = as_data_url(photo.getvalue())
    >>> url.startswith("data:image/jpeg")
    True
    >>> Image.open(io.BytesIO(base64.b64decode(url[23:]))).size
    (1280, 960)
    """
    picture = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    picture.thumbnail((LONG_SIDE, LONG_SIDE))
    out = io.BytesIO()
    picture.convert("RGB").save(out, format="JPEG", quality=JPEG_QUALITY)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()
