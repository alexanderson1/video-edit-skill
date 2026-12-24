---
name: video-edit
description: "Cuts raw talking clips down to the speaker's clean lines, a whole folder at a time, with straight cuts only (no zooms, captions, effects or music). Built for coach videos (Lana, Sunni, Bayley, Cassie and similar) where someone off camera says a line and the coach repeats it on a mic: it keeps only the louder voice, picks the last clean take of every line, removes the prompt voice, bad takes and dead air, cleans gym noise from the audio, and saves each edit under Edits/ in the same folder structure as the source. Trigger with /video-edit or phrases like 'edit this folder', 'edit week 8', 'cut these coach clips', 'do the rest of the block', 'remove the prompt voice', 'fix this edit'."
---

# /video-edit

Request: $ARGUMENTS

A folder of raw clips in, one finished `<clip> - Edit.mp4` per clip out, under `Edits/` with the same folders as
the source. The picture is only cut, never changed: no zoom, crop, captions, grades, inserts or sound effects.

In a typical clip someone off camera quietly says a line and the speaker repeats it on a lapel mic. The edit keeps
only the speaker: the louder voice. The scripts tell the two voices apart by loudness and mark every line; you
read the transcript and decide which takes stay. A clip with one voice works the same way (every line is the
speaker's).

Read `references/gotchas.md` before the first edit, and `references/review-rounds.md` before fixing edits the
user has reviewed. `SK` is this skill's folder (the one holding this SKILL.md),
as a full path.

## Step 0: Setup (every run, a few seconds)

Run the setup script with whichever Python the machine has. Try in order until one prints STATUS lines:
`python3 "SK/scripts/setup.py"`, then `python "SK/scripts/setup.py"`, then `py -3 "SK/scripts/setup.py"`.
It only checks, installs what is missing into the skill's own folder, and prints READY.

- ffmpeg or Python MISSING: the line ends with the exact fix for this machine. Give it to the user and stop.
- `whisper GPU TEST FAILED`: it still works, on the CPU with a smaller model. Tell the user; the line says what to check.
- `voice isolator NOT INSTALLED`: optional. Ask once whether to install it (`setup.py --isolator`, several
  minutes); without it the edits keep the original audio.

Then read `SK/.platform.json`:
- `PY` = its `python` value: the skill's own Python. Run EVERY script below with it, never a bare `python3`.
- `whisper`: the model chosen for this machine (`large-v3` on an NVIDIA card with 8 GB or more, such as the T4
  this skill mainly runs on; `small.en` on a CPU).

Commands: full paths in double quotes, one command per call. In PowerShell put `&` in front.

## Hard rules
1. Never change, move or delete a raw clip. Everything is written under `Edits/`.
2. Straight cuts only. Nothing is added to the picture or the sound.
   The edit plays at the same frame rate as its clip, always: 30 in, 30 out. assemble.py measures the clip's real
   rate (a header can claim 9 or 27 for footage shot at 30) and prints it; check_cuts.py compares edit and clip.
   The edit has the shape of its clip, always: portrait in, portrait out. assemble.py prints the size it cuts at
   ("1080x1920 portrait"); check_cuts.py compares edit and clip.
3. Only the louder voice stays. No prompt, no chat, no swearing, no fluffed takes.
4. Prove every edit from the finished file (step 5), every clip of a batch, not just the first.
5. A clip you are unsure about is reported, not silently skipped or guessed.

## Workflow

`<FOLDER>` is the folder of raw clips (all its subfolders are included; any `Edits` folder is skipped).
`<EDITS>` is where edits go. Leave `--edits` out and it is an `Edits` folder beside `<FOLDER>`:
`Lana/week8` -> `Lana/Edits/week8/`. Pass `--edits "<TOP>/Edits"` when the layout is deeper
(`Bayley/Weekly and Daily Videos/week 4` with `--edits "Bayley/Edits"` -> `Bayley/Edits/Weekly and Daily Videos/week 4/`).
Use the SAME `--edits` for steps 1 and 2. If the folder is missing or holds no clips, ask.

### 1. Isolate the voices (skip when the isolator is not installed)
```bash
PY SK/scripts/isolate.py "<FOLDER>" [--edits "<EDITS>"]
```
Removes the gym noise from every clip's audio first, so the transcript and the cut points come from clean sound,
and the edit gets that sound. Run it in the background on a big folder and wait for it before step 2.
`ISOLATOR MISSING` (exit code 2): carry on; everything then uses the original audio. Say so in the report.

### 2. Transcribe and label the voices
```bash
PY SK/scripts/ingest.py "<FOLDER>" [--edits "<EDITS>"] [--prompt "names and terms: RDLs, hip thrusts, Lana"]
```
Run it in the background on a big folder and start reading transcripts as they appear. It prints one line per
clip. Act on its flags:
- `NEARLY EMPTY`: mention the clip, do not edit it.
- `voices close in loudness` (under 6 dB): the M/p labels are weak for this clip; go by the words.
- `one voice only`: no prompt was found by loudness; every line is marked M.
- A clip that already has a transcript is skipped. Footage re-uploaded under the same names needs `--redo`.

For each clip, read `<EDITS>/<same folders>/work/<clip>/transcript.txt`:
- **lines**: time, speaker (`M` = loud voice on the mic, `p` = quiet prompt), loudness, text.
- **voice map**: who speaks when, measured from the audio. Trust these times over the word times.
- **pauses**: where a cut can go.
- **script**: what the quiet voice says, heard with the loud voice muted. This is the script's wording.

### 3. Pick takes -> `work/<clip>/edl.json`
Work out the script (from the `p` lines and the script pass), then keep the speaker's LAST complete, clean take
of each script line. Only `M` lines are candidates.

```json
[{"id": "s1", "in": 12.24, "out": 15.14, "line": "Today we've got RDLs and hamstring curls."}]
```
- `in`: about 0.06 s before the start of the `M` stretch in the voice map. `out`: its end, or up to 0.05 s after.
  assemble.py makes the end wait for a trailing "s" or "t" by itself.
- Said in pieces: one segment per piece, all of them kept. A retake replaces every earlier take of that line.
- When the prompt corrects itself ("I should say..."), the corrected line is the script.
- A quiet bit straight after the speaker with no pause is usually the speaker trailing off, not the prompt: keep it.
- When unsure where a line ends, keep more. A little dead air is better than a clipped word.
- `line` is the wording as the script has it ("RDLs", not "Fardios"): step 5 compares against it.
- Unclear who is speaking? Look before deciding:
  ```bash
  PY SK/scripts/listen.py map "<clip or voice.wav>" 12 18              # loudness every 50 ms
  PY SK/scripts/listen.py text "<clip or voice.wav>" 12.2-13.4 14.9-17   # what is said in those slices
  ```
Write the EDL for every clip of the folder, then cut them all in one go.

Two optional fields, for the cases the defaults cannot handle (both come up in review rounds, see below):
- `"exact": true`: cut this segment exactly at `in` and `out`. assemble.py does not move them, and the sound stops
  exactly at `out` (the picture runs on to the next whole frame, in silence). For a cut that has to land within a
  few hundredths of a second of the other voice.
- `"clip": "<full path to another raw clip>"`: take this segment from that clip instead (a line recorded as a
  separate "part 2" that belongs at the end of this edit). `in`/`out` are times in that clip. Its isolated voice is
  found in that clip's own work folder; ingest it first.

### 4. Cut
```bash
PY SK/scripts/assemble.py "<EDITS>" [--res 1080]
```
Cuts every clip that has an `edl.json` and no edit yet (`--redo` cuts again; an `edl.json` given by name is always
cut). Size and frame rate are the clip's own; pass `--res 1080` only if the user wants smaller files. For 4K
clips on a machine with an NVIDIA card add `--gpu`: the card encodes the picture, about 5 times faster (a block of
4K 60 fps clips takes under 2 hours instead of about 8) at the same quality, with files about a quarter bigger. It prints
each cut point it moved, and `check:` for what needs a look:
- `quiet voice inside the segment`: the prompt is inside a kept stretch. Split the segment around it.
- `quiet speech ... runs straight on ... kept`: a soft ending or the prompt. Look at the map; trim `out` if it is the prompt.
- `pause inside the segment`: dead air, or a false start ("Make... Make those last reps"). Start after the pause, or split.
- `may end mid-sound`: the cut lands in the middle of a word. Move `out` to the next pause.
- `no loud-voice speech`: the segment holds only the quiet voice. Wrong times, or a `p` line was picked.

### 5. Check every edit
```bash
PY SK/scripts/check_cuts.py "<EDITS>"
```
For each edit:
- `says:` must read as the script once through, against `planned:`: every line once, no prompt phrases, no
  missing first words, no clipped endings. Whisper sometimes invents "Thank you." at the very end: check the map
  there before treating it as real.
- `check:` lines: quiet voice left in, a silence of 0.85 s or more (usually a prompt the transcript missed: find
  it with `listen.py map` on the source and cut around it), or sound near full scale.
- `check: the edit is N fps but its clip's frames come at M`: the picture has lost or gained frames (choppy). Never
  send such an edit. `PY SK/scripts/assemble.py "<work>/edl.json" --same-cuts` cuts it again at the clip's rate
  with exactly the same cuts and sound.
- `check: the edit is 1920x1080 (landscape) but its clip plays at 1080x1920 (portrait)`: the clip's rotation flag
  was missed and the picture is squashed or on its side. Never send such an edit. `--same-cuts` repairs it too.
- Look at `work/<clip>/cut_check.jpg`: each pair is before | after a cut; the "after" frame must be a clean frame
  of the speaker.
Fix `edl.json`, then `assemble.py "<work>/edl.json"` and check again, until the edit is right.

### 6. Report
Say how many clips were edited and where they are, each edit's length against its original, whether the audio is
isolated or original, and list only the clips that need the user's eye and why (a take you were unsure about, a
script line never said cleanly, voices too close to tell apart, a nearly empty clip, a gap in the numbering).

