#!/usr/bin/env python3
"""Movement tutorials: trim the dead space before the movement starts and after it finishes.
The picture decides, and the edit has no sound (these clips get a voiceover later). One piece is kept per clip, whole:
no rep is ever cut into, and nothing inside the kept piece is removed.

Usage (PY = the skill's Python from .platform.json; it has numpy):
  PY moves.py find  <folder or clips ...> [--edits <TOP>/Edits] [--redo] [--lead 0.5] [--tail 0.5]
  PY moves.py look  <clip or edit> <from> <to> [--fps 10] [--width 200] [--cols 10] [--out strip.jpg]
  PY moves.py set   <work folder ...> [--in S] [--out S] [--line "back squat"]      (or: set <Edits> --all)
  PY moves.py cut   <Edits folder, work folders or edl.json files ...> [--gpu] [--redo] [--res 1080]
  PY moves.py check <Edits folder, or work folders ...>

find   measures every clip and proposes where to trim. Per clip, into <Edits>/<same folders>/work/<clip>/ :
         moves.txt    what happens when: still, REPEATING movement (reps), other movement (walking in, setting up,
                      getting up), and the proposed in / out with anything that needs a look
         sheet.jpg    the whole clip, two pictures a second, time stamped: green = kept, red = removed
         ends.jpg     ten pictures a second around the proposed in (top) and out (bottom)
         moves.json   the measurements, source.json  where the original is and where the edit goes
       The originals are only read. A clip already measured is skipped unless --redo.
look   a strip of any stretch of a clip, for a closer look before deciding.
set    writes work/<clip>/edl.json: the proposal, or the in / out you give (and redraws the sheets for it).
cut    writes "<clip> - Edit.mp4": every picture of the clip from in to out, once, with its own timing (nothing
       is re-timed), at the clip's size and shape, with no sound (--sound keeps the clip's). A clip that already has an edit is
       skipped unless --redo; an edl.json given by name is always cut.
check  proves each trim from the finished file: trim_check.jpg (what was removed beside how the edit starts and
       ends), its length, that it has the clip's pictures one for one and the clip's shape, that no repeating
       movement is left outside it and that neither end lands inside movement.

How the movement is found: ten small pictures a second. "Moving" is how much of the picture changes from one to
the next. A moving stretch is REPEATING when its poses come back between one and eight seconds away (a rep looks
like the reps around it), and "other" when they do not (walking to the camera happens once). The proposal is the longest
run of repeating movement, from where its first rep starts moving to where its last one comes to rest, plus the
lead and tail. It is a proposal: look at the sheets before `set`.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import frames as fr  # noqa: E402
import skillenv  # noqa: E402

try:
    import numpy as np
except ImportError:      # the system Python may not have it; the skill's venv does
    np = None

FPS = 10          # pictures a second the movement is measured at
WIDTH = 144       # their width in pixels
CELL = 4          # each CELL x CELL block is averaged before comparing (takes out noise and grain)
LEVEL = 8.0       # a block has changed when its brightness moved by more than this (of 255)
START = 2.5       # % of the picture changing in a tenth of a second: something has started to move
LOW = 1.0         # ... and it is still moving until less than this changes
#                   (both are lowered for a clip where little of the picture ever moves: see levels())
JOIN = 2          # stretches of movement this many pictures apart are one stretch
APART = 1.0       # a pose "comes back" when a picture at least this many seconds away shows it again ...
WITHIN = 8.0      # ... and at most this many: reps repeat soon, a pick-up and a put-down are a whole set apart
SAME = (1.0, 1.5)  # ... within (this x the movement at that moment) + this, in % of the picture
BIG = 1.5         # ... and other movement that travels over this many times that distance is not a rep either
TIGHT = 1.6       # a piece whose poses come back this much less closely than the usual rep's is not a rep
SMALL = 0.7       # repeating movement that travels under this share of the usual rep's distance is a fidget or
#                   a step: the reps of one set all travel nearly the same distance (within a tenth, measured)
DEEP = 0.35       # a dip to this share of the movement on both sides of it separates two pieces
PAUSE_N = 0.0     # movement that travels like a rep joins the set next to it across a pause up to this long (s)
PAUSE_F = 0.5     # ... and small repeating movement across a pause up to this long
BREAK = 1.0       # this many seconds of other movement end a set
REST = 8.0        # so does this long a rest between reps
LEAD, TAIL = 0.5, 0.5   # seconds kept before the first rep starts moving / after the last one comes to rest


# ------------------------------------------------------------------ measuring (numpy only, no ffmpeg)
def small(pics):
    """[n, h, w, 3] pictures -> [n, h/CELL, w/CELL] brightness, each block averaged."""
    g = pics.astype(np.float32).mean(axis=3)
    n, h, w = g.shape
    h2, w2 = h // CELL, w // CELL
    return g[:, :h2 * CELL, :w2 * CELL].reshape(n, h2, CELL, w2, CELL).mean(axis=(2, 4))


def movement(sm):
    """% of the picture that changed since the picture before, for every picture (the first copies the second)."""
    if len(sm) < 2:
        return np.zeros(len(sm))
    m = (np.abs(sm[1:] - sm[:-1]) > LEVEL).mean(axis=(1, 2)) * 100.0
    return np.concatenate([m[:1], m])


def nearest(sm, fps=FPS):
    """For every picture: how different (% of the picture) the most similar picture is that lies at least APART and
    at most WITHIN seconds away. Small = this pose comes back soon, as a rep's does. The far limit matters: picking
    the bar up before the set and putting it down after it mirror each other, a whole set apart."""
    n = len(sm)
    flat = sm.reshape(n, -1)
    gap, reach = max(1, round(APART * fps)), max(2, round(WITHIN * fps))
    out = np.full(n, 100.0)
    for i in range(n):
        lo, hi = max(0, i - reach), min(n, i + reach + 1)
        d = (np.abs(flat[lo:hi] - flat[i]) > LEVEL).mean(axis=1) * 100.0
        d[max(0, i - gap + 1 - lo):i + gap - lo] = 100.0
        out[i] = d.min()
    return out


def levels(moved):
    """(start, low) for this clip. A squat seen close up changes 15-30% of the picture and START / LOW suit it. A slow
    cable row seen from across the gym changes 2-4%: there the slow half of every rep sits under LOW and would count
    as stillness, so both levels come down to a share of the clip's own range (its quietest tenth to its busiest)."""
    if len(moved) < 10:
        return START, LOW
    ordered = np.sort(np.asarray(moved, dtype=float))
    quiet, busy = ordered[int(0.1 * (len(ordered) - 1))], ordered[int(0.9 * (len(ordered) - 1))]
    span = max(0.0, busy - quiet)
    return (float(min(START, max(0.6, quiet + 0.2 * span))), float(min(LOW, max(0.3, quiet + 0.07 * span))))


