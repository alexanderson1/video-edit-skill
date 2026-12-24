#!/usr/bin/env python3
"""Tests for the loudness logic and the Edits/ layout. Standard library only, no ffmpeg:
    python3 -m unittest discover tests

The audio is synthetic (tone bursts at two levels), so these prove the arithmetic, not how real gym footage sounds.
"""
import math
import os
import struct
import sys
import tempfile
import unittest
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
import skillenv  # noqa: E402
import voices  # noqa: E402

SR = 16000
# (start, end, amplitude): the quiet prompt says a line, the loud voice repeats it. Twice.
SCRIPT = [(1.0, 2.5, 0.03), (3.2, 5.0, 0.30), (6.0, 7.2, 0.03), (8.0, 9.6, 0.30)]


def tone_wav(path, bursts, seconds=11.0, noise=0.0005):
    n = int(seconds * SR)
    amp = [noise] * n
    for s, e, a in bursts:
        for i in range(int(s * SR), int(e * SR)):
            amp[i] = a
    data = b''.join(struct.pack('<h', int(32767 * amp[i] * math.sin(2 * math.pi * 440 * i / SR))) for i in range(n))
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data)


def analysed(bursts):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 't.wav')
        tone_wav(p, bursts)
        db = voices.envelope(p)
    units = voices.speech_units(db)
    thr, gap = voices.voice_threshold(units, db)
    voices.mark_near(units, thr if gap >= voices.ONE_VOICE_DB else None)
    return db, units, thr, gap


class TwoVoices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, cls.units, cls.thr, cls.gap = analysed(SCRIPT)

    def test_four_runs_of_speech_at_the_right_times(self):
        self.assertEqual(len(self.units), 4)
        for u, (s, e, _) in zip(self.units, SCRIPT):
            self.assertAlmostEqual(u['s'], s, delta=0.05)
            self.assertAlmostEqual(u['e'], e, delta=0.05)

    def test_gap_is_the_20_db_between_the_levels(self):
        self.assertAlmostEqual(self.gap, 20.0, delta=1.0)

    def test_loud_is_near_quiet_is_not(self):
        self.assertEqual([u['near'] for u in self.units], [False, True, False, True])
        self.assertEqual([p[0] for p in voices.phrases(self.units)], ['p', 'M', 'p', 'M'])

    def test_words_are_labelled_by_where_they_fall(self):
        self.assertEqual(voices.label(self.units, 3.4, 3.9), 'M')
        self.assertEqual(voices.label(self.units, 1.2, 1.8), 'p')
        self.assertEqual(voices.label(self.units, 5.2, 5.4), 'M')   # in the pause right after the loud voice
        self.assertLess(voices.level(self.db, 1.2, 1.8), voices.level(self.db, 3.4, 3.9) - 15)

    def test_clamp_moves_a_start_out_of_the_prompt(self):
        s, e, notes = voices.clamp(self.units, 2.2, 5.1, 11.0)
        self.assertAlmostEqual(s, 2.53, delta=0.05)   # just after the prompt ends at 2.5
        self.assertLessEqual(s, 3.2)                  # never past the loud voice's first sound
        self.assertEqual(e, 5.1)
        self.assertTrue(any('start moved' in n for n in notes))

    def test_clamp_moves_an_end_back_before_the_next_prompt(self):
        s, e, notes = voices.clamp(self.units, 3.1, 6.4, 11.0)
        self.assertEqual(s, 3.1)
        self.assertAlmostEqual(e, 5.97, delta=0.05)
        self.assertGreaterEqual(e, 5.0)
        self.assertTrue(any('end moved' in n for n in notes))

    def test_clamp_leaves_a_clean_segment_alone(self):
        self.assertEqual(voices.clamp(self.units, 3.1, 5.2, 11.0), (3.1, 5.2, []))

    def test_clamp_reports_a_prompt_swallowed_whole(self):
        _, _, notes = voices.clamp(self.units, 3.1, 9.7, 11.0)
        self.assertTrue(any('quiet voice inside' in n for n in notes))

    def test_clamp_reports_a_segment_with_only_the_prompt(self):
        self.assertEqual(voices.clamp(self.units, 1.0, 2.5, 11.0)[2], ['no loud-voice speech in this segment'])

    def test_summary_round_trips(self):
        rec = voices.summary({'units': self.units, 'thr': self.thr, 'gap': self.gap, 'dur': 11.0, 'one_voice': False}, 'original')
        self.assertEqual(voices.units_from(rec), self.units)


