---
name: movement-trim
description: "Trims movement tutorial clips (one exercise per clip, filmed to get a voiceover later) down to the movement itself: removes the dead space before the first rep starts and after the last rep finishes, and keeps everything in between as ONE uncut piece, never cutting into a rep. The edit has no sound. Works from the picture, a whole folder at a time, and saves each trim under Edits/ in the same folder structure as the source. Trigger with /movement-trim or phrases like 'edit the movement tutorials', 'trim the exercise demos', 'cut the dead space before and after the movement', 'trim these for the voiceover', 'do the rest of the tutorials', 'fix this trim'. Not for talking clips (coach videos, overviews): those are the video-edit skill on the coach-cuts branch."
---

# /movement-trim

Request: $ARGUMENTS

A folder of raw exercise clips in, one finished `<clip> - Edit.mp4` per clip out, under `Edits/` with the same
folders as the source. Each clip shows one movement: the coach gets into position, does a set, and stops. The edit
is that set and nothing else: it starts just before the first rep starts moving and ends just after the last rep
comes to rest. A voiceover goes over it later, so the edit has no sound and the picture is everything.

The scripts measure where the picture moves and propose a trim; you look at the pictures and decide. `SK` is this
skill's folder (the one holding this SKILL.md), as a full path. Read `references/movement-gotchas.md` before the
first clip.

This branch (`movement-trims`) only adds to the coach-video skill: `scripts/moves.py`, `scripts/frames.py`, their
tests and this file. The coach scripts are untouched and are not used here.

## Step 0: Setup (every run, a few seconds)

Run `python3 "SK/scripts/setup.py"` (then `python`, then `py -3`, until one prints STATUS lines). It only checks,
installs what is missing into the skill's own folder, and prints READY.

- ffmpeg or Python MISSING: the line ends with the exact fix for this machine. Give it to the user and stop.
- Whisper and the voice isolator are not used for movement clips. `voice isolator NOT INSTALLED` and
  `whisper GPU TEST FAILED` do not matter here; do not install anything for them.

Then read `SK/.platform.json`: `PY` = its `python` value, the skill's own Python. Run every script below with it,
never a bare `python3` (the system Python has no numpy). Full paths in double quotes, one command per call.

## Hard rules
1. Never change, move or delete a raw clip. Everything is written under `Edits/`.
2. ONE piece per clip. Nothing is removed from the middle, and no rep is cut into: not its first inch of
   movement, not the last inch of its return. When unsure where the movement starts or ends, keep more.
3. Every removed picture is looked at. Nothing with a red border on `sheet.jpg` may show the exercise being done,
   unless you decided that on purpose (a shorter attempt, reps done before the camera was adjusted) and report it. The measurements miss reps in ways that
   leave no warning (see the gotchas), and the sheet is the only thing that catches those.
4. The picture is only trimmed: the same pictures at the same timing, size and shape as the clip. The edit has
   no sound (the user's rule, 2026-12-24: the voiceover replaces it; `cut --sound` keeps the clip's if asked). No
   zoom, crop, captions, speed change or music.
5. Prove every trim from the finished file (step 5), every clip of a batch, not just the first, and have the
   batch looked at a second time by someone who did not decide the trims.
6. A clip you are unsure about is reported, not silently skipped or guessed.

**New folder: test clips first.** Measure the whole folder and decide every trim if you like (that touches no
footage), but cut only one to three clips of different kinds, show them, and wait for the go-ahead before cutting
the rest. The user checks how tight the trim is and what counts as "the movement" there, and a wrong call would
repeat across the batch. Skip this only if the user has approved a test for this folder or says to do them all.

## Workflow

`<FOLDER>` is the folder of raw clips (all its subfolders are included; any `Edits` folder is skipped).
`<EDITS>` is where edits go. Leave `--edits` out and it is an `Edits` folder beside `<FOLDER>`:
`cain/movement_tutorials` -> `cain/Edits/movement_tutorials/`. If the folder is missing or holds no clips, ask.

### 1. Measure
```bash
PY SK/scripts/moves.py find "<FOLDER>" [--edits "<EDITS>"] [--lead 0.5] [--tail 0.5]
```
About 10 s a clip on a machine with an NVIDIA card (it decodes there), 20-30 s without. Run it in the background
on a big folder. It prints one line per clip with the proposed in / out and `check:` lines, and writes
`<EDITS>/<same folders>/work/<clip>/`:
- `moves.txt`: what happens when (still, REPEATING movement, small movement, other movement), the proposal and
  its `check:` lines.
- `sheet.jpg`: the whole clip, two pictures a second, time stamped. Green border = kept, red = removed.
- `ends.jpg`: ten pictures a second around the proposed in (top two rows) and out (bottom two rows).

A clip already measured is skipped. Footage re-uploaded under the same names needs `--redo`.

