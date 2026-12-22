#!/usr/bin/env python3
"""Step 1: isolate the voices of every raw clip, before anything is transcribed or cut.

Usage:  PY isolate.py <folder or clips ...> [--edits <TOP>/Edits] [--redo]

Gyms are noisy. Inworld's Voice Isolator (https://github.com/inworld-ai/voice-isolator) removes the music and the
room, so the pauses come out near silent: the transcript is cleaner, the cut points are easier to find, and the
finished edit gets this audio. For each clip it writes <Edits>/<same folders>/work/<clip>/voice.wav (mono, 48 kHz,
brought back to the loudness the clip had). The raw clips are only read.

It keeps every human voice, so the quiet prompt is still there: removing that is the cut's job.
Clips that already have a voice.wav are skipped unless --redo. All clips go through in a few big runs, so the
model loads once per run (about 15 s a clip on a GPU; slow without one).

Exit code 2 and a line starting ISOLATOR MISSING when the isolator is not installed: carry on without it (ingest
and assemble then use the original audio), or install it with  PY setup.py --isolator
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import skillenv  # noqa: E402
import voices  # noqa: E402

BATCH = 25   # clips per run of the isolator: bounds the temp space (a 5 minute clip is about 60 MB of WAV)


def loudness(ff, wav):
    """Integrated loudness in LUFS, or None."""
    err = subprocess.run([ff, '-hide_banner', '-nostats', '-i', wav, '-af', 'ebur128', '-f', 'null', '-'],
                         **skillenv.TEXT).stderr
    found = re.findall(r'I:\s*(-?\d+(?:\.\d+)?) LUFS', err)
    return float(found[-1]) if found else None


def duration(fp, f):
    out = subprocess.run([fp, '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', f],
                         **skillenv.TEXT).stdout.strip()
    try:
        return float(out)
    except ValueError:
        return 0.0


def run_batch(tool, ff, fp, batch):
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        src, dst = os.path.join(tmp, 'in'), os.path.join(tmp, 'out')
        os.makedirs(src)
        os.makedirs(dst)
        for i, c in enumerate(batch):
            r = subprocess.run([ff, '-v', 'error', '-y', '-i', c['clip'], '-map', '0:a:0', '-vn', '-ac', '1',
                                '-af', voices.ALIGN, '-ar', '48000', '-c:a', 'pcm_f32le',
                                os.path.join(src, f'{i:04d}.wav')], **skillenv.TEXT)
            if r.returncode:
                print(f"FAILED (no readable audio): {c['clip']}\n{r.stderr.strip()}", flush=True)
        if subprocess.run([tool, src, dst, '--no-background']).returncode:
            raise SystemExit('voice-isolate failed; nothing was written for this run')
        for i, c in enumerate(batch):
            before, after = os.path.join(src, f'{i:04d}.wav'), os.path.join(dst, f'{i:04d}.wav')
            if not os.path.isfile(after):
                print(f"FAILED (no output): {c['clip']}", flush=True)
                failed += 1
                continue
            a_l, b_l = loudness(ff, before), loudness(ff, after)
            gain = 0.0 if a_l is None or b_l is None else max(-6.0, min(8.0, a_l - b_l))
            os.makedirs(c['work'], exist_ok=True)
            out, part = os.path.join(c['work'], 'voice.wav'), os.path.join(c['work'], 'voice.part.wav')
            r = subprocess.run([ff, '-v', 'error', '-y', '-i', after, '-ac', '1',
                                '-af', f'volume={gain:.2f}dB,alimiter=limit=0.89:level=false',
                                '-ar', '48000', '-c:a', 'pcm_s16le', part], **skillenv.TEXT)
            if r.returncode or not os.path.getsize(part):
                print(f"FAILED (write): {c['clip']}\n{r.stderr.strip()}", flush=True)
                failed += 1
                continue
            os.replace(part, out)
            drift = duration(fp, out) - duration(fp, before)
            warn = f'  << length differs from the clip by {drift:+.2f}s, check the sync' if abs(drift) > 0.05 else ''
            print(f"  isolated ({gain:+.1f} dB): {c['clip']}{warn}", flush=True)
    return failed


def main():
    skillenv.utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('inputs', nargs='+', help='a folder of raw clips (subfolders included), or clips')
    ap.add_argument('--edits', help='the Edits folder (default: "Edits" beside the folder given)')
    ap.add_argument('--redo', action='store_true', help='isolate clips that already have a voice.wav')
    a = ap.parse_args()
    root, clips = skillenv.find_clips(a.inputs, a.edits)
    todo = [c for c in clips if a.redo or not os.path.isfile(os.path.join(c['work'], 'voice.wav'))]
    print(f'{len(clips)} clip(s), {len(todo)} to isolate -> {root}', flush=True)
    if not todo:
        return 0
    tool = skillenv.isolator_tool()
    if not tool:
        print('ISOLATOR MISSING -> the edits will use the original audio. To install it: run setup.py with --isolator '
              '(or set VOICE_ISOLATOR_ENV to an environment that has inworld-voice-isolation).', flush=True)
        return 2
    ff, fp = skillenv.tool('ffmpeg'), skillenv.tool('ffprobe')
    failed = 0
    for k in range(0, len(todo), BATCH):
        failed += run_batch(tool, ff, fp, todo[k:k + BATCH])
    if failed:
        print(f'{failed} clip(s) failed; they will use the original audio', flush=True)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
