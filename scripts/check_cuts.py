#!/usr/bin/env python3
"""Step 5: prove each finished edit, from the finished file.

Usage:  PY check_cuts.py <Edits folder, or work folders ...> [--no-text] [--model NAME]

For every edit that assemble.py wrote (found through work/<clip>/segments.json):
  1. work/<clip>/cut_check.jpg: the last frame before and the first frame after every cut, side by side in pairs.
     LOOK at it: each "after" frame must show the new shot cleanly.
  2. "says:" the edit transcribed start to finish. It should read as the script, once through: every line there
     once, no prompt phrases, no missing first words, no clipped endings. (Whisper sometimes invents "Thank you."
     at the very end of a file: check the loudness there before treating it as real.)
  3. "check:" lines for what the loudness says is wrong:
       - quiet-voice speech inside a kept segment (the prompt got in)
       - a silence of 0.85 s or more inside the edit (usually a prompt the transcript missed, or dead air)
       - sound peaking close to full scale
       - an edit whose frame rate is not its clip's own (cut it again: assemble.py --same-cuts)
       - an edit whose picture is not the shape of its clip: a portrait clip that came out landscape, squashed
         (cut it again: assemble.py --same-cuts)
Nothing is changed. Fix edl.json and run assemble.py again.
"""
import argparse
import math
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import assemble  # noqa: E402
import skillenv  # noqa: E402
import voices  # noqa: E402

COLS = 8   # frames per row of the sheet: four cuts, each as before | after


def cut_sheet(ff, edit, cut_frames, sheet):
    wanted = [n for f in cut_frames for n in (f - 1, f)]
    if not wanted:
        return False
    sel = '+'.join(f'eq(n\\,{n})' for n in wanted)
    rows = math.ceil(len(wanted) / COLS)
    r = subprocess.run([ff, '-loglevel', 'error', '-y', '-i', edit, '-an', '-vf',
                        f"select='{sel}',scale=180:-2,tile={COLS}x{rows}", '-fps_mode', 'vfr', '-frames:v', '1', sheet],
                       **skillenv.TEXT)
    return r.returncode == 0 and os.path.isfile(sheet)


def long_silences(ff, edit, total):
    out = subprocess.run([ff, '-hide_banner', '-i', edit, '-vn', '-af', 'silencedetect=n=-38dB:d=0.85', '-f', 'null', '-'],
                         **skillenv.TEXT).stderr
    starts = [float(x) for x in re.findall(r'silence_start: (-?[\d.]+)', out)]
    ends = [float(x) for x in re.findall(r'silence_end: (-?[\d.]+)', out)]
    return [(s, e) for s, e in zip(starts, ends) if s > 0.2 and e < total - 0.2]


def peak(ff, edit):
    out = subprocess.run([ff, '-hide_banner', '-i', edit, '-vn', '-af', 'volumedetect', '-f', 'null', '-'],
                         **skillenv.TEXT).stderr
    m = re.search(r'max_volume: (-?[\d.]+) dB', out)
    return float(m.group(1)) if m else None


def rate_differs(edit_fps, clip_fps):
    """More than 0.05% apart. 29.97 against 30 counts: it is a frame lost every 33 s. A phone's 59.935 against
    59.94 does not."""
    return clip_fps > 0 and edit_fps > 0 and abs(edit_fps - clip_fps) / clip_fps > 0.0005


def fps_problem(planned_fps, edit, clip):
    """The edit must play at the rate its clip's frames come at. -> text of the problem, or None."""
    fp = skillenv.tool('ffprobe')
    real = assemble.real_fps(fp, clip) if os.path.isfile(clip) else 0.0
    got = assemble.real_fps(fp, edit) or planned_fps
    if rate_differs(got, real):
        return (f"the edit is {got:.2f} fps but its clip's frames come at {real:.2f}: frames were dropped or doubled. "
                'Cut it again with assemble.py --same-cuts (same cuts, same sound)')
    return None


def shape_differs(edit_size, clip_size):
    """Sizes as shown, (width, height). The edit may be smaller than its clip (--res) but never another shape:
    portrait stays portrait, and width to height stays the same within 2%."""
    (ew, eh), (cw, ch) = edit_size, clip_size
    if min(ew, eh, cw, ch) <= 0:
        return False
    return abs((ew / eh) / (cw / ch) - 1) > 0.02


