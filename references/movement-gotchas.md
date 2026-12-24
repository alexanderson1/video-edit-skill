# Movement-trim gotchas (each one came up on the first folder)

## Where the proposal goes wrong
- **The first rep from a dead stop is often not marked as a rep.** Its first half (the first pull, the first
  curl up, the first descent) matches the later reps less closely than they match each other, so it was marked
  "other movement" on about half of the first folder and the proposal started at the far end of rep 1, with the
  bar already at the chest (IMG_6991, 6983, 6989, 7003, 7004). The proposal now reaches over movement that runs
  straight into the set and travels as far as a rep, which fixed seven of those clips, but the same reach takes in
  a pick-up or a put-down that happens to travel as far (IMG_6974: dumbbells lifted to the shoulders; IMG_6979,
  IMG_6997: the put-down). Scored against the trims decided by eye on the first folder (44 clips), the proposal
  was within 0.6 s at both ends on 16, started more than 0.6 s too late on 12 and ended too early on 1. So: the
  first rep and the last one are always checked on `ends.jpg`, whatever the notes say.
- **What the exercise is decides what counts as a rep, and the pictures can mislead.** IMG_6994 was read as a
  straight-arm pulldown, so the first pull (bar brought down from shoulder height while hinging over) was kept as
  rep 1. The user named it a triceps pushdown: that pull was only getting into position, and the trim moved from
  1.4 to 4.05, the top of the first real rep. Give the user the list of exercise names with the test clips, by
  file name (`IMG_6994 - Edit`), and recheck the start of any clip whose name they correct.
- **A slow first rep, or a pause after the first reps, splits the set.** IMG_6987 (cable lateral raise): two
  raises, a 0.9 s pause, seven more; the first two did not match the rest and were left red. IMG_6968 (EZ-bar
  curl): the first two curls measured half the travel of the others (a wall screen changes behind him) and were
  marked "small". IMG_6995 (triceps pushdown): only the forearms move, 1-3% of the picture, and nine of eleven
  reps were marked "other". None of these has a camera move to explain it. Count the reps on the sheet.
- **A camera that is moved during the set hides reps, with no warning.** The user moves the camera to adjust it,
  and the trim starts after that (SKILL.md, "What counts as the movement"), so the proposal's later start is often
  right in the end, but it must still be found on the sheet. IMG_6998 (seated cable row): the phone
  was nudged twice in the first 8 seconds. Poses are matched picture against picture, so nothing before a nudge
  matches anything after it: three real reps were marked "other movement" and the proposal started at 14.3 s
  instead of 4.0 s. The only sign in `moves.txt` was a run of "other movement" lines travelling 45-53% of the
  picture (a whole-picture shift) and `movement at ..., right before the first rep, is left out`. The sheet showed
  it at once: arms pulled back inside red borders. This is why every red picture gets looked at.
- **A slow camera drift does not show in the numbers.** IMG_7007 (forearm plank): the framing slid sideways by
  about 4% of the picture's width over the first five seconds of the hold while "% of the picture changing" read
  0-4 and `moves.txt` said "still". It shows on a `look` strip at one picture a second (the rack upright and the
  feet both shift), and on IMG_7005 (sit-up) a second, smaller slide came four seconds after the pan seemed to
  end. The trim starts after the camera has stopped, so compare the background of the first kept picture with one
  from the middle of the set before trusting a start that follows a camera move. A drift of about 1% during the
  first rep was accepted by the user (IMG_6998); 2-4% was not left in.
- **Small or slow movement.** A cable row seen from across the gym changes 2-4% of the picture; a squat close up
  changes 15-30%. The levels for "moving" and "still" come down by themselves for such a clip (`moves.txt` prints
  the ones used), but the slow half of a rep can still sit close to "still". Check on `ends.jpg` that the last rep
  has fully returned, and use `look` when the pictures barely differ: its numbers show where the movement dies
  away.
- **Steps and shuffles look like "standing", and standing comes back all the time.** Stepping back from the rack
  before a squat and stepping forward after it match the top of every rep roughly. They are told apart because
  reps match each other much more closely; a piece that only matches roughly is left out and reported as
  `it looks only roughly like the reps`. Look at each of those: a first rep done differently (from the floor, with
  a pause, slower) can land there too.
