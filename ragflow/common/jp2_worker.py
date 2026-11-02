#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#

"""Resource-limited JPEG2000 decoder used by :mod:`common.image_safety`."""

import io
import resource
import sys

from common.image_safety import (
    JPEG2000_DECODE_CPU_SECONDS,
    JPEG2000_DECODE_MEMORY_BYTES,
    MAX_IMAGE_PIXELS,
    MAX_JPEG2000_INPUT_BYTES,
)


def main() -> int:
    # This process handles one attacker-controlled codestream. Keep its native
    # allocations and CPU time bounded even if the decoder loops or over-allocates.
    resource.setrlimit(resource.RLIMIT_AS, (JPEG2000_DECODE_MEMORY_BYTES, JPEG2000_DECODE_MEMORY_BYTES))
    resource.setrlimit(resource.RLIMIT_CPU, (JPEG2000_DECODE_CPU_SECONDS, JPEG2000_DECODE_CPU_SECONDS + 1))

    payload = sys.stdin.buffer.read(MAX_JPEG2000_INPUT_BYTES + 1)
    if len(payload) > MAX_JPEG2000_INPUT_BYTES:
        return 2

    from PIL import Image, Jpeg2KImagePlugin

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    image = Jpeg2KImagePlugin.Jpeg2KImageFile(io.BytesIO(payload))
    Image._decompression_bomb_check(image.size)
    image.load()
    image.convert("RGB").save(sys.stdout.buffer, format="PNG")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
