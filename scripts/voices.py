#!/usr/bin/env python3
"""Tell the two voices of a clip apart by loudness, and keep cuts out of the quiet one.

In coach clips someone off camera says a line (quiet, away from the mic) and the coach repeats it on a lapel mic
(loud). Everything here works on loudness alone, measured on the speech band (250-3800 Hz) so gym music and its
bass do not count as speech. Standard library only (numpy is used when it is there, for speed).

  analyse(file, tmp)      -> {'db', 'units', 'thr', 'gap', 'dur', 'one_voice'}: runs of speech, each marked
                             near (the loud voice) or not, and how many dB separate the two voices
  phrases(units)          -> [(who, start, end, level)] with who 'M' (loud, on the mic) or 'p' (quiet prompt)
  label(units, s, e)      -> 'M' or 'p' for a stretch of time (a word, a line)
  clamp(units, s, e, dur, hiss) -> (s, e, notes): a cut that does not reach into the quiet voice and waits for a
                             trailing "s" or "t" to die away
  pauses(units)           -> [(start, end)] of every stretch without speech
  hiss_envelope(file, tmp)   loudness above 3.5 kHz every 10 ms, where "s", "sh", "f" and "t" live

Adapted from the coach edit script (video_edit.py): same thresholds, which were tuned on real gym footage.
"""
import array
import math
import os
import subprocess
import sys
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import skillenv  # noqa: E402

HOP = 0.02            # loudness frame, seconds
FINE = 0.01           # frame of the hiss envelope
SEG_GAP = 0.30        # pause that separates two phrases
MIN_SEG = 0.40        # blips shorter than this are not a phrase
HISS_HZ = 3500
JOINED = 0.25         # quiet speech closer than this to the loud voice is taken as that voice trailing off
ONE_VOICE_DB = 4.0    # under this the "two voices" are one person speaking louder and softer
ALIGN = 'aresample=async=1:first_pts=0'   # audio that starts late is padded, so its times match the video's


def to_wav(src, dst, rate=16000, af=None):
    """First audio stream of `src` as mono 16-bit WAV, starting at time 0."""
    r = subprocess.run([skillenv.tool('ffmpeg'), '-y', '-loglevel', 'error', '-i', src, '-map', '0:a:0', '-ac', '1',
                        '-af', ALIGN + (',' + af if af else ''), '-ar', str(rate), '-c:a', 'pcm_s16le', dst],
                       **skillenv.TEXT)
    if r.returncode:
        raise SystemExit(f"Couldn't read the audio in {src}:\n{r.stderr}")
    return dst


