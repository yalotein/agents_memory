from io import BytesIO

import pytest
from PIL import Image

from common.image_safety import MAX_IMAGE_PIXELS, configure_image_safety


def test_configure_image_safety_sets_pixel_limit_and_rejects_oversized_images():
    configure_image_safety()

    assert Image.MAX_IMAGE_PIXELS == MAX_IMAGE_PIXELS
    Image._decompression_bomb_check((5000, 5000))
    with pytest.raises(Image.DecompressionBombWarning):
        Image._decompression_bomb_check((5001, 5000))


def test_jpeg2000_uses_isolated_decoder_and_rejects_invalid_codestreams():
    configure_image_safety()

    source = Image.new("RGB", (16, 12), (10, 30, 80))
    encoded = BytesIO()
    source.save(encoded, format="JPEG2000")

    decoded = Image.open(BytesIO(encoded.getvalue()))
    assert decoded.format == "PNG"
    assert decoded.size == (16, 12)
    assert decoded.getpixel((0, 0)) == (10, 30, 80)

    malformed = b"\xff\x4f\xff\x51" + b"not-a-jpeg2000-codestream"
    with pytest.raises(OSError, match="JPEG2000 decoder rejected"):
        Image.open(BytesIO(malformed))
