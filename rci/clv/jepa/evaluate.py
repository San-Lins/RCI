"""JEPA-01 离线逐步评测。python -m rci.clv.jepa.evaluate [单录像.jsonl]
--compare 单录像.jsonl 比较回退基线。--codec 需 PyAV 16.1.0。
特征响应见 python -m rci.clv.jepa.response [无 B 帧 JSONL ...]。
帧率与历史对照见 python -m rci.clv.jepa.history [features.jsonl]。
冻结潜在模型见 python -m rci.clv.jepa.latent [单录像.jsonl]。

输入按到达顺序读取，禁止重排。每段冷启动。逐对先计分再在线更新，
不代表冻结权重的留出评测。耗时仅累计有效配对的预测与更新，单位 ns，
不含读取、校验、计分和未配对的末次预测。短序列计时受时钟噪声影响。
"""
import json
import sys
from math import isfinite
from time import perf_counter_ns as clock

from .predictor import Predictor


def mse(x, y):
    return sum((a - b) ** 2 for a, b in zip(x, y)) / len(y)


def evaluate(rows, factory=Predictor, synthetic=False):
    stats = {}
    session = pending = last_revision = last_time = None
    gaps = anchors = 0
    for row in rows:
        if row.get("predicted") or row.get("source", "clv") != "clv":
            raise ValueError("expected CLV observation")
        sid, rev, t = row["session"], row["revision"], row["observed_ms"]
        if not sid or row["received_ms"] != t or type(t) is not int or t < 0:
            raise ValueError("session or clock")
        if sid != session:
            session, pending, last_revision, last_time = sid, None, None, None
        if type(rev) is not int or (last_revision is not None and rev <= last_revision):
            raise ValueError("revision")
        last_revision = rev
        kind, raw = row["type"], row["features"]
        if kind == "stream.gap":
            if row["gap"] is not True or raw is not None:
                raise ValueError("gap")
            pending = last_time = None
            gaps += 1
            continue
        if kind not in ("stream.anchor", "clv.motion") or row["gap"] is not False:
            raise ValueError("event")
        if not isinstance(raw, list) or len(raw) != 3 or not all(
            type(v) in (float, int) and isfinite(v) for v in raw
        ):
            raise ValueError("features")
        if last_time is not None and t <= last_time:
            raise ValueError("timestamp")
        last_time = t
        x = tuple(raw)
        if kind == "stream.anchor":
            model, pending = factory(), None
            anchors += 1
        elif pending is None:
            raise ValueError("missing anchor")

        if pending is not None:
            previous, hold, guess, hold_ns, predict_ns = pending
            label = row["phase"] if synthetic else "motion"
            s = stats.setdefault(label, dict(n=0, hold_mse=0., model_mse=0.,
                                             hold_ns=0, predict_ns=0, update_ns=0))
            s["n"] += 1
            s["hold_mse"] += mse(hold, x)
            s["model_mse"] += mse(guess, x)
            s["hold_ns"] += hold_ns
            s["predict_ns"] += predict_ns
            start = clock()
            model.update(previous, x)
            s["update_ns"] += clock() - start

        # 下一行尚未读取。持久性直接复用不可变元组。
        start = clock()
        hold = x
        hold_ns = clock() - start
        start = clock()
        guess = model.predict(x)
        predict_ns = clock() - start
        pending = x, hold, guess, hold_ns, predict_ns

    for s in stats.values():
        for key in ("hold_mse", "model_mse"):
            s[key] /= s["n"]
    return dict(anchors=anchors, gaps=gaps, scores=stats)


def event(i, value, phase="steady", kind="clv.motion", session="demo"):
    gap = kind == "stream.gap"
    return dict(session=session, revision=i, observed_ms=i*100, received_ms=i*100,
                type=kind, gap=gap, phase=phase,
                features=None if gap else [value, 0., abs(value)])


def trajectory():
    yield event(0, 0., kind="stream.anchor")
    for i in range(1, 101):
        yield event(i, i/100)
    for i in range(1, 21):
        yield event(100+i, (100-i)/100, "reverse")
    yield event(121, None, kind="stream.gap")
    yield event(122, .1, kind="stream.anchor")
    yield event(123, .11, "restart")


class ResetPredictor(Predictor):
    """只依据已计分的一步误差决定下一步是否回退。"""

    def update(self, features, target):
        if mse(self.predict(features), target) > mse(features, target):
            self.delta = None
            return
        super().update(features, target)


def compare(make_rows, synthetic=False):
    # 每次重建输入迭代器，不预读目标。仅在比较时核对两次样本口径。
    baseline = evaluate(make_rows(), Predictor, synthetic)
    reset = evaluate(make_rows(), ResetPredictor, synthetic)
    assert baseline["scores"].keys() == reset["scores"].keys()
    for label, s in baseline["scores"].items():
        candidate = reset["scores"][label]
        assert (s["n"], s["hold_mse"]) == (candidate["n"], candidate["hold_mse"])
        for key in ("model_mse", "predict_ns", "update_ns"):
            s["reset_" + key] = candidate[key]
    return baseline


def stress():
    for mode in ("turn", "stop", "alternate"):
        for row in trajectory():
            if row["revision"] > 100:
                break
            yield dict(row, session=mode, phase="warmup")
        for i in range(1, 21):
            value = {"turn": 100-i, "stop": 100, "alternate": 100-i%2}[mode]
            label = "turn_first" if mode == "turn" and i == 1 else mode
            yield event(100+i, value/100, label, session=mode)