- **Picking the bar up before the set and putting it down after it mirror each other.** IMG_6966 (bent-over row):
  bend, grip, stand up with the bar at the start; lower it, let go, stand up at the end. Matched across the whole
  clip those count as "repeating" and the proposal ran on to the last picture. Poses are therefore matched only
  one to eight seconds away. A set shorter than that (three quick reps) can still pull its pick-up and put-down
  in: look at both ends.
- **The last rep running straight on into the put-down**, with no pause to split at, used to count as one long
  repeating piece. A piece is now cut where repeating movement turns into other movement, and `moves.txt` says
  `the last rep runs straight into other movement`. Place that cut by eye: the proposal has no tail there, and
  the last rep's return must be complete before it.
- **A movement done once that goes down and comes back** (bending to pick up dumbbells and standing up) has poses
  that come back, like one rep. If it touches the set it is kept with it: look at the start.
- **Unracking and re-racking.** On the incline press (IMG_6972) the lift-off and the re-rack match the reps only
  roughly, so the proposal starts after the lift-off, with the bar already over the chest, which is where the user
  wants it: the test clip that kept the lift-off and re-rack (19.3-37.0) was sent back, and the trim became 20.7
  (bar still over the chest) to 35.3 (last lockout). The proposal's end ran on through the re-rack (36.4), since
  that travels as far as a rep: find the last lockout on a `look` strip.
- **Two attempts.** A short first attempt (or one rep), a reset, then the full set. The longest one is kept. Both
  show as repeating movement; the proposal takes the longer and prints `repeating movement also at ...`. `check` keeps printing it for the finished trim:
  that line is expected there, and goes in the report.
- **One rep, a hold, a carry, a stretch.** Nothing repeats, so there is no set to find: the proposal is first
  movement to last movement and says so. Decide from the sheet.
- **The clip starts or ends inside a rep.** `already moving at the first picture` / `still moving at the last
  picture`. Nothing can bring back what was not recorded: keep to that edge and report it.
- **Someone walking through the background** counts as movement. It usually shows as "other movement" inside or
  beside the set and can shorten the lead or tail; it does not split a set unless it lasts a second or more.

## Cutting
- **The phone's "60 fps" is about 59.78, with uneven gaps** (most pictures 1/60 s apart, one in thirty 1/600 s
  later). `moves.py cut` passes every picture through with its own time. `assemble.py` snaps the rate to 59.94 and
  doubles a picture about every 6 seconds; `check_cuts.py` flags that on every clip. Movement clips are cut with
  `moves.py cut` only.
- **iPhone HDR clips** (HLG, 10 bit, stored on their side with a rotation flag) come out upright, 8 bit H.264,
  still tagged HLG, the same as the coach edits. `check` compares the shape.
- **in / out are clip seconds to a hundredth.** The edit starts on the first picture at or after `in` and ends on
  the last one before `out`.
- **The edit has no sound.** The user asked for it removed from every clip (the voiceover replaces it). With
  `cut --sound` the clip's own sound is kept, with 20-30 ms fades at both ends so it does not click. `check` says
  which an edit has, and flags one that has sound when it should not.

## Reading the sheets
- Times stamped on the pictures are clip seconds on `sheet.jpg`, `ends.jpg` and the red pictures of
  `trim_check.jpg`; the green pictures of `trim_check.jpg` are seconds in the edit.
- The dot font has no curves: 3 and 9, 0 and 8 look alike at a glance. Count along the row when it matters.
- Green and red on `sheet.jpg` and `ends.jpg` show the proposal until `set` records a different trim, which
  draws them again. On the first folder they were not redrawn, and the second look had to read the stamps
  against `edl.json`.
- `sheet.jpg` shows two pictures a second: enough to see whether a rep is in red, not enough to place a cut. Place
  cuts from `ends.jpg` or `look`.
- A whole-picture shift between two neighbouring pictures (everything jumps, not just the person) is the camera,
  not the exercise.

## Speed
- Measuring: about 10 s a clip with an NVIDIA card decoding, 20-30 s on the CPU. The pose comparison is every
  picture against every other, so a clip of several minutes takes noticeably longer.
- Cutting a 20 s 1080p60 clip: about 25 s with `--gpu`, about 90 s without.
