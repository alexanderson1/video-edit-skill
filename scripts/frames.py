#!/usr/bin/env python3
"""Small pictures of a clip, read through ffmpeg into numpy, and sheets of them with the time stamped on each.

No image library and no ffmpeg text filter is needed: the stamp is a 3x5 dot font drawn straight into the pixels,
and the sheet is written by ffmpeg from raw pixels. Used by moves.py; nothing here changes a clip.

  read(ff, fp, clip, fps, width, start, end)  -> (frames [n, h, w, 3] uint8, times [n] in clip seconds)
  sheet(ff, tiles, path, cols)            tiles = [(picture, label, colour)] -> one jpg
"""
import os
import subprocess

try:
    import numpy as np
except ImportError:      # the system Python may not have it; the skill's venv does
    np = None

FONT = {
    '0': '111101101101111', '1': '010110010010111', '2': '111001111100111', '3': '111001111001111',
    '4': '101101111001001', '5': '111100111001111', '6': '111100111101111', '7': '111001010010010',
    '8': '111101111101111', '9': '111001111001111', '.': '000000000000010', ':': '000010000010000',
    '-': '000000111000000', ' ': '000000000000000', 's': '000011110011110', '>': '100010001010100',
    '<': '001010100010001', '|': '010010010010010', 'x': '000101010101000',
}
YELLOW, GREEN, RED, WHITE = (255, 230, 0), (60, 255, 90), (255, 70, 70), (255, 255, 255)


def shown_size(fp, clip):
    """(width, height) as a player shows the clip: swapped for a phone clip stored on its side."""
    import assemble
    return assemble.shown_size(fp, clip)


_GPU = None


def use_gpu():
    """True on a machine that setup.py found an NVIDIA card on (the same record that puts whisper on the GPU)."""
    global _GPU
    if _GPU is None:
        import skillenv
        _GPU = (skillenv.load().get('whisper') or {}).get('device') == 'cuda'
    return _GPU


def read(ff, fp, clip, fps, width, start=None, end=None):
    """Frames of `clip` from `start` to `end` (seconds; the whole clip when left out), `fps` a second, scaled to
    `width` pixels wide, upright. -> (frames, times). Times are clip seconds of each frame."""
    size = shown_size(fp, clip)
    if not size:
        raise RuntimeError(f'cannot read the picture size of {clip}')
    w = max(16, int(width) // 2 * 2)
    h = max(16, round(size[1] * w / size[0] / 2) * 2)
    tail = []
    if start is not None:
        tail += ['-ss', f'{max(0.0, start):.3f}']
    if end is not None:
        tail += ['-t', f'{max(0.05, end - max(0.0, start or 0.0)):.3f}']
    tail += ['-i', clip, '-an', '-vf', f'fps={fps}:start_time=0,scale={w}:{h}:flags=area',
             '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-']
    raw = None
    # an NVIDIA card decodes phone footage about 2.5 times faster; anything it cannot do is read the normal way
    for hw in ((['-hwaccel', 'cuda'], []) if use_gpu() else ([],)):
        raw = subprocess.run([ff, '-loglevel', 'error', *hw, *tail], capture_output=True)
        if raw.returncode == 0 and len(raw.stdout) >= w * h * 3:
            break
    if raw.returncode or len(raw.stdout) < w * h * 3:
        raise RuntimeError(f"ffmpeg could not read {clip}: {raw.stderr.decode('utf-8', 'replace').strip()[-300:]}")
    n = len(raw.stdout) // (w * h * 3)
    frames = np.frombuffer(raw.stdout[:n * w * h * 3], dtype=np.uint8).reshape(n, h, w, 3)
    times = (start or 0.0) + np.arange(n) / float(fps)
    return frames, times


def stamp(img, text, colour=YELLOW, scale=2, at=(3, 3)):
    """Write `text` into the top left of the picture (in place), on a black box."""
    text = ''.join(c if c in FONT else ' ' for c in str(text))
    x0, y0 = at
    bw, bh = len(text) * 4 * scale + scale, 5 * scale + 2 * scale
    img[y0:y0 + bh, x0:x0 + bw] = (img[y0:y0 + bh, x0:x0 + bw] * 0.25).astype(np.uint8)
    for k, c in enumerate(text):
        bits = FONT[c]
        for r in range(5):
            for q in range(3):
                if bits[r * 3 + q] == '1':
                    yy, xx = y0 + scale + r * scale, x0 + scale + (k * 4 + q) * scale
                    img[yy:yy + scale, xx:xx + scale] = colour
    return img


def frame_border(img, colour, width=3):
    img[:width], img[-width:], img[:, :width], img[:, -width:] = colour, colour, colour, colour
    return img


def sheet(ff, tiles, path, cols=10, gap=4):
    """tiles: [(picture, label, colour or None)], all the same size -> a jpg with `cols` pictures a row.
    A tile with a colour gets a border in it (the kept part of a trim is green, the removed part red)."""
    if not tiles:
        return False
    h, w = tiles[0][0].shape[:2]
    rows = -(-len(tiles) // cols)
    W, H = cols * (w + gap) + gap, rows * (h + gap) + gap
    W, H = W + W % 2, H + H % 2
    canvas = np.full((H, W, 3), 24, dtype=np.uint8)
    for k, (img, label, colour) in enumerate(tiles):
        img = img.copy()
        if colour:
            frame_border(img, colour)
        if label:
            stamp(img, label, colour or YELLOW)
        y, x = gap + (k // cols) * (h + gap), gap + (k % cols) * (w + gap)
        canvas[y:y + h, x:x + w] = img
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    r = subprocess.run([ff, '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}',
                        '-i', '-', '-frames:v', '1', '-update', '1', '-q:v', '3', path],
                       input=canvas.tobytes(), capture_output=True)
    return r.returncode == 0 and os.path.isfile(path)
