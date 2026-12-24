#!/usr/bin/env python3
"""Keep only the hiss in a fraction of a second of a clip's isolated voice.

Usage:  PY hiss_only.py <work/<clip> folder> START-END [START-END ...]
        PY hiss_only.py <work/<clip> folder> --list | --undo

For the spot where the prompt starts talking UNDER the speaker's last consonant ("rounds", "pace", "lunges" with
his next line already under the "s"): no cut point there is clean. Inside each span only the sound above ~3 kHz is
kept, so her "s" stays whole and his voice under it goes. Then put `out` at the end of the hiss and cut again
(assemble.py reads the changed voice.wav).

  * Spans are seconds in the ORIGINAL clip, like in/out in edl.json. Keep them short (0.05-0.25 s) and on unvoiced
    sound only ("s", "sh", "f", "t", "k"): a vowel or an "m" inside a span would lose its body. Look first with
    `listen.py close`.
  * The untouched track is kept as voice.full.wav and the spans in hiss_only.json; every run rebuilds voice.wav
    from the untouched track with all the spans, so a span can be added at any time. --undo puts it back.
  * Only the isolated voice (work/<clip>/voice.wav) is changed. The raw clip is never touched.
"""
import argparse
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import closeup  # noqa: E402
import skillenv  # noqa: E402


def stamp(path):
    st = os.stat(path)
    return [st.st_size, int(st.st_mtime)]


def main():
    skillenv.utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('work', help='the work/<clip> folder')
    ap.add_argument('spans', nargs='*', metavar='START-END')
    ap.add_argument('--list', action='store_true', help='show the spans already filtered')
    ap.add_argument('--undo', action='store_true', help='restore the untouched voice.wav and forget the spans')
    a = ap.parse_args()
    work = skillenv.path_arg(a.work)
    voice, full, rec_path = (os.path.join(work, n) for n in ('voice.wav', 'voice.full.wav', 'hiss_only.json'))
    if not os.path.isfile(voice):
        raise SystemExit(f"No voice.wav in {work}. This works on the isolated voice: run isolate.py first.")
    new = []
    for sp in a.spans:
        try:
            s, e = (float(v) for v in sp.split('-'))
        except ValueError:
            raise SystemExit(f"Can't read the span {sp!r}: write it as START-END in seconds, e.g. 38.21-38.32")
        if not 0.02 <= e - s <= 1.0:
            raise SystemExit(f'{sp}: a span is 0.02 to 1 s long (a word ending, not a line)')
        new.append((round(s, 3), round(e, 3)))
    if not (new or a.list or a.undo):
        raise SystemExit('Give at least one START-END span in seconds, e.g. 38.21-38.32')
    rec = skillenv.read_json(rec_path, {}) or {}
    spans = [tuple(s) for s in rec.get('spans', [])]
    # a voice.wav that was written again since (isolate.py --redo) is the new untouched track; the old spans are void
    stale = bool(spans) and rec.get('written') != stamp(voice)
    if stale or not os.path.isfile(full):
        if stale:
            print('voice.wav was rewritten since the last run: starting again from it, earlier spans dropped')
        spans = []
        if not (a.list or (a.undo and not stale)):
            shutil.copy2(voice, full)
    if a.list:
        print(' '.join(f'{s:.3f}-{e:.3f}' for s, e in spans) or 'no spans')
        return 0
    if a.undo:
        if os.path.isfile(full) and not stale:
            shutil.copy2(full, voice)
        for p in (full, rec_path):
            if os.path.isfile(p):
                os.remove(p)
        print('voice.wav restored')
        return 0
    spans += new
    x, rate = closeup.read_wav(full)
    closeup.write_wav(voice, closeup.hiss_only(x, rate, spans), rate)
    skillenv.write_json(rec_path, {'spans': spans, 'written': stamp(voice)})
    print(f"{len(spans)} span(s) in voice.wav now hold only the hiss: " + ' '.join(f'{s:.3f}-{e:.3f}' for s, e in spans))
    print('Cut again: assemble.py "<work>/edl.json"')
    return 0


if __name__ == '__main__':
    sys.exit(main())
