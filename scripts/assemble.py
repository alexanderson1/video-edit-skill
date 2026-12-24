#!/usr/bin/env python3
"""Step 4: cut each clip down to the segments of its EDL. Straight cuts only: no zoom, crop, captions or effects.

Usage:  PY assemble.py <Edits folder, or edl.json files ...> [--res 1080] [--gpu] [--redo] [--same-cuts] [--original-audio]

For every work/<clip>/edl.json found it writes "<clip> - Edit.mp4" beside the work folder:
  [{"id": "s1", "in": 12.66, "out": 15.72, "line": "Today we've got RDLs and hamstring curls."}, ...]
in/out are seconds in the original clip. Segments play in the order listed. Two optional fields per segment:
  "exact": true    cut exactly at in/out: no automatic moving, and the sound stops exactly at `out` (the picture runs
                   on to the next whole frame, in silence). For cuts within a few hundredths of a second of the
                   other voice, placed by hand with `listen.py close`.
  "clip": "<path>" take this segment from another raw clip (a "part 2" that belongs in this edit). in/out are times
                   in that clip, used exactly as written. Its isolated voice comes from that clip's own work folder.

  * The picture comes from the original, at its own size (--res 1080 scales the short side down) and ALWAYS at its
    own frame rate: the rate its frames really come at, measured, not the header's average (which can be wrong).
    iPhone clips stored sideways with a rotation flag come out upright (portrait in, portrait out).
  * The sound is the isolated voice (work/<clip>/voice.wav) when isolate.py made one, else the original audio.
    --original-audio forces the original.
  * Every in/out point (except in "exact" and "clip" segments) goes through voices.clamp: it is moved off quiet-voice speech and waits for a trailing "s"
    or "t" to die away. Each change is printed. Lines starting "check:" need a look (listen.py map).
  * Each segment is a whole number of frames with 20-30 ms audio fades, so the joins do not click or drift. Its
    sound is that long too, so it really ends up to half a frame before or after `out`, unless it is "exact".
Writes work/<clip>/segments.json: the in/out actually used and each segment's first frame in the edit.
A clip that already has an edit is skipped unless --redo. The originals are only read.
--same-cuts cuts every existing edit again exactly as it was last cut (the in/out and the sound recorded in
segments.json, not edl.json): for an edit whose cuts are approved but whose picture has to be made again, such as
one that check_cuts.py reports at a different frame rate from its clip.
"""
import argparse
import math
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import skillenv  # noqa: E402
import voices  # noqa: E402

COMMON_FPS = [(24000, 1001), (24, 1), (25, 1), (30000, 1001), (30, 1), (50, 1), (60000, 1001), (60, 1), (120, 1)]


def nice_fps(text):
    """avg_frame_rate ("30000/1001", "2997/100", a slightly variable phone rate) -> (num, den) of a standard rate."""
    try:
        n, d = (text.split('/') + ['1'])[:2]
        v = float(n) / float(d)
    except (ValueError, ZeroDivisionError):
        return 30, 1
    if v <= 0:
        return 30, 1
    best = min(COMMON_FPS, key=lambda r: abs(r[0] / r[1] - v))
    return best if abs(best[0] / best[1] - v) / v < 0.01 else (max(1, round(v)), 1)


def real_fps(fp, f, seconds=20):
    """Frames per second as the frames of the first 20 s are actually spaced, or 0 when that cannot be read.
    The header's average can be far off (a clip trimmed on the phone, or with one frame held for a long time,
    reports 8.5 or 27 for footage shot at 30) or slightly off (29.95 for frames that come at exactly 30)."""
    out = subprocess.run([fp, '-v', 'error', '-select_streams', 'v:0', '-read_intervals', f'%+{seconds}',
                          '-show_entries', 'packet=pts_time', '-of', 'csv=p=0', f], **skillenv.TEXT).stdout
    return fps_from_times(out.split())