def shape_problem(edit, clip):
    """The edit must show the picture in the shape its clip has when played. -> text of the problem, or None."""
    fp = skillenv.tool('ffprobe')
    got = assemble.shown_size(fp, edit)
    real = assemble.shown_size(fp, clip) if os.path.isfile(clip) else None
    if got and real and shape_differs(got, real):
        kind = lambda s: 'portrait' if s[1] > s[0] else 'landscape' if s[0] > s[1] else 'square'
        return (f"the edit is {got[0]}x{got[1]} ({kind(got)}) but its clip plays at {real[0]}x{real[1]} ({kind(real)}): "
                'the picture is squashed or on its side. Cut it again with assemble.py --same-cuts (same cuts, same sound)')
    return None


def check(work, ff, model, name):
    rec = skillenv.read_json(os.path.join(work, 'segments.json'))
    if not rec or not os.path.isfile(rec.get('edit', '')):
        print(f'{work}: no edit yet (run assemble.py)')
        return False
    edit, segs = rec['edit'], rec['segments']
    fps = rec['fps'][0] / rec['fps'][1]
    total = sum(s['frames'] for s in segs) / fps
    print(f'== {os.path.basename(edit)}   {int(total // 60)}:{total % 60:04.1f}, {len(segs)} segments', flush=True)
    problems = []

    sheet = os.path.join(work, 'cut_check.jpg')
    if len(segs) > 1:
        if cut_sheet(ff, edit, [s['frame'] for s in segs[1:]], sheet):
            times = ', '.join('%.2fs' % (s['frame'] / fps) for s in segs[1:])
            print(f'  cuts at {times}\n  look at: {sheet}')
        else:
            problems.append('could not pull the frames at the cuts')

    clip = (skillenv.read_json(os.path.join(work, 'source.json'), {}) or {}).get('clip', '')
    for wrong in (fps_problem(fps, edit, clip), shape_problem(edit, clip)):
        if wrong:
            problems.append(wrong)

    units = voices.units_from(skillenv.read_json(os.path.join(work, 'voices.json'), {}))
    for s in segs:
        seg_units = units
        if s.get('clip'):     # a segment taken from another clip is judged by that clip's own voices
            w2 = skillenv.work_for_clip(s['clip'], work)
            seg_units = voices.units_from(skillenv.read_json(os.path.join(w2, 'voices.json'), {})) if w2 else []
        for u in seg_units:
            ov = min(u['e'], s['out']) - max(u['s'], s['in'])
            if not u['near'] and u['e'] - u['s'] >= 0.3 and ov >= 0.2:
                at = s['frame'] / fps + max(0.0, u['s'] - s['in'])
                problems.append(f"quiet voice in segment {s.get('id', '?')}: source {u['s']:.2f}-{u['e']:.2f}, "
                                f"at {at:.2f}s in the edit")
    for a, b in long_silences(ff, edit, total):
        problems.append(f'{b - a:.2f}s of silence at {a:.2f}-{b:.2f}s in the edit')
    pk = peak(ff, edit)
    if pk is not None and pk > -0.5:
        problems.append(f'sound peaks at {pk:.1f} dB')

    if model is not None:
        with tempfile.TemporaryDirectory() as tmp:
            wav = voices.to_wav(edit, os.path.join(tmp, 'e.wav'))
            lines, _ = skillenv.transcribe_words(model, name, wav)
        print('  says: ' + ' '.join(t for _, _, t in lines))
        print('  planned: ' + ' '.join(str(s.get('line', '')).strip() for s in segs))
    for p in problems:
        print(f'  check: {p}')
    if not problems:
        print('  no loudness problems found')
    return not problems


def main():
    skillenv.utf8_stdio()
    skillenv.boot_cuda()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('inputs', nargs='+', help='an Edits folder (every finished edit under it), or work folders')
    ap.add_argument('--no-text', action='store_true', help='skip the transcription (frames and loudness only)')
    ap.add_argument('--model', help='whisper model, instead of the one setup.py chose for this machine')
    a = ap.parse_args()
    works = skillenv.find_work(a.inputs, 'segments.json')
    if not works:
        raise SystemExit('No finished edits found there (no segments.json). Run assemble.py first.')
    model = name = None
    if not a.no_text:
        model, name, device = skillenv.load_whisper(a.model)
        print(f'whisper: {name} on {device}', flush=True)
    ff = skillenv.tool('ffmpeg')
    clean = sum(1 for w in works if check(w, ff, model, name))
    print(f'{len(works)} edit(s) checked, {len(works) - clean} with something to look at')


if __name__ == '__main__':
    main()
