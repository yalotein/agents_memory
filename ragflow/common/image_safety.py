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

"""Process-wide resource bounds for Pillow image decoders."""

import fcntl
import io
import os
import subprocess
import sys
import time
import warnings


MAX_IMAGE_PIXELS = 25_000_000
MAX_JPEG2000_INPUT_BYTES = 128 * 1024 * 1024
MAX_JPEG2000_OUTPUT_BYTES = 128 * 1024 * 1024
JPEG2000_DECODE_MEMORY_BYTES = 1024 * 1024 * 1024
JPEG2000_DECODE_CPU_SECONDS = 8
JPEG2000_DECODE_TIMEOUT_SECONDS = 12
JPEG2000_DECODE_LOCK_TIMEOUT_SECONDS = 5
JPEG2000_DECODE_LOCK_PATH = "/tmp/ragflow-jpeg2000-decode.lock"


def _jpeg2000_lock():
    """Serialize native JPEG2000 decodes to bound aggregate memory use."""
    fd = os.open(JPEG2000_DECODE_LOCK_PATH, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    deadline = time.monotonic() + JPEG2000_DECODE_LOCK_TIMEOUT_SECONDS
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fd
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise OSError("JPEG2000 decoder is busy")
                time.sleep(0.05)
    except BaseException:
        os.close(fd)
        raise


def _open_jpeg2000_isolated(fp, filename=None):
    """Decode JPEG2000 in a one-shot process with memory and CPU limits.

    Pillow wheels bundle OpenJPEG, independently of the distro library scanned
    as an OS package. OpenJPEG versions in the current runtime can allocate
    without a useful per-image bound on malformed codestreams. Process limits
    contain that decoder while preserving JPEG2000 support for valid images.
    """
    position = fp.tell()
    try:
        fp.seek(0)
        payload = fp.read(MAX_JPEG2000_INPUT_BYTES + 1)
    finally:
        fp.seek(position)
    if len(payload) > MAX_JPEG2000_INPUT_BYTES:
        raise OSError("JPEG2000 input exceeds the 128 MiB decoder limit")

    lock_fd = _jpeg2000_lock()
    try:
        try:
            result = subprocess.run(
                [sys.executable, "-m", "common.jp2_worker"],
                input=payload,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=JPEG2000_DECODE_TIMEOUT_SECONDS,
                check=False,
                close_fds=True,
            )
        except subprocess.TimeoutExpired as exc:
            raise OSError("JPEG2000 decoding exceeded its time limit") from exc
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)

    if result.returncode != 0 or not result.stdout:
        raise OSError("JPEG2000 decoder rejected the image or exceeded its resource limits")
    if len(result.stdout) > MAX_JPEG2000_OUTPUT_BYTES:
        raise OSError("JPEG2000 decoded image exceeds the output limit")

    from PIL import Image

    image = Image.open(io.BytesIO(result.stdout))
    if filename:
        image.filename = filename
    return image


def configure_image_safety() -> None:
    """Reject oversized images before pixel data is decoded.

    The pixel threshold limits decoded dimensions. JPEG2000 is additionally
    routed through a resource-limited worker because Pillow wheels bundle
    OpenJPEG and the native decoder has no reliable per-image allocation cap.
    """
    from PIL import Image
    from PIL import Jpeg2KImagePlugin

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    warnings.filterwarnings("error", category=Image.DecompressionBombWarning)
    Image.register_open("JPEG2000", _open_jpeg2000_isolated, Jpeg2KImagePlugin._accept)
