"""Offline edge suppression. python -m rci.clv.jepa.dedup features.jsonl racer.jsonl"""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
from time import perf_counter_ns

from rci.clv.state import replay
from .dual import HASHES, START, WIDTHS, detect, windows

MODES = ("none", "fixed", "low1", "low2")
GAPS = (1, 2, 4, 8)


class EdgeGate:
    """One calibrated block per instance. Never emit without an observed edge."""

    def __init__(self, mode, base):
        if mode not in MODES:
            raise ValueError(mode)
        self.mode = mode
        self.limit = base + .0025
        self.previous = self.sent = None
        self.streak = 0
        self.ready = False

    def step(self, stamp, value, edge):
        if self.previous is not None and stamp <= self.previous:
            raise ValueError("non-increasing time")
        self.previous = stamp
        if edge and (self.mode == "none" or self.sent is None or self.ready
                     or stamp - self.sent >= 67):
            self.sent = stamp
            self.ready = False
            self.streak = 0
            return True
        self.streak = self.streak + 1 if value <= self.limit else 0
        if self.mode in ("low1", "low2") and self.streak >= int(self.mode[-1]):
            self.ready = True
        return False


def apply(mode, times, values, edges):
    gate = EdgeGate(mode, sum(values[:8])/8)
    kept = [i for i in range(8, len(values))
            if gate.step(times[i], values[i], i in edges)]
    assert set(kept) <= edges
    return kept


def cases():
    for amplitude in (.005, .010, .020):
        for width in WIDTHS:
            yield amplitude, width, (START,), 0
        for width in (1, 2, 4):
            for gap in GAPS:
                yield amplitude, width, (10, 10+width+gap), gap


def counts(edges, starts, width):
    return [sum(s <= i < s+width for i in edges) for s in starts]


def measure(blocks):
    stats = {m: Counter() for m in MODES}
    for block in blocks:
        t, x = zip(*block)
        background = set(detect(x, "dual")[0])
        controls = {m: apply(m, t, x, background) for m in MODES}
        for mode, kept in controls.items():
            stats[mode]["background"] += len(kept)
        for amp, w, starts, gap in cases():
            values = [v + amp if any(s <= i < s+w for s in starts) else v
                      for i, v in enumerate(x)]
            edges = set(detect(values, "dual")[0])
            before = counts(edges, starts, w)
            for mode, out in stats.items():
                begin = perf_counter_ns()
                kept = apply(mode, t, values, edges)
                out["ns"] += perf_counter_ns()-begin
                found = counts(kept, starts, w)
                control = counts(controls[mode], starts, w)
                if not gap:
                    out["single"] += int(found[0] > 0)
                    out["single_net"] += int(found[0] > 0)-int(control[0] > 0)
                    out["single_dup"] += max(0, found[0]-1)
                    continue
                out["both"] += int(all(found))
                out["both_net"] += int(all(found))-int(all(control))
                out["pair_dup"] += sum(max(0, k-1) for k in found)
                out["second"] += int(found[1] > 0)
                out["lost_first"] += int(before[0] > 0 and not found[0])
                lost = int(before[1] > 0 and not found[1])
                out["lost_second"] += lost
                out[f"lost_gap{gap}"] += lost
                out[f"second_gap{gap}"] += int(found[1] > 0)
                out["split_loss"] += int(all(before) and not all(found))
    return stats


def check():
    for mode in MODES:
        gate = EdgeGate(mode, 0.)
        assert gate.step(0, .01, True)
        assert not gate.step(16, .0025, False)
        assert gate.step(33, .01, True) == (mode in ("none", "low1"))
        try:
            gate.step(33, .01, True)
        except ValueError:
            pass
        else:
            raise AssertionError("accepted duplicate timestamp")
    gate = EdgeGate("low2", 0.)
    assert gate.step(0, .01, True)
    assert not gate.step(16, .0, False)
    assert not gate.step(33, .0, False)
    assert gate.step(50, .01, True)
    gate = EdgeGate("fixed", 0.)
    assert gate.step(0, .02, True)
    assert not gate.step(66, .02, True)
    assert gate.step(67, .02, True)
    assert counts([10, 11, 13], (10, 13), 2) == [2, 1]
    stats = measure([[(i*1000//60, .0) for i in range(32)]])
    assert stats["none"]["lost_second"] == 0
    assert stats["fixed"]["lost_second"] > 0


def run(paths):
    total = {m: Counter() for m in MODES}
    seen = set()
    for path in paths:
        blob = Path(path).read_bytes()
        name = HASHES[hashlib.sha256(blob).hexdigest()]
        if name in seen:
            raise ValueError("duplicate file")
        seen.add(name)
        lines = blob.splitlines()
        replay(lines)
        blocks = list(windows(map(json.loads, lines)))
        stats = measure(blocks)
        reference = stats["none"]
        expected = {"minecraft": (20, 139, 4), "racer": (15, 124, 8)}
        assert (len(blocks), reference["single"], reference["single_dup"]) == expected[name]
        for mode, values in stats.items():
            total[mode].update(values)
        print("dedup", name, json.dumps(stats))
    if paths:
        print("dedup total", json.dumps(total))


if __name__ == "__main__":
    check()
    run(sys.argv[1:])