class Details(unittest.TestCase):
    def test_trailing_off_still_counts_as_the_loud_voice(self):
        # the loud voice drops by 8 dB for its last half second, with no pause
        _, units, _, _ = analysed([(1.0, 2.5, 0.03), (3.2, 4.5, 0.30), (4.62, 5.1, 0.12), (6.0, 7.2, 0.03), (8.0, 9.6, 0.30)])
        tail = [u for u in units if abs(u['s'] - 4.62) < 0.06]
        self.assertTrue(tail and tail[0]['near'])

    def test_one_speaker_is_not_split_into_two(self):
        _, units, _, gap = analysed([(1.0, 2.5, 0.30), (3.2, 5.0, 0.27), (6.0, 7.2, 0.30)])
        self.assertLess(gap, voices.ONE_VOICE_DB)
        self.assertTrue(all(u['near'] for u in units))

    def test_hiss_makes_the_end_wait(self):
        units = [{'s': 1.0, 'e': 2.0, 'lvl': -12.0, 'near': True}]
        hiss = [-80.0] * 400
        for i in range(195, 222):   # an "s" that carries on to 2.22, past the speech band's end at 2.0
            hiss[i] = -40.0
        s, e, notes = voices.clamp(units, 0.95, 2.02, 4.0, hiss)
        self.assertAlmostEqual(e, 2.26, delta=0.03)
        self.assertTrue(any('dying away' in n for n in notes))

    def test_end_mid_sound_is_flagged(self):
        units = [{'s': 1.0, 'e': 3.0, 'lvl': -12.0, 'near': True}]
        hiss = [-80.0] * 100 + [-40.0] * 200 + [-80.0] * 100
        _, _, notes = voices.clamp(units, 0.95, 2.0, 4.0, hiss)   # cut in the middle of the run of speech
        self.assertTrue(any('mid-sound' in n for n in notes))