def fps_from_times(texts):
    """Frame times -> frames per second: one over the average gap between a frame and the next, leaving out the
    odd gaps (a held frame, a dropped one). Fine enough to tell 29.97 from 30."""
    times = []
    for t in texts:
        try:
            times.append(float(t.strip().strip(',')))
        except ValueError:
            pass
    times.sort()
    gaps = sorted(b - a for a, b in zip(times, times[1:]) if b - a > 1e-6)
    if len(gaps) < 10:
        return 0.0
    middle = gaps[len(gaps) // 2]
    usual = [g for g in gaps if abs(g - middle) < 0.2 * middle]
    return len(usual) / sum(usual)


def pick_fps(avg_text, real):
    """The rate to cut at: the standard rate nearest to the pace the frames really come at (`real`), so that the
    edit plays at its clip's own rate. The header's average decides only when the pace could not be measured.
    A wrong rate drops frames: 9 fps from 30 is a slideshow, 29.97 from 30 loses a frame every 33 s."""
    if real <= 0:
        return nice_fps(avg_text)
    best = min(COMMON_FPS, key=lambda r: abs(r[0] / r[1] - real))
    return best if abs(best[0] / best[1] - real) / real < 0.003 else (max(1, round(real)), 1)


def rotation_of(text):
    """The rotation flag in ffprobe's `stream_side_data=rotation` answer, in degrees (0 when there is none).
    A clip can carry several kinds of side data and only the display matrix has a rotation; the others come back
    as empty fields. An iPhone HDR clip answers ",-90": a Dolby Vision record first, then the display matrix.
    Reading only the first field misses the flag, and the edit comes out sideways-sized and squashed."""
    for field in str(text).replace('\n', ',').split(','):
        try:
            return int(float(field))
        except ValueError:
            continue
    return 0


def upright(w, h, turn):
    """Width and height as the clip is shown: swapped when it is stored turned by 90 or 270 degrees."""
    return (h, w) if abs(turn) % 180 == 90 else (w, h)


def shown_size(fp, f):
    """-> (width, height) of a clip or an edit as a player shows it, or None when it cannot be read."""
    out = subprocess.run([fp, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height',
                          '-of', 'csv=p=0', f], **skillenv.TEXT).stdout.strip().split(',')
    rot = subprocess.run([fp, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream_side_data=rotation',
                          '-of', 'csv=p=0', f], **skillenv.TEXT).stdout
    try:
        return upright(int(out[0]), int(out[1]), rotation_of(rot))
    except (ValueError, IndexError):
        return None


def video_info(fp, f):
    """-> (upright width, upright height, (fps num, fps den)). ffmpeg turns a clip with a rotation flag upright
    when decoding, so width and height are swapped for 90 / 270."""
    out = subprocess.run([fp, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height,avg_frame_rate',
                          '-of', 'csv=p=0', f], **skillenv.TEXT).stdout.strip().split(',')
    rot = subprocess.run([fp, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream_side_data=rotation',
                          '-of', 'csv=p=0', f], **skillenv.TEXT).stdout
    w, h = upright(int(out[0]) // 2 * 2, int(out[1]) // 2 * 2, rotation_of(rot))
    return w, h, pick_fps(out[2] if len(out) > 2 else '', real_fps(fp, f))


def seg_plan(s, e, fps, exact):
    """-> (video frames, seconds the segment takes in the edit, audio filter) for the stretch s..e of a clip.
    Normally the sound is as long as the picture: a whole number of frames, the nearest to e - s, so it ends up to
    half a frame before or after e. Exact: the sound stops (and its fade-out ends) at e itself; the picture runs to
    the next whole frame and the rest of that frame is silent. Either way sound and picture are equally long."""
    length = e - s
    if exact:
        n = max(1, math.ceil(length * fps - 0.02))     # an `out` a hair past a frame edge does not cost a whole frame
        d = n / fps
        return n, d, (f'atrim=end={length:.6f},afade=t=in:d=0.02,afade=t=out:st={max(0.0, length - 0.03):.4f}:d=0.03,'
                      f'apad,atrim=end={d:.6f}')
    n = max(1, round(length * fps))
    d = n / fps
    return n, d, f'apad,atrim=end={d:.6f},afade=t=in:d=0.02,afade=t=out:st={max(0.0, d - 0.03):.3f}:d=0.03'


def other_clip(seg, work, isolated, fp, W, H):
    """A segment with "clip": -> (that clip, its sound file or None for its own audio, error text or None)."""
    c = os.path.abspath(skillenv.path_arg(str(seg['clip'])))
    if not os.path.isfile(c):
        return c, None, f"its clip is not there: {c}"
    w2, h2, _ = video_info(fp, c)
    if abs(w2 * H - h2 * W) > 0.01 * h2 * W:
        return c, None, f"its clip is {w2}x{h2}, a different shape from this edit's {W}x{H}"
    if not isolated:
        return c, None, None
    v = skillenv.path_arg(str(seg['voice'])) if seg.get('voice') else None
    if not v:
        w2 = skillenv.work_for_clip(c, work)
        v = os.path.join(w2, 'voice.wav') if w2 else None
    if not v or not os.path.isfile(v):
        return c, None, (f"no isolated voice for {os.path.basename(c)}: run isolate.py and ingest.py on it first "
                         '(or cut this edit with --original-audio)')
    return c, v, None


def same_cuts(rec, fps_now=0.0):
    """segments.json of the last cut -> an edit list that repeats it: every segment exact, ending where its sound
    ended then (a normal segment's sound was a whole number of frames at the rate of that cut).
    When the rate is now a hair different (29.97 then, 30 now) a normal segment keeps its number of frames instead,
    so the pacing stays as it was: its sound ends a thousandth of its length earlier, 2 ms on a 2 s line."""
    fps = rec['fps'][0] / rec['fps'][1]
    if fps_now and abs(fps_now / fps - 1) < 0.005:
        fps = fps_now
    edl = []
    for g in rec['segments']:
        seg = {k: g[k] for k in ('id', 'line', 'clip', 'voice') if k in g}
        was_exact = g.get('exact') or g.get('clip')
        seg.update({'in': g['in'], 'out': g['out'] if was_exact else round(g['in'] + g['frames'] / fps, 4), 'exact': True})
        edl.append(seg)
    return edl


def frames(fp, f):
    out = subprocess.run([fp, '-v', 'error', '-count_packets', '-select_streams', 'v:0', '-show_entries', 'stream=nb_read_packets',
                          '-of', 'csv=p=0', f], **skillenv.TEXT).stdout.strip().split(',')[0]
    return int(out) if out.isdigit() else 0


X264 = ['-c:v', 'libx264', '-crf', '18', '-preset', 'medium']
# the NVIDIA card's encoder at the picture quality of the line above (measured on 4K 60 fps phone footage: SSIM
# 0.991 against 0.990), about 5 times faster there, files about a quarter bigger
NVENC = ['-c:v', 'h264_nvenc', '-preset', 'p6', '-tune', 'hq', '-rc', 'vbr', '-cq', '26', '-b:v', '0',
         '-spatial-aq', '1', '-temporal-aq', '1', '-rc-lookahead', '32', '-bf', '3', '-b_ref_mode', 'middle',
         '-profile:v', 'high']


def nvenc_works(ff):
    """True when this ffmpeg can encode on an NVIDIA card right now (a quarter of a second of test picture)."""
    try:
        r = subprocess.run([ff, '-loglevel', 'error', '-f', 'lavfi', '-i', 'color=s=256x256:r=30:d=0.25', *NVENC,
                            '-pix_fmt', 'yuv420p', '-f', 'null', '-'], timeout=60, **skillenv.TEXT)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


def assemble(work, ff, fp, res, original_audio, same=False, codec=None):
    src = skillenv.read_json(os.path.join(work, 'source.json'))
    edl = skillenv.read_json(os.path.join(work, 'edl.json'))
    last = skillenv.read_json(os.path.join(work, 'segments.json')) if same else None
    if same:
        if not last or not last.get('segments'):
            print(f'FAILED {work}: --same-cuts needs the segments.json of an earlier cut')
            return False
        edl, original_audio = same_cuts(last), original_audio or not last.get('isolated_audio', True)
    if not src or not os.path.isfile(src.get('clip', '')):
        print(f'FAILED {work}: source.json is missing or the original clip is not there (run ingest.py)')
        return False
    if not isinstance(edl, list) or not edl:
        print(f'FAILED {work}: edl.json is empty or not a list of segments')
        return False
    clip, edit = src['clip'], src['edit']
    voice = os.path.join(work, 'voice.wav')
    audio = voice if os.path.isfile(voice) and not original_audio else None
    rec = skillenv.read_json(os.path.join(work, 'voices.json'), {})
    units, dur = voices.units_from(rec), rec.get('dur') or src.get('duration') or 0.0
    W, H, (fn, fd) = video_info(fp, clip)
    if res and min(W, H) > res:
        k = res / min(W, H)
        W, H = round(W * k / 2) * 2, round(H * k / 2) * 2
    fps = fn / fd
    if same:
        edl = same_cuts(last, fps)
    print(f"{os.path.basename(clip)} -> {os.path.basename(edit)}   {W}x{H} {'portrait' if H > W else 'landscape'} {fps:.2f} fps, "
          f"{'isolated voice' if audio else 'original audio'}", flush=True)

    os.makedirs(os.path.dirname(edit), exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        hiss = voices.hiss_envelope(audio or clip, tmp)
        parts, meta, frame = [], [], 0
        for k, seg in enumerate(edl):
            sclip, saudio = clip, audio
            if seg.get('clip'):
                sclip, saudio, err = other_clip(seg, work, bool(audio), fp, W, H)
                if err:
                    print(f"FAILED segment {seg.get('id', k + 1)}: {err}")
                    return False
            exact = bool(seg.get('exact') or seg.get('clip'))
            if exact:
                s, e, notes = float(seg['in']), float(seg['out']), []
            else:
                s, e, notes = voices.clamp(units, float(seg['in']), float(seg['out']), dur or float(seg['out']), hiss)
            for n in notes:
                moved = n.startswith(('start moved', 'end moved'))
                print(f"  {'      ' if moved else 'check:'} {seg.get('id', k + 1)}: {n}", flush=True)
            n, d, af = seg_plan(s, e, fps, exact)
            out = os.path.join(tmp, f'seg_{k:03d}.mov')
            cmd = [ff, '-loglevel', 'error', '-y', '-ss', f'{s:.3f}', '-t', f'{d + 0.5:.3f}', '-i', sclip]
            if audio:
                cmd += ['-ss', f'{s:.3f}', '-t', f'{d + 0.5:.3f}', '-i', saudio or sclip]
            cmd += ['-map', '0:v:0', '-map', '1:a:0' if audio else '0:a:0',
                    # the frame count is cut in the filter, not with -frames:v: that option ends the whole output as
                    # soon as the last frame is written, up to ~0.1 s before the sound is, and every such segment
                    # then pulls the sound of all later ones ahead of the picture
                    '-vf', f'scale={W}:{H}:flags=lanczos,setsar=1,fps={fn}/{fd}:start_time=0,trim=end_frame={n}',
                    # exactly d seconds of sound, so sound and picture stay together across every join; no clicks
                    '-af', af,
                    *(codec or X264), '-pix_fmt', 'yuv420p',
                    '-c:a', 'pcm_s16le', '-ar', '48000', out]
            r = subprocess.run(cmd, **skillenv.TEXT)
            got = frames(fp, out) if r.returncode == 0 else 0
            if not got:
                print(f"FAILED segment {seg.get('id', k + 1)} ({s}-{e}):\n{r.stderr.strip()}")
                return False
            parts.append(out)
            meta.append({**seg, 'in': s, 'out': e, 'asked_in': seg['in'], 'asked_out': seg['out'],
                         'frame': frame, 'frames': got})
            frame += got
        # the list holds bare file names (resolved next to concat.txt), so no drive letters or backslashes end up in it
        concat = os.path.join(tmp, 'concat.txt')
        with open(concat, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(''.join(skillenv.concat_entry(os.path.basename(p)) for p in parts))
        part = os.path.join(tmp, 'edit.mp4')
        r = subprocess.run([ff, '-loglevel', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', concat,
                            '-c:v', 'copy', '-af', 'alimiter=limit=0.89:level=false', '-c:a', 'aac', '-b:a', '192k',
                            '-movflags', '+faststart', part], **skillenv.TEXT)
        if r.returncode or not os.path.getsize(part):
            print(f'FAILED joining {os.path.basename(edit)}:\n{r.stderr.strip()}')
            return False
        total = frames(fp, part)
        os.replace(part, edit)
    skillenv.write_json(os.path.join(work, 'segments.json'),
                        {'edit': edit, 'fps': [fn, fd], 'isolated_audio': bool(audio), 'segments': meta})
    kept = frame / fps
    print(f"  {len(meta)} segments, {int(kept // 60)}:{kept % 60:04.1f} from {int(dur // 60)}:{dur % 60:04.1f}"
          + ('' if total == frame else f'  << FRAME MISMATCH: segments {frame}, file {total}') + f'\n  -> {edit}', flush=True)
    return True


def main():
    skillenv.utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('inputs', nargs='+', help='an Edits folder (every edl.json under it), or edl.json files')
    ap.add_argument('--res', type=int, metavar='P', help='output size, e.g. 1080 for 1080p (default: same as the clip)')
    ap.add_argument('--redo', action='store_true', help='cut again clips that already have an edit')
    ap.add_argument('--gpu', action='store_true',
                    help="encode the picture on the NVIDIA card: about 5 times faster on 4K clips, the same quality, "
                         "files about a quarter bigger")
    ap.add_argument('--same-cuts', action='store_true',
                    help='cut existing edits again with exactly the cuts and sound of their last cut (implies --redo)')
    ap.add_argument('--original-audio', action='store_true', help='keep the original sound even when voice.wav exists')
    a = ap.parse_args()
    works = skillenv.find_work(a.inputs, 'segments.json' if a.same_cuts else 'edl.json')
    if not works:
        raise SystemExit('No finished edits found there (no segments.json).' if a.same_cuts
                         else 'No edl.json found there. Write work/<clip>/edl.json first.')
    ff, fp = skillenv.tool('ffmpeg'), skillenv.tool('ffprobe')
    codec = None
    if a.gpu:
        codec = NVENC if nvenc_works(ff) else None
        print('picture encoded on the NVIDIA card' if codec else
              '--gpu: this ffmpeg cannot encode on an NVIDIA card here; using the normal encoder', flush=True)
    done = failed = skipped = 0
    for w in works:
        src = skillenv.read_json(os.path.join(w, 'source.json'), {})
        named = any(os.path.isfile(skillenv.path_arg(x)) for x in a.inputs)   # an edl.json given by name is always cut
        if not (a.redo or a.same_cuts) and not named and os.path.isfile(src.get('edit', '')):
            skipped += 1
            continue
        if assemble(w, ff, fp, a.res, a.original_audio, a.same_cuts, codec):
            done += 1
        else:
            failed += 1
    print(f'{done} edit(s) written' + (f', {skipped} already there (use --redo to cut them again)' if skipped else '')
          + (f', {failed} FAILED' if failed else ''))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
