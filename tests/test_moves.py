#!/usr/bin/env python3
"""Tests for the movement-tutorial trim (moves.py, frames.py). No ffmpeg:
    PY -m unittest discover tests        (PY = the skill's Python; these need numpy and are skipped without it)

The clips are synthetic: a bright block on a textured wall that walks in, does "reps" (its top half goes down and
comes back), and walks out. They prove the arithmetic, not how a real gym clip behaves.
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))

try:
    import numpy as np
except ImportError:          # the system Python may not have it; the skill's venv does
    np = None

import frames  # noqa: E402
import moves  # noqa: E402
import skillenv  # noqa: E402

W, H, FPS = 144, 256, moves.FPS


def wall():
    rng = np.random.default_rng(3)
    g = np.linspace(40, 90, H)[:, None] + np.zeros((H, W)) + rng.normal(0, 2, (H, W))
    return np.clip(g, 0, 255)


def picture(x, depth, size=1.0, wide=40):
    """The block standing at column x, its top `depth` pixels lower than when it stands tall."""
    img = wall()
    w, h = int(wide * size), int(120 * size)
    top = 110 + int(depth)
    x0, x1 = int(max(0, x)), int(min(W, x + w))
    if x1 > x0:
        img[top:110 + h, x0:x1] = 230
    return np.repeat(img[:, :, None], 3, axis=2).astype(np.uint8)


def clip(walk_in=3.0, wait=1.0, reps=5, rep=2.0, pause=0.6, hold=1.0, walk_out=2.0, depth=70, size=1.0, stand=52,
         wide=40):
    """-> (pictures, second the first rep starts, second the last rep ends)."""
    pics = []
    for k in range(int(walk_in * FPS)):
        pics.append(picture(-40 + (stand + 40) * (k + 1) / (walk_in * FPS), 0, size, wide))
    pics += [picture(stand, 0, size, wide)] * int(wait * FPS)
    first = len(pics) / FPS
    for r in range(reps):
        for k in range(1, int(rep * FPS) + 1):
            pics.append(picture(stand, depth * 0.5 * (1 - np.cos(2 * np.pi * k / (rep * FPS))), size, wide))
        if r < reps - 1:
            pics += [picture(stand, 0, size, wide)] * int(pause * FPS)
    last = len(pics) / FPS
    pics += [picture(stand, 0, size, wide)] * int(hold * FPS)
    for k in range(int(walk_out * FPS)):
        pics.append(picture(stand + (W - stand) * (k + 1) / (walk_out * FPS), 0, size, wide))
    return np.stack(pics), first, last


def measure(pics):
    sm = moves.small(pics)
    return sm, moves.movement(sm), moves.nearest(sm)


@unittest.skipIf(np is None, 'numpy is not installed')
class Measuring(unittest.TestCase):
    def test_still_pictures_do_not_move(self):
        pics = np.stack([picture(50, 0)] * 30)
        sm, moved, near = measure(pics)
        self.assertEqual(float(moved.max()), 0.0)
        self.assertEqual(float(near.max()), 0.0)          # every pose comes back: the picture never changes
        self.assertEqual(moves.stretches(moved), [])

    def test_stretches_start_high_and_reach_out_low(self):
        moved = np.array([0, 0, 0.5, 1.2, 4, 6, 1.5, 0.4, 0, 0, 0, 3, 0, 0], dtype=float)
        self.assertEqual(moves.stretches(moved), [(3, 7), (11, 12)])
        self.assertEqual(moves.stretches(moved, start=1.0, low=0.3), [(2, 8), (11, 12)])
        joined = np.array([0, 3, 3, 0.2, 0.2, 3, 3, 0], dtype=float)           # two pictures apart: one stretch
        self.assertEqual(moves.stretches(joined), [(1, 7)])

    def test_levels_come_down_for_a_clip_where_little_moves(self):
        big = np.array([0.2] * 30 + [15.0] * 30)
        self.assertEqual(moves.levels(big), (moves.START, moves.LOW))
        small_start, small_low = moves.levels(np.array([0.2] * 30 + [3.0] * 30))
        self.assertLess(small_start, 1.0)
        self.assertLess(small_low, moves.LOW)
        self.assertGreaterEqual(small_low, 0.3)

    def test_a_pause_inside_a_stretch_splits_it(self):
        moved = np.array([0, 2, 8, 12, 8, 1.2, 8, 12, 8, 2, 0], dtype=float)
        parts = moves.split_at_pauses(moved, 1, 10)
        self.assertEqual(len(parts), 2)
        self.assertLess(parts[0][1], parts[1][0] + 1)
        self.assertEqual(moves.split_at_pauses(np.array([0, 5, 8, 12, 9, 7, 10, 12, 8, 2, 0], dtype=float), 1, 10),
                         [(1, 10)])                         # a shallow dip is not a pause


    def test_a_change_of_kind_inside_a_piece_splits_it(self):
        back = np.array([True] * 16 + [False] * 14)
        self.assertEqual(moves.split_at_change(back, 0, 30), [(0, 16, True), (16, 30, False)])
        blip = np.array([True] * 10 + [False] * 2 + [True] * 10)                   # two pictures: not a change
        self.assertEqual(moves.split_at_change(blip, 0, 22), [(0, 22, True)])
        self.assertEqual(moves.split_at_change(np.array([False] * 9), 2, 9), [(2, 9, False)])


@unittest.skipIf(np is None, 'numpy is not installed')
class Proposal(unittest.TestCase):
    def test_walk_in_reps_walk_out(self):
        pics, first, last = clip()
        sm, moved, near = measure(pics)
        p = moves.propose(moved, near, sm, len(pics) / FPS)
        self.assertEqual({q['kind'] for q in p['pieces'] if q['b'] / FPS <= first}, {'N'})       # the walk in
        self.assertIn('R', {q['kind'] for q in p['pieces']})
        # never inside a rep, and no more than the lead / tail of stillness around the set
        self.assertLessEqual(p['in'], first)
        self.assertGreaterEqual(p['in'], first - moves.LEAD - 0.15)
        self.assertGreaterEqual(p['out'], last)
        self.assertLessEqual(p['out'], last + moves.TAIL + 0.15)
        self.assertEqual(moves.removed_reps(p['pieces'], p['in'], p['out']), [])

    def test_the_last_rep_running_into_the_walk_off_is_cut_between_them(self):
        pics, first, last = clip(hold=0.0)                          # no pause at all after the last rep
        sm, moved, near = measure(pics)
        p = moves.propose(moved, near, sm, len(pics) / FPS)
        self.assertGreaterEqual(p['out'], last - 0.11)
        self.assertLessEqual(p['out'], last + 0.4)                  # not on to the end of the clip
        self.assertLess(p['out'], len(pics) / FPS - 1.0)

    def test_the_lead_stops_at_other_movement(self):
        pics, first, last = clip(wait=0.2, hold=0.2)                # he walks in and starts almost at once
        sm, moved, near = measure(pics)
        p = moves.propose(moved, near, sm, len(pics) / FPS)
        self.assertLessEqual(p['in'], first)
        self.assertGreaterEqual(p['in'], first - 0.35)             # not back into the walk
        self.assertGreaterEqual(p['out'], last)
        self.assertLessEqual(p['out'], last + 0.35)

    def test_small_slow_movement_is_still_found_whole(self):
        # the reps change about 3% of the picture at their fastest and well under 1% near each turn, while the walk
        # in and out changes far more: the levels have to come from the set, not from the walk
        pics, first, last = clip(depth=60, rep=3.0, wide=110, stand=12, pause=1.0)
        sm, moved, near = measure(pics)
        reps = moved[int(first * FPS):int(last * FPS)]
        self.assertLess(float(reps.max()), 6.0)
        p = moves.propose(moved, near, sm, len(pics) / FPS)
        self.assertLess(p['start'], moves.START)
        self.assertLessEqual(p['in'], first + 0.11)
        self.assertGreaterEqual(p['out'], last - 0.11)
        self.assertLessEqual(p['out'], last + moves.TAIL + 0.3)

    def test_an_earlier_take_is_reported_not_kept(self):
        a, first_a, last_a = clip(reps=2, walk_out=0.0, hold=0.5)
        fuss = np.stack([picture(52 + 30 * np.sin(k / 3.0), 0, 1.0 + 0.02 * k) for k in range(25)])   # gets up, shifts
        b, first_b, last_b = clip(walk_in=0.0, reps=5, stand=70)
        pics = np.concatenate([a, fuss, b])
        off = (len(a) + len(fuss)) / FPS
        sm, moved, near = measure(pics)
        p = moves.propose(moved, near, sm, len(pics) / FPS)
        self.assertGreaterEqual(p['in'], off)                       # the proposal is the long set
        self.assertGreaterEqual(p['out'], off + last_b)
        self.assertTrue(any('repeating movement also at' in n for n in p['notes']), p['notes'])
        self.assertTrue(moves.removed_reps(p['pieces'], p['in'], p['out']))

    def test_one_movement_done_once_is_flagged(self):
        pics, _, _ = clip(reps=1, walk_in=2.0, walk_out=0.0)
        sm, moved, near = measure(pics)
        p = moves.propose(moved, near, sm, len(pics) / FPS)
        self.assertIsNotNone(p['in'])
        self.assertTrue(any('repeating movement' in n for n in p['notes']) or p['sets'])

    def test_nothing_moving_gives_no_proposal(self):
        pics = np.stack([picture(50, 0)] * 40)
        sm, moved, near = measure(pics)
        p = moves.propose(moved, near, sm, 4.0)
        self.assertIsNone(p['in'])
        self.assertIn('nothing moves', p['notes'][0])

    def test_recording_that_starts_inside_a_rep_says_so(self):
        pics, first, last = clip(walk_in=0.0, wait=0.0)
        sm, moved, near = measure(pics[5:])                         # half a second into the first rep
        p = moves.propose(moved, near, sm, len(pics[5:]) / FPS)
        self.assertEqual(p['in'], 0.0)
        self.assertTrue(any('already moving at the first picture' in n for n in p['notes']), p['notes'])


@unittest.skipIf(np is None, 'numpy is not installed')
class Checks(unittest.TestCase):
    def test_cut_in_movement_needs_movement_on_both_sides(self):
        moved = [0, 0, 0, 0, 0, 5, 9, 9, 9, 9, 5, 0, 0, 0, 0, 0]
        self.assertEqual(moves.cut_in_movement(moved, 0.3, 2.5), 0.0)     # still before, moving later: a clean start
        self.assertEqual(moves.cut_in_movement(moved, 1.2, 2.5), 0.0)     # just come to rest: a clean end
        self.assertGreater(moves.cut_in_movement(moved, 0.7, 2.5), 0.0)   # in the middle of it

    def test_removed_reps_joins_neighbours(self):
        pieces = [{'a': 11, 'b': 21, 'kind': 'R'}, {'a': 24, 'b': 34, 'kind': 'R'}, {'a': 80, 'b': 90, 'kind': 'f'},
                  {'a': 101, 'b': 121, 'kind': 'R'}]
        self.assertEqual(moves.removed_reps(pieces, 9.0, 13.0), [(1.0, 3.3)])
        self.assertEqual(moves.removed_reps(pieces, 0.5, 13.0), [])
        self.assertEqual(moves.removed_reps(pieces, 0.5, 11.0), [(10.0, 12.0)])   # the out point is inside the last rep


@unittest.skipIf(np is None, 'numpy is not installed')
class SetCommand(unittest.TestCase):
    def work(self, tmp, **rec):
        w = os.path.join(tmp, 'Edits', 'work', 'clip1')
        base = {'fps': 10, 'duration': 20.0, 'in': 2.0, 'out': 15.0, 'pieces': [], 'moved': []}
        skillenv.write_json(os.path.join(w, 'moves.json'), {**base, **rec})
        return w

    def run_set(self, *argv):
        old, sys.argv = sys.argv, ['moves.py', 'set', *argv]
        try:
            with open(os.devnull, 'w') as null:
                out, sys.stdout = sys.stdout, null
                try:
                    return moves.main()
                finally:
                    sys.stdout = out
        finally:
            sys.argv = old

    def test_the_proposal_then_an_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = self.work(tmp)
            self.run_set(w, '--line', 'back squat')
            edl = skillenv.read_json(os.path.join(w, 'edl.json'))
            self.assertEqual(len(edl), 1)
            self.assertEqual((edl[0]['in'], edl[0]['out'], edl[0]['exact'], edl[0]['line']), (2.0, 15.0, True, 'back squat'))
            self.run_set(w, '--out', '99')                        # past the end of the clip: held to its length
            edl = skillenv.read_json(os.path.join(w, 'edl.json'))
            self.assertEqual((edl[0]['in'], edl[0]['out'], edl[0]['line']), (2.0, 20.0, 'back squat'))

    def test_no_proposal_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = self.work(tmp, **{'in': None, 'out': None})
            self.run_set(w)
            self.assertFalse(os.path.isfile(os.path.join(w, 'edl.json')))


@unittest.skipIf(np is None, 'numpy is not installed')
class Sheets(unittest.TestCase):
    def test_stamp_writes_into_the_corner_only(self):
        img = np.full((60, 80, 3), 128, dtype=np.uint8)
        frames.stamp(img, '12.5', frames.GREEN)
        self.assertTrue((img[3:17, 3:36] != 128).any())
        self.assertTrue((img[30:, :] == 128).all())
        self.assertTrue(((img == frames.GREEN).all(axis=2)).any())

    def test_small_averages_blocks(self):
        pics = np.zeros((2, 8, 8, 3), dtype=np.uint8)
        pics[1, :4, :4] = 200
        sm = moves.small(pics)
        self.assertEqual(sm.shape, (2, 2, 2))
        self.assertAlmostEqual(float(sm[1, 0, 0]), 200.0)
        self.assertEqual(float(moves.movement(sm)[1]), 25.0)       # one block of four changed


if __name__ == '__main__':
    unittest.main()