class Layout(unittest.TestCase):
    """Edits/ mirrors the source folders, and nothing in an Edits folder is ever taken for a raw clip."""

    def tree(self, d, files):
        for f in files:
            p = os.path.join(d, *f.split('/'))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, 'wb').close()

    def test_week_folder_goes_to_edits_beside_it(self):
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            self.tree(d, ['Lana/week8/day1.mov', 'Lana/week8/day2.MOV', 'Lana/week8/._day1.mov', 'Lana/week8/notes.txt'])
            root, clips = skillenv.find_clips([os.path.join(d, 'Lana', 'week8')])
            self.assertEqual(root, os.path.join(d, 'Lana', 'Edits'))
            self.assertEqual([os.path.basename(c['clip']) for c in clips], ['day1.mov', 'day2.MOV'])
            self.assertEqual(clips[0]['out_dir'], os.path.join(d, 'Lana', 'Edits', 'week8'))
            self.assertEqual(clips[0]['work'], os.path.join(d, 'Lana', 'Edits', 'week8', 'work', 'day1'))
            self.assertEqual(clips[0]['edit'], os.path.join(d, 'Lana', 'Edits', 'week8', 'day1 - Edit.mp4'))

    def test_subfolders_keep_their_structure(self):
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            self.tree(d, ['Lana/block1/week1/a.mp4', 'Lana/block1/week2/b.mp4', 'Lana/block1/top.mov'])
            edits = os.path.join(d, 'Lana', 'Edits')
            _, clips = skillenv.find_clips([os.path.join(d, 'Lana', 'block1')], edits)
            self.assertEqual(sorted(os.path.relpath(c['edit'], edits) for c in clips),
                             [os.path.join('block1', 'top - Edit.mp4'), os.path.join('block1', 'week1', 'a - Edit.mp4'),
                              os.path.join('block1', 'week2', 'b - Edit.mp4')])

    def test_edits_folders_and_finished_edits_are_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            self.tree(d, ['Lana/week1/a.mov', 'Lana/Edits/week1/a - Edit.mp4', 'Lana/Final Edits/a.mp4',
                          'Lana/week1/a - Edit.mp4', 'Lana/week1/Edits/x.mov'])
            _, clips = skillenv.find_clips([os.path.join(d, 'Lana')], os.path.join(d, 'Lana', 'Edits'))
            self.assertEqual([os.path.relpath(c['clip'], d) for c in clips], [os.path.join('Lana', 'week1', 'a.mov')])

    def test_single_clip_and_clip_outside_the_tree(self):
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            self.tree(d, ['Lana/week8/day1.mov', 'elsewhere/x/day9.mov'])
            root, clips = skillenv.find_clips([os.path.join(d, 'Lana', 'week8', 'day1.mov')])
            self.assertEqual(clips[0]['edit'], os.path.join(d, 'Lana', 'Edits', 'week8', 'day1 - Edit.mp4'))
            _, clips = skillenv.find_clips([os.path.join(d, 'elsewhere', 'x', 'day9.mov')], os.path.join(d, 'Lana', 'Edits'))
            self.assertEqual(clips[0]['out_dir'], os.path.join(d, 'Lana', 'Edits', 'x'))

    def test_same_name_two_extensions_do_not_collide(self):
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            self.tree(d, ['w/day1.mov', 'w/day1.mp4'])
            _, clips = skillenv.find_clips([os.path.join(d, 'w')])
            self.assertEqual(len({c['work'] for c in clips}), 2)
            self.assertEqual(len({c['edit'] for c in clips}), 2)

    def test_fps_snaps_to_standard_rates(self):
        import assemble
        self.assertEqual(assemble.nice_fps('30000/1001'), (30000, 1001))
        self.assertEqual(assemble.nice_fps('2997/100'), (30000, 1001))
        self.assertEqual(assemble.nice_fps('30/1'), (30, 1))
        self.assertEqual(assemble.nice_fps('359640/6001'), (60000, 1001))   # a phone's slightly variable 59.93
        self.assertEqual(assemble.nice_fps('0/0'), (30, 1))
        self.assertEqual(assemble.nice_fps('15/1'), (15, 1))


class PictureShape(unittest.TestCase):
    """A portrait clip must come out portrait. iPhone clips are stored sideways with a rotation flag."""

    def test_rotation_flag_behind_other_side_data(self):
        import assemble
        self.assertEqual(assemble.rotation_of('-90'), -90)              # a plain iPhone clip
        self.assertEqual(assemble.rotation_of(',-90\n'), -90)           # HDR: a Dolby Vision record comes first
        self.assertEqual(assemble.rotation_of('\n-90\n\n'), -90)        # one side data entry per line
        self.assertEqual(assemble.rotation_of(',,90,'), 90)
        self.assertEqual(assemble.rotation_of('180'), 180)
        self.assertEqual(assemble.rotation_of(''), 0)                   # no flag at all
        self.assertEqual(assemble.rotation_of(',\n'), 0)

    def test_upright_size(self):
        import assemble
        self.assertEqual(assemble.upright(1920, 1080, -90), (1080, 1920))
        self.assertEqual(assemble.upright(1920, 1080, 270), (1080, 1920))
        self.assertEqual(assemble.upright(1920, 1080, 180), (1920, 1080))
        self.assertEqual(assemble.upright(1920, 1080, 0), (1920, 1080))

    def test_an_edit_of_another_shape_is_flagged(self):
        import check_cuts
        self.assertTrue(check_cuts.shape_differs((1920, 1080), (1080, 1920)))    # portrait clip, landscape edit
        self.assertTrue(check_cuts.shape_differs((1080, 1080), (1080, 1920)))
        self.assertFalse(check_cuts.shape_differs((1080, 1920), (1080, 1920)))
        self.assertFalse(check_cuts.shape_differs((608, 1080), (1080, 1920)))    # --res: smaller, same shape
        self.assertFalse(check_cuts.shape_differs((1920, 1080), (3840, 2160)))
        self.assertFalse(check_cuts.shape_differs((0, 0), (1080, 1920)))         # unreadable: nothing to say


if __name__ == '__main__':
    unittest.main(verbosity=1)
