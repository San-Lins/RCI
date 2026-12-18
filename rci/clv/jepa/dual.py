"""短事件离线诊断。python3 -m rci.clv.jepa.dual [features.jsonl racer.jsonl]
仅测运动幅值的观测上升沿。下一步预测不参与判定。"""
from collections import Counter
import hashlib
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns

from rci.clv.state import replay

METHODS = ("raw", "avg4", "dual")
WIDTHS = (1, 2, 4, 8)
START = 12
HASHES = {
    "203fde6c6f9358324a8ca0a3ce3e6e1b7cd3b61c510ebb5bf0cb59858a107f1f": "minecraft",
    "af99f7d33a387b2b9c3f0ea48da343e1b9b04e09552fb73c58bb5f988aceb0a0": "racer",
}


def windows(rows):
    block = []
    for row in rows:
        if row["type"] != "clv.motion":
            block = []
        if not row["gap"]:
            block.append((row["observed_ms"], row["features"][2]))
        if len(block) == 32:
            yield block
            block = []


def detect(values, method):
    """固定八步校准。先评价上一步趋势，再使用当步实测值。"""
    if method not in METHODS:
        raise ValueError(method)
    edges, h = [], []
    total = error = 0.
    active = False
    for i, x in enumerate(values):
        if i >= 8:
            error += (forecast-x)**2
        h = h[-3:] + [x]
        avg = sum(h)/len(h)
        forecast = x if method == "raw" else avg
        if i < 8:
            total += x
            continue
        base = total/8
        slow = avg >= base + .005
        if method == "raw":
            above = x >= base + .005
        elif method == "avg4":
            above = slow
        else:
            above = slow or x >= base + .010
        if above and not active:
            edges.append(i)
        active = above
    return edges, error


def measure(blocks, method):
    counts = Counter()
    hits, extra = Counter(), Counter()
    delays = []
    mse = ns = 0
    for block in blocks:
        times, x = zip(*block)
        start = perf_counter_ns()
        bg, loss = detect(x, method)
        ns += perf_counter_ns()-start
        mse += loss
        counts["bg_windows"] += bool(bg)
        counts["bg_edges"] += len(bg)
        for width in WIDTHS:
            end = START + width
            control = any(START <= j < end for j in bg)
            for amplitude in (.005, .010, .020):
                trial = [v + amplitude if START <= j < end else v
                         for j, v in enumerate(x)]
                edges, _ = detect(trial, method)
                match = [j for j in edges if START <= j < end]
                counts["trials"] += 1
                counts["control_hits"] += control
                counts["lost"] += int(control and not match)
                counts["duplicates"] += max(0, len(match)-1)
                counts["late"] += sum(j >= end for j in edges)
                counts["late_control"] += sum(j >= end for j in bg)
                if match:
                    hits[width] += 1
                    extra[width] += not control
                    delays.append(times[match[0]]-times[START])
    return dict(counts, hits=sum(hits.values()), by_width=dict(hits),
                added=sum(extra.values()), added_by_width=dict(extra),
                median_ms=median(delays) if delays else None,
                trend_mse=mse/(24*len(blocks)), ns=ns)


def check():
    for width in WIDTHS:
        seq = [0.]*START + [.01]*width + [0.]*(32-START-width)
        assert detect(seq, "dual")[0] == [START]
        assert detect(seq, "avg4")[0] == ([] if width == 1 else [START+1])
    # 下一步趋势值相同，当步双路径可先触发。
    assert detect(seq, "avg4")[1] == detect(seq, "dual")[1]
    def row(i, kind="clv.motion"):
        return dict(type=kind, gap=kind == "stream.gap", observed_ms=i,
                    features=None if kind == "stream.gap" else [0., 0., .01])
    rows = [row(0, "stream.anchor")] + [row(i) for i in range(1, 31)]
    rows += [row(31, "stream.gap"), row(32, "stream.anchor")]
    rows += [row(i) for i in range(33, 64)]
    assert list(windows(rows)) == [[(i, .01) for i in range(32, 64)]]
    assert not detect([0.]*32, "dual")[0]


def run(path):
    blob = Path(path).read_bytes()
    digest = hashlib.sha256(blob).hexdigest()
    name = HASHES[digest]
    lines = blob.splitlines()
    report = replay(lines)
    blocks = list(windows(map(json.loads, lines)))
    scores = {m: measure(blocks, m) for m in METHODS}
    assert scores["avg4"]["trend_mse"] == scores["dual"]["trend_mse"]
    print("dual-result", name, json.dumps(dict(sha=digest, replay=report,
          windows=len(blocks), scores=scores), allow_nan=False))


if __name__ == "__main__":
    check()
    for path in sys.argv[1:]:
        run(path)
