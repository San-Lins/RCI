"""离线线性潜在预测。python3 -m rci.clv.jepa.latent
依赖 numpy==2.3.5 和 av==16.1.0。只在训练录像拟合，没有测试时更新。
"""
import hashlib
from io import BytesIO
import json
from time import perf_counter_ns

import numpy as np

from rci.clv.state import events, replay, video_samples
from .evaluate import evaluate


# 沿用 CLV 合成纹理编码设置，单独改变纹理和每帧平移步长。
def clip(seed, velocities, fps=25):
    """Encode deterministic moving luma texture, without an external recording."""
    from io import BytesIO
    import av

    output = BytesIO()
    with av.open(output, "w", format="mp4") as container:
        stream = container.add_stream("libx264", rate=fps)
        stream.width, stream.height = 320, 192
        stream.pix_fmt = "yuv420p"
        stream.codec_context.thread_count = 1
        stream.options = {"x264-params": f"bframes=0:b-adapt=0:keyint={fps}:scenecut=0"}
        texture = bytes((x * (17 + 2*seed) ^ (x // 13) * (41+seed)) % 220 + 16 for x in range(320))
        position = 0
        for i in range(6*fps):
            position += velocities[i % len(velocities)]
            frame = av.VideoFrame(320, 192, "yuv420p")
            frame.pts = i
            y, u, v = frame.planes
            buf = bytearray(y.buffer_size)
            for line in range(192):
                offset = (line // 8 * 7 + position) % 320
                start = line * y.line_size
                buf[start:start + 320] = texture[offset:] + texture[:offset]
            y.update(bytes(buf))
            for plane in (u, v):
                plane.update(bytes([128]) * plane.buffer_size)
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    return output.getvalue()


TRAIN = {
    1: [1]*25 + [3]*25 + [-2]*25,
    2: [-4]*30 + [0]*20 + [2]*25,
    3: [1, 2, 3, 4, 3, 2, 1, 0, -1, -2, -3, -4],
}
TEST = {
    11: ("pan", [2]),
    12: ("turn", [3]*75 + [-3]*75),
    13: ("stop_go", [4]*15 + [0]*15),
    14: ("alternate", [2, -2]),
}


def recording(seed, velocities, seen, fps=25):
    data = clip(seed, velocities, fps)
    sid = hashlib.sha256(data).hexdigest()
    if sid in seen:
        raise ValueError("duplicate recording")
    seen.add(sid)
    stats = {}
    samples = video_samples(BytesIO(data), stats)
    rows = list(events(samples, sid, 250, stats))
    counts = replay(map(json.dumps, rows))
    assert stats["frames"] == 6*fps and counts["pairs"] > 0
    assert not stats["b_frames"] and not stats["future_ref_frames"]
    print("latent-input", seed, sid, json.dumps(counts))
    return rows, counts["pairs"]


def training_pairs(rows):
    previous = None
    for row in rows:
        if row["type"] == "clv.motion":
            assert previous is not None
            yield previous, row["features"]
        previous = row["features"]  # gap 清空，anchor 覆盖前段


class Frozen:
    def __init__(self, predict):
        self.predict = predict

    def update(self, features, target):
        pass


def fit(pairs):
    # 仅用训练输入确定投影，下一步目标投影到同一基底。
    x, y = np.asarray(pairs, dtype=float).transpose(1, 0, 2)
    mx, my = x.mean(axis=0), y.mean(axis=0)
    xc, yc = x - mx, y - my
    _, singular, vt = np.linalg.svd(xc, full_matrices=False)
    if singular[1] <= 1e-10:
        raise ValueError("training rank < 2")
    penalty = .001 * (xc**2).sum()

    def ridge(basis):
        z = xc @ basis
        w = np.linalg.solve(z.T @ z + penalty*np.eye(z.shape[1]),
                            z.T @ (yc @ basis))
        # 正交补只用训练均值。直接在三维空间比较重建误差。
        return lambda a: tuple(my + ((a - mx) @ basis @ w) @ basis.T)

    return {"mean": lambda a: tuple(my), "ridge3": ridge(np.eye(3)),
            "pca2": ridge(vt[:2].T)}, singular.tolist()


def evaluation_sets(seen, gameplay_path):
    for seed, (name, velocities) in TEST.items():
        yield name, *recording(seed, velocities, seen)
    if gameplay_path is not None:
        data = gameplay_path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        print("latent-jsonl", digest)
        lines = data.splitlines()
        counts = replay(lines)
        rows = list(map(json.loads, lines))
        sessions = {row["session"] for row in rows}
        if len(sessions) != 1 or sessions & seen or not counts["pairs"]:
            raise ValueError("expected one independent recording")
        yield "game", rows, counts["pairs"]


def run(gameplay_path=None):
    seen, pairs = set(), []
    for seed, velocities in TRAIN.items():
        rows, n = recording(seed, velocities, seen)
        block = list(training_pairs(rows))
        assert len(block) == n
        pairs.extend(block)
    start = perf_counter_ns()
    models, singular = fit(pairs)
    print("latent-fit", len(pairs), perf_counter_ns() - start, singular)
    for name, rows, n in evaluation_sets(seen, gameplay_path):
        result = {}
        for key, predict in models.items():
            s = evaluate(iter(rows), lambda: Frozen(predict))["scores"]["motion"]
            assert s["n"] == n and np.isfinite(s["model_mse"])
            if not result:
                result.update(n=n, hold=s["hold_mse"], hold_ns=s["hold_ns"])
            assert result["hold"] == s["hold_mse"]
            result[key] = s["model_mse"]
            result[key + "_ns"] = s["predict_ns"]
        print("latent-score", name, json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    parser = argparse.ArgumentParser()
    parser.add_argument("jsonl", type=Path, nargs="?")
    run(parser.parse_args().jsonl)
