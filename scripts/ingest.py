#!/usr/bin/env python3
"""Step 2: transcribe every raw clip of a folder and mark who is speaking, by loudness.

Usage (PY = the skill's Python from .platform.json; it has faster-whisper):
  PY ingest.py <folder or clips ...> [--edits <TOP>/Edits] [--redo] [--model NAME] [--prompt "RDLs, Lana"] [--original-audio]

Searches the folder and its subfolders for clips (any "Edits" folder is skipped). The output mirrors the source
folders: Lana/week8/day1.mov with --edits Lana/Edits goes to Lana/Edits/week8/. Without --edits, an "Edits" folder
beside the folder given is used. Per clip it writes into <Edits>/<same folders>/work/<clip>/ :
  transcript.txt   read this to pick takes: lines with times, loudness and speaker (M = the loud voice on the mic,
                   p = the quiet prompt), a voice map taken from the audio itself, the pauses, and the script
                   as heard with the loud voice muted
  words.json       every word: text, start, end, dB, who
  voices.json      the runs of speech and the loudness that separates the voices (assemble.py and check_cuts.py use it)
  source.json      where the original is and where the edit goes
The originals are only read. A clip that already has a transcript is skipped unless --redo: if footage was
re-uploaded under the same names, use --redo, or new video gets cut with old timings.

When isolate.py ran first, the words come from the isolated voice (work/<clip>/voice.wav); --original-audio takes
them from the original instead. The speakers are labelled from whichever audio, original or isolated, keeps the
two voices further apart in loudness. The script pass (the quiet voice alone) always listens to the original.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import skillenv  # noqa: E402
import voices  # noqa: E402

LINE_GAP = 0.30   # a pause this long between words starts a new line


def probe(fp, f):
    out = subprocess.run([fp, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height,avg_frame_rate',
                          '-show_entries', 'format=duration', '-of', 'json', f], **skillenv.TEXT).stdout
    try:
        j = json.loads(out)
        s = j['streams'][0]
        return s['width'], s['height'], s['avg_frame_rate'], float(j['format']['duration'])
    except (ValueError, KeyError, IndexError):
        return 0, 0, '0/0', 0.0


def lines_from(words):
    """Words joined into lines; a new line at a pause or when the speaker changes."""
    out = []
    for w in words:
        if out and out[-1]['who'] == w['who'] and w['start'] - out[-1]['end'] < LINE_GAP:
            out[-1]['end'] = w['end']
            out[-1]['text'] += ' ' + w['text']
            out[-1]['db'] = max(out[-1]['db'], w['db'])
        else:
            out.append({'who': w['who'], 'start': w['start'], 'end': w['end'], 'text': w['text'], 'db': w['db']})
    return out


def script_pass(ff, model, name, wav, units, tmp, prompt):
    """What the quiet voice says: mute the loud voice, boost what is left and transcribe it in one go. Whisper
    hears quiet speech far better this way, but the times are only approximate."""
    loud = [(s, e) for who, s, e, _ in voices.phrases(units) if who == 'M']
    if not loud:
        return ''
    expr = '+'.join(f'between(t,{s - 0.05:.2f},{e + 0.10:.2f})' for s, e in loud)
    quiet = os.path.join(tmp, 'quiet.wav')
    r = subprocess.run([ff, '-y', '-loglevel', 'error', '-i', wav, '-af',
                        f"volume=enable='{expr}':volume=0,loudnorm=I=-18", '-ar', '16000', '-ac', '1', quiet],
                       **skillenv.TEXT)
    if r.returncode:
        return ''
    segs, _ = skillenv.transcribe_words(model, name, quiet, prompt)
    return ' '.join(t for _, _, t in segs)


def ingest(c, model, name, prompt, ff, fp, original_audio=False):
    clip, work = c['clip'], c['work']
    os.makedirs(work, exist_ok=True)
    w, h, fr, dur = probe(fp, clip)
    voice = os.path.join(work, 'voice.wav')
    isolated = os.path.isfile(voice)
    with tempfile.TemporaryDirectory() as tmp:
        an = {'original': voices.analyse(clip, tmp, 'orig')}
        if isolated:
            an['isolated'] = voices.analyse(voice, tmp, 'iso')
        # label speakers from the audio that keeps the voices further apart
        labels = max(an, key=lambda k: (not an[k]['one_voice'], an[k]['gap']))
        use = an[labels]
        heard = voice if isolated and not original_audio else clip
        wav = voices.to_wav(heard, os.path.join(tmp, 'w.wav'))
        segs, words = skillenv.transcribe_words(model, name, wav, prompt)
        for x in words:
            x['db'] = voices.level(use['db'], x['start'], x['end'])
            x['who'] = voices.label(use['units'], x['start'], x['end'])
        # the script pass always listens to the original: the isolator thins out the quiet voice, and whisper
        # then mishears it more often
        orig = wav if heard == clip else voices.to_wav(clip, os.path.join(tmp, 'o.wav'))
        script = '' if use['one_voice'] else script_pass(ff, model, name, orig, use['units'], tmp, prompt)

    lines = lines_from(words)
    gaps = ', '.join(f"{an[k]['gap']:.1f} dB on the {k} audio" for k in an)
    head = [f'===== {os.path.basename(clip)}   ({int(dur // 60)}:{dur % 60:04.1f}, {w}x{h}, {fr} fps)',
            f'source: {clip}',
            'audio: ' + ('isolated voice (work/voice.wav)' if heard == voice else
                         'original' + (' (voice.wav exists, not used for the words)' if isolated else ' (not isolated)'))
            + f'   whisper: {name}']
    if use['one_voice']:
        head.append(f'voices: only ONE voice found by loudness ({gaps}). Every line is marked M: judge from the words.')
    else:
        head.append(f'voices: the loud voice is {gaps} above the quiet one; labels from the {labels} audio'
                    + ('' if use['gap'] >= 6 else '   << CLOSE: under 6 dB, check M/p against the words'))
    body = ['', '-- lines   M = loud voice on the mic, p = quiet prompt. Times are whisper word times (can be off '
            'by a few tenths where the voices alternate quickly).']
    body += [f"[{l['start']:7.2f}-{l['end']:7.2f}] {l['who']} {l['db']:5.1f}dB  {l['text']}" for l in lines]
    body += ['', '-- voice map   from the audio itself, more exact than the word times: who, start-end, peak dB']
    body.append('  '.join(f'{who} {s:.2f}-{e:.2f} ({lvl:.0f})' for who, s, e, lvl in voices.phrases(use['units'])))
    body += ['', '-- pauses   every stretch of 0.35 s or more without speech (start-end): where a cut can go',
             '  '.join(f'{a:.2f}-{b:.2f}' for a, b in voices.pauses(use['units']))]
    if script:
        body += ['', '-- script   the quiet voice with the loud voice muted. Use it for the WORDING of the script; '
                 'its times are not reliable.', script]
    body += ['', '-- words', ' '.join(f"{x['text']}@{x['start']:.2f}{'' if x['who'] == 'M' else '(p)'}" for x in words)]
    with open(os.path.join(work, 'transcript.txt'), 'w', encoding='utf-8') as fh:   # utf-8: whisper emits curly quotes
        fh.write('\n'.join(head + body) + '\n')
    skillenv.write_json(os.path.join(work, 'words.json'), words)
    skillenv.write_json(os.path.join(work, 'voices.json'), voices.summary(use, labels))
    skillenv.write_json(os.path.join(work, 'source.json'),
                        {'clip': clip, 'edit': c['edit'], 'isolated': isolated, 'labels': labels, 'duration': round(dur, 3),
                         'whisper': name})

    n_m = sum(1 for l in lines if l['who'] == 'M')
    note = ''
    if len(words) < 4:
        note = '   << NEARLY EMPTY: hardly any speech'
    elif use['one_voice']:
        note = '   << one voice only'
    elif use['gap'] < 6:
        note = '   << voices close in loudness'
    print(f"{os.path.basename(clip)}: {dur:.0f}s, {len(lines)} lines ({n_m} M, {len(lines) - n_m} p), "
          f"loud voice +{use['gap']:.1f} dB ({labels}{', isolated audio' if isolated else ''}){note}", flush=True)


def main():
    skillenv.utf8_stdio()
    skillenv.boot_cuda()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('inputs', nargs='+', help='a folder of raw clips (subfolders included), or clips')
    ap.add_argument('--edits', help='the Edits folder (default: "Edits" beside the folder given)')
    ap.add_argument('--redo', action='store_true', help='transcribe clips that already have a transcript')
    ap.add_argument('--model', help='whisper model, instead of the one setup.py chose for this machine')
    ap.add_argument('--original-audio', action='store_true',
                    help='take the words from the original audio even when an isolated voice.wav exists')
    ap.add_argument('--prompt', help='names and terms whisper should know, e.g. "RDLs, hip thrusts, Lana"')
    a = ap.parse_args()
    root, clips = skillenv.find_clips(a.inputs, a.edits)
    if not clips:
        raise SystemExit('No video clips found there.')
    todo = [c for c in clips if a.redo or not os.path.isfile(os.path.join(c['work'], 'transcript.txt'))]
    print(f'{len(clips)} clip(s), {len(todo)} to transcribe -> {root}', flush=True)
    if not todo:
        return
    model, name, device = skillenv.load_whisper(a.model)
    print(f'whisper: {name} on {device}', flush=True)
    ff, fp = skillenv.tool('ffmpeg'), skillenv.tool('ffprobe')
    for c in todo:
        try:
            ingest(c, model, name, a.prompt, ff, fp, a.original_audio)
        except SystemExit as e:   # one unreadable clip must not stop the folder
            print(f"FAILED {c['clip']}: {e}", flush=True)
    print(f'transcripts are in {root} (work/<clip>/transcript.txt in each folder)')


if __name__ == '__main__':
    main()