def stretches(moved, start=START, low=LOW):
    """Runs of movement as [a, b) picture numbers: a run starts where `start` is reached, and reaches out both ways
    for as long as `low` is. Runs JOIN pictures apart or less are one."""
    n, runs, i = len(moved), [], 0
    while i < n:
        if moved[i] >= start:
            a = i
            while a > 0 and moved[a - 1] >= low:
                a -= 1
            b = i + 1
            while b < n and moved[b] >= low:
                b += 1
            if runs and a - runs[-1][1] <= JOIN:
                runs[-1][1] = b
            else:
                runs.append([a, b])
            i = b
        else:
            i += 1
    return [(a, b) for a, b in runs]


def split_at_pauses(moved, a, b, start=START):
    """One stretch [a, b) -> its pieces, cut wherever the movement dips to DEEP of the peaks on both sides (the
    turn at the bottom of a rep, the pause between a rep and the walk to the rack). Around a dip that goes under
    `start` the two pieces stop short of each other; over a shallower one they touch."""
    m = np.asarray(moved, dtype=float)
    dips = [i for i in range(a + 1, b - 1) if m[i] <= m[i - 1] and m[i] <= m[i + 1] and (m[i] < m[i - 1] or m[i] < m[i + 1])]
    cuts = []
    for i in sorted(dips, key=lambda k: m[k]):
        lo = max([c for c in cuts if c < i], default=a)
        hi = min([c for c in cuts if c > i], default=b)
        if i - lo < 2 or hi - i < 2:
            continue
        if m[i] <= DEEP * min(m[lo:i].max(), m[i + 1:hi].max()):
            cuts.append(i)
    out, edges = [], [a] + sorted(cuts) + [b]
    for lo, hi in zip(edges, edges[1:]):
        if lo != a:
            while lo < hi - 1 and moved[lo] < start:
                lo += 1
        if hi != b:
            while hi > lo + 1 and moved[hi - 1] < start:
                hi -= 1
        out.append((lo, hi))
    return out


def split_at_change(back, a, b, fps=FPS):
    """One piece [a, b) -> [(a, b, poses come back?)], cut where it changes from movement whose poses come back to
    movement whose poses do not, or the other way (the last rep's return running straight on into putting the bar
    down, with no pause to split at). A side shorter than 0.4 s does not count as a change."""
    win, least = max(1, round(0.25 * fps)), max(2, round(0.4 * fps))
    lab = [bool(np.mean(back[max(a, i - win):min(b, i + win + 1)]) >= 0.5) for i in range(a, b)]
    parts, st = [], 0
    for k in range(1, len(lab) + 1):
        if k == len(lab) or lab[k] != lab[st]:
            parts.append([a + st, a + k, lab[st]])
            st = k
    while len(parts) > 1:
        k = min(range(len(parts)), key=lambda q: parts[q][1] - parts[q][0])
        if parts[k][1] - parts[k][0] >= least:
            break
        q = parts[k - 1] if k > 0 else parts[k + 1]           # too short to mean anything: it joins its neighbour
        q[0], q[1] = min(q[0], parts[k][0]), max(q[1], parts[k][1])
        parts.pop(k)
        merged = []
        for part in parts:
            if merged and merged[-1][2] == part[2]:
                merged[-1][1] = part[1]
            else:
                merged.append(part)
        parts = merged
    return [(x, y, z) for x, y, z in parts]


def far(sm, a, b):
    """How far the picture gets from where piece [a, b) began, in % of the picture: a rep goes a long way from its
    start, a shuffle of the feet does not."""
    first = sm[max(0, a - 1)]
    return float(max((np.abs(sm[i] - first) > LEVEL).mean() for i in range(a, b)) * 100.0)


