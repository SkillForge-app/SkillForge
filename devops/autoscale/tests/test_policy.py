"""The autoscaler's policy (decide, safe_down_target), without Docker, Redis or PostgreSQL. Run by checks.sh:
    python -m unittest discover -s devops/autoscale/tests -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autoscaler import Container, Limits, Observation, Policy, PolicyState, decide, safe_down_target  # noqa: E402

LIM = Limits(min=1, max=6)
POL = Policy(up_after=2, up_cooldown=10, down_window=120, down_cooldown=60, down_step=2)


def obs(ready=0, running=0, oldest=0.0, replicas=1):
    return Observation(ready=ready, running=running, oldest_wait=oldest, replicas=replicas)


def run(state, seconds, step=5, **kw):
    """Feed the same observation every `step` seconds from state's last time; return the last decision."""
    t = state.history[-1][0] if state.history else 0.0
    d = None
    for _ in range(int(seconds / step)):
        t += step
        d = decide(obs(**kw), LIM, POL, state, t)
    return d, t


class ScaleUp(unittest.TestCase):
    def test_burst_goes_straight_to_demand(self):
        st = PolicyState()
        d = decide(obs(ready=5, running=1, oldest=3, replicas=1), LIM, POL, st, 0)
        self.assertEqual((d.action, d.target, d.reason), ("up", 6, "demand"))

    def test_capped_at_max(self):
        d = decide(obs(ready=20, running=1, oldest=3, replicas=1), LIM, POL, PolicyState(), 0)
        self.assertEqual((d.action, d.target), ("up", 6))
        d = decide(obs(ready=20, running=6, oldest=30, replicas=6), LIM, POL, PolicyState(), 0)
        self.assertEqual((d.action, d.reason), ("hold", "at_max"))

    def test_waits_up_after_seconds(self):
        # A job enqueued a moment ago is picked up by an idle worker: no scale-up yet.
        d = decide(obs(ready=1, running=1, oldest=1, replicas=1), LIM, POL, PolicyState(), 0)
        self.assertEqual(d.action, "hold")

    def test_workers_still_starting_are_not_added_twice(self):
        st = PolicyState()
        st.last_up = 0
        # 6 replicas exist (just created), only 1 registered as busy, 5 still queued: demand == replicas.
        d = decide(obs(ready=5, running=1, oldest=8, replicas=6), LIM, POL, st, 5)
        self.assertEqual(d.action, "hold")
        # More work arrives inside the cooldown: wait.
        d = decide(obs(ready=8, running=1, oldest=9, replicas=4), LIM, POL, st, 6)
        self.assertEqual((d.action, d.reason), ("hold", "up_cooldown"))
        d = decide(obs(ready=8, running=1, oldest=12, replicas=4), LIM, POL, st, 11)
        self.assertEqual((d.action, d.target), ("up", 6))

    def test_below_min_is_raised(self):
        d = decide(obs(replicas=0), Limits(2, 4), POL, PolicyState(), 0)
        self.assertEqual((d.action, d.target), ("up", 2))


class ScaleDown(unittest.TestCase):
    def test_not_before_a_full_window(self):
        st = PolicyState()
        d, _ = run(st, 60, ready=0, running=0, replicas=6)
        self.assertEqual((d.action, d.reason), ("hold", "warming_up"))

    def test_to_window_peak_in_steps(self):
        st = PolicyState()
        d, t = run(st, 125, ready=0, running=2, replicas=6)
        self.assertEqual((d.action, d.target), ("down", 4))  # peak 2, but at most 2 at a time
        st.last_change = t
        d, t = run(st, 30, ready=0, running=2, replicas=4)
        self.assertEqual((d.action, d.reason), ("hold", "down_cooldown"))
        d, t = run(st, 35, ready=0, running=2, replicas=4)
        self.assertEqual((d.action, d.target), ("down", 2))

    def test_hysteresis_a_dip_does_not_remove_workers(self):
        st = PolicyState()
        run(st, 100, ready=0, running=5, replicas=5)
        d, _ = run(st, 30, ready=0, running=1, replicas=5)  # a 30 s dip inside the 120 s window
        self.assertEqual(d.action, "hold")

    def test_never_below_min(self):
        st = PolicyState()
        d, _ = run(st, 200, ready=0, running=0, replicas=2)
        self.assertEqual((d.action, d.target), ("down", 1))

    def test_above_max_is_lowered(self):
        d = decide(obs(replicas=8), LIM, POL, PolicyState(), 0)
        self.assertEqual((d.action, d.target), ("down", 6))


class Victims(unittest.TestCase):
    CS = [Container(f"{n:012x}" + "f" * 52, n, "running", "h") for n in (1, 2, 3, 4)]

    def test_idle_top_replicas_go(self):
        self.assertEqual(safe_down_target(2, self.CS, busy=set()), (2, ""))

    def test_stops_at_a_busy_one(self):
        busy = {self.CS[2].short_id}  # number 3 is busy: only 4 can go
        self.assertEqual(safe_down_target(2, self.CS, busy), (3, "busy_victim"))

    def test_top_busy_blocks_all(self):
        busy = {self.CS[3].short_id}
        self.assertEqual(safe_down_target(1, self.CS, busy), (4, "busy_victim"))

    def test_busy_below_target_does_not_matter(self):
        busy = {self.CS[0].short_id}
        self.assertEqual(safe_down_target(1, self.CS, busy), (1, ""))


if __name__ == "__main__":
    unittest.main()
