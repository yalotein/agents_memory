#!/usr/bin/env python3
"""Burn a synthetic cursor overlay into the demo video (PIL-based compositor).

Reads /tmp/cursor_marks.json ([t, x, y]) and re-encodes the webm to mp4 with a
pointer that glides between marks and pulses on click. Reliable across ffmpeg
versions because it does its own frame compositing via drawtext-free PNG
overlays sampled at 30 fps with static per-frame positions (single overlay
filter with eval=frame + expr driven by sendcmd is fragile).
"""
import json
import subprocess
import sys
from PIL import Image, ImageDraw

WEBM = sys.argv[1]
OUT = "/home/xiaozhou/Projects/agents_memory/docs/assets/demo-video/demo.mp4"
# Playwright records at 25 fps
FPS = 25
marks = json.load(open("/tmp/cursor_marks.json"))

# --- prepare cursor sprite (white outline arrow, visible on dark & light) ---
S = 4
im = Image.new("RGBA", (20*S, 26*S), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
arrow = [(2*S,1*S),(2*S,17*S),(6*S,13*S),(9*S,20*S),(12*S,19*S),(9*S,12*S),(14*S,12*S)]
d.polygon(arrow, fill=(30,30,30,235), outline=(255,255,255,255))
d.line(arrow + [arrow[0]], fill=(255,255,255,255), width=S//2 + 1)
cursor = im.resize((20, 26), Image.LANCZOS)

# click pulse sprite (ring)
pulse = Image.new("RGBA", (44, 44), (0, 0, 0, 0))
pd = ImageDraw.Draw(pulse)
pd.ellipse([4, 4, 40, 40], outline=(80, 200, 255, 220), width=4)

probe = subprocess.run(
    ["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v",
     "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", WEBM],
    capture_output=True, text=True)
try:
    nframes = int(probe.stdout.strip())
except ValueError:
    nframes = None  # read until EOF

def pos_at(t):
    if t <= marks[0][0]:
        return marks[0][1], marks[0][2], 0
    for i in range(len(marks) - 1):
        t0, x0, y0 = marks[i]
        t1, x1, y1 = marks[i + 1]
        if t0 <= t <= t1:
            span = max(t1 - t0, 0.35)
            k = min(1.0, (t - t0) / span)
            k = k * k * (3 - 2 * k)
            return x0 + (x1 - x0) * k, y0 + (y1 - y0) * k, i + 1 if k >= 1 else i
    return marks[-1][1], marks[-1][2], len(marks)

# --- extract every frame, composite cursor, pipe to ffmpeg ---
extract = subprocess.Popen(
    ["ffmpeg", "-loglevel", "error", "-i", WEBM, "-f", "image2pipe",
     "-vcodec", "png", "-"], stdout=subprocess.PIPE)
encode = subprocess.Popen(
    ["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-vcodec", "png",
     "-video_size", "1600x900", "-framerate", str(FPS), "-i", "-",
     "-c:v", "libx264", "-preset", "medium",
     "-crf", "19", "-pix_fmt", "yuv420p", "-movflags", "+faststart", OUT],
    stdin=subprocess.PIPE)

i = 0
buf = b""
while True:
    chunk = extract.stdout.read(65536)
    if not chunk:
        break
    buf += chunk
    frame = None
    # PNG stream ends with IEND; split complete images out of the buffer
    while True:
        end = buf.find(b"IEND")
        if end == -1:
            break
        end += 8  # IEND + CRC
        import io
        frame = Image.open(io.BytesIO(buf[:end]))
        frame.load()
        buf = buf[end:]
    if frame is None:
        continue
    frame = frame.convert("RGBA")
    t = i / FPS
    x, y, _ = pos_at(t)
    frame.alpha_composite(cursor, (int(x) - 3, int(y) - 1))
    # click pulse for 0.25s right after each mark
    for mt, mx, my in marks:
        if mt < t <= mt + 0.25:
            frame.alpha_composite(pulse, (int(mx) - 22, int(my) - 22))
    frame.save(encode.stdin, "PNG")
    i += 1
    if nframes is not None and i >= nframes:
        break
encode.stdin.close()
encode.wait()
print("burned:", OUT)