How it decides: movement is how much of the picture changes from one tenth of a second to the next. A stretch of
movement is REPEATING when its poses come back between one and eight seconds away (a rep looks like the reps
around it), it matches them as closely as they match each other, and it travels as far as they do. It is "other"
when its poses do not come back (walking to the camera happens once) and "small" when it barely leaves where it
started (a step, a fidget). The proposal is the longest run of repeating movement, from where its first rep starts
moving to where its last one comes to rest, plus the lead and tail (0.5 s each, less where other movement is
closer than that). Movement that runs straight into the first rep or out of the last one and travels as far as a
rep is kept with the set and named in a note: it is either a rep done a little differently (the first one, from a
dead stop) or the pick-up / put-down, and only the pictures tell which. Every `check:` line names a place to look
at; none of them is a verdict.

### 2. Look at every clip and decide
On a big folder, split the clips among two or three subagents (about 15 clips each) and give each one this
section and the gotchas; they record the trims (step 3) and hand back a table: clip, exercise, proposal, their
in / out, what was removed at each end, and what they were unsure about. On the first folder the proposal was
right at both ends on about a third of the clips, so nobody takes it unread. Spot-check the clips they moved
furthest and the ones they were unsure about.

For each clip open `sheet.jpg`, then `ends.jpg`, with `moves.txt` beside them, and answer four questions:

1. **Is the green part the set?** All the reps of one continuous set, nothing else.
2. **Is anything red a rep?** Go through every red picture. Reps in red mean the proposal is wrong (move in / out)
   or the clip holds another take (see below).
3. **Does it start right?** In the first green pictures of `ends.jpg` the body is in the start position and has
   not begun the first rep. The pictures just before it (red) are setting up, not the rep.
4. **Does it end right?** The last green pictures show the last rep fully returned. The red ones after it are
   letting go, standing up or walking off.

When 144 pixels at 10 a second is not enough to tell, look closer (any stretch, any size):
```bash
PY SK/scripts/moves.py look "<clip>" 21.5 24 [--fps 15] [--width 240] [--cols 10] [--out "<file>.jpg"]
```
It also prints how much of the picture is moving at each picture, so you can see where a movement really dies away.

What counts as the movement (the defaults; the user may change them after the test clips):
- **Start**: the last moment the body is settled in the start position before the first rep, with about half a
  second of that stillness kept. Stepping back from the rack, shuffling the feet, picking the weights up off the
  floor, adjusting the bench and walking in are dead space.
- **End**: the last rep fully returned (locked out, arms long again, weight back where the reps start from), with
  about half a second kept. Standing up, walking to the camera and reaching for the phone are dead space.
