#!/usr/bin/env python3
"""A close look at a fraction of a second of sound, and a filter that keeps only the hiss of a word ending.

Loudness alone cannot place a cut when the prompt starts within a few hundredths of a second of the speaker's last
sound, or talks under the speaker's final "s". These helpers show what is there, 10 ms at a time:

  rows(samples, rate, start, end)  -> [(time, low dB, mid dB, high dB, pitch Hz or 0)]
        low  = under 500 Hz (voicing), mid = 500-2500 Hz (vowels), high = above 2500 Hz ("s", "t", "k", "f")
        pitch = the voice's pitch when the sound is voiced. A steady low pitch that starts right where the speaker's
        higher voice stops is the other person, however quiet; a speaker's own creaky ending wanders instead.
  hiss_only(samples, rate, spans)  -> samples with only the sound above ~3 kHz left inside each (start, end) span

Needs numpy (it is in the skill's venv). Used by `listen.py close` and `hiss_only.py`.
"""
import wave

LOW_HZ, HIGH_HZ = 500, 2500
PITCH_HZ = (75, 400)
CUT_HZ, SLOPE_HZ = 2500, 1000     # hiss_only: nothing below CUT_HZ, everything above CUT_HZ + SLOPE_HZ


def read_wav(path):
    """-> (samples as floats in -1..1, rate). Mono 16-bit WAV."""
    import numpy as np
    with wave.open(path, 'rb') as w:
        rate, n, ch = w.getframerate(), w.getnframes(), w.getnchannels()
        x = np.frombuffer(w.readframes(n), np.int16).astype(np.float64) / 32768.0
    return (x[::ch] if ch > 1 else x), rate


def write_wav(path, x, rate):
    import numpy as np
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.clip(np.round(x * 32768.0), -32768, 32767).astype(np.int16).tobytes())


def pitch_at(x, rate, centre, win=0.04, least=0.5):
    """Pitch in Hz of the 40 ms around sample `centre`, or 0 when the sound there is not voiced."""
    import numpy as np
    half = int(win * rate / 2)
    if centre - half < 0 or centre + half > len(x):
        return 0.0
    f = x[centre - half:centre + half]
    f = f - f.mean()
    ac = np.correlate(f, f, 'full')[len(f) - 1:]
    if ac[0] <= 1e-10:
        return 0.0
    ac = ac / ac[0]
    lo, hi = int(rate / PITCH_HZ[1]), min(int(rate / PITCH_HZ[0]), len(ac) - 1)
    k = lo + int(np.argmax(ac[lo:hi]))
    return rate / k if ac[k] >= least else 0.0


def rows(x, rate, start, end, step=0.01):
    import numpy as np
    win = int(0.02 * rate)
    han = np.hanning(win)
    freq = np.fft.rfftfreq(win, 1.0 / rate)
    bands = (freq < LOW_HZ, (freq >= LOW_HZ) & (freq < HIGH_HZ), freq >= HIGH_HZ)
    out = []
    for i in range(int(round((end - start) / step)) + 1):
        t = start + i * step
        c = int(round(t * rate))
        if c - win // 2 < 0 or c + win // 2 > len(x):
            continue
        power = np.abs(np.fft.rfft(x[c - win // 2:c - win // 2 + win] * han)) ** 2
        out.append((round(t, 3),) + tuple(10 * float(np.log10(power[b].sum() / win + 1e-12)) for b in bands)
                   + (pitch_at(x, rate, c),))
    return out


def hiss_only(x, rate, spans, edge=0.008):
    """Inside each (start, end) span keep only the sound above ~3 kHz: the speaker's "s" or "t" stays, a voice
    talking under it goes. The span's first and last 8 ms cross-fade, so nothing clicks."""
    import numpy as np
    y = x.copy()
    pad = int(0.2 * rate)
    for a, b in spans:
        i, k = max(0, int(a * rate)), min(len(x), int(b * rate))
        n = int(edge * rate)
        if k - i < 2 * n + 2:
            continue
        lo, hi = max(0, i - pad), min(len(x), k + pad)
        spec = np.fft.rfft(x[lo:hi])
        freq = np.fft.rfftfreq(hi - lo, 1.0 / rate)
        gain = np.clip((freq - CUT_HZ) / SLOPE_HZ, 0, 1)
        high = np.fft.irfft(spec * (0.5 - 0.5 * np.cos(np.pi * gain)), hi - lo)[i - lo:k - lo]
        mix = np.ones(k - i)
        mix[:n] = np.linspace(0, 1, n)
        mix[-n:] = np.linspace(1, 0, n)
        y[i:k] = x[i:k] * (1 - mix) + high * mix
    return y
