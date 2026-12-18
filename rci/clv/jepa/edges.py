"""python -m rci.clv.jepa.edges features.jsonl racer.jsonl"""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
from time import perf_counter_ns

from rci.clv.state import replay
from .dual import HASHES, detect, windows
from .dedup import apply, cases, counts

MODES = ("joint", "fast", "both", "delta")


def edges(x, mode):
    if mode not in MODES:
        raise ValueError(mode)
    base = sum(x[:8])/8
    fast = slow = False
    result = set()
    for i in range(8, len(x)):
        f = x[i] >= base + .010
        s = sum(x[i-3:i+1])/4 >= base + .005
        fire = (f or s) and not (fast or slow)
        if mode in ("fast", "both"):
            fire |= f and not fast
        if mode == "both":
            fire |= s and not slow
        if mode == "delta":
            fire |= x[i] >= base + .005 and x[i] - x[i-1] >= .005
        if fire:
            result.add(i)
        fast, slow = f, s
    return result


def evaluate(blocks):
    scores = {m: Counter() for m in MODES}
    causes = Counter()
    for block in blocks:
        t, x = zip(*block)
        controls = {m: apply("low1", t, x, edges(x, m)) for m in MODES}
        for m in MODES:
            scores[m]["bg"] += len(controls[m])
        for amp, width, starts, gap in cases():
            v = [a + amp if any(s <= i < s+width for s in starts) else a
                 for i, a in enumerate(x)]
            raw, matched = {}, {}
            for m in MODES:
                out = scores[m]
                begin = perf_counter_ns()
                candidates = edges(v, m)
                kept = apply("low1", t, v, candidates)
                out["ns"] += perf_counter_ns()-begin
                if m == "joint":
                    assert candidates == set(detect(v, "dual")[0])
                raw[m] = counts(candidates, starts, width)
                hits = counts(kept, starts, width)
                matched[m] = hits
                ctrl = counts(controls[m], starts, width)
                out["dup"] += sum(max(n-1, 0) for n in hits)
                if not gap:
                    out["single"] += int(bool(hits[0]))
                    continue
                second = int(bool(hits[1]))
                before = bool(matched["joint"][1])
                out["second"] += second
                out["second_net"] += second-int(bool(ctrl[1]))
                out["both"] += int(all(hits))
                out["both_net"] += int(all(hits))-int(all(ctrl))
                out["gain"] += int(second and not before)
                out["loss"] += int(before and not second)
                out[f"gap{gap}"] += second
                out["raw_second"] += int(bool(raw[m][1]))
            if gap and not raw["joint"][1]:
                cause = "fast" if raw["fast"][1] else "slow" if raw["both"][1] else "none"
                causes[cause] += 1
    return scores, causes


def check():
    # 慢路保持高位时，第二个快速沿仍应可见。
    x = [0.]*10 + [.02, 0., .02] + [0.]*19
    assert edges(x, "joint") == {10}
    assert edges(x, "fast") == {10, 12}
    assert edges(x, "both") == {10, 12}
    assert apply("low1", list(range(32)), x, edges(x, "fast")) == [10, 12]
    # 首次快沿后慢沿独立出现，门控抑制同一事件的第二次报告。
    y = [0.]*10 + [.012, .012] + [0.]*20
    assert edges(y, "both") == {10, 11}
    assert apply("low1", list(range(32)), y, edges(y, "both")) == [10]
    for mode in MODES:
        for end in range(8, 33):
            assert edges(x[:end], mode) == {j for j in edges(x, mode) if j < end}
    scores, causes = evaluate([[(i*1000//60, 0.) for i in range(32)]])
    assert scores["joint"]["raw_second"] + sum(causes.values()) == 36


def run(paths):
    total = {m: Counter() for m in MODES}
    all_causes, seen = Counter(), set()
    for path in paths:
        blob = Path(path).read_bytes()
        name = HASHES[hashlib.sha256(blob).hexdigest()]
        if name in seen:
            raise ValueError("duplicate recording")
        seen.add(name)
        lines = blob.splitlines()
        replay(lines)
        blocks = list(windows(map(json.loads, lines)))
        scores, causes = evaluate(blocks)
        expected = {"minecraft": (20, 241, 197, 1), "racer": (15, 255, 206, 5)}
        ref = scores["joint"]
        assert (len(blocks), ref["second"], ref["both"], ref["dup"]) == expected[name]
        assert ref["raw_second"] + sum(causes.values()) == 36*len(blocks)
        for m in MODES:
            total[m].update(scores[m])
        all_causes.update(causes)
        print("edges", name, json.dumps([scores, causes]))
    if seen == set(HASHES.values()):
        assert sum(all_causes.values()) == 756
        for s in total.values():
            assert s["second"] == 496 + s["gain"] - s["loss"]
        print("edges total", json.dumps([total, all_causes]))


if __name__ == "__main__":
    check()
    run(sys.argv[1:])
