#!/usr/bin/env python3
"""Settle who says what at an unclear spot of a clip (or of a finished edit).

  PY listen.py map  FILE START END [--step 0.05]
      Loudness of the speech band (250-3800 Hz) in dB, on the same scale as transcript.txt. Ten steps per row; the
      row label is the time of its first value. The loud voice and the quiet one show as two clear levels.
  PY listen.py text FILE [START-END ...] [--model NAME] [--prompt "RDLs, Lana"]
      Transcribe just those slices, or the whole file when no slices are given.
  PY listen.py close FILE START END [--step 0.01]
      A fraction of a second, one row per 10 ms: the sound under 500 Hz (voicing), 500-2500 Hz (vowels) and above
      2500 Hz (the hiss of "s", "t", "k", "f"), in dB, and the pitch where it is voiced. For placing a cut within a
      few hundredths of a second of the other voice: a steady lower pitch starting right where the speaker's own
      stops is the prompt; silence and then a burst in `high` is the end of "six" or "next", still to come.
      Read references/review-rounds.md for the patterns.

FILE is a clip, an edit, or a work/<clip>/voice.wav. Slices of the quiet prompt often come back garbled, or with
an invented "Bye." on the end: use them to tell who is speaking, not for the script's wording.
"""
import argparse
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import skillenv  # noqa: E402
import voices  # noqa: E402


def main():
    skillenv.utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    m = sub.add_parser('map')
    m.add_argument('file')
    m.add_argument('start', type=float)
    m.add_argument('end', type=float)
    m.add_argument('--step', type=float, default=0.05)
    t = sub.add_parser('text')
    t.add_argument('file')
    t.add_argument('slices', nargs='*', metavar='START-END')
    t.add_argument('--model')
    t.add_argument('--prompt')
    c = sub.add_parser('close')
    c.add_argument('file')
    c.add_argument('start', type=float)
    c.add_argument('end', type=float)
    c.add_argument('--step', type=float, default=0.01)
    a = ap.parse_args()
    f = skillenv.path_arg(a.file)
    if not os.path.exists(f):
        raise SystemExit(f"Can't find {f}")
    if a.cmd == 'text':
        skillenv.boot_cuda()

    with tempfile.TemporaryDirectory() as tmp:
        if a.cmd == 'map':
            db = voices.band_envelope(f, tmp, a.step)
            first, last = max(0, round(a.start / a.step)), min(len(db), round(a.end / a.step))
            for i in range(first, last, 10):
                print(f'{i * a.step:7.2f}  ' + ' '.join(f'{x:4.0f}' for x in db[i:min(i + 10, last)]))
            return
        if a.cmd == 'close':
            import closeup
            x, rate = closeup.read_wav(voices.to_wav(f, os.path.join(tmp, 'c.wav')))
            print('   time    low   mid  high  pitch')
            for t, low, mid, high, pitch in closeup.rows(x, rate, max(0.0, a.start), a.end, a.step):
                print(f'{t:7.2f}  {low:5.0f} {mid:5.0f} {high:5.0f}  ' + (f'{pitch:5.0f}' if pitch else '    .'))
            return
        model, name, device = skillenv.load_whisper(a.model)
        wav = voices.to_wav(f, os.path.join(tmp, 'a.wav'))
        if not a.slices:
            lines, _ = skillenv.transcribe_words(model, name, wav, a.prompt)
            for s, e, text in lines:
                print(f'[{s:7.2f}-{e:7.2f}] {text}')
            return
        for sl in a.slices:
            s, e = (float(x) for x in sl.split('-'))
            snip = os.path.join(tmp, 'snip.wav')
            subprocess.run([skillenv.tool('ffmpeg'), '-y', '-loglevel', 'error', '-ss', f'{max(0.0, s):.3f}', '-to', f'{e:.3f}',
                            '-i', wav, '-af', 'loudnorm=I=-20', '-ar', '16000', snip], **skillenv.TEXT)
            lines, _ = skillenv.transcribe_words(model, name, snip, a.prompt)
            print(f"{sl:>13} | {' '.join(x for _, _, x in lines)}", flush=True)


if __name__ == '__main__':
    main()