def check_reset():
    original = compare(trajectory, True)
    print("JEPA-reset", json.dumps(original))
    scores = original["scores"]
    for key in ("steady", "restart"):
        assert scores[key]["model_mse"] == scores[key]["reset_model_mse"]
    assert scores["reverse"]["reset_model_mse"] < scores["reverse"]["hold_mse"]
    result = compare(stress, True)["scores"]
    print("JEPA-stress", json.dumps(result))
    first = result["turn_first"]
    assert first["n"] == 1 and result["turn"]["n"] == 19
    assert first["reset_model_mse"] == first["model_mse"] > first["hold_mse"]
    assert result["stop"]["reset_model_mse"] > result["stop"]["hold_mse"]
    assert result["alternate"]["reset_model_mse"] > result["alternate"]["hold_mse"]


def codec_compare():
    import hashlib
    from io import BytesIO
    from rci.clv.state import events, replay, synthetic_video, video_samples

    for bf in (0, 2):
        data = synthetic_video(bf)
        sid = hashlib.sha256(data).hexdigest()
        stats = {}
        samples = video_samples(BytesIO(data), stats)
        lines = [json.dumps(row, allow_nan=False)
                 for row in events(samples, sid, 250, stats)]
        expected = replay(lines)
        report = compare(lambda: map(json.loads, lines))
        assert report["scores"]["motion"]["n"] == expected["pairs"] > 0
        assert bool(stats["b_frames"]) == bool(bf)
        report["future_ref_frames"] = stats["future_ref_frames"]
        print("JEPA-codec", bf, sid, json.dumps(report))


def hosted_edges():
    """只在托管任务中加载临时依赖。"""
    import os
    import subprocess
    import tempfile

    if (os.getenv("GITHUB_REPOSITORY") != "San-Lins/RCI" or
            os.getenv("RUNNER_ENVIRONMENT") != "github-hosted" or
            os.getenv("GITHUB_JOB") != "replay"):
        return
    with tempfile.TemporaryDirectory() as target:
        subprocess.run([sys.executable, "-m", "pip", "install", "--isolated",
                        "--only-binary=:all:", "--no-deps", "--no-cache-dir",
                        "--target", target, "av==16.1.0", "numpy==2.4.6"], check=True, timeout=60)
        subprocess.run([sys.executable, "-m", "rci.clv.state", "racer", target],
                       env=dict(os.environ, PYTHONPATH=target), check=True, timeout=120)
        subprocess.run([sys.executable, "-m", "rci.clv.state", "gameplay", target],
                       env=dict(os.environ, PYTHONPATH=target), check=True, timeout=95)
        subprocess.run([sys.executable, "-m", "rci.clv.jepa.edges",
                        os.path.join(target, "features.jsonl"), os.path.join(target, "racer.jsonl")],
                       env=dict(os.environ, PYTHONPATH=target), check=True, timeout=60)


def check():
    result = evaluate(trajectory(), synthetic=True)
    print("JEPA-01", json.dumps(result))
    scores = result["scores"]
    assert [scores[k]["n"] for k in ("steady", "reverse", "restart")] == [100, 20, 1]
    assert scores["steady"]["model_mse"] < scores["steady"]["hold_mse"]
    assert scores["reverse"]["model_mse"] > scores["reverse"]["hold_mse"]
    assert scores["restart"]["model_mse"] == scores["restart"]["hold_mse"]

    calls = []

    class Probe(Predictor):
        def predict(self, x):
            calls.append(x)
            return super().predict(x)

    def example():
        yield event(0, .1, kind="stream.anchor")
        assert calls == [(.1, 0., .1)]
        yield event(1, .2)
        yield event(2, None, kind="stream.gap")
        yield event(3, .8, kind="stream.anchor")
        yield event(4, .7)

    pair = evaluate(example(), Probe)
    print("CLV-01-Q1", json.dumps(pair))
    assert pair["scores"]["motion"]["n"] == 2
    assert pair["scores"]["motion"]["model_mse"] == pair["scores"]["motion"]["hold_mse"]
    # 直接消费 CLV 导出器的 JSONL，覆盖合并缺口和异常时间线。
    from fractions import Fraction
    from rci.clv.state import events

    x = [.1, 0., .1]
    samples = [(Fraction(i, 25), v) for i, v in enumerate([x, x, None, None, x, x])]
    broken = [(0, x), (1, x), (1, x), (None, x), (0, x), (Fraction(11, 10), x)]
    for stream, expected in ((samples, 2), (broken, 0)):
        lines = map(json.dumps, events(stream, "demo", 250, {}))
        report = evaluate(map(json.loads, lines))
        print("CLV export", json.dumps(report))
        assert sum(s["n"] for s in report["scores"].values()) == expected

    rows = list(trajectory())
    other = event(0, .9, kind="stream.anchor", session="other")
    assert not evaluate([rows[0], other])["scores"]
    for invalid in ([rows[0], dict(rows[1], predicted=True)],
                    [rows[0], rows[0]], [rows[0], rows[121], rows[123]],
                    [rows[0], event(1, .1, session="other")],
                    [rows[0], dict(rows[1], observed_ms=0, received_ms=0)],
                    [rows[0], dict(rows[1], features=None)]):
        try:
            evaluate(invalid)
        except ValueError:
            continue
        raise AssertionError("invalid stream accepted")


    check_reset()
    from .dual import check as check_dual
    check_dual()
    from .dedup import check as check_dedup
    check_dedup()
    from .edges import check as check_edges
    check_edges()
    hosted_edges()


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check()
    elif sys.argv[1:] == ["--codec"]:
        codec_compare()
    elif sys.argv[1:2] == ["--compare"] and len(sys.argv) == 3:
        def read_rows():
            with open(sys.argv[2], encoding="utf-8") as stream:
                yield from map(json.loads, stream)
        print(json.dumps(compare(read_rows), allow_nan=False))
    else:
        with open(sys.argv[1], encoding="utf-8") as stream:
            print(json.dumps(evaluate(map(json.loads, stream)), allow_nan=False))