def envelope(path, hop=HOP):
    """RMS level in dBFS of every `hop` seconds of a mono 16-bit WAV."""
    with wave.open(path, 'rb') as w:
        sr, raw = w.getframerate(), w.readframes(w.getnframes())
    n = max(1, int(sr * hop))
    try:
        import numpy as np
    except ImportError:
        np = None
    if np is not None:
        a = np.frombuffer(raw, dtype='<i2').astype(np.float64)
        k = len(a) // n
        if not k:
            return []
        rms = np.sqrt((a[:k * n].reshape(k, n) ** 2).mean(axis=1))
        return (20 * np.log10(rms / 32768 + 1e-9)).tolist()
    a = array.array('h')
    a.frombytes(raw[:len(raw) // 2 * 2])
    if sys.byteorder == 'big':
        a.byteswap()
    return [20 * math.log10(math.sqrt(sum(x * x for x in a[i:i + n]) / n) / 32768 + 1e-9)
            for i in range(0, len(a) - n + 1, n)]


def band_envelope(src, tmp, hop=HOP, tag='band'):
    """Loudness of the speech band only."""
    wav = to_wav(src, os.path.join(tmp, f'{tag}.wav'), af='highpass=f=250,lowpass=f=3800')
    return envelope(wav, hop)


def hiss_envelope(src, tmp, tag='hiss'):
    """Loudness above HISS_HZ every 10 ms. Taken at 32 kHz because a 16 kHz copy stops at 8 kHz."""
    wav = to_wav(src, os.path.join(tmp, f'{tag}.wav'), rate=32000, af=f'highpass=f={HISS_HZ},highpass=f={HISS_HZ}')
    return envelope(wav, FINE)


# ------------------------------------------------------------------ telling the voices apart
def _p90(vals):
    vals = sorted(vals)
    return vals[int(0.9 * (len(vals) - 1))]


def speech_units(db):
    """Runs of speech, split wherever there is at least 80 ms of quiet."""
    if not db:
        return []
    ordered = sorted(db)
    # the gym has music playing, so the quiet between lines can sit well above -38 dB
    floor = min(max(ordered[int(len(ordered) * 0.2)] + 8, -52), -20)
    runs, st, last = [], None, None
    for i, v in enumerate(db):
        if v >= floor:
            if st is None:
                st = i
            elif (i - last - 1) * HOP >= 0.08:
                runs.append((st, last))
                st = i
            last = i
    if st is not None:
        runs.append((st, last))
    units = []
    for a, b in runs:
        if (b - a + 1) * HOP < 0.06:
            continue
        units.append({'s': round(a * HOP, 3), 'e': round((b + 1) * HOP, 3), 'lvl': round(_p90(db[a:b + 1]), 1)})
    return units


def voice_threshold(units, db):
    """-> (loudness that separates the loud voice from the quiet one, dB between them), or (None, 0.0).
    Measured per phrase, not per word, so soft word endings do not look like a second voice."""
    spans, cur = [], None
    for u in units:
        if cur and u['s'] - cur[1] < SEG_GAP:
            cur[1] = u['e']
        else:
            if cur:
                spans.append(cur)
            cur = [u['s'], u['e']]
    if cur:
        spans.append(cur)
    lv = sorted(_p90(db[int(s / HOP):int(e / HOP)]) for s, e in spans if e - s >= MIN_SEG and int(e / HOP) > int(s / HOP))
    if len(lv) < 2:
        return None, 0.0
    best = None
    for k in range(1, len(lv)):
        lo, hi = lv[:k], lv[k:]
        m0, m1 = sum(lo) / len(lo), sum(hi) / len(hi)
        score = len(lo) * len(hi) * (m1 - m0) ** 2
        if best is None or score > best[0]:
            best = (score, (lv[k - 1] + lv[k]) / 2, m1 - m0)
    return best[1], best[2]


def mark_near(units, thr):
    """The loud voice is above thr. Speech that runs straight on from it (under 0.2 s gap) and is somewhat quieter
    counts too: sentences often trail off at the end."""
    for u in units:
        u['near'] = thr is None or u['lvl'] >= thr
    if thr is None:
        return
    for order in (units, units[::-1]):
        ext, prev = 0.0, None
        for u in order:
            if u['near']:
                ext = 0.0
            elif prev is not None and prev['near'] and u['lvl'] >= thr - 6 \
                    and abs(u['s'] - prev['e'] if order is units else prev['s'] - u['e']) < 0.2 \
                    and ext + (u['e'] - u['s']) <= 1.5:
                u['near'] = True
                ext += u['e'] - u['s']
            prev = u


def single_voice(units, thr, gap):
    """True when loudness shows one speaker, not two. Either the two levels are too close, or the "quiet voice"
    hardly speaks: in a prompt-and-repeat clip the prompt talks about as long as the coach, while one person's
    soft sentence endings add up to a few seconds at most."""
    if thr is None or gap < ONE_VOICE_DB:
        return True
    mark_near(units, thr)
    loud = sum(e - s for who, s, e, _ in phrases(units) if who == 'M')
    quiet = sum(e - s for who, s, e, _ in phrases(units) if who == 'p' and e - s >= MIN_SEG)
    return quiet < 0.08 * loud


def analyse(src, tmp, tag='a'):
    """Everything known about the voices of one audio or video file."""
    db = band_envelope(src, tmp, tag=tag + '_band')
    units = speech_units(db)
    thr, gap = voice_threshold(units, db)
    one = single_voice(units, thr, gap)
    mark_near(units, None if one else thr)
    return {'db': db, 'units': units, 'thr': None if one else round(thr, 1), 'gap': round(gap, 1),
            'dur': round(len(db) * HOP, 3), 'one_voice': one}


def pauses(units, least=0.35):
    """-> [(start, end)] of every stretch without speech of `least` seconds or more."""
    return [(a['e'], b['s']) for a, b in zip(units, units[1:]) if b['s'] - a['e'] >= least]


def summary(an, audio):
    """The part of an analysis worth keeping on disk (voices.json)."""
    return {'audio': audio, 'thr': an['thr'], 'gap': an['gap'], 'dur': an['dur'], 'one_voice': an['one_voice'],
            'units': [[u['s'], u['e'], u['lvl'], int(u['near'])] for u in an['units']]}


def units_from(rec):
    return [{'s': s, 'e': e, 'lvl': lvl, 'near': bool(near)} for s, e, lvl, near in rec.get('units', [])]


def phrases(units):
    """-> [(who, start, end, level)]: one voice's units joined, ended when the other voice speaks or at a pause."""
    out = []
    for u in units:
        who = 'M' if u['near'] else 'p'
        if out and out[-1][0] == who and u['s'] - out[-1][2] < SEG_GAP:
            out[-1][2], out[-1][3] = u['e'], max(out[-1][3], u['lvl'])
        else:
            out.append([who, u['s'], u['e'], u['lvl']])
    return [tuple(p) for p in out if p[2] - p[1] >= 0.12]


def level(db, s, e):
    """Loudness of a stretch (its 90th percentile), in dB."""
    a, b = max(0, int(s / HOP)), min(len(db), max(int(s / HOP) + 1, int(math.ceil(e / HOP))))
    return round(_p90(db[a:b]), 1) if db[a:b] else -90.0


def label(units, s, e):
    """'M' when most of the speech between s and e belongs to the loud voice, else 'p'."""
    near = other = 0.0
    for u in units:
        ov = min(u['e'], e) - max(u['s'], s)
        if ov > 0:
            if u['near']:
                near += ov
            else:
                other += ov
    if near == other == 0.0:   # whisper put the word in a pause: go by the nearest speech
        mid = (s + e) / 2
        u = min(units, key=lambda u: min(abs(u['s'] - mid), abs(u['e'] - mid)), default=None)
        return 'M' if u is None or u['near'] else 'p'
    return 'M' if near >= other else 'p'


# ------------------------------------------------------------------ cut points
def hiss_floor(hiss, s, e):
    """Background level of the hiss band around a line (its quietest moments)."""
    a, b = max(0, int((s - 0.5) / FINE)), min(len(hiss), int((e + 0.5) / FINE))
    vals = sorted(hiss[a:b]) or [-90.0]
    return vals[int(0.15 * (len(vals) - 1))]


def hiss_reach(hiss, t, step, limit):
    """From time t, follow the hiss band while it stays above the background (allowing a dip of up to 40 ms, like
    the stop inside "-sts"). Returns where the sound dies away."""
    if not hiss:
        return t
    thr = max(hiss_floor(hiss, t - 0.5, t + 0.5) + 7, -60.0)   # -60: isolated audio has no background at all
    i = j = min(max(int(t / FINE), 0), len(hiss) - 1)
    best = i
    while 0 <= j + step < len(hiss) and abs(j + step - i) * FINE <= limit:
        j += step
        if hiss[j] >= thr:
            best = j
        elif abs(j - best) > 4:
            break
    return (best + (1 if step > 0 else 0)) * FINE


def _quiet(u):
    """A unit of the quiet voice. Blips under 0.2 s are breaths or the loud voice's own soft endings."""
    return not u['near'] and u['e'] - u['s'] >= 0.2


def clamp(units, s, e, dur, hiss=None):
    """-> (s, e, notes). The in/out points of one segment, adjusted so that:
      * the start does not sit inside quiet-voice speech that ends just before the line,
      * the end does not run on into quiet-voice speech that follows it,
      * the end waits for a trailing hiss ("s", "t", "f") of the last word to die away.
    Each change, and anything it cannot fix (the quiet voice in the middle, an end mid-sound), is a note."""
    notes = []
    near = [u for u in units if u['near'] and u['e'] > s and u['s'] < e]
    if not near:
        return s, e, (['no loud-voice speech in this segment'] if units else [])
    first, last = max(near[0]['s'], s), min(near[-1]['e'], e)
    s0, e0 = s, e
    for u in units:
        if not _quiet(u):
            continue
        before, after = s - 0.03 < u['e'] <= first + 0.02, last - 0.02 <= u['s'] < e + 0.03
        if (before and first - u['e'] < JOINED) or (after and u['s'] - last < JOINED):
            # no pause between it and the loud voice: more often that voice's own soft start or ending than a prompt
            if min(u['e'], e) - max(u['s'], s) > 0.1:
                notes.append(f"quiet speech at {u['s']:.2f}-{u['e']:.2f} runs straight on from the loud voice and "
                             'was kept: a soft ending, or the prompt?')
        elif before:
            s = max(s, min(u['e'] + 0.03, first))
        elif after:
            e = min(e, max(u['s'] - 0.03, last))
        elif u['s'] >= first and u['e'] <= last and u['e'] - u['s'] >= 0.3:
            notes.append(f"quiet voice inside the segment at {u['s']:.2f}-{u['e']:.2f}")
    for a, b in zip(near, near[1:]):
        if b['s'] - a['e'] >= 0.5 and not any(_quiet(u) and a['e'] <= u['s'] < b['s'] for u in units):
            notes.append(f"{b['s'] - a['e']:.2f}s pause inside the segment at {a['e']:.2f}-{b['s']:.2f}: dead air, or a "
                         'false start before it? Split the segment or start after the pause')
    if s != s0:
        notes.append(f'start moved {s0:.2f} -> {s:.2f} to clear the quiet voice')
    if e != e0:
        notes.append(f'end moved {e0:.2f} -> {e:.2f} to clear the quiet voice')
    if hiss and e0 >= near[-1]['e'] - 0.05:
        reach = hiss_reach(hiss, last - 0.03, 1, 0.35) + 0.04
        if reach > e:
            nxt = min([u['s'] for u in units if u['s'] >= last and (u['near'] or _quiet(u))], default=dur)
            e2 = min(reach, nxt - 0.03, dur)
            if e2 > e + 0.005:
                notes.append(f'end moved {e:.2f} -> {e2:.2f}: the last sound was still dying away')
                e = e2
    if hiss and e < dur - 0.05:
        k = int(e / FINE)
        tail = hiss[max(0, k - 4):k]
        if tail and min(tail) >= max(hiss_floor(hiss, s, e) + 10, -55.0):
            notes.append(f'may end mid-sound at {e:.2f}')
    return round(max(0.0, s), 3), round(min(dur, e), 3), notes
