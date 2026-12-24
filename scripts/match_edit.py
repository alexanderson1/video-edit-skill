#!/usr/bin/env python3
"""Recover the edit list of an edit that was made elsewhere (no work folder, no edl.json).

Usage:  PY match_edit.py <Edits folder, or work folders ...> --from <folder holding the old edits> [--redo]

Someone hands over finished edits and asks for fixes "to these", or to redo a block "the same way". The take
choices are in those files, not written down anywhere. Run isolate.py and ingest.py on the raw clips first (that
makes work/<clip>/), then this: for every work/<clip> it finds the old "<clip> - Edit.mp4" under --from, lines its
sound up against the raw clip, and writes work/<clip>/edl.json with the same segments in the same order.

  * It prints how much of each old edit was found in the clip. Under 97% (PARTIAL) means the old edit holds sound
    that is not in this clip (another clip's line appended, music, a different recording): look before trusting it.
  * A cut that fell in silence cannot be placed exactly (silence matches silence anywhere): the segment's in/out
    then sit in the middle of that silence. assemble.py's clamp, or a look with `listen.py close`, settles them.
  * `line` is filled from the loud voice's words in that stretch, as ingest.py heard them. Correct the wording to
    the script's before step 5 compares against it.
A clip that already has an edl.json is skipped unless --redo. Nothing but edl.json and old_edit_match.json is written.
"""
import argparse
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import skillenv  # noqa: E402

RATE = 8000
WIN, HOP = 0.4, 0.05      # the old edit is slid over the clip 0.4 s at a time
LEAST = 0.6               # a window that correlates less than this was not found


def load(path):
    import numpy as np
    r = subprocess.run([skillenv.tool('ffmpeg'), '-v', 'error', '-i', path, '-vn', '-ac', '1', '-ar', str(RATE),
                        '-f', 'f32le', '-'], capture_output=True)
    return np.frombuffer(r.stdout, np.float32).astype(np.float64)


