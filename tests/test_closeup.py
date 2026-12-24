#!/usr/bin/env python3
"""Tests for the close-up helpers, the hiss-only filter, exact cuts and the old-edit matcher. No ffmpeg:
    PY -m unittest discover tests        (PY = the skill's Python; these need numpy and are skipped without it)

The sound is synthetic (tones and noise), so these prove the arithmetic, not how a real voice behaves.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))

try:
    import numpy as np
except ImportError:          # the system Python may not have it; the skill's venv does
    np = None

import assemble  # noqa: E402
import closeup  # noqa: E402
import match_edit  # noqa: E402

SR = 16000


def tone(hz, seconds, amp=0.2):
    t = np.arange(int(seconds * SR)) / SR
    return amp * np.sin(2 * np.pi * hz * t)


@unittest.skipIf(np is None, 'numpy is not installed')
class CloseUp(unittest.TestCase):
    def test_pitch_of_a_voice_and_of_noise(self):
        x = tone(150, 1.0)
        self.assertAlmostEqual(closeup.pitch_at(x, SR, SR // 2), 150, delta=3)
        self.assertAlmostEqual(closeup.pitch_at(tone(240, 1.0), SR, SR // 2), 240, delta=5)
        noise = np.random.default_rng(1).normal(0, 0.1, SR)
        self.assertEqual(closeup.pitch_at(noise, SR, SR // 2), 0.0)

    def test_rows_put_voicing_low_and_hiss_high(self):
        x = np.concatenate([tone(150, 0.5), tone(5000, 0.5)])
        r = closeup.rows(x, SR, 0.2, 0.8)
        self.assertAlmostEqual(r[1][0] - r[0][0], 0.01, places=6)
        voiced, hiss = r[0], r[-1]
        self.assertGreater(voiced[1], voiced[3] + 30)      # low band far above the high band
        self.assertGreater(hiss[3], hiss[1] + 30)
        self.assertAlmostEqual(voiced[4], 150, delta=3)

    def test_rows_stop_at_the_ends_of_the_sound(self):
        self.assertEqual(closeup.rows(tone(150, 0.1), SR, 0.5, 0.6), [])

    def test_hiss_only_removes_the_voice_under_the_hiss_and_nothing_else(self):
        x = tone(150, 2.0) + tone(5000, 2.0, 0.05)
        y = closeup.hiss_only(x, SR, [(1.0, 1.2)])
        self.assertTrue(np.array_equal(y[:int(0.99 * SR)], x[:int(0.99 * SR)]))
        self.assertTrue(np.array_equal(y[int(1.21 * SR):], x[int(1.21 * SR):]))
        before, after = closeup.rows(x, SR, 1.1, 1.1)[0], closeup.rows(y, SR, 1.1, 1.1)[0]
        self.assertLess(after[1], before[1] - 40)           # the 150 Hz voice is gone
        self.assertAlmostEqual(after[3], before[3], delta=1)  # the hiss is as it was
        self.assertLess(float(np.abs(np.diff(y)).max()), 0.2)   # no click at the edges

    def test_hiss_only_ignores_a_span_too_short_to_fade(self):
        x = tone(150, 1.0)
        self.assertTrue(np.array_equal(closeup.hiss_only(x, SR, [(0.5, 0.505)]), x))


class ExactCuts(unittest.TestCase):
    def test_a_normal_segment_is_a_whole_number_of_frames_of_sound(self):
        n, d, af = assemble.seg_plan(10.0, 11.49, 30.0, False)
        self.assertEqual(n, 45)
        self.assertAlmostEqual(d, 1.5)
        self.assertIn('atrim=end=1.500000', af)

    def test_an_exact_segment_stops_the_sound_at_out_and_pads_the_picture(self):
        n, d, af = assemble.seg_plan(10.0, 11.49, 30.0, True)
        self.assertEqual(n, 45)                              # the next whole frame after 1.49 s
        self.assertTrue(af.startswith('atrim=end=1.490000,'))
        self.assertIn('afade=t=out:st=1.4600:d=0.03', af)      # the fade ends at `out`, not at the frame edge
        self.assertTrue(af.endswith('apad,atrim=end=1.500000'))

    def test_an_exact_segment_never_ends_before_out(self):
        for out in (11.0, 11.001, 11.017, 11.033, 11.034, 11.05):
            n, d, _ = assemble.seg_plan(10.0, out, 30.0, True)
            self.assertGreaterEqual(d + 1e-3, out - 10.0)
            self.assertLess(d - (out - 10.0), 1 / 30.0 + 1e-3)

    def test_a_tiny_segment_still_has_a_frame(self):
        self.assertEqual(assemble.seg_plan(5.0, 5.001, 30.0, True)[0], 1)
        self.assertEqual(assemble.seg_plan(5.0, 5.001, 30.0, False)[0], 1)


class RealFrameRate(unittest.TestCase):
    def times(self, fps, seconds=20, held=None):
        t = [i / fps for i in range(int(seconds * fps))]
        return [f'{x:.6f}' for x in t] + ([f'{held:.6f}'] if held else [])

    def test_the_pace_of_the_frames_not_the_header_average(self):
        # shot at 30, but the header says 8.54 (one frame held for minutes) or 27.05 (trimmed on the phone)
        real = assemble.fps_from_times(self.times(30, held=358.0))
        self.assertAlmostEqual(real, 30.0, delta=0.05)
        self.assertEqual(assemble.pick_fps('52440/6143', real), (30, 1))
        self.assertEqual(assemble.pick_fps('2705/100', real), (30, 1))
        self.assertEqual(assemble.pick_fps('24/1', real), (30, 1))      # a header that is a standard rate, and wrong

    def test_a_header_that_is_right_is_kept(self):
        self.assertEqual(assemble.pick_fps('30000/1001', assemble.fps_from_times(self.times(29.97))), (30000, 1001))
        self.assertEqual(assemble.pick_fps('2995/100', assemble.fps_from_times(self.times(30))), (30, 1))   # header a hair off
        self.assertEqual(assemble.pick_fps('30/1', assemble.fps_from_times(self.times(29.97))), (30000, 1001))
        self.assertEqual(assemble.pick_fps('5996/100', 59.935), (60000, 1001))     # an iPhone's 60
        self.assertEqual(assemble.pick_fps('24/1', 23.99), (24, 1))
        self.assertEqual(assemble.pick_fps('30/1', 28.4), (28, 1))                 # truly non-standard: nearest whole rate
        self.assertEqual(assemble.pick_fps('24000/1001', assemble.fps_from_times(self.times(23.976))), (24000, 1001))
        self.assertEqual(assemble.pick_fps('60/1', 60.0), (60, 1))

    def test_frames_out_of_order_and_unreadable_lines(self):
        t = self.times(30, seconds=2)
        mixed = t[1::2] + t[0::2] + ['N/A', '']          # packets come in decode order, not display order
        self.assertAlmostEqual(assemble.fps_from_times(mixed), 30.0, delta=0.05)

    def test_without_readable_times_the_header_decides(self):
        self.assertEqual(assemble.fps_from_times(['N/A'] * 50), 0.0)
        self.assertEqual(assemble.pick_fps('30/1', 0.0), (30, 1))
        self.assertEqual(assemble.pick_fps('2705/100', 0.0), (27, 1))


class SameCuts(unittest.TestCase):
    LAST = {'fps': [27, 1], 'isolated_audio': True, 'segments': [
        {'id': 's1', 'in': 3.56, 'out': 5.36, 'asked_in': 3.5, 'asked_out': 5.3, 'line': 'Full body today.', 'frame': 0, 'frames': 49},
        {'id': 's2', 'in': 7.93, 'out': 9.444, 'exact': True, 'line': 'RPE six.', 'frame': 49, 'frames': 41},
        {'id': 's3', 'in': 19.8, 'out': 23.07, 'clip': '/raw/day_3_part2.mov', 'line': 'Part two.', 'frame': 90, 'frames': 89}]}

    def test_every_segment_ends_where_its_sound_ended(self):
        edl = assemble.same_cuts(self.LAST)
        self.assertEqual([g['id'] for g in edl], ['s1', 's2', 's3'])
        self.assertTrue(all(g['exact'] for g in edl))
        self.assertAlmostEqual(edl[0]['out'], 3.56 + 49 / 27, places=3)    # a normal segment: whole frames of the old rate
        self.assertEqual(edl[1]['out'], 9.444)                              # an exact one: as written
        self.assertEqual((edl[2]['out'], edl[2]['clip']), (23.07, '/raw/day_3_part2.mov'))
        self.assertEqual(edl[0]['line'], 'Full body today.')

    def test_the_sound_is_as_long_at_the_new_rate(self):
        for g in assemble.same_cuts(self.LAST):
            n, d, af = assemble.seg_plan(g['in'], g['out'], 30.0, True)
            self.assertIn(f"atrim=end={g['out'] - g['in']:.6f}", af)
            self.assertLess(abs(d - (g['out'] - g['in'])), 1 / 30 + 1e-3)

    def test_a_hair_of_a_rate_change_keeps_the_frame_counts(self):
        last = dict(self.LAST, fps=[30000, 1001])
        edl = assemble.same_cuts(last, 30.0)
        n = [assemble.seg_plan(g['in'], g['out'], 30.0, True)[0] for g in edl]
        self.assertEqual(n[0], 49)                                   # 29.97 -> 30: the same 49 frames, no added pause
        self.assertAlmostEqual(edl[0]['out'], 3.56 + 49 / 30, places=3)
        self.assertEqual(edl[1]['out'], 9.444)                       # an exact segment still ends where it was told to
        far = assemble.same_cuts(self.LAST, 30.0)                    # 27 -> 30: the sound keeps its full length
        self.assertAlmostEqual(far[0]['out'], 3.56 + 49 / 27, places=3)

    def test_cutting_the_same_cuts_twice_changes_nothing(self):
        once = assemble.same_cuts(self.LAST)
        again = {'fps': [30, 1], 'segments': [dict(g, frame=0, frames=assemble.seg_plan(g['in'], g['out'], 30.0, True)[0])
                                               for g in once]}
        self.assertEqual(assemble.same_cuts(again), once)


class Encoders(unittest.TestCase):
    def test_both_encoders_are_h264_and_take_a_quality_not_a_bitrate(self):
        self.assertEqual(assemble.X264[:2], ['-c:v', 'libx264'])
        self.assertIn('-crf', assemble.X264)
        self.assertEqual(assemble.NVENC[:2], ['-c:v', 'h264_nvenc'])
        self.assertEqual(assemble.NVENC[assemble.NVENC.index('-b:v') + 1], '0')      # quality mode: no bitrate target
        self.assertIn('-cq', assemble.NVENC)

    def test_a_machine_without_the_card_or_ffmpeg_says_no(self):
        self.assertFalse(assemble.nvenc_works('/no/such/ffmpeg'))


class EditRateIsTheClipRate(unittest.TestCase):
    def test_what_counts_as_a_different_rate(self):
        import check_cuts
        self.assertTrue(check_cuts.rate_differs(9.0, 30.0))
        self.assertTrue(check_cuts.rate_differs(27.0, 30.0))
        self.assertTrue(check_cuts.rate_differs(29.0, 30.0))
        self.assertTrue(check_cuts.rate_differs(29.97, 30.0))       # a frame lost every 33 s
        self.assertTrue(check_cuts.rate_differs(23.976, 24.0))
        self.assertFalse(check_cuts.rate_differs(30.0, 30.0))
        self.assertFalse(check_cuts.rate_differs(59.9401, 59.935))  # a phone's 60 against 60000/1001
        self.assertFalse(check_cuts.rate_differs(24.0, 23.99))
        self.assertFalse(check_cuts.rate_differs(30.0, 0.0))      # the clip could not be read: nothing to compare


@unittest.skipIf(np is None, 'numpy is not installed')
class MatchOldEdit(unittest.TestCase):
    def clip(self):
        """30 s of 'speech': bursts of noise with pauses between them, different everywhere."""
        rng = np.random.default_rng(7)
        x = np.zeros(30 * match_edit.RATE)
        for s in range(1, 29, 2):
            a, b = int(s * match_edit.RATE), int((s + 1.4) * match_edit.RATE)
            x[a:b] = rng.normal(0, 0.2, b - a)
        return x

    def test_finds_the_takes_and_their_order(self):
        s = self.clip()
        R = match_edit.RATE
        e = np.concatenate([s[int(4.9 * R):int(8.5 * R)], s[int(12.9 * R):int(16.5 * R)]]) * 0.7   # quieter, as an edit can be
        segs, dur = match_edit.match(e, s)
        self.assertAlmostEqual(dur, 7.2, places=2)
        self.assertEqual(len(segs), 2)
        self.assertAlmostEqual(segs[0]['src'][0], 4.9, delta=0.02)
        self.assertAlmostEqual(segs[1]['src'][1], 16.5, delta=0.02)
        # the cut fell in silence on both sides: it is placed inside that silence, and reported as unsure
        self.assertTrue(8.4 <= segs[0]['src'][1] <= 9.0)
        self.assertTrue(12.4 <= segs[1]['src'][0] <= 13.0)
        self.assertGreater(segs[0]['unsure'], 0.05)
        self.assertAlmostEqual(sum(g['edit'][1] - g['edit'][0] for g in segs), dur, places=2)

    def test_a_line_moved_to_the_end_comes_back_in_edit_order(self):
        s = self.clip()
        R = match_edit.RATE
        e = np.concatenate([s[int(12.9 * R):int(16.5 * R)], s[int(4.9 * R):int(8.5 * R)]])
        segs, _ = match_edit.match(e, s)
        self.assertEqual(len(segs), 2)
        self.assertGreater(segs[0]['src'][0], segs[1]['src'][0])

    def test_sound_that_is_not_in_the_clip_is_not_matched(self):
        s = self.clip()
        other = np.random.default_rng(99).normal(0, 0.2, 5 * match_edit.RATE)
        segs, dur = match_edit.match(other, s)
        self.assertLess(sum(g['edit'][1] - g['edit'][0] for g in segs), 0.5 * dur)

    def test_picks_the_old_edit_in_the_folder_of_the_same_name(self):
        found = {'day_1 - edit': ['/old/week_1/day_1 - Edit.mp4', '/old/week_2/day_1 - Edit.mp4'],
                 'overview - edit': ['/old/week_1/overview - Edit.mp4']}
        self.assertEqual(match_edit.pick(found, '/raw/week_2/day_1.mov'), '/old/week_2/day_1 - Edit.mp4')
        self.assertEqual(match_edit.pick(found, '/raw/anything/overview.mov'), '/old/week_1/overview - Edit.mp4')
        self.assertIsNone(match_edit.pick(found, '/raw/week_9/day_1.mov'))      # two candidates, neither in week_9
        self.assertIsNone(match_edit.pick(found, '/raw/week_1/day_5.mov'))


if __name__ == '__main__':
    unittest.main()