def pieces_of(moved, near, sm, fps=FPS, start=START, low=LOW):
    """Every stretch of movement, cut at its pauses, each piece marked
         'R'  repeating: its poses come back at least APART seconds away, and it travels like the usual rep
         'f'  small: its poses come back, but it never gets far from where it started (a fidget, a step)
         'N'  other: its poses never come back (walking in, picking up, getting up), or only roughly, far less
              closely than the reps match each other ('loose': a step back from the rack looks like standing)
    -> [{'a', 'b', 'kind', 'peak', 'far', 'match'}] in time order."""
    n = len(moved)
    local = np.array([moved[max(0, i - 1):i + 2].max() for i in range(n)])
    back = near <= SAME[0] * local + SAME[1]
    out = []
    for run, (a, b) in enumerate(stretches(moved, start, low)):
        for lo, hi in split_at_pauses(moved, a, b, start):
            for x, y, comes_back in split_at_change(back, lo, hi, fps):
                out.append({'a': int(x), 'b': int(y), 'kind': 'R' if comes_back else 'N', 'run': run,
                            'peak': float(moved[x:y].max()), 'far': far(sm, x, y),
                            'match': float(np.median(near[x:y]))})
    # a rep matches the other reps closely; a step or a shuffle only comes back roughly (it looks like "standing")
    reps = sorted(p['match'] for p in out if p['kind'] == 'R' and p['b'] - p['a'] >= 0.3 * fps)
    if reps:
        usual = reps[len(reps) // 2]
        for p in out:
            if p['kind'] == 'R' and p['match'] > max(TIGHT * usual, usual + 1.5):
                p['kind'], p['loose'] = 'N', True
    reps = sorted(p['far'] for p in out if p['kind'] == 'R' and p['b'] - p['a'] >= 0.3 * fps)
    if reps:
        usual = reps[int(0.8 * (len(reps) - 1))]
        for p in out:
            p['size'] = round(p['far'] / usual, 2) if usual > 0 else 0.0      # travel against the usual rep's
            if p['kind'] == 'R' and p['far'] < SMALL * usual:
                p['kind'] = 'f'
    return out


def rep_sized(p):
    """A piece that is not marked as a rep but travels like one. The first rep from a dead stop (arms fully long,
    bar on the floor) matches the later reps less closely than they match each other, so it can be marked 'loose'
    or 'other'; a step or a shuffle marked the same way travels much less, a walk to the camera much more."""
    size = p.get('size')
    if size is None or p['kind'] != 'N':
        return False
    return size >= SMALL if p.get('loose') else SMALL <= size <= BIG


def grow(s, pieces, fps=FPS):
    """Let a set reach over movement that runs straight into its first rep or out of its last one, with no
    stillness between (the same stretch of movement): small movement that touches it, and rep-sized movement that
    was not marked as a rep (see rep_sized). One short piece of other movement in between (the turn at the end of
    a half rep, under half a second) does not stop it. What was taken in is listed in s['joined']."""
    order = sorted(pieces, key=lambda p: p['a'])

    def run_at(edge, first):
        inside = [p for p in order if p['a'] >= s['a'] and p['b'] <= s['b']]
        return (inside[0] if first else inside[-1]).get('run') if inside else None

    for first in (True, False):
        while True:
            side = [p for p in order if p['b'] <= s['a']] if first else [p for p in order if p['a'] >= s['b']]
            if not side:
                break
            near_one = side[-1] if first else side[0]
            run = run_at(s, first)
            gap = (s['a'] - near_one['b'] if first else near_one['a'] - s['b']) / fps
            same = near_one.get('run') == run
            take = None
            if near_one['kind'] == 'f' and gap <= PAUSE_F:
                take = [near_one]
            elif (same or gap <= PAUSE_N) and rep_sized(near_one):
                take = [near_one]
            elif (same and near_one['kind'] == 'N' and near_one['b'] - near_one['a'] < 0.5 * fps
                  and len(side) > 1):
                beyond = side[-2] if first else side[1]
                if beyond.get('run') == run and rep_sized(beyond):
                    take = [near_one, beyond]
            if not take:
                break
            for p in take:
                s['a'], s['b'] = min(s['a'], p['a']), max(s['b'], p['b'])
                p['joined'] = True
            s['joined'].append({'end': 'start' if first else 'end', 'a': min(p['a'] for p in take),
                                'b': max(p['b'] for p in take), 'small': take[0]['kind'] == 'f'})


def sets_of(pieces, fps=FPS):
    """Runs of reps: repeating pieces with nothing between them but stillness, small movement and short other
    movement. Movement that runs straight into the first rep or out of the last one is kept with it (see grow).
    -> [{'a', 'b', 'seconds' of repeating movement, 'pieces', 'joined'}], the longest first."""
    sets, cur, other = [], None, 0
    for p in pieces:
        if p['kind'] == 'N':
            other += p['b'] - p['a']
            if cur and other >= BREAK * fps:
                sets.append(cur)
                cur = None
            continue
        if p['kind'] != 'R':
            continue
        if cur and p['a'] - cur['b'] > REST * fps:
            sets.append(cur)
            cur = None
        if cur is None:
            cur = {'a': p['a'], 'b': p['b'], 'seconds': 0.0, 'pieces': 0, 'joined': []}
        cur['b'] = p['b']
        cur['seconds'] += (p['b'] - p['a']) / fps
        cur['pieces'] += 1
        other = 0
    if cur:
        sets.append(cur)
    for s in sets:
        grow(s, pieces, fps)
    return sorted(sets, key=lambda s: -s['seconds'])


def t_start(a, fps=FPS):
    """A stretch [a, b): its first changed picture is `a`, so the movement began at the picture before."""
    return max(0, a - 1) / fps


def t_end(b, fps=FPS):
    """... and picture b - 1 is the last that differed from the one before it: there the movement has come to rest."""
    return max(0, b - 1) / fps


def propose(moved, near, sm, dur, lead=LEAD, tail=TAIL, fps=FPS):
    """-> {'in', 'out', 'pieces', 'sets', 'notes'}. in / out are None when nothing moves at all."""
    start, low = levels(moved)
    pieces = pieces_of(moved, near, sm, fps, start, low)
    sets = sets_of(pieces, fps)
    if sets:
        # the levels again, from the set itself: a long walk to the camera must not hide how little the reps move
        s2, l2 = levels(moved[sets[0]['a']:sets[0]['b']])
        if s2 < start - 1e-6 or l2 < low - 1e-6:
            start, low = min(start, s2), min(low, l2)
            pieces = pieces_of(moved, near, sm, fps, start, low)
            sets = sets_of(pieces, fps)
    notes = []
    real = [p for p in pieces if p['kind'] in 'RN']
    other = [p for p in pieces if p['kind'] == 'N']
    if sets:
        best = sets[0]
        a, b = best['a'], best['b']
        for j in best['joined']:
            where, rep = ('into the first', 'start') if j['end'] == 'start' else ('out of the last', 'end')
            what = ('small movement' if j['small'] else 'movement that looks only roughly like the reps but travels as far')
            notes.append(f"{what} at {t_start(j['a'], fps):.1f}-{t_end(j['b'], fps):.1f} s runs straight {where} rep and is "
                         f"kept with it (a rep done a little differently, or setting up?): look at the {rep}")
        for s in sets[1:]:
            if s['seconds'] >= 1.5:
                notes.append(f"repeating movement also at {t_start(s['a'], fps):.1f}-{t_end(s['b'], fps):.1f} s "
                             f"({s['seconds']:.1f} s of it): another take, or part of the same set? It is outside the proposal")
    elif real:
        a, b = real[0]['a'], real[-1]['b']
        notes.append('no repeating movement found (one rep, a hold, or a flow): the proposal is only first movement '
                     'to last movement. Decide from the sheet')
    else:
        return {'in': None, 'out': None, 'pieces': pieces, 'sets': sets, 'start': start, 'low': low,
                'notes': ['nothing moves in this clip: no proposal']}
    s, e = t_start(a, fps), t_end(b, fps)
    # the lead and the tail stop at other movement (walking in, racking the bar), not at stillness or a fidget
    before = max([t_end(p['b'], fps) for p in other if p['b'] <= a], default=0.0)
    after = min([t_start(p['a'], fps) for p in other if p['a'] >= b], default=dur)
    n = len(moved)
    head = next((p for p in pieces if p['a'] <= 1), None)
    foot = next((p for p in reversed(pieces) if p['b'] >= n - 1), None)
    if a <= 1:
        notes.append('already moving at the first picture: the recording may start inside the first rep')
    elif head and head['b'] <= a and a - head['b'] <= 1.5 * fps:
        notes.append(f"the clip is already moving at the first picture (until {t_end(head['b'], fps):.1f} s), just before "
                     'the first rep found: if that was a rep, it began before the recording')
    elif s - before < 0.2 and before > 0:
        notes.append(f'other movement runs straight into the first rep at {s:.1f} s, with no pause: look at the start')
    if b >= n - 1:
        notes.append('still moving at the last picture: the recording may stop inside the last rep')
    elif foot and foot['a'] >= b and foot['a'] - b <= 1.5 * fps:
        notes.append(f"the clip is still moving at the last picture (from {t_start(foot['a'], fps):.1f} s), just after the "
                     'last rep found: if that is a rep, the recording stops inside it')
    elif after - e < 0.2 and after < dur:
        notes.append(f'the last rep runs straight into other movement at {e:.1f} s, with no pause: look at the end')
    # movement left out right beside the set is the one place a rep can be lost without a trace: a rep the camera
    # was moved during, or a first rep done differently, does not match the others
    for p in pieces:
        if p['kind'] == 'R' or (p['b'] - p['a'] < 0.5 * fps and not p.get('loose')):
            continue
        if p['a'] >= a and p['b'] <= b:
            continue                                   # inside the set: kept anyway
        if 0 <= a - p['b'] <= 1.5 * fps or 0 <= p['a'] - b <= 1.5 * fps:
            side = 'before the first' if p['b'] <= a else 'after the last'
            notes.append(f"movement at {t_start(p['a'], fps):.1f}-{t_end(p['b'], fps):.1f} s, right {side} rep, is left out"
                         + (' (it looks only roughly like the reps)' if p.get('loose') else '')
                         + ': make sure it is not a rep')
    t_in = max(0.0, s - min(lead, max(0.0, s - before)))
    t_out = min(dur, e + min(tail, max(0.0, after - e)))
    return {'in': round(t_in, 2), 'out': round(t_out, 2), 'moves': [round(s, 2), round(e, 2)],
            'pieces': pieces, 'sets': sets, 'notes': notes, 'start': start, 'low': low}


def story(pieces, dur, fps=FPS):
    """The clip as lines of text: what happens from when to when."""
    names = {'R': 'REPEATING movement', 'N': 'other movement', 'f': 'small movement'}
    rows, at = [], 0.0
    for p in pieces:
        s, e = t_start(p['a'], fps), t_end(p['b'], fps)
        if s - at >= 0.15:
            rows.append((at, s, 'still', None))
        rows.append((s, e, names[p['kind']], p['far']))
        at = e
    if dur - at >= 0.15:
        rows.append((at, dur, 'still', None))
    return [f"  {s:6.1f} - {e:6.1f}   {what}" + (f"   (travels {pk:.0f}% of the picture)" if pk is not None else '')
            for s, e, what, pk in rows]


def removed_reps(pieces, t_in, t_out, fps=FPS):
    """Repeating movement (not fidgets) with more than 0.3 s outside in..out -> [(from, to)] in clip seconds, pieces
    less than a second apart given as one stretch."""
    out = []
    for p in pieces:
        if p['kind'] != 'R':
            continue
        s, e = t_start(p['a'], fps), t_end(p['b'], fps)
        cut = max(0.0, min(e, t_in) - s) + max(0.0, e - max(s, t_out))
        if cut > 0.3:
            if out and s - out[-1][1] < 1.0:
                out[-1] = (out[-1][0], e)
            else:
                out.append((s, e))
    return out


def cut_in_movement(moved, t, level, fps=FPS):
    """% of the picture changing around clip second t when it is changing on BOTH sides of it (so a cut there lands
    inside one continuous movement), else 0. Movement that only starts after the cut, or has just ended, is not it."""
    i = int(round(t * fps))
    before, after = moved[max(0, i - 1):i + 1], moved[i + 1:i + 3]
    if len(before) and len(after) and max(before) >= level and max(after) >= level:
        return float(max(max(before), max(after)))
    return 0.0


# ------------------------------------------------------------------ find
def duration(fp, clip):
    import subprocess
    out = subprocess.run([fp, '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', clip],
                         **skillenv.TEXT).stdout.strip()
    try:
        return float(out)
    except ValueError:
        return 0.0


def draw_sheets(ff, work, pics, times, t_in, t_out):
    """sheet.jpg (whole clip, 2 a second) and ends.jpg (10 a second around in and out), coloured by the trim."""
    def tile(i):
        if t_in is None:
            return pics[i], f'{times[i]:.1f}', None
        kept = t_in - 1e-6 <= times[i] <= t_out + 1e-6
        return pics[i], f'{times[i]:.1f}', fr.GREEN if kept else fr.RED
    step = max(1, round(FPS / 2))
    ok = fr.sheet(ff, [tile(i) for i in range(0, len(pics), step)], os.path.join(work, 'sheet.jpg'), cols=14)
    if t_in is not None:
        cols, tiles = 12, []
        for t in (t_in, t_out):
            c = int(round(t * FPS))
            idx = [i for i in range(c - cols, c + cols)]
            for i in idx:
                tiles.append(tile(i) if 0 <= i < len(pics) else (np.full_like(pics[0], 24), '', None))
        ok = fr.sheet(ff, tiles, os.path.join(work, 'ends.jpg'), cols=cols) and ok
    return ok


def find_one(c, ff, fp, lead, tail):
    clip, work = c['clip'], c['work']
    os.makedirs(work, exist_ok=True)
    dur = duration(fp, clip)
    pics, times = fr.read(ff, fp, clip, FPS, WIDTH)
    dur = dur or len(pics) / FPS
    sm = small(pics)
    moved, near = movement(sm), nearest(sm)
    prop = propose(moved, near, sm, dur, lead, tail)
    if dur < 3.0:
        prop['notes'].insert(0, f'only {dur:.1f} s long: probably a false start, not a movement')
    skillenv.write_json(os.path.join(work, 'source.json'),
                        {'clip': clip, 'edit': c['edit'], 'duration': round(dur, 3), 'kind': 'movement'})
    skillenv.write_json(os.path.join(work, 'moves.json'),
                        {'fps': FPS, 'duration': round(dur, 3), 'moved': [round(float(x), 2) for x in moved],
                         'near': [round(float(x), 2) for x in near], 'pieces': prop['pieces'], 'sets': prop['sets'],
                         'in': prop['in'], 'out': prop['out'], 'moves': prop.get('moves'), 'notes': prop['notes'],
                         'lead': lead, 'tail': tail, 'start': round(prop['start'], 2), 'low': round(prop['low'], 2)})
    draw_sheets(ff, work, pics, times, prop['in'], prop['out'])
    head = [f'clip: {clip}', f'length: {dur:.1f} s',
            f"moving = {prop['start']:.1f}% of the picture or more changing in a tenth of a second; still = under {prop['low']:.1f}%",
            '', 'what happens (seconds):'] + story(prop['pieces'], dur) + ['']
    if prop['in'] is None:
        head.append('proposal: none')
        line = f"{os.path.basename(clip):24s} {dur:5.1f} s   no proposal"
    else:
        kept = prop['out'] - prop['in']
        head += [f"proposal: in {prop['in']:.2f}  out {prop['out']:.2f}   ({kept:.1f} s kept, "
                 f"{prop['in']:.1f} s off the start, {dur - prop['out']:.1f} s off the end)",
                 f"  the movement itself runs {prop['moves'][0]:.1f} - {prop['moves'][1]:.1f}; "
                 f"lead {lead} s, tail {tail} s where the clip has them"]
        line = (f"{os.path.basename(clip):24s} {dur:5.1f} s   in {prop['in']:6.2f}  out {prop['out']:6.2f}   "
                f"keeps {kept:5.1f} s")
    head += [f'  check: {n}' for n in prop['notes']]
    head += ['', f"look at: {os.path.join(work, 'sheet.jpg')}", f"         {os.path.join(work, 'ends.jpg')}"]
    with open(os.path.join(work, 'moves.txt'), 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('\n'.join(head) + '\n')
    print(line + ''.join(f'\n    check: {n}' for n in prop['notes']), flush=True)


def cmd_find(a):
    root, clips = skillenv.find_clips(a.inputs, a.edits)
    if not clips:
        raise SystemExit('No clips found there.')
    ff, fp = skillenv.tool('ffmpeg'), skillenv.tool('ffprobe')
    print(f'{len(clips)} clip(s); edits go under {root}', flush=True)
    done = skipped = failed = 0
    for c in clips:
        if not a.redo and os.path.isfile(os.path.join(c['work'], 'moves.json')):
            skipped += 1
            continue
        try:
            find_one(c, ff, fp, a.lead, a.tail)
            done += 1
        except (RuntimeError, OSError, ValueError) as e:
            print(f"{os.path.basename(c['clip'])}: FAILED: {e}", flush=True)
            failed += 1
    print(f'{done} clip(s) measured' + (f', {skipped} already done (use --redo to measure them again)' if skipped else '')
          + (f', {failed} FAILED' if failed else ''))
    return 1 if failed else 0


# ------------------------------------------------------------------ look
def cmd_look(a):
    ff, fp = skillenv.tool('ffmpeg'), skillenv.tool('ffprobe')
    clip = os.path.abspath(skillenv.path_arg(a.clip))
    pics, times = fr.read(ff, fp, clip, a.fps, a.width, a.start, a.end)
    out = a.out or os.path.join(os.path.dirname(clip), f'{os.path.splitext(os.path.basename(clip))[0]} '
                                                         f'{a.start:g}-{a.end:g}.jpg')
    sm = small(pics)
    moved = movement(sm)
    fr.sheet(ff, [(pics[i], f'{times[i]:.2f}', None) for i in range(len(pics))], out, cols=a.cols)
    print('moving (% of the picture changed since the picture before):')
    print('  ' + '  '.join(f'{times[i]:.2f}:{moved[i]:.0f}' for i in range(len(pics))))
    print(f'look at: {out}')
    return 0


# ------------------------------------------------------------------ set
def redraw(work, t_in, t_out):
    """sheet.jpg and ends.jpg again, coloured by a trim that is not the proposal: a sheet that still showed the
    proposal's green and red after the trim was changed by hand would mislead whoever looks at it next."""
    src = skillenv.read_json(os.path.join(work, 'source.json'), {}) or {}
    if not os.path.isfile(src.get('clip', '')):
        return False
    try:
        ff, fp = skillenv.tool('ffmpeg'), skillenv.tool('ffprobe')
        pics, times = fr.read(ff, fp, src['clip'], FPS, WIDTH)
        return bool(draw_sheets(ff, work, pics, times, t_in, t_out))
    except Exception:
        return False


def cmd_set(a):
    works = skillenv.find_work(a.inputs, 'moves.json')
    if not works:
        raise SystemExit('No measured clips found there (no moves.json). Run moves.py find first.')
    if (a.t_in is not None or a.t_out is not None or a.line) and len(works) != 1:
        raise SystemExit('--in / --out / --line are for one clip: give its work folder.')
    if len(works) > 1 and not a.all:
        raise SystemExit(f'{len(works)} clips found there. Give one work folder, or --all to take every proposal '
                         'that has no edl.json yet (only after looking at every sheet).')
    n = 0
    for w in works:
        rec = skillenv.read_json(os.path.join(w, 'moves.json'), {})
        path = os.path.join(w, 'edl.json')
        if len(works) > 1 and os.path.isfile(path):
            continue
        old = (skillenv.read_json(path) or [{}])[0] if os.path.isfile(path) else {}
        t_in = a.t_in if a.t_in is not None else old.get('in', rec.get('in'))
        t_out = a.t_out if a.t_out is not None else old.get('out', rec.get('out'))
        name = os.path.basename(w)
        if t_in is None or t_out is None:
            print(f'{name}: no proposal; give --in and --out')
            continue
        dur = rec.get('duration') or t_out
        t_in, t_out = max(0.0, float(t_in)), min(float(dur), float(t_out))
        if t_out - t_in < 0.5:
            print(f'{name}: in {t_in} / out {t_out} leaves nothing; not written')
            continue
        seg = {'id': 'move', 'in': round(t_in, 3), 'out': round(t_out, 3), 'exact': True,
               'line': a.line or old.get('line', '')}
        skillenv.write_json(path, [seg])
        n += 1
        lost = removed_reps(rec.get('pieces', []), t_in, t_out, rec.get('fps', FPS))
        redrawn = (t_in, t_out) != (rec.get('in'), rec.get('out')) and redraw(w, t_in, t_out)
        print(f"{name}: in {t_in:.2f}  out {t_out:.2f}   keeps {t_out - t_in:.1f} of {dur:.1f} s"
              + ('   (sheet.jpg and ends.jpg redrawn for this trim)' if redrawn else '')
              + ''.join(f'\n    note: repeating movement at {s:.1f}-{e:.1f} s is outside this trim' for s, e in lost))
    print(f'{n} edl.json written. Cut with moves.py cut.')
    return 0


# ------------------------------------------------------------------ cut
def frame_times(fp, f, start=None, end=None):
    """Times of the pictures of a file, in order; with start / end only those from `start` up to (not including) `end`."""
    import subprocess
    cmd = [fp, '-v', 'error', '-select_streams', 'v:0']
    if start is not None:
        cmd += ['-read_intervals', f'{max(0.0, start - 3.0):.3f}%{end + 1.0:.3f}']
    out = subprocess.run(cmd + ['-show_entries', 'packet=pts_time', '-of', 'csv=p=0', f], **skillenv.TEXT).stdout
    times = []
    for t in out.split():
        try:
            times.append(float(t.strip().strip(',')))
        except ValueError:
            pass
    times.sort()
    if start is None:
        return times
    return [t for t in times if start - 1e-4 <= t < end - 1e-4]


def has_audio(fp, f):
    import subprocess
    out = subprocess.run([fp, '-v', 'error', '-select_streams', 'a:0', '-show_entries', 'stream=codec_name', '-of', 'csv=p=0', f],
                         **skillenv.TEXT).stdout
    return bool(out.strip())


def cut_one(work, ff, fp, res, codec, keep_sound=False):
    """One clip -> its edit: every picture from in to out, once, each as far from the next as it was in the clip.
    Nothing is re-timed (a phone's "60 fps" is really about 59.8 with uneven gaps; forcing a round rate would
    double or drop a picture every few seconds), so the edit plays exactly like that stretch of the clip.
    The edit has no sound unless keep_sound: a voiceover goes over it, and the gym noise is not wanted."""
    import subprocess
    import assemble
    src, edl = skillenv.read_json(os.path.join(work, 'source.json')), skillenv.read_json(os.path.join(work, 'edl.json'))
    if not src or not os.path.isfile(src.get('clip', '')):
        print(f'FAILED {work}: source.json is missing or the original clip is not there (run moves.py find)')
        return False
    if not isinstance(edl, list) or len(edl) != 1:
        print(f'FAILED {work}: edl.json must hold exactly ONE piece (a movement is never cut in the middle)')
        return False
    clip, edit, seg = src['clip'], src['edit'], edl[0]
    s, e = float(seg['in']), float(seg['out'])
    W, H, (fn, fd) = assemble.video_info(fp, clip)
    if res and min(W, H) > res:
        k = res / min(W, H)
        W, H = round(W * k / 2) * 2, round(H * k / 2) * 2
    want = frame_times(fp, clip, s, e)
    if len(want) < 2:
        print(f'FAILED {work}: no pictures between {s} and {e} s')
        return False
    # from the first wanted picture to just before the first unwanted one, whatever the gaps between them are
    first, length = want[0], (want[-1] - want[0]) + 0.5 * (want[-1] - want[-2])
    print(f"{os.path.basename(clip)} -> {os.path.basename(edit)}   {W}x{H} {'portrait' if H > W else 'landscape'}, "
          f"{len(want)} pictures, {len(want) / (e - s):.2f} a second as in the clip", flush=True)
    os.makedirs(os.path.dirname(edit), exist_ok=True)
    part = os.path.join(work, 'cutting.mp4')
    cmd = [ff, '-loglevel', 'error', '-y', '-ss', f'{max(0.0, first - 0.002):.4f}', '-t', f'{length:.4f}', '-i', clip,
           '-map', '0:v:0']
    sound = keep_sound and has_audio(fp, clip)
    if sound:
        cmd += ['-map', '0:a:0', '-af', f'afade=t=in:d=0.02,afade=t=out:st={max(0.0, length - 0.03):.3f}:d=0.03',
                '-c:a', 'aac', '-b:a', '192k']
    else:
        cmd += ['-an']
    cmd += ['-vf', f'scale={W}:{H}:flags=lanczos,setsar=1', '-fps_mode', 'passthrough', '-enc_time_base', 'demux',
            *(codec or assemble.X264), '-pix_fmt', 'yuv420p', '-movflags', '+faststart', part]
    r = subprocess.run(cmd, **skillenv.TEXT)
    if r.returncode and '-enc_time_base' in ' '.join(cmd):      # an older ffmpeg without that option
        cmd = [c for k, c in enumerate(cmd) if c != '-enc_time_base' and cmd[k - 1] != '-enc_time_base']
        r = subprocess.run(cmd, **skillenv.TEXT)
    got = assemble.frames(fp, part) if r.returncode == 0 else 0
    if not got:
        print(f'FAILED {os.path.basename(edit)}:\n{r.stderr.strip()}')
        return False
    os.replace(part, edit)
    skillenv.write_json(os.path.join(work, 'segments.json'),
                        {'edit': edit, 'fps': [fn, fd], 'isolated_audio': False, 'kind': 'movement', 'sound': sound,
                         'segments': [{**seg, 'in': s, 'out': e, 'asked_in': seg['in'], 'asked_out': seg['out'],
                                       'frame': 0, 'frames': got, 'clip_frames': len(want)}]})
    dur = src.get('duration') or 0.0
    print(f"  {e - s:.1f} s from {dur:.1f} s, {'with the clip\'s sound' if sound else 'no sound'}" + ('' if abs(got - len(want)) <= 1 else
                                                 f'  << PICTURE COUNT: the clip has {len(want)} there, the edit {got}')
          + f'\n  -> {edit}', flush=True)
    return True


def cmd_cut(a):
    import assemble
    works = skillenv.find_work(a.inputs, 'edl.json')
    works = [w for w in works if os.path.isfile(os.path.join(w, 'moves.json'))]
    if not works:
        raise SystemExit('No movement clips with an edl.json found there. Run moves.py find, then moves.py set.')
    ff, fp = skillenv.tool('ffmpeg'), skillenv.tool('ffprobe')
    codec = None
    if a.gpu:
        codec = assemble.NVENC if assemble.nvenc_works(ff) else None
        print('picture encoded on the NVIDIA card' if codec else
              '--gpu: this ffmpeg cannot encode on an NVIDIA card here; using the normal encoder', flush=True)
    named = any(os.path.isfile(skillenv.path_arg(x)) for x in a.inputs)      # an edl.json given by name is always cut
    done = failed = skipped = 0
    for w in works:
        src = skillenv.read_json(os.path.join(w, 'source.json'), {}) or {}
        if not a.redo and not named and os.path.isfile(src.get('edit', '')):
            skipped += 1
            continue
        if cut_one(w, ff, fp, a.res, codec, a.sound):
            done += 1
        else:
            failed += 1
    print(f'{done} edit(s) written' + (f', {skipped} already there (use --redo to cut them again)' if skipped else '')
          + (f', {failed} FAILED' if failed else ''))
    return 1 if failed else 0


# ------------------------------------------------------------------ check
def cmd_check(a):
    import check_cuts
    works = skillenv.find_work(a.inputs, 'segments.json')
    works = [w for w in works if os.path.isfile(os.path.join(w, 'moves.json'))]
    if not works:
        raise SystemExit('No trimmed movement clips found there. Run moves.py find, set, then cut.')
    ff, fp = skillenv.tool('ffmpeg'), skillenv.tool('ffprobe')
    bad = 0
    for w in works:
        rec, seg = skillenv.read_json(os.path.join(w, 'moves.json'), {}), skillenv.read_json(os.path.join(w, 'segments.json'), {})
        src = skillenv.read_json(os.path.join(w, 'source.json'), {})
        edit, clip, segs = seg.get('edit', ''), src.get('clip', ''), seg.get('segments') or []
        if not os.path.isfile(edit) or not segs:
            print(f'{w}: no edit yet (run moves.py cut)')
            bad += 1
            continue
        problems = []
        if len(segs) != 1:
            problems.append(f'{len(segs)} pieces in this edit: a movement trim is ONE piece, nothing cut from the middle')
        t_in, t_out = float(segs[0]['in']), float(segs[-1]['out'])
        dur = rec.get('duration') or src.get('duration') or 0.0
        length = duration(fp, edit)
        print(f"== {os.path.basename(edit)}   {length:.1f} s of {dur:.1f} s   (clip {t_in:.2f} - {t_out:.2f}; "
              f"{t_in:.1f} s off the start, {max(0.0, dur - t_out):.1f} s off the end)", flush=True)
        if abs(length - (t_out - t_in)) > 0.06:
            problems.append(f'the edit is {length:.2f} s long but in..out is {t_out - t_in:.2f} s')
        if os.path.isfile(clip):
            have, got = len(frame_times(fp, clip, t_in, t_out)), len(frame_times(fp, edit))
            if abs(have - got) > 1:
                problems.append(f'the clip has {have} pictures between in and out but the edit has {got}: pictures were '
                                'dropped or doubled (the edit must be cut with moves.py cut, not assemble.py)')
            wrong = check_cuts.shape_problem(edit, clip)
            if wrong:
                problems.append(wrong)
        if has_audio(fp, edit) != bool(seg.get('sound')):
            problems.append('the edit has sound but was to be cut without it (cut it again)' if not seg.get('sound')
                            else 'the edit has no sound but was cut with --sound')
        for s, e in removed_reps(rec.get('pieces', []), t_in, t_out, rec.get('fps', FPS)):
            problems.append(f'repeating movement at {s:.1f}-{e:.1f} s of the clip is outside the trim: part of a rep, '
                            'or another take? Look at sheet.jpg')
        moved, mf = rec.get('moved') or [], rec.get('fps', FPS)
        for name, t in (('first', t_in), ('last', t_out)):
            pc = cut_in_movement(moved, t, rec.get('start', START), mf) if 0.15 < t < dur - 0.15 else 0.0
            if pc:
                problems.append(f'the {name} picture of the edit is in the middle of movement '
                                f'({pc:.0f}% of the picture changing around {t:.2f} s): a rep may be cut into')
        # the proof from the finished file: its first and last pictures beside what was removed around them
        try:
            n = 6
            before = fr.read(ff, fp, clip, FPS, WIDTH, max(0.0, t_in - n / FPS), t_in) if t_in > 0.05 else (np.zeros((0,)), [])
            first = fr.read(ff, fp, edit, FPS, WIDTH, 0.0, n / FPS)
            last = fr.read(ff, fp, edit, FPS, WIDTH, max(0.0, length - n / FPS), length)
            after = fr.read(ff, fp, clip, FPS, WIDTH, t_out, min(dur, t_out + n / FPS)) if dur - t_out > 0.05 else (np.zeros((0,)), [])
            blank = np.full_like(first[0][0], 24)

            def row(pair, colour, k, pad_left):
                tiles = [(pair[0][i], f'{pair[1][i]:.2f}', colour) for i in range(min(k, len(pair[0])))]
                fill = [(blank, '', None)] * (k - len(tiles))
                return fill + tiles if pad_left else tiles + fill
            tiles = (row(before, fr.RED, n, True) + row(first, fr.GREEN, n, False)
                     + row(last, fr.GREEN, n, True) + row(after, fr.RED, n, False))
            sheet = os.path.join(w, 'trim_check.jpg')
            if fr.sheet(ff, tiles, sheet, cols=2 * n):
                print(f'  look at: {sheet}   (top: removed | the edit starts.  bottom: the edit ends | removed)')
            want = fr.read(ff, fp, clip, FPS, WIDTH, t_in, t_in + 0.15)[0][:1]
            diff = float(movement(small(np.concatenate([want, first[0][:1]])))[-1])
            if diff > 6.0:
                problems.append(f'the edit does not start on the clip\'s picture at {t_in:.2f} s '
                                f'({diff:.0f}% of the picture differs)')
        except RuntimeError as e:
            problems.append(f'could not pull the pictures for trim_check.jpg: {e}')
        for p in problems:
            print(f'  check: {p}')
        if not problems:
            print('  one piece, every picture of the clip between in and out, same shape, no reps outside it, '
                  'no cut inside movement, ' + ("the clip's sound" if seg.get('sound') else 'no sound'))
        bad += bool(problems)
    print(f'{len(works)} trim(s) checked, {bad} with something to look at')
    return 0


def main():
    skillenv.utf8_stdio()
    if np is None:
        raise SystemExit("numpy is missing: run this with the skill's Python (see .platform.json), not the system one.")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('find', help='measure clips and propose where to trim')
    p.add_argument('inputs', nargs='+', help='a folder of raw clips (subfolders included), or clips')
    p.add_argument('--edits', help='the Edits folder (default: "Edits" beside the folder given)')
    p.add_argument('--redo', action='store_true', help='measure again clips that were already measured')
    p.add_argument('--lead', type=float, default=LEAD, help=f'seconds kept before the first rep starts moving (default {LEAD})')
    p.add_argument('--tail', type=float, default=TAIL, help=f'seconds kept after the last rep comes to rest (default {TAIL})')
    p.set_defaults(fn=cmd_find)
    p = sub.add_parser('look', help='a time-stamped strip of part of a clip')
    p.add_argument('clip')
    p.add_argument('start', type=float)
    p.add_argument('end', type=float)
    p.add_argument('--fps', type=float, default=10)
    p.add_argument('--width', type=int, default=200)
    p.add_argument('--cols', type=int, default=10)
    p.add_argument('--out')
    p.set_defaults(fn=cmd_look)
    p = sub.add_parser('set', help='write edl.json: the proposal, or your own in / out')
    p.add_argument('inputs', nargs='+', help='a work folder (or an Edits folder with --all)')
    p.add_argument('--in', dest='t_in', type=float, help='first second to keep (clip time)')
    p.add_argument('--out', dest='t_out', type=float, help='last second to keep (clip time)')
    p.add_argument('--line', help='what the clip shows, e.g. "back squat": kept in edl.json for the report')
    p.add_argument('--all', action='store_true', help='take the proposal for every clip that has no edl.json yet')
    p.set_defaults(fn=cmd_set)
    p = sub.add_parser('cut', help='cut each clip that has an edl.json down to its one piece')
    p.add_argument('inputs', nargs='+', help='an Edits folder (every edl.json under it), work folders, or edl.json files')
    p.add_argument('--res', type=int, metavar='P', help='output size, e.g. 1080 for 1080p (default: same as the clip)')
    p.add_argument('--gpu', action='store_true', help='encode the picture on the NVIDIA card (about 3 times faster)')
    p.add_argument('--redo', action='store_true', help='cut again clips that already have an edit')
    p.add_argument('--sound', action='store_true', help="keep the clip's own sound (default: the edit has no sound)")
    p.set_defaults(fn=cmd_cut)
    p = sub.add_parser('check', help='prove each finished trim from the finished file')
    p.add_argument('inputs', nargs='+', help='an Edits folder, or work folders')
    p.set_defaults(fn=cmd_check)
    a = ap.parse_args()
    return a.fn(a)


if __name__ == '__main__':
    sys.exit(main())
