# Gotchas (each one cost an edit)

## Who is speaking
- The M/p labels are a guess from loudness. The lapel mic is often only 6-7 dB louder than the prompt; ingest.py
  prints the gap and flags anything under 6 dB. In those clips go by the words: the prompt says a line first, the
  speaker repeats it.
- Whisper's word times can be a few tenths off, up to about 1 s where the voices alternate quickly, and a word can
  be attached to the wrong speaker's line. The voice map and the pauses come from the audio itself: take in/out
  points from them.
- The speaker may trail off at the end of a line, and whisper sometimes misses a soft phrase. A quiet bit straight
  after the speaker with no pause is usually still the speaker. clamp keeps it and prints a note.
- That same quiet bit can be the prompt starting his next line 10-30 ms after her last sound, or under her last
  "s". Loudness cannot tell the two apart there; pitch can: `listen.py close` shows a steady lower pitch starting
  where hers stops. The user hears every one of these. `references/review-rounds.md` has the patterns.
- A clip with one speaker (a program overview read alone) shows soft sentence endings as a "quiet voice" a few dB
  down. ingest.py detects this (the quiet voice hardly speaks) and marks every line M.
- Slices of the quiet prompt often transcribe garbled ("King Cross" for "hip thrusts") or with an invented "Bye."
  on the end. Use `listen.py text` to tell who is speaking, and the script pass for the wording.
- A prompt the transcript missed is the usual way the other voice gets into an edit. Its sign is a long silence
  (0.85 s or more) inside the edit, which check_cuts.py flags, or a `p` stretch in the voice map with no line.

## Cut points
- A short first word ("We're", "You") can sit right after the prompt. Start the segment on the `M` stretch's start
  in the voice map, not on the word time.
- Word endings like "s", "sh", "f" and "t" barely show in the speech band. assemble.py follows the hiss band and
  moves the end out until the sound has died away; it prints every move.
- Words that end in a stop and a hiss ("six", "seconds", "minutes", "next", "left") have 0.05-0.12 s of silence
  before the final sound. The automatic wait stops at that silence and the word comes out as "si-". Check these
  endings with `listen.py close` and set `out` after the release, with `"exact": true`.
- A segment's sound is a whole number of video frames, so it really ends up to half a frame (17 ms at 30 fps)
  before or after `out`. Where the prompt follows within a few hundredths of a second that is the difference
  between clean and audible: mark the segment `"exact": true` and the sound stops at `out`.
- The speaker sometimes runs on into the next line in a low voice and then says it again properly. Moving `out`
  later to "finish the word" there pulls in the first words of the retake's line twice. Never extend past the end
  of the current word.
- A transcript of the edit that reads right does not prove the cuts. 40 ms of the other voice is not a word, and a
  word cut at its last consonant still transcribes whole.
- Whisper invents "Thank you." or "We'll be right back." at the end of a file, more so on isolated audio where the
  pauses are near silent, and more so with the large models. Check the loudness there before believing it.
- Lines said in pieces need one segment per piece. One long segment across a pause keeps the dead air and can
  swallow a prompt in the middle.

## Audio
- Isolation runs first, on the raw clips (isolate.py), so the transcript and the cut points come from clean
  audio and the edit gets that audio. It keeps every human voice: it does not remove the prompt.
- The isolator can change how far apart the two voices are. ingest.py measures the gap on the original and on the
  isolated audio and labels from whichever keeps them further apart; the transcript header says which.
- voice.wav must be as long as the clip's audio. isolate.py prints a warning when it is not; such a clip can drift
  out of sync by the end, so cut it with `--original-audio`.
- Gym music sits well above -38 dB, so a fixed silence threshold finds no pauses in the original audio. The
  pauses in transcript.txt are measured against each clip's own background level instead.

- When the prompt talks under the speaker's final "s" there is no clean cut point. `hiss_only.py` leaves only the
  sound above ~3 kHz in that fraction of a second of voice.wav: her hiss stays, his voice goes.

## Video
- iPhone clips are stored sideways with a rotation flag. ffmpeg turns them upright when decoding; assemble.py
  swaps width and height to match. Never add a transpose.
- HDR iPhone clips (Dolby Vision) carry more than one kind of side data, and ffprobe answers the rotation question
  with an empty field first (",-90"). Read only the first field and the flag is missed: every edit of the block
  came out 1920x1080 landscape from portrait clips, the picture squashed to fit. Nothing in the words or the sound
  shows it. assemble.py takes the first field that is a number and prints the shape ("1080x1920 portrait");
  check_cuts.py compares the shape of every edit with its clip and flags a difference;
  `assemble.py --same-cuts` repairs it without moving a cut. Look at `cut_check.jpg` too: a squashed picture is
  plain to see there.
- Phones record at a slightly variable rate (29.97-30.0). assemble.py snaps to the standard rate nearest to the
  measured frame spacing (not to the header's average: a header saying 29.95 over frames that come at exactly 30
  is 30, and cutting it at 29.97 loses a frame every 33 s) and makes every segment a whole number of frames, with exactly that much sound, so picture and sound stay together
  across any number of cuts.
- A clip's header can give a wrong average frame rate: 8.5 or 27 for footage shot at 30 (trimmed on the phone, or
  one frame held for a long time). Cutting at that rate drops frames; at 9 fps the edit is a slideshow, at 27 it
  just looks slightly off. The rule is output rate = input rate: assemble.py measures how the frames are really
  spaced and cuts at that, check_cuts.py flags any edit whose rate is not its clip's, and
  `assemble.py --same-cuts` repairs one without moving a cut or changing the sound.
- Only frames pulled from the finished file prove a cut (check_cuts.py).

## Machine
- Python scripts run in the skill's own venv. Its path differs per OS, so read `python` from `SK/.platform.json`.
- Linux with an NVIDIA card (the EC2 T4): setup.py installs cuBLAS and cuDNN into the venv and tests a real GPU
  transcription. The scripts restart themselves once with those libraries on `LD_LIBRARY_PATH`; a one-off
  `python -c` that loads Whisper on `cuda` does not get that and fails with a missing `libcudnn` or `libcublas`.
  Use `listen.py text` for one-off transcriptions.
- The first transcription downloads the model (large-v3 about 3 GB, small.en about 0.5 GB).
- The isolator and Whisper never run at the same time, so they do not compete for the card's memory. Do not start
  ingest.py while isolate.py is still running.
- Transcription dies with `open() got an unexpected keyword argument 'metadata_errors'`: the venv has PyAV 19.
  Run `scripts/setup.py` again; it pins `av<19` and repairs the venv.
- An external drive on a Mac holds `._name.mov` shadow files. They are skipped (hidden files are never clips).
- Never delete the user's files. The scripts only write under Edits/ and remove their own temp files.

## Windows (works, but on the CPU)
- Claude Code on Windows runs commands in Git Bash when Git for Windows is installed, otherwise in PowerShell.
  Write commands that work in both: full paths in double quotes with forward slashes, one command per call, no
  `&&`, no `~` in arguments. In PowerShell start a quoted program with `&`.
- `python3` is usually a Microsoft Store stub ("Python was not found"). Use `PY` for everything. Before the venv
  exists, try `python`, then `py -3`.
- A program installed while Claude Code is open is not found until Claude Code is fully quit and reopened.
- Transcription on Windows always uses the CPU: `cuda` dies with `Library cublas64_12.dll is not found` on PCs
  that have an NVIDIA card but no CUDA toolkit.
- Windows on ARM (Snapdragon): the transcription engine has no ARM build; setup.py asks for the x64 Python.