def match(e, s):
    """e = the old edit's samples, s = the clip's. -> ([{'edit': [a, b], 'src': [a, b], 'unsure': seconds}], edit length).
    'unsure' is how wide the stretch is in which the cut after that segment could sit without changing the sound."""
    import numpy as np
    W, H = int(WIN * RATE), int(HOP * RATE)
    if len(e) <= W or len(s) <= W:
        return [], len(e) / RATE
    n = 1 << int(np.ceil(np.log2(len(s) + W)))
    Fs = np.fft.rfft(s, n)
    cs = np.concatenate([[0.0], np.cumsum(s * s)])
    runs, cur = [], None
    for i in range(0, len(e) - W, H):
        w = e[i:i + W]
        en = float(np.sqrt((w * w).sum()))
        if en < 0.02:
            continue
        c = np.fft.irfft(Fs * np.conj(np.fft.rfft(w, n)), n)[:len(s) - W]
        r = c / (np.sqrt(np.maximum(cs[W:W + len(c)] - cs[:len(c)], 1e-9)) * en)
        k = int(np.argmax(r))
        if r[k] < LEAST:
            continue
        t, off = i / RATE, k / RATE - i / RATE
        if cur and abs(off - cur['off']) < 0.02:
            cur['t1'], cur['n'] = t + WIN, cur['n'] + 1
        else:
            if cur:
                runs.append(cur)
            cur = {'off': off, 't0': t, 't1': t + WIN, 'n': 1}
    if cur:
        runs.append(cur)
    out = []
    for g in runs:
        if g['n'] < 2:
            continue
        if out and abs(out[-1]['off'] - g['off']) < 0.02:
            out[-1]['t1'] = g['t1']
        else:
            out.append(g)
    dur = len(e) / RATE
    if not out:
        return [], dur

    def gain(g):
        i0, i1 = int((g['t0'] + 0.05) * RATE), int((g['t1'] - 0.05) * RATE)
        j0 = i0 + int(round(g['off'] * RATE))
        ss = s[max(0, j0):j0 + (i1 - i0)]
        ee = e[i0:i0 + len(ss)]
        return float(ee @ ss / max(ss @ ss, 1e-9))

    def resid(i0, i1, g):
        j0 = i0 + int(round(g['off'] * RATE))
        pad = np.zeros(i1 - i0)
        lo, hi = max(0, -j0), min(i1 - i0, len(s) - j0)
        if hi > lo:
            pad[lo:hi] = s[j0 + lo:j0 + hi]
        return (e[i0:i1] - g['gain'] * pad) ** 2

    for g in out:
        g['gain'], g['a'], g['b'], g['unsure'] = gain(g), g['t0'], g['t1'], 0.0
    out[0]['a'], out[-1]['b'] = 0.0, dur
    # the cut between two runs: the split that explains the old edit best, each side at its own level. Where both
    # sides explain it equally (silence in both), take the middle of that stretch.
    for g, h in zip(out, out[1:]):
        lo, hi = max(g['t0'] + 0.1, g['t1'] - 0.8), min(h['t1'] - 0.1, h['t0'] + 0.8)
        ia, ib = int(lo * RATE), int(hi * RATE)
        if ib <= ia:
            g['b'] = h['a'] = round((g['t1'] + h['t0']) / 2, 3)
            continue
        rg = np.concatenate([[0.0], np.cumsum(resid(ia, ib, g))])
        rh = np.concatenate([[0.0], np.cumsum(resid(ia, ib, h))])
        tot = rg + (rh[-1] - rh)
        m = tot.min()
        ok = np.where(tot <= m + 1e-7 + 0.02 * abs(m))[0]
        g['b'] = h['a'] = round(lo + int(ok[len(ok) // 2]) / RATE, 3)
        g['unsure'] = round((ok[-1] - ok[0]) / RATE, 3)
    return [{'edit': [round(g['a'], 3), round(g['b'], 3)],
             'src': [round(max(0.0, g['a'] + g['off']), 3), round(g['b'] + g['off'], 3)],
             'unsure': g['unsure']} for g in out], dur


def old_edits(folder):
    """{lower-case file name without extension: [paths]} of every video under `folder`."""
    found = {}
    for d, _, files in os.walk(folder):
        for f in files:
            stem, ext = os.path.splitext(f)
            if ext.lower() in ('.mp4', '.mov', '.m4v') and not f.startswith('.'):
                found.setdefault(stem.lower(), []).append(os.path.join(d, f))
    return found


def pick(found, clip_path):
    """The old edit of this clip: "<clip> - Edit" (or just "<clip>"); among several, the one in a folder of the same name."""
    stem = os.path.splitext(os.path.basename(clip_path))[0].lower()
    parent = os.path.basename(os.path.dirname(clip_path)).lower()
    for name in (stem + ' - edit', stem + '-edit', stem + '_edit', stem):
        c = found.get(name, [])
        same = [p for p in c if os.path.basename(os.path.dirname(p)).lower() == parent]
        if same or len(c) == 1:
            return (same or c)[0]
        if c:
            return None
    return None


def main():
    skillenv.utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('inputs', nargs='+', help='an Edits folder (every work/<clip> under it), or work folders')
    ap.add_argument('--from', dest='old', required=True, help='the folder holding the old edits')
    ap.add_argument('--redo', action='store_true', help='write edl.json again where there is one')
    a = ap.parse_args()
    works = skillenv.find_work(a.inputs, 'source.json')
    if not works:
        raise SystemExit('No work/<clip> folders found there. Run isolate.py and ingest.py on the raw clips first.')
    old = skillenv.path_arg(a.old)
    if not os.path.isdir(old):
        raise SystemExit(f"Can't find the folder of old edits: {old}")
    found = old_edits(old)
    done = partial = missing = skipped = 0
    for w in works:
        src = skillenv.read_json(os.path.join(w, 'source.json'), {})
        clip, name = src.get('clip', ''), os.path.basename(w)
        if os.path.isfile(os.path.join(w, 'edl.json')) and not a.redo:
            skipped += 1
            continue
        edit = pick(found, clip)
        if not edit or os.path.abspath(edit) == os.path.abspath(src.get('edit', '')):
            print(f'{name}: NO OLD EDIT found under {old}', flush=True)
            missing += 1
            continue
        e = load(edit)
        best = None
        voice = os.path.join(w, 'voice.wav')
        for s_path in ([voice] if os.path.isfile(voice) else []) + ([clip] if os.path.isfile(clip) else []):
            segs, dur = match(e, load(s_path))
            cov = sum(g['edit'][1] - g['edit'][0] for g in segs)
            if best is None or cov > best[0]:
                best = (cov, segs, dur)
            if dur and cov > 0.97 * dur:
                break
        if not best or not best[1]:
            print(f'{name}: NOTHING of {os.path.basename(edit)} was found in the clip', flush=True)
            missing += 1
            continue
        cov, segs, dur = best
        words = skillenv.read_json(os.path.join(w, 'words.json'), []) or []
        edl = []
        for i, g in enumerate(segs):
            s0, s1 = g['src']
            line = ' '.join(x.get('text', '') for x in words if isinstance(x, dict) and x.get('who') == 'M'
                            and s0 - 0.15 <= (x.get('start', 0) + x.get('end', 0)) / 2 <= s1 + 0.15)
            edl.append({'id': f's{i + 1}', 'in': round(s0, 2), 'out': round(s1, 2), 'line': line})
        skillenv.write_json(os.path.join(w, 'old_edit_match.json'), {'edit': edit, 'length': round(dur, 3), 'segments': segs})
        skillenv.write_json(os.path.join(w, 'edl.json'), edl)
        whole = cov > 0.97 * dur
        order = all(x['in'] < y['in'] for x, y in zip(edl, edl[1:]))
        done += 1
        partial += 0 if whole else 1
        print(f"{name}: {len(edl)} segments, {cov:.1f} of {dur:.1f} s found"
              + ('' if whole else '  << PARTIAL: the old edit holds sound that is not in this clip')
              + ('' if order else '  (segments are not in clip order: a line was moved)'), flush=True)
    print(f'{done} edit list(s) written' + (f', {partial} PARTIAL' if partial else '')
          + (f', {missing} without an old edit' if missing else '')
          + (f', {skipped} already had an edl.json (use --redo)' if skipped else ''))
    return 1 if missing or partial else 0


if __name__ == '__main__':
    sys.exit(main())