## Fixing an existing edit (review rounds)
The user has watched the edits and lists spots: "week 4 day 2 at 14 seconds I can hear him say 'or alternating'",
"the end of 'six' is cut off". They hear 40 ms of the other voice, however quiet, and every clipped consonant.
Read `references/review-rounds.md` first; in short:

1. Change ONLY the spots named. "The rest are perfect" means every other line must come out the same as before.
   Copy `edl.json` (and the edit, if they may want it back) before touching anything.
2. Find the spot. The user's time is in the edit and good to about a second; `segments.json` has each segment's
   first `frame` in the edit, so the join nearest that time gives the place in the clip.
3. Look at it 10 ms at a time, in the clip's sound and in the finished edit:
   ```bash
   PY SK/scripts/listen.py close "<work>/voice.wav" 36.25 36.60
   ```
4. Move `in`/`out` to where the speaker's own sound starts or ends, and mark each segment you change
   `"exact": true`. Where the other voice talks under the speaker's last "s", filter that fraction of a second
   first: `PY SK/scripts/hiss_only.py "<work>" 38.21-38.32`.
5. Cut again (`assemble.py "<work>/edl.json"`), then prove each spot from the finished file with
   `listen.py close "<edit>" ...` and `check_cuts.py "<work>"`. A transcript that reads right is not proof: a 40 ms
   blip is not a word.
