"""离线特征响应诊断。python -m rci.clv.jepa.response [文件.jsonl ...]
同 latent.py 依赖。每个文件一段已核验无 B、无未来参考的 CLV 录像。
"""
import hashlib
import json
import math
from pathlib import Path
import sys
from time import perf_counter_ns

import numpy as np

from rci.clv.state import replay
from .history import resample, train
from .latent import TRAIN, recording


def average(h):
    return np.mean(h, axis=0) if len(h) == 4 else h[-1]


def forecasts(rows, learned):
    """预测先于下一行，记录每个有效目标、上一观测及未修改的预测。"""
    h, pending, age, segment = [], {}, 0, 0
    for row in rows:
        if row["type"] != "clv.motion":
            h, pending, age = [], {}, 0
            segment += 1
        if row["gap"]:
            continue
        x = np.asarray(row["features"], dtype=float)
        if pending:
            yield segment, row["observed_ms"], h[-1], x, pending
        h = h[-3:] + [x]
        pending = {}
        for key, fn in (("hold", lambda v: v[-1]), ("avg4", average), ("f60h4", learned)):
            start = perf_counter_ns()
            guess = fn(h)
            pending[key] = (guess, perf_counter_ns()-start)
        start = perf_counter_ns()
        age += 1
        if len(h) == 4:
            d = np.diff(h, axis=0)
            if d[2] @ d[2] > 4.5 * (d[0] @ d[0] + d[1] @ d[1]):
                age = 1
        guess = average(h) if age >= 4 else x
        pending["adaptive"] = (guess, perf_counter_ns()-start)


def crossing(records, i, key, horizon):
    # 按被预测目标的时间计。0 表示预测在变化当步达到阈值。
    _, start, a, b, _ = records[i]
    delta = b-a
    for j in range(i, i+horizon):
        segment, stamp, _, _, preds = records[j]
        if segment != records[i][0]:
            break
        if (preds[key][0]-a) @ delta >= .5 * (delta @ delta):
            return stamp-start
    return None


def summarize(records):
    n = len(records)
    if n < 2:
        raise ValueError("too few pairs")
    magnitude = [np.linalg.norm(b-a) for _, _, a, b, _ in records]
    top = sorted(range(n), key=lambda i: -magnitude[i])[:math.ceil(n/10)]
    mask = np.zeros(n, dtype=bool)
    mask[top] = True
    # 除跳变本身，前后各三个相邻变化均不超过跳幅 1/4。
    eligible = [i for i in top if 3 <= i < n-3 and magnitude[i] > 0
                and records[i-3][0] == records[i+3][0]
                and max(magnitude[i-3:i]+magnitude[i+1:i+4]) <= magnitude[i]/4]
    out = dict(n=n, top=len(top), eligible=len(eligible))
    for key in records[0][4]:
        losses = np.array([np.mean((p[key][0]-b)**2) for _, _, _, b, p in records])
        lags = [crossing(records, i, key, 4) for i in eligible]
        hits = [x for x in lags if x is not None]
        out[key] = dict(mse=float(losses.mean()), jump=float(losses[mask].mean()),
                        rest=float(losses[~mask].mean()), miss=len(lags)-len(hits),
                        median_ms=float(np.median(hits)) if hits else None,
                        ns=sum(p[key][1] for _, _, _, _, p in records))
    return out


def pulses(learned):
    for width in (1, 2, 4, 8):
        def rows():
            for i in range(16+width):
                x = .01 if 8 <= i < 8+width else 0.
                yield dict(type="clv.motion" if i else "stream.anchor", gap=False,
                           features=[x, 0., x], observed_ms=i*1000/60)
        rec = list(forecasts(rows(), learned))
        result = {k: crossing(rec, 7, k, min(width, 4)) for k in rec[0][4]}
        assert (result["avg4"] is None) == (width <= 2)
        assert (result["adaptive"] is None) == (width == 1)
        print("pulse-ms", width, json.dumps(result))


def run(paths):
    seen = set()
    streams = [recording(k, resample(v, 60), seen, 60)[0] for k, v in TRAIN.items()]
    learned = train(streams, 60, 4)
    pulses(learned)
    for path in paths:
        blob = Path(path).read_bytes()
        lines = blob.splitlines()
        counts = replay(lines)
        sessions = {json.loads(line)["session"] for line in lines}
        if len(sessions) != 1 or seen & sessions:
            raise ValueError("expected independent recording")
        seen.update(sessions)
        rec = list(forecasts(map(json.loads, lines), learned))
        assert len(rec) == counts["pairs"]
        print("response", hashlib.sha256(blob).hexdigest(),
              json.dumps(summarize(rec), allow_nan=False))


if __name__ == "__main__":
    run(sys.argv[1:])
