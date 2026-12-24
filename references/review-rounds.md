# Review rounds: fixing the spots the user lists

The user watches every edit and sends back a list: a clip, a time in the edit, and what is wrong there. Two
complaints make up nearly all of it: **the other voice is audible** ("I can hear him say 'or alternating'", "for a
split second") and **a word ending is cut off** ("the end of 'six' is cut off"). Both were learned over several
rounds on two full blocks (122 clips); everything below cost at least one round.

## What the user hears
- 40 ms of the prompt at -50 dB. A "very quiet blip" is a defect. So is the first consonant of his next word.
- A final "s", "t", "k" that is missing or shortened. "Six" that ends at "si-" is a defect.
- Nothing else. When they say "the rest are perfect", the rest must not change: not the pacing, not a frame.

## Why the usual checks do not see these
- **Whisper** transcribes the edit correctly either way. A 40 ms blip is not a word, and "seconds" cut at "sec-"
  still reads "seconds". A clean transcript proves the words, not the cuts.
- **Loudness labels** (M/p) work on stretches of 0.2 s and more. The prompt's onset right against the speaker's
  last sound is shorter than that, and often as loud as her fading syllable.
- **The automatic end-of-word wait** in assemble.py follows the hiss until it dies away. It stops at the silence
  inside "six" (the "k" is 0.05-0.12 s of nothing, then the "s" comes), and it runs on into the prompt when he
  starts under her hiss.
- **A speaker classifier** was tried (spectral shape, per 20 ms frame, about 95% right on held-out frames). It was
  wrong at exactly these spots: her creaky last syllables scored as him, his first 60 ms scored as her. Do not let
  any automatic call move a line end without looking at it.

## How to look
```bash
PY SK/scripts/listen.py close "<work>/voice.wav" 36.25 36.60     # the clip, around a cut point
PY SK/scripts/listen.py close "<clip> - Edit.mp4" 13.80 14.30    # the finished edit, around a join
```
One row per 10 ms: `low` (under 500 Hz, voicing), `mid` (500-2500 Hz, vowels), `high` (above 2500 Hz, the hiss of
"s", "t", "k", "f"), and `pitch` when the sound is voiced.

Reading it:
- **Pitch tells the two apart at a line end.** Each voice has its own range (in the coach clips so far: her
  200-290 Hz, him 130-160 Hz). When her pitch stops and a *steady* lower pitch starts in the very next rows, that is
  him: "walking" at 366 Hz, two quiet rows, then 128, 128, 125 Hz. It does not matter that it is quiet or that the
  loudness label says M.
- **Her own low endings look different.** A phrase-final syllable can drop 15-20 dB and go creaky ("-onds" of
  "seconds", "week", "effort"): the pitch falls smoothly out of her own range and then wanders (188, 152, 129,
  141, 86), and a hiss in `high` usually follows it. That is hers and belongs in the edit.
- **A stop before the last sound.** "six", "seconds", "minutes", "next", "left", "week": after the vowel come
  5-12 rows of near silence (the closure) and then the release, strongest in `high`. The word ends after the
  release.
- **He starts under her hiss.** `high` stays level (her "s" goes on) while `low`/`mid` jump up and a low pitch
  appears. There is no clean cut point; see "hiss only" below.
- **She runs on.** Sometimes she starts the next line in a low voice straight after this one, stops, and says it
  again properly. Extending `out` into that duplicates words ("into six rounds of, into six rounds of"). Never
  extend past the end of the current word.

## Where the cut goes
- Prompt audible after a line: `out` = the last 10 ms that is only her. If his onset follows within 30 ms, that
  is still the place; the 30 ms fade-out takes care of the edge.
- Prompt audible before a line: `in` = 20-30 ms before her first sound, after his last row, including the faint
  tail of his hiss (it can trail on 0.1 s at -55 dB after his voice stops).
- Word cut off: `out` = where the release hiss has died away (`high` back near the floor).
- He talks under her last "s": filter the span, then cut at the end of her hiss.
  ```bash
  PY SK/scripts/hiss_only.py "<work>" 38.215-38.32
  ```
  Only the sound above ~3 kHz is left in the span, so her hiss stays whole and his voice under it goes. Use it on
  unvoiced sound only, 0.05-0.25 s. The untouched track is kept beside it (`--undo` restores).
- Mark every segment you change `"exact": true`. Without it a segment's sound is a whole number of video frames, so
  its real end lands up to half a frame (17 ms at 30 fps) either side of `out`: enough to let his onset back in or
  to shave the "t" you just restored.

## Changing only what was named
- Copy `edl.json` and `segments.json` before the first change of a round.
- Segments you do not touch need no change: assemble.py cuts them to the same frames and the same sound again.
- A segment whose `in` moves but whose end was fine: set `out` to the end that was actually heard before
  (old `in` + its whole number of frames / fps, from the old `segments.json`) and mark it `exact`. Otherwise the
  frame rounding shifts the end you were not asked to touch.
- Afterwards compare old and new: every untouched segment should be sample-for-sample alike (decode both edits and
  correlate segment by segment; anything under 0.995 was changed).

## Finding the spot
- The time the user gives is in the edit and good to about a second, usually the second shown when they paused.
  Take the join nearest to it (`segments.json`: `frame` / fps is each segment's start in the edit) and look at both
  sides of that join.
- "For a split second right after the word" next to a cut-off word is often the same defect: the stump of the word
  itself sounds like a low blip.
- A clip named incompletely ("week 6 day, at 2 and 8 seconds"): do not guess. Look at every candidate clip at those
  times; the one that has a low steady pitch at both is the one meant.
- "She is meant to say ..." about a phrase that is not in the edit: search `transcript.txt` for it. If the speaker
  never says it in any take, nothing can be cut in. Say so, and say what the take does end on.

## Requests about structure
- "Append part 2 to the end of day 3 and remove the part 2 file": add the part-2 segment to day 3's `edl.json` with
  `"clip"` pointing at the part-2 raw clip, cut day 3 again, and take the part-2 edit out of the Edits folder
  (keep it in its work folder, never delete the raw clip). Do what was asked even if another place in the script
  would read better; mention the alternative in the report.

## Proving it and reporting
- For each spot, `listen.py close` on the finished edit across the join: her last sound, the fade, her next sound,
  and no steady low pitch between.
- `check_cuts.py` for the words and the cut frames, as always.
- Report spot by spot in the user's own order: what was wrong, what was done. Then what could not be done, and any
  clip you had to identify yourself. No table of numbers.