- **Unracking and re-racking** a barbell (bench press, incline press) is dead space: the trim runs from the top
  of the first rep, bar already out and held still over the chest, to the lockout of the last rep, before the bar
  starts back to the rack (the user's rule, 2026-12-24, after seeing a test clip that kept them). Walking a squat
  out of the rack and back in is dead space too.
- **Lowering the weights to the floor or letting go of a handle** after the last rep is dead space, unless it is
  one unbroken motion with the last rep's return.
- **Two attempts in one clip** (a rep or a short attempt, a reset, then the set): keep the longest one and report
  the other (the user's rule, 2026-12-24). Never join two attempts, and never keep the fuss between them.
- **A rest inside the set** stays in. Nothing is cut from the middle, however long the pause.
- **The last rep runs straight into the put-down** (no pause at all): end where the rep is complete, with no
  tail. A tail there would show the put-down starting.
- **A different movement after the set** (one curl with both arms after a set of alternating curls): dead space.
- **The clip starts or ends in the middle of a rep**: keep only the complete reps and report it.
- **One rep, a hold, or a flow with no repeats** (`no repeating movement found`): the proposal is only first
  movement to last movement. Decide from the sheet: from settled in the start position to settled at the finish.
  A hold (plank, side plank) runs from settled in the hold to just before coming out of it.
- **Nearly empty or a false start** (a second or two, nothing done): do not edit it; report it.
- **The camera moves near the start**: that is the user adjusting it. Start after the camera has settled, and
  count the next rep as the first one, even though reps were done before it (the user's rule, 2026-12-24). Start
  on the settled start position before that rep, not partway through the rep the camera move ended in. Report it
  in one line. A slow drift does not show in the movement numbers: compare the background of the first kept
  picture with one from the middle of the set (`look ... --fps 1 --width 260`), and start later if the frame is
  still sliding. A drift of about 1% of the picture during the first rep was accepted; 2-4% was not. A camera
  move in the middle or at the end of a set has not come up: keep every rep and ask.

### 3. Record the trim
```bash
PY SK/scripts/moves.py set "<work folder>" [--in 4.0] [--out 31.7] --line "seated cable row"
```
Without `--in` / `--out` it takes the proposal. `--line` is what the clip shows; it goes in the report. This
writes `work/<clip>/edl.json` (one piece, `in` and `out` in clip seconds), and when the trim is not the proposal
it draws `sheet.jpg` and `ends.jpg` again, so green and red always show the recorded trim. After looking at every clip,
`set "<EDITS>" --all` takes the proposal for each clip that has no `edl.json` yet.

### 4. Cut
```bash
PY SK/scripts/moves.py cut "<EDITS>" [--gpu]
```
Cuts every clip that has an `edl.json` and no edit yet (`--redo` cuts again; an `edl.json` given by name is always
cut). `--gpu` encodes on an NVIDIA card, about 3 times faster (about 20 s a clip). The edit holds every picture
of the clip from in to out, once, with the clip's own timing: nothing is re-timed. It has no sound; `--sound`
keeps the clip's, only if the user asks for it. Do NOT cut movement clips with `assemble.py`: it
snaps a phone's 59.8 pictures a second to 59.94 and doubles a picture every few seconds.

### 5. Check every trim
```bash
PY SK/scripts/moves.py check "<EDITS>"
```
For each edit it prints its length against the clip and `check:` lines, and writes `work/<clip>/trim_check.jpg`.
- Look at `trim_check.jpg` for every clip. Top row: the last removed pictures (red), then how the edit starts
  (green). Bottom row: how the edit ends (green), then the first removed pictures (red). The first green picture
  must be the settled start position; the last green picture the finished last rep; the red ones no part of a rep.
- `repeating movement at ... is outside the trim`: a rep may have been left out. Right for a shorter attempt,
  for reps done before the camera was adjusted, and for a put-down that looks like half a rep; say which in the
  report.
- `the first / last picture of the edit is in the middle of movement`: the cut lands inside one continuous
  movement. Look closer with `look`. At the end it is right when the last rep is complete in green and the red
  pictures are the put-down (24 of the first 44 edits read like this); otherwise move in / out to where it is
  still.
- `the edit has sound but was to be cut without it`: cut again.
- `the clip has N pictures between in and out but the edit has M`: pictures were dropped or doubled. Cut again
  with `moves.py cut "<work>/edl.json"`.
- `the edit is ... but its clip plays at ...`: the shape changed. Cut again the same way.
Fix with `moves.py set "<work>" --in ... --out ...`, then `moves.py cut "<work>/edl.json"`, and check again.

**The second look.** For a batch, give every `trim_check.jpg` and `sheet.jpg` to subagents that did not decide
the trims (about 15 clips each), with the rules under "What counts as the movement" and the instruction to doubt
the trim: is any part of a rep in red, is the last rep complete in green, is there dead space left in green, and
after a camera move is the frame really steady from the first green picture on. They change nothing and hand
back a verdict per clip with the in / out they would use. On the first folder this found no clipped rep and
three edits where the camera was still drifting.

### 6. Report
For the test clips: the full path of each edit, its length against the original, what was trimmed off each end
and why it ends where it does, and every judgement call (which attempt, a camera move, where a barbell lift
starts). Then ask whether to cut the rest.

For a batch: how many were trimmed and where they are, and only the clips that need the user's eye and why (two
attempts, a camera move, a first rep done differently, a clip that starts or stops inside a rep, no repeats
found, a false start that was not edited, a gap in the numbering).

### 7. Upload, when the user asks to view them
The user watches the edits from S3. Edits go beside the raw upload, in the same bucket and folder the raw clips
came from (`<bucket>/<coach>/<folder>/`, next to `raw_videos.zip`): the separate files under `edits-v1/` (sent
with `--content-type video/mp4`, so each opens directly) and one `edits-v1.zip` (`zip -0`, the videos do not
compress). Test clips go under `test-edits/`. A later round is `edits-v2`: never overwrite or delete what is
already there without asking. Confirm the upload by listing it and comparing sizes.

## Fixing a trim the user has watched
"IMG_6972 starts too late", "leave a bit more at the end of the squat", "that one should be the first take".
1. Change only the clips named. Copy `edl.json` (and the edit, if they may want it back) first.
2. The user's times are in the edit: clip time = `in` + edit time.
3. `moves.py look` at the spot, `moves.py set "<work>" --in ... --out ...`, `moves.py cut "<work>/edl.json"`,
   `moves.py check "<work>"`, and look at `trim_check.jpg`.
4. "Tighter" or "looser" for the whole folder is a new lead / tail: shift every `in` and `out` by that much with
   `set`, keeping each one off the movement next to it, rather than measuring again.

## Defaults (from the first run, on Cain's movement tutorials)
- Trim only: one piece per clip, the clip's own pictures, timing, size and shape, with no sound.
- Half a second of stillness before the first rep and after the last one, where the clip has it (the user
  watched three test clips cut this way and approved them).
- A barbell press runs from the bar held over the chest to the last lockout: no unracking, no re-racking.
- Someone looks at every sheet. The proposal is a guide, not the decision.
- The longest attempt wins when a clip holds two.
- A trim starts after the user has finished adjusting the camera.
- When unsure, keep more: dead air costs nothing under a voiceover, a clipped rep cannot be fixed by it.
