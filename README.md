> **Branch `movement-trims`: the movement-tutorial trim.** This branch adds a second skill on top of the coach-video
> one: `/movement-trim` takes a folder of exercise clips (one movement per clip, filmed for a voiceover) and trims
> the dead space before the first rep and after the last one, keeping the set as one uncut piece. It works from the
> picture, and the edits have no sound. Its instructions are this branch's `SKILL.md`; its code is `scripts/moves.py` and
> `scripts/frames.py`, and nothing of the coach-video code is changed. Install it under its own name
> (`git clone -b movement-trims <repo> ~/.claude/skills/movement-trim`) so both skills can sit side by side. The rest
> of this page describes the coach-video skill (`main` / `coach-cuts`).

# Video Edit
### A Claude Code skill for cutting raw clips down to the speaker's lines

Point it at a folder of raw clips, type `/video-edit`, and Claude cuts every clip down to the speaker's clean lines. It is built for coach videos where someone off camera says a line and the coach repeats it on a mic: only the louder voice is kept. The picture is only cut, never changed: no zooms, captions, grades or effects.

---

## What it does

1. Removes the gym noise from each clip's audio (optional voice isolator), so everything after works from clean sound.
2. Transcribes every clip and marks each line as the loud voice on the mic or the quiet prompt, by loudness.
3. Claude reads the transcripts, works out the script and keeps the last clean take of every line.
4. Cuts each clip straight from the original, at its own size and its own frame rate (measured, never guessed from the header), with no dead air between lines.
5. Checks every finished edit: frames at each cut, the words of the edit against the script, any quiet voice or long silence left in, and that its frame rate and its shape (portrait stays portrait) are the clip's.
6. Saves each edit as `<clip> - Edit.mp4` under `Edits/`, in the same folders as the source. The raw clips are never changed.

```
Lana/week8/day1.mov      ->   Lana/Edits/week8/day1 - Edit.mp4
Lana/week8/day2.mov      ->   Lana/Edits/week8/day2 - Edit.mp4
```

---

## Requirements

- [Claude Code](https://docs.anthropic.com/en/docs/claude-code)
- [ffmpeg](https://ffmpeg.org)
- Python 3.10 or newer

The skill is built first for a **Linux machine with an NVIDIA card** (an EC2 instance with a T4): there it transcribes on the GPU with Whisper `large-v3`, and the voice isolator takes about 15 seconds a clip. On a Mac or a Windows PC it works on the processor with a smaller model (`small.en`), which is slower and a little less accurate, and the isolator is slow.

| | Linux | Mac | Windows (PowerShell) |
|---|---|---|---|
| ffmpeg | `sudo apt install ffmpeg` | `brew install ffmpeg` | `winget install --id Gyan.FFmpeg -e` |
| Python | `sudo apt install python3 python3-venv` | `brew install python` | `winget install --id Python.Python.3.12 -e` |

On Linux the NVIDIA driver must be installed (`nvidia-smi` prints the card). The skill installs the CUDA libraries it needs into its own folder; nothing else on the machine changes.

---

## Install

Copy this folder to `~/.claude/skills/video-edit` on the machine that will do the editing (for example with `git clone <your copy of this repo> ~/.claude/skills/video-edit`), then run the setup once:

```bash
python3 ~/.claude/skills/video-edit/scripts/setup.py --isolator
```

It prints a `STATUS` line per item and ends with `READY`. On the T4 it should say `whisper OK (large-v3 on the GPU ...)`. Leave out `--isolator` to skip the voice isolator; edits then keep the original audio. The first transcription downloads the Whisper model (about 3 GB for `large-v3`).

---

## Usage

```
/video-edit Lana/week8
```
Edits every clip in the folder and its subfolders into `Lana/Edits/week8/`.

```
/video-edit "Bayley/Weekly and Daily Videos" and save to Bayley/Edits
```
A whole tree at once; the folders under `Edits/` match the source.

```
the wk4day2 edit cuts off "sets" at the end of the third line
```
Claude fixes that edit and cuts it again.

```
week 4 day 2 at 14 seconds I can hear him say "or alternating", and "six" is cut off in the overview at 5 seconds
```
A review round: Claude changes only the spots named, placing each cut to the hundredth of a second, and proves them from the finished file. `references/review-rounds.md` holds what several such rounds taught.

```
here are the edits someone else made, fix these
```
Edits that came without their working files: `match_edit.py` lines each one up against its raw clip and recovers the edit list, so fixes start from the same takes.

Running the steps by hand (`PY` is the `python` value in `.platform.json`):

```bash
PY scripts/isolate.py  "<folder>" --edits "<Edits>"
PY scripts/ingest.py   "<folder>" --edits "<Edits>"
# write work/<clip>/edl.json for each clip
PY scripts/assemble.py "<Edits>"
PY scripts/check_cuts.py "<Edits>"

# for fixing reviewed edits
PY scripts/listen.py close "<work>/voice.wav" 36.25 36.60        # the sound 10 ms at a time: who is it, where does the word end
PY scripts/hiss_only.py "<work>" 38.21-38.32                     # the prompt talks under her last "s": keep only the hiss there
PY scripts/match_edit.py "<Edits>" --from "<old edits folder>"   # recover edl.json from edits made elsewhere
PY scripts/assemble.py "<Edits>" --same-cuts                     # make the picture again (e.g. at the right frame rate), cuts and sound untouched
```
A segment in `edl.json` can carry `"exact": true` (cut exactly at in/out, the sound stops at `out`) and `"clip": "<another raw clip>"` (a line taken from a different clip, such as a separate "part 2").

---

## Tests

```bash
python3 -m unittest discover tests
```
(The close-up, hiss filter and old-edit matcher tests need numpy and are skipped without it; run them with the skill's own Python.)

These cover the loudness logic on synthetic audio, the `Edits/` layout and the per-machine choices by simulation. They do not prove the GPU path: only a run on the Linux machine does.

---

## Credits

Based on the [video-edit skill](https://github.com/tenfoldmarc/video-edit-skill) by [@tenfoldmarc](https://www.instagram.com/tenfoldmarc), with its effects removed and the coach-video logic added. Uses [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and, optionally, Inworld's [Voice Isolator](https://github.com/inworld-ai/voice-isolator).
