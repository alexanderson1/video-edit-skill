# Windows test checklist

The skill is built for Linux with an NVIDIA card and was run on a Mac. On Windows the code paths were reviewed and unit-tested by simulation only; this checklist is the real-machine run, from a clean Windows PC to one finished edit. It takes about 20 minutes, most of it waiting. On Windows everything runs on the processor.

Do the steps in order and tick the boxes. When something fails, stop and send what the "If it fails" line asks for to whoever gave you the skill.

## What you need

- A Windows 10 or Windows 11 PC with about 5 GB of free disk space
- A Claude plan that includes Claude Code
- A folder with one or two raw clips (someone says a line off camera, the speaker repeats it)

## Step 1: Install the two tools

Open PowerShell (Start menu, type `PowerShell`, Enter). Paste these one at a time. If it asks you to agree to terms, type `Y` and Enter.

```
winget install --id Gyan.FFmpeg -e
winget install --id Python.Python.3.12 -e
```

Close PowerShell, open a NEW PowerShell window and paste these one at a time:

```
ffmpeg -version
python --version
```

- [ ] `ffmpeg` prints a version and `python` prints Python 3.12.

**If it fails:** copy everything in the PowerShell window and send it. (On a Snapdragon / ARM laptop, add `--architecture x64` to the Python line.)

## Step 2: Put the skill in place

- [ ] Copy the skill folder to `%USERPROFILE%\.claude\skills\video-edit`. It must contain `SKILL.md`.

## Step 3: Run the machine check by itself

```
python "$HOME\.claude\skills\video-edit\scripts\setup.py"
```

The first run takes 1 to 3 minutes (it downloads the transcription tools).

- [ ] The first line says `STATUS system Windows ...`
- [ ] One line says `STATUS whisper OK (small.en on the CPU ...)`
- [ ] The last line says `READY`

Then:

```
python -m unittest discover "$HOME\.claude\skills\video-edit\tests"
Get-Content "$HOME\.claude\skills\video-edit\.platform.json"
```

- [ ] The tests end with `OK`.

**Send back either way:** every line these commands printed.

## Step 4: Restart Claude Code

- [ ] Quit Claude completely (right-click its icon near the clock, Quit) and open it again. It only sees newly installed programs after a restart.

## Step 5: Edit the test folder

In the Code tab, paste this with your folder's path:

```
/video-edit C:\Users\<you>\Videos\test-clips
```

Tick each stage as Claude reports it:

- [ ] It ran the setup check and said the voice isolator is optional
- [ ] It transcribed the clips and reported how many dB apart the two voices are
- [ ] It cut each clip and ran the check
- [ ] It told you where the edits are: an `Edits` folder beside your test folder, with a `test-clips` folder inside

## Step 6: Watch the result

- [ ] Each edit plays upright, with the voice in sync at the end as well as the start
- [ ] Only the speaker is heard: no off-camera voice
- [ ] No line is cut off at its start or end
- [ ] At each cut the picture changes cleanly (no black frame, no frozen frame)
- [ ] Your raw clips are unchanged

## Things you may see

- **"Python was not found"** when Claude tries `python3`: normal on Windows, it should move on to `python` by itself.
- **Transcription taking a few minutes per clip:** expected on a processor.
- **A Smart App Control or antivirus popup:** screenshot it and send it.

## What to send back

1. Windows version, processor and RAM (Settings > System > About).
2. Everything printed in Step 3.
3. The number of the first step that failed, if any, and a screenshot of what Claude showed.
4. Whether you got finished edits and how they did against the Step 6 boxes.
