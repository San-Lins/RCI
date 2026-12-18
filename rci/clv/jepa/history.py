"""JEPA-01 速率与历史消融。python -m rci.clv.jepa.history [features.jsonl]
使用 latent.py 相同依赖。文件参数限定为已核验的 P1H 开发集。
"""
import hashlib
import json
from pathlib import Path
import sys
from time import perf_counter_ns

import numpy as np

from rci.clv.state import replay
from .latent import TRAIN, recording, training_pairs

DIGEST = "203fde6c6f9358324a8ca0a3ce3e6e1b7cd3b61c510ebb5bf0cb59858a107f1f"


def resample(steps, fps):
    # 在位置域线性插值后取整到像素，首个时间点为一帧结束。
    pos = np.r_[0, np.cumsum(np.resize(steps, 150))]
    grid = np.arange(6 * fps + 1) * 25 / fps
    return np.diff(np.rint(np.interp(grid, np.arange(151), pos))).astype(int).tolist()


def windows(rows, size):
    history = []
    for row in rows:
        if row["type"] != "clv.motion":
            history.clear()
        if row["gap"]:
            continue
        if len(history) == size:
            yield history.copy(), row["features"]
            history.pop(0)
        history.append(row["features"])


def train(streams, fps, size):
    # 两种历史长度共用同一帧级 PCA 基底。
    inputs = np.array([a for rows in streams for a, _ in training_pairs(rows)])
    center = inputs.mean(axis=0)
    basis = np.linalg.svd(inputs-center, full_matrices=False)[2][:2].T
    pairs = [pair for rows in streams for pair in windows(rows, size)]
    x, y = map(np.asarray, zip(*pairs))
    mx, my = x.mean(axis=0), y.mean(axis=0)
    z = ((x-mx) @ basis).reshape(len(x), -1)
    reg = .001 * np.square(x-mx).sum()
    weights = np.linalg.solve(z.T @ z + reg*np.eye(z.shape[1]),
                              z.T @ ((y-my) @ basis))
    print("history-fit", fps, size, len(pairs))

    def predict(history):
        if len(history) < size:
            return history[-1]
        encoded = (np.asarray(history[-size:])-mx) @ basis
        return my + encoded.ravel() @ weights @ basis.T
    return predict


def score(rows, models, expected, turn=None):
    errors = {k: [] for k in models}
    elapsed = dict.fromkeys(models, 0)
    history, pending, first = [], {}, {}
    cold = 0
    for i, row in enumerate(rows):
        if row["type"] != "clv.motion":
            history.clear()
            pending.clear()
        if row["gap"]:
            continue
        x = np.asarray(row["features"])
        if pending:
            cold += len(history) < 4
            for key, (guess, ns) in pending.items():
                errors[key].append(float(np.square(x-guess).mean()))
                elapsed[key] += ns
                if i == turn:
                    first[key] = errors[key][-1]
        history = history[-3:] + [x]
        for key, predict in models.items():
            start = perf_counter_ns()
            guess = predict(history)
            pending[key] = guess, perf_counter_ns()-start
    assert all(len(v) == expected > 0 and np.isfinite(v).all() for v in errors.values())
    if turn is not None:
        assert len(first) == len(models)
    return dict(n=expected, cold=cold, first=first, ns=elapsed,
                mse={k: float(np.mean(v)) for k, v in errors.items()})


def run(path=None):
    seen = set()
    models = {"hold": lambda h: h[-1],
              "avg4": lambda h: np.mean(h, axis=0) if len(h) == 4 else h[-1]}
    for fps in (25, 60):
        streams = [recording(k, resample(v, fps), seen, fps)[0]
                   for k, v in TRAIN.items()]
        for size in (1, 4):
            models[f"f{fps}h{size}"] = train(streams, fps, size)
    # 反向发生在第 197 帧（从零计），与第 180 帧关键帧错开。
    rows, n = recording(21, [2]*197 + [-2]*163, seen, 60)
    assert len(rows) == 360 and rows[197]["observed_ms"] == 197000//60
    print("history-turn", json.dumps(score(rows, models, n, 197)))
    if path is not None:
        blob = Path(path).read_bytes()
        if hashlib.sha256(blob).hexdigest() != DIGEST:
            raise ValueError("P1H features hash mismatch")
        lines = blob.splitlines()
        report = replay(lines)
        assert report["pairs"] == 811
        result = score(map(json.loads, lines), models, 811)
        assert result["cold"] == 811 - sum(1 for _ in windows(map(json.loads, lines), 4))
        assert np.isclose(result["mse"]["f25h1"], 5.6672018560832927e-5, atol=1e-12)
        print("history-game", json.dumps(result))


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else None)