6. Report spot by spot what was done, and say plainly what could not be done (a script line the speaker never
   said in any take cannot be cut in).

### Edits cut before the frame-rate fix, or by anything else
Blocks edited earlier can hold edits at the wrong rate (23-29 fps, one at 9, from 30 fps clips). Find and repair
them without changing a single cut:
```bash
PY SK/scripts/check_cuts.py "<EDITS>" --no-text          # lists every edit whose rate is not its clip's
PY SK/scripts/assemble.py "<EDITS>" --same-cuts          # or name only the flagged work/<clip>/edl.json files
```
`--same-cuts` repeats each edit's last cut from `segments.json` (same in/out, same sound), so approved edits stay
approved; only the picture is made again.

### Edits that were made elsewhere
No work folder, only finished edits and the raw clips: run steps 1 and 2 on the raw clips, then
```bash
PY SK/scripts/match_edit.py "<EDITS>" --from "<folder holding the old edits>"
```
It lines each old edit's sound up against its raw clip and writes the `edl.json` that reproduces it (same takes,
same order). Cut, check, and go on from there as with any edit.

## Defaults that came out of real use (do not re-litigate)
- Splice only. No zooms or any other visual change.
- Someone reads the transcript and judges who is speaking. Loudness labels are a guide, not the decision.
- The last clean take wins, even when an earlier one was also fine.
- The isolated track is mono and its pauses are almost silent. That is expected.
- Not a trace of the other voice, and no clipped word endings: the user hears both, at any length and any level.
- In a review round, only what was named changes.
- Output frame rate = input frame rate, for every clip. The user saw a 9 fps edit as "very choppy" at once.
- Output shape = input shape, for every clip. Phone clips are portrait; a landscape edit of one is squashed.
