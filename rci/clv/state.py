"""Single-session visual observations with optional out-of-band prediction.

python -m rci.clv.state                     # dependency-free event checks
python -m rci.clv.state check-codec         # PyAV 16.1.0 with libx264
python -m rci.clv.state export input.mp4 > rows.jsonl 2> stats.json
python -m rci.clv.state replay rows.jsonl

python -m rci.clv.state gameplay EMPTY_DIRECTORY  # download public P1H excerpt

python -m rci.clv.state benchmark EMPTY_DIRECTORY  # requires NumPy and PyAV
python -m rci.clv.state racer EMPTY_DIRECTORY  # public Tux Racer P50/P95 check
python -m rci.clv.state paced  # public Tux Racer DTS-paced decode, PyAV only
python -m rci.clv.state burst  # virtual feature delivery stalls on public Tux Racer
Use export --batch for opt-in NumPy reduction (floating point rounding can differ).
Consume outputs only on success. Positive MV source indicates a future
reference. Keep such recordings separate from causal prediction tests.
"""
from copy import deepcopy


class VisualState:
    def __init__(self, predictor=None):
        self.predictor = predictor
        self.last = None
        self.gap = False
        self.seen = set()

    def observe(self, event):
        e = event
        if e.get("predicted") or e.get("kind") == "prediction" or e["source"] != "clv":
            return None
        if e["id"] in self.seen or e["observed_ms"] > e["received_ms"]:
            return None
        if self.last is not None:
            if e["session"] != self.last["session"]:
                raise ValueError("session")
            if (e["observed_ms"], e["revision"]) <= (self.last["observed_ms"], self.last["revision"]):
                return None
        if self.gap and e["type"] != "stream.anchor":
            return None
        if e["type"] != "stream.gap" and e["received_ms"] >= e["expires_ms"]:
            return None
        self.gap = e["type"] == "stream.gap"
        self.last = deepcopy(e)
        self.seen.add(e["id"])
        return deepcopy(e)

    def predict(self):
        snap = self.last
        if not snap or snap["type"] == "stream.gap" or not snap.get("features") or self.predictor is None:
            return None
        return self.predictor.predict(tuple(snap["features"]))


def motion_features(vectors, width, height, stats=None):
    """Block-weighted FFmpeg reference offsets, not object velocities."""
    from math import hypot

    sx = sy = length = 0.0
    count = 0
    future = False
    for mv in vectors:
        if stats is not None and mv.source > 0:
            future = True
        if mv.motion_scale <= 0:
            return None
        x = mv.motion_x / (mv.motion_scale * width)
        y = mv.motion_y / (mv.motion_scale * height)
        sx += x
        sy += y
        length += hypot(x, y)
        count += 1
    if stats is not None:
        stats['future_ref_frames'] += future
    return [sx / count, sy / count, length / count] if count else None


def events(samples, session, max_gap_ms, stats):
    """Consume (PTS in rational seconds, features or None) in display order."""
    if max_gap_ms <= 0:
        raise ValueError("max_gap_ms")
    origin = previous = None
    active = False
    revision = t = 0
    stats.update(frames=0, missing_mv=0, bad_pts=0, jumps=0, gaps=0, anchors=0)

    def event(kind, values, reason=None):
        nonlocal revision
        revision += 1
        return dict(id=f"{session}:{revision}", session=session, source="clv",
                    type=kind, revision=revision, observed_ms=t, received_ms=t,
                    expires_ms=t + max_gap_ms, gap=values is None, features=values,
                    confidence=float(values is not None), reason=reason,
                    evidence=[f"{session}/frame/{stats['frames'] - 1}"])

    for stamp, values in samples:
        stats["frames"] += 1
        stats["missing_mv"] += values is None
        reason = None
        if stamp is None or (previous is not None and stamp <= previous):
            stats["bad_pts"] += 1
            reason = "invalid_pts"
            values = None
        else:
            if origin is None:
                origin = stamp
            if previous is not None and (stamp - previous) * 1000 > max_gap_ms:
                stats["jumps"] += 1
                reason = "time_jump"
            previous = stamp
            t = int((stamp - origin) * 1000)
            if values is None:
                reason = reason or "missing_mv"
        if reason and (active or not revision):
            stats["gaps"] += 1
            yield event("stream.gap", None, reason)
            active = False
        if values is not None:
            stats["anchors"] += not active
            yield event("clv.motion" if active else "stream.anchor", values)
            active = True
    if not stats["frames"]:
        raise ValueError("empty video")


def replay(lines):
    """Validate the offline subset and pass every record through VisualState."""
    import json
    import math

    state = VisualState()
    active = False
    pairs = gaps = anchors = rows = 0
    for rows, line in enumerate(lines, 1):
        e = json.loads(line)
        values = e["features"]
        gap = e["type"] == "stream.gap"
        expected = "clv.motion" if active else "stream.anchor"
        valid = (values is None if gap else
                 e["type"] == expected and isinstance(values, list) and
                 len(values) == 3 and all(type(x) in (int, float) and math.isfinite(x)
                                          for x in values))
        if (not valid or e["gap"] is not gap or e["revision"] != rows or
                e["received_ms"] != e["observed_ms"] or state.observe(e) is None):
            raise ValueError(f"invalid CLV row {rows}")
        pairs += active and not gap
        anchors += not active and not gap
        gaps += gap
        active = not gap
    if not rows:
        raise ValueError("empty replay")
    return dict(rows=rows, pairs=pairs, gaps=gaps, anchors=anchors)


def batch_features(vectors, width, height, stats):
    """Use PyAV structured arrays. Convert before multiplying uint16 scales."""
    import numpy as np

    if not len(vectors):
        return None
    blocks = vectors.to_ndarray()
    scale = blocks["motion_scale"].astype(np.float64)
    if scale.min() <= 0:
        return None
    stats["future_ref_frames"] += bool((blocks["source"] > 0).any())
    x = blocks["motion_x"] / (scale * width)
    y = blocks["motion_y"] / (scale * height)
    return [float(x.mean()), float(y.mean()), float(np.hypot(x, y).mean())]


def benchmark(data, session, count=837, with_b=False, reference=None):
    import hashlib
    from io import BytesIO
    import json
    from statistics import median
    import numpy as np

    modes = ["off", "scalar", "batch"]
    times = {key: [] for key in modes}
    hashes = {}
    latency = {key: [] for key in modes}
    flags = None
    error = 0.0
    for rotation in (-1, 0, 1, 2):
        order = modes if rotation < 0 else modes[rotation:] + modes[:rotation]
        for mode in order:
            stats = {}
            trace = []
            samples = list(video_samples(BytesIO(data), stats, export_mvs=mode != "off",
                                         batch=mode == "batch", trace=trace))
            if bool(stats["b_frames"]) != with_b or len(trace) != count:
                raise ValueError(f"expected B={with_b}, got {stats}, frames={len(trace)}")
            if mode != "off":
                actual = [future for _, future in trace]
                if flags is None:
                    flags = actual
                if actual != flags or bool(sum(actual)) != with_b:
                    raise ValueError("future reference mismatch")
            stamps = [t for t, _ in samples]
            if reference is None:
                reference = stamps
            if stamps != reference or len(samples) != count:
                raise ValueError("clock mismatch")
            if mode != "off":
                rows = list(events(samples, session, 250, stats))
                lines = [json.dumps(row, allow_nan=False, separators=(",", ":")) for row in rows]
                report = replay(lines)
                digest = hashlib.sha256(("\n".join(lines) + "\n").encode()).hexdigest()
                if hashes.setdefault(mode, digest) != digest:
                    raise ValueError("unstable output")
                if mode == "scalar" and rotation < 0:
                    baseline, expected = rows, report
                    payload = ("\n".join(lines) + "\n").encode()
                if report != expected or len(rows) != len(baseline) or not report["pairs"]:
                    raise ValueError("different segmentation")
                for row, original in zip(rows, baseline):
                    a, b = row["features"], original["features"]
                    if dict(row, features=b) != original or (a is None) != (b is None):
                        raise ValueError("event mismatch")
                    if a is not None:
                        error = max(error, *(abs(x-y) for x, y in zip(a, b)))
                if error > 1e-12:
                    raise ValueError(f"feature error {error}")
            elif any(v is not None for _, v in samples):
                raise ValueError("unexpected control vectors")
            if rotation >= 0:
                d, f = stats["decode_ns"], stats["feature_ns"]
                latency[mode].extend(ns for ns, _ in trace)
                times[mode].append([d, f, d + f])
    medians = {k: list(map(median, zip(*runs))) for k, runs in times.items()}
    for values in latency.values():
        values.sort()
    percentiles = {k: [v[(len(v)*p+99)//100-1] for p in (50, 95)] for k, v in latency.items()}
    print("CLV-batch", json.dumps(dict(mp4=session, numpy=np.__version__, pyav=stats["pyav"],
          b_frames=stats["b_frames"], future=sum(flags), feature_p50_p95_ns=percentiles,
          runs_ns=times, median_ns=medians, jsonl=hashes, max_abs=error, replay=expected)), flush=True)
    return payload


def video_samples(source, stats, export_mvs=True, batch=False, trace=None):
    """Full decode including decoder flush. No RGB conversion or model calls."""
    from time import perf_counter_ns
    import av

    extract = batch_features if batch else motion_features
    with av.open(source) as container:
        stream = container.streams.video[0]
        codec = stream.codec_context
        if codec.name != "h264":
            raise ValueError("expected H.264")
        if export_mvs:
            codec.options = {**codec.options, "flags2": "+export_mvs"}
        codec.thread_count = 1
        stats.update(future_ref_frames=0, b_frames=0, pyav=av.__version__, codec=codec.name, stream=stream.index,
                     time_base=str(stream.time_base), width=codec.width, height=codec.height,
                     demux_ns=0, decode_ns=0, feature_ns=0, rgb_ns=0, model_calls=0)
        packets = iter(container.demux(stream))
        while True:
            start = perf_counter_ns()
            packet = next(packets, None)
            stats["demux_ns"] += perf_counter_ns() - start
            if packet is None:
                break
            start = perf_counter_ns()
            frames = packet.decode()
            stats["decode_ns"] += perf_counter_ns() - start
            for frame in frames:
                before = stats["future_ref_frames"]
                start = perf_counter_ns()
                stats["b_frames"] += frame.pict_type == av.video.frame.PictureType.B
                stamp = None if frame.pts is None else frame.pts * frame.time_base
                vectors = frame.side_data.get("MOTION_VECTORS")
                values = extract(() if vectors is None or frame.is_corrupt else vectors,
                                         frame.width, frame.height, stats)
                elapsed = perf_counter_ns() - start
                stats["feature_ns"] += elapsed
                if trace is not None:
                    trace.append((elapsed, stats["future_ref_frames"] - before))
                yield stamp, values


def cli():
    import argparse
    import hashlib
    import json
    import sys

    parser = argparse.ArgumentParser(description="CLV-01 candidate JSONL")
    parser.add_argument("mode", choices=("export", "replay"))
    parser.add_argument("path")
    parser.add_argument("--batch", action="store_true", help="NumPy motion reduction for export")
    parser.add_argument("--max-gap-ms", type=int, default=250)
    args = parser.parse_args()
    if args.mode == "replay":
        with open(args.path, encoding="utf-8") as lines:
            print(json.dumps(replay(lines)))
        return
    digest = hashlib.sha256()
    with open(args.path, "rb") as source:
        for chunk in iter(lambda: source.read(1 << 20), b""):
            digest.update(chunk)
        source.seek(0)
        session = digest.hexdigest()
        stats = dict(batch=args.batch, sha256=session, dimension=3, max_gap_ms=args.max_gap_ms,
                     schema="clv-motion-draft-1", units=["dx/w", "dy/h", "norm"])
        for row in events(video_samples(source, stats, batch=args.batch), session, args.max_gap_ms, stats):
            print(json.dumps(row, allow_nan=False, separators=(",", ":")))
    print(json.dumps(stats), file=sys.stderr)
    if not stats["anchors"]:
        raise ValueError("no usable vectors with valid timestamps")


def synthetic_video(bframes):
    """Encode deterministic moving luma texture, without an external recording."""
    from io import BytesIO
    import av

    output = BytesIO()
    with av.open(output, "w", format="mp4") as container:
        stream = container.add_stream("libx264", rate=25)
        stream.width, stream.height = 320, 192
        stream.pix_fmt = "yuv420p"
        stream.codec_context.thread_count = 1
        stream.options = {"x264-params": f"bframes={bframes}:b-adapt=0:keyint=25:scenecut=0"}
        texture = bytes((x * 17 ^ (x // 13) * 41) % 220 + 16 for x in range(320))
        for i in range(75):
            frame = av.VideoFrame(320, 192, "yuv420p")
            frame.pts = i
            y, u, v = frame.planes
            buf = bytearray(y.buffer_size)
            for line in range(192):
                offset = (line // 8 * 7 + i * 3) % 320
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


def check_codec():
    import hashlib
    import json
    from io import BytesIO
    from fractions import Fraction

    for bf in (0, 2):
        data = synthetic_video(bf)
        session = hashlib.sha256(data).hexdigest()
        baseline = {}
        raw = list(video_samples(BytesIO(data), baseline, export_mvs=False))
        assert [t for t, _ in raw] == [Fraction(i, 25) for i in range(75)]
        assert all(value is None for _, value in raw)
        assert bool(baseline["b_frames"]) == bool(bf)
        outputs = []
        for _ in range(2):
            stats = {}
            samples = list(video_samples(BytesIO(data), stats))
            assert [t for t, _ in samples] == [t for t, _ in raw]
            assert any(v and v[2] > 0 for _, v in samples)
            lines = [json.dumps(row, allow_nan=False, separators=(",", ":"))
                     for row in events(samples, session, 250, stats)]
            report = replay(lines)
            assert stats["bad_pts"] == 0 and stats["missing_mv"] >= 3
            assert report["pairs"] == 75 - stats["missing_mv"] - stats["anchors"] > 0
            outputs.append(lines)
        assert outputs[0] == outputs[1]
        assert bool(stats["future_ref_frames"]) == bool(bf)
        check_files(data, outputs[0], report, session)
        stats.update(sha256=session, replay=report, control_decode_ns=baseline["decode_ns"],
                     repeat_equal=True, cli_equal=True)
        print("CLV-H264", json.dumps(stats))


def check_files(data, expected, report, session):
    """Check the public CLI, including metadata separation and byte stability."""
    import json
    from pathlib import Path
    import subprocess
    import sys
    import tempfile

    command = [sys.executable, "-m", "rci.clv.state"]
    with tempfile.TemporaryDirectory() as folder:
        video = Path(folder) / "test.mp4"
        rows = Path(folder) / "features.jsonl"
        video.write_bytes(data)
        for _ in range(2):
            result = subprocess.run(command + ["export", str(video)], capture_output=True,
                                    check=True, timeout=15)
            assert json.loads(result.stderr)["sha256"] == session
            assert result.stdout == ("\n".join(expected) + "\n").encode()
            rows.write_bytes(result.stdout)
        assert json.loads(subprocess.check_output(command + ["replay", str(rows)],
                                                  timeout=15)) == report


def gameplay(directory, compare=False):
    """Re-encode the P1H public excerpt; keep video in temporary storage.

    Xbox México, Xbox Masterclass https://www.youtube.com/watch?v=T1Ua2SVUhYw&t=68s
    https://commons.wikimedia.org/wiki/File:Minecraft_Beta_Gameplay.webm
    CC BY 3.0 https://creativecommons.org/licenses/by/3.0/
    Changes: remove audio, resize to 640x360, CFR 60, H.264 without B frames.
    """
    import hashlib
    import json
    from fractions import Fraction
    from io import BytesIO
    from pathlib import Path
    from urllib.request import Request, urlopen
    import av

    directory = Path(directory)
    url = "https://upload.wikimedia.org/wikipedia/commons/5/5a/Minecraft_Beta_Gameplay.webm"
    request = Request(url, headers={"User-Agent": "RCI-Research/1.0 (https://github.com/San-Lins/RCI)"})
    with urlopen(request, timeout=25) as response:
        raw = response.read(16 << 20)
    if len(raw) >= 16 << 20 or not raw.startswith(bytes.fromhex("1a45dfa3")):
        raise ValueError("unexpected WebM")
    original = hashlib.sha256(raw).hexdigest()
    if original != "dab1b8f52bf86753b6c4cabf34bb9d626ffd350f2a6c457f8a20f0c4a192111f":
        raise ValueError("P1H WebM SHA-256 mismatch")
    print("CLV-source", original, flush=True)
    out = BytesIO()
    with av.open(BytesIO(raw), format="webm") as source, av.open(out, "w", format="mp4") as target:
        stream = target.add_stream("libx264", rate=60)
        stream.width, stream.height, stream.pix_fmt = 640, 360, "yuv420p"
        stream.codec_context.thread_count = 1
        stream.options = {"crf": "20", "preset": "veryfast",
                          "x264-params": "bframes=0:ref=1:keyint=120:scenecut=0:asm=0"}
        count = 0
        for frame in source.decode(video=0):
            if count >= 837 or (frame.width, frame.height) != (1920, 1080):
                raise ValueError("unexpected source size")
            if count == 0:
                start = frame.pts * frame.time_base
            if abs(frame.pts * frame.time_base - start - Fraction(count, 60)) > Fraction(2, 1000):
                raise ValueError("source clock drift")
            scaled = frame.reformat(640, 360, format="yuv420p")
            scaled.pts, scaled.time_base = count, Fraction(1, 60)
            for packet in stream.encode(scaled):
                target.mux(packet)
            count += 1
        if count != 837:
            raise ValueError(f"unexpected frame count {count}")
        for packet in stream.encode():
            target.mux(packet)
    data = out.getvalue()
    session = hashlib.sha256(data).hexdigest()
    if compare:
        benchmark(data, session)
        return
    result = dict(source_sha256=original, sha256=session, runs=[])
    previous = None
    for enabled in (False, True, True, False):
        stats = dict(export_mvs=enabled)
        samples = list(video_samples(BytesIO(data), stats, export_mvs=enabled))
        if [t for t, _ in samples] != [Fraction(i, 60) for i in range(count)]:
            raise ValueError("unexpected output clock")
        if stats["b_frames"] or stats["future_ref_frames"]:
            raise ValueError("future reference")
        if enabled:
            lines = [json.dumps(row, allow_nan=False, separators=(",", ":"))
                     for row in events(samples, session, 250, stats)]
            report = replay(lines)
            if not report["pairs"] or report["pairs"] != count - stats["missing_mv"] - stats["anchors"]:
                raise ValueError("pair accounting")
            result["replay"] = report
            payload = ("\n".join(lines) + "\n").encode()
            if previous is not None and previous != payload:
                raise ValueError("non-reproducible features")
            previous = payload
        elif any(v is not None for _, v in samples):
            raise ValueError("control exported vectors")
        result["runs"].append(stats)
    result["jsonl_sha256"] = hashlib.sha256(previous).hexdigest()
    with (directory / "features.jsonl").open("xb") as file:
        file.write(previous)
    print("CLV-game", json.dumps(result), flush=True)


def latency_summary(values):
    """Nearest-rank P50/P95/max, nanoseconds in, milliseconds out."""
    ordered = sorted(values)
    return [round(ordered[(len(ordered)*p + 99)//100 - 1] / 1e6, 4)
            for p in (50, 95, 100)] if ordered else []


def paced_replay(data, stamps, bf):
    """DTS-paced, single-thread decode. Match each displayed PTS to its packet."""
    import hashlib
    from io import BytesIO
    import json
    from time import perf_counter_ns as clock, sleep
    import av

    pending, seen, displayed = {}, set(), []
    late, calls, wall, advance, ahead, tail = [], [], [], [], [], []
    first = last = frontier = None
    b_count = 0
    with av.open(BytesIO(data)) as container:
        stream = container.streams.video[0]
        codec = stream.codec_context
        codec.thread_count = 1
        codec.options = {**codec.options, "flags2": "+export_mvs"}
        for packet in container.demux(stream):
            flush = packet.size == 0
            if not flush:
                if packet.pts is None or packet.dts is None:
                    raise ValueError("missing packet timestamp")
                pts = packet.pts * packet.time_base
                dts = packet.dts * packet.time_base
                if pts in seen or (last is not None and dts <= last):
                    raise ValueError("duplicate PTS or non-increasing DTS")
                if first is None:
                    first, epoch = dts, clock()
                last = dts
                seen.add(pts)
                frontier = pts if frontier is None else max(frontier, pts)
                deadline = epoch + round((dts - first) * 1_000_000_000)
                remaining = deadline - clock()
                if remaining > 0:
                    sleep(remaining / 1e9)
            start = clock()
            frames = packet.decode()
            end = clock()
            if not flush:
                pending[pts] = (start, dts)
                late.append(max(0, start - deadline))
                calls.append(end - start)
            for frame in frames:
                stamp = frame.pts * frame.time_base
                if frame.is_corrupt or stamp not in pending:
                    raise ValueError("unmatched output")
                sent, origin = pending.pop(stamp)
                displayed.append(stamp)
                b_count += int(frame.pict_type == av.video.frame.PictureType.B)
                if flush:
                    tail.append((end - sent) / 1e6)
                else:
                    wall.append(end - sent)
                    advance.append(round((last - origin) * 1_000_000_000))
                    ahead.append(round((frontier - stamp) * 1_000_000_000))
    if (pending or displayed != stamps or len(stamps) != 600 or
            bool(b_count) != bool(bf) or not wall or
            (not bf and (any(advance) or any(ahead))) or
            (bf and (not any(advance) or not any(ahead)))):
        raise ValueError("incomplete or unexpected reordering")
    metrics = dict(schedule=late, decode=calls, packet_to_output=wall,
                   dts_advance=advance, pts_lookahead=ahead)
    print("CLV-paced", json.dumps(dict(sha256=hashlib.sha256(data).hexdigest(),
          b_frames=b_count, packets=len(calls), steady=len(wall), flush_ms=tail,
          ms={k: latency_summary(v) for k, v in metrics.items()})), flush=True)


class FeatureWindow:
    """Optional clock-driven guard for ordered, self-contained motion samples only."""

    def __init__(self):
        self.state = VisualState()
        self.now = -1
        self.closed_until = -1

    def tick(self, now):
        if now < self.now:
            raise ValueError("clock rollback")
        self.now = now
        last = self.state.last
        if not last or self.state.gap or now < last["expires_ms"]:
            return None
        deadline = last["expires_ms"]
        gap = dict(last, type="stream.gap", id="timeout/" + last["id"],
                   observed_ms=deadline, received_ms=now, expires_ms=deadline,
                   features=None, gap=True, confidence=0.0, reason="expired")
        accepted = self.state.observe(gap)
        if accepted is None:
            raise RuntimeError("timeout not recorded")
        self.closed_until = deadline
        return accepted

    def deliver(self, row, now):
        """Drive tick before delivery. Recovery requires a post-cutoff feature."""
        if now != self.now:
            raise ValueError("tick first")
        t = row["observed_ms"]
        if t < self.closed_until or t > row["received_ms"] or row["received_ms"] > now:
            return None
        if row["type"] not in ("stream.gap", "stream.anchor", "clv.motion"):
            raise ValueError("not a motion observation")
        if row["type"] != "stream.gap" and (now >= row["expires_ms"] or
                                             not row.get("features")):
            return None
        if self.state.gap and row["type"] == "clv.motion":
            # Each independent coded-motion statistic can seed a new segment.
            row = dict(row, type="stream.anchor")
        return self.state.observe(row)


def batch_tail(trace):
    """At equal delivery time, retain only the final accepted state for action."""
    from itertools import groupby
    return [list(group)[-1] for _, group in groupby(trace, key=lambda item: item[0])]


def pulse_score(trace, evidence, start, stop, delay):
    """Ground truth labels affect scoring only, never admission or batching."""
    retained = any(start <= t < stop for _, t in evidence)
    first = next((now for now, t in trace if start <= t < stop), None)
    if first is None:
        return "miss", retained
    if not retained or first < start:
        raise AssertionError("invalid trace")
    return ("timely" if first + delay < stop else "late"), retained


def pulse_replay(rows):
    import json

    if any(row["gap"] for row in rows[149:189]):
        raise ValueError("pulse region must have continuous observations")
    clock = [row["observed_ms"] for row in rows]
    for pause in (0, 50, 100, 250, 500):
        fifo, latest = [], []
        burst_trial(rows, pause, "fifo", fifo)
        burst_trial(rows, pause, "latest", latest)
        tail = batch_tail(fifo)
        if tail != latest:
            raise AssertionError("trace mismatch on continuous burst")
        for name, action, evidence in (("fifo", fifo, fifo), ("latest", latest, latest),
                                       ("split", tail, fifo)):
            for delay in (0, 10):
                totals = dict(timely=0, late=0, miss=0, retained=0)
                by_width = {}
                for width in (1, 2, 4, 8):
                    counts = dict.fromkeys(totals, 0)
                    for index in range(150, 180):
                        result, kept = pulse_score(action, evidence, clock[index],
                                                   clock[index + width], delay)
                        counts[result] += 1
                        counts["retained"] += int(kept)
                    by_width[width] = list(counts.values())
                    for key in totals:
                        totals[key] += counts[key]
                if pause == 0 and totals["timely"] != 120:
                    raise AssertionError("control failed")
                print("CLV-pulse", pause, name, delay, json.dumps([totals, by_width]))


def check_pulse():
    group = [(50, 10), (50, 30), (50, 50)]
    last = batch_tail(group)
    assert pulse_score(group, group, 10, 30, 0) == ("late", True)
    assert pulse_score(last, last, 10, 30, 0) == ("miss", False)
    assert pulse_score(last, group, 10, 30, 0) == ("miss", True)
    assert pulse_score(last, group, 50, 60, 9) == ("timely", True)
    assert pulse_score(last, group, 50, 60, 10) == ("late", True)


def burst_trial(rows, pause, policy, trace=None):
    from itertools import groupby

    release = 2500 + pause
    guard = FeatureWindow()
    state = guard.state
    out = dict(peak=0, expired=0, cutoff=0, skipped=0, stale_ms=0,
               timeout=0, first_age=None, accepted=0)
    def arrival(row):
        t = row["observed_ms"]
        return release if 2500 <= t < release else t

    for now, group in groupby(rows, arrival):
        batch = list(group)
        out["peak"] = max(out["peak"], len(batch))
        if state.last and not state.gap:
            due = state.last["expires_ms"]
            if due <= now:
                cleared = now
                if policy != "original":
                    scheduled = min(now, due + (30 if policy == "delayed" else 0))
                    timeout = guard.tick(scheduled)
                    if timeout is None or not state.gap:
                        raise AssertionError("timeout")
                    out["timeout"] += 1
                    cleared = timeout["received_ms"]
                out["stale_ms"] += cleared - due
        if policy != "original":
            guard.tick(now)
        for index, raw in enumerate(batch):
            row = dict(raw, received_ms=now)
            gap = row["type"] == "stream.gap"
            expired = not gap and now >= row["expires_ms"]
            if expired:
                out["expired"] += 1
            elif not gap and row["observed_ms"] < guard.closed_until:
                out["cutoff"] += 1
            elif (policy == "latest" and not gap and index + 1 < len(batch)
                  and batch[index + 1]["type"] == "clv.motion"):
                out["skipped"] += 1
                continue
            accepted = state.observe(row) if policy == "original" else guard.deliver(row, now)
            if accepted and expired:
                raise AssertionError("stale delivery")
            if accepted and not gap:
                if trace is not None:
                    trace.append((now, accepted["observed_ms"]))
                out["accepted"] += 1
                if now >= release and out["first_age"] is None:
                    out["first_age"] = now - row["observed_ms"]
    if not state.last or state.last["id"] != rows[-1]["id"]:
        raise AssertionError("did not recover")
    return out


def burst_replay(data, stamps):
    import hashlib
    from io import BytesIO
    import json

    stats = {}
    samples = list(video_samples(BytesIO(data), stats))
    if stats["b_frames"] or stats["future_ref_frames"] or [t for t, _ in samples] != stamps:
        raise ValueError("expected display-ordered no-B input")
    session = hashlib.sha256(data).hexdigest()
    rows = list(events(samples, session, 250, stats))
    lines = [json.dumps(r, separators=(",", ":")) for r in rows]
    original = hashlib.sha256(("\n".join(lines) + "\n").encode()).hexdigest()
    print("CLV-input", session, original, stats["time_base"], replay(lines))
    if original != "af99f7d33a387b2b9c3f0ea48da343e1b9b04e09552fb73c58bb5f988aceb0a0":
        raise ValueError("unexpected racer features")
    for row in rows:
        row["expires_ms"] = row["observed_ms"] + 100
    pulse_replay(rows)
    for pause in (0, 50, 100, 250, 500):
        results = [burst_trial(rows, pause, p) for p in ("original", "fifo", "latest", "delayed")]
        print("CLV-burst", pause, json.dumps(results), flush=True)
        for result in results:
            if sum(result[k] for k in ("accepted", "skipped", "cutoff", "expired")) != 595:
                raise AssertionError("unaccounted observations")
        if results[3]["stale_ms"] != min(30, results[0]["stale_ms"]):
            raise AssertionError("delayed expiry mismatch")
        if pause >= 100 and not (results[0]["stale_ms"] and results[1]["timeout"] == 1
                                 and results[2]["timeout"] == 1):
            raise AssertionError("missing timeout")


def check_window():
    window = FeatureWindow()
    a = dict(id="a", session="s", source="clv", observed_ms=0, received_ms=0,
             expires_ms=100, revision=1, type="stream.anchor", features=[0., 0., 0.])
    window.tick(0)
    assert window.deliver(a, 0)
    assert window.tick(99) is None and window.tick(100)["type"] == "stream.gap"
    assert window.tick(100) is None and window.state.predict() is None
    late = dict(a, id="b", observed_ms=90, received_ms=100, expires_ms=190, revision=2)
    assert window.deliver(late, 100) is None
    fresh = dict(late, observed_ms=100, type="clv.motion", expires_ms=200)
    assert window.deliver(dict(fresh, predicted=True), 100) is None
    assert window.deliver(fresh, 100)["type"] == "stream.anchor"
    assert window.deliver(fresh, 100) is None
    assert window.tick(190) is None
    assert window.deliver(dict(late, id="c"), 190) is None
    delayed = window.tick(230)
    assert delayed["observed_ms"] == 200 and delayed["received_ms"] == 230
    assert window.tick(231) is None


def racer(directory, paced=False, burst=False):
    """Sunspire Studios, Tux Racer, Ingo's Speedway (GPL-2.0-or-later).
    https://commons.wikimedia.org/wiki/File:Tux_Racer_gameplay_(Ingo%27s_Speedway).webm
    Temporary, silent 640x360 transcodes. Save only no-B scalar observations.
    """
    import hashlib
    from fractions import Fraction
    from io import BytesIO
    from pathlib import Path
    from urllib.request import Request, urlopen
    import av

    url = "https://upload.wikimedia.org/wikipedia/commons/d/de/Tux_Racer_gameplay_%28Ingo%27s_Speedway%29.webm"
    req = Request(url, headers={"User-Agent": "RCI-Research/1.0 (https://github.com/San-Lins/RCI)"})
    with urlopen(req, timeout=25) as response:
        raw = response.read(16 << 20)
    if len(raw) >= 16 << 20 or not raw.startswith(bytes.fromhex("1a45dfa3")):
        raise ValueError("unexpected WebM")
    digest = hashlib.sha256(raw).hexdigest()
    if digest != "2bd3de57b4bcfd359e42c69cb84ada87b9532d9bf2db0ce39430ae30ae174aa2":
        raise ValueError("unexpected Tux Racer digest")
    print("CLV-source", digest, flush=True)
    for bf in (0, 2):
        output = BytesIO()
        stamps = []
        with av.open(BytesIO(raw), format="webm") as src, av.open(output, "w", format="mp4") as dst:
            rate = src.streams.video[0].average_rate or 30
            stream = dst.add_stream("libx264", rate=rate)
            stream.width, stream.height, stream.pix_fmt = 640, 360, "yuv420p"
            codec = stream.codec_context
            codec.thread_count = 1
            codec.max_b_frames = bf
            codec.time_base = Fraction(1, 1000)
            stream.options = {"crf": "20", "preset": "veryfast",
                              "x264-params": f"bframes={bf}:b-adapt=0:ref=1:keyint=120:scenecut=0:asm=0"}
            for frame in src.decode(video=0):
                stamp = frame.pts * frame.time_base
                if not stamps:
                    first = stamp
                stamps.append(stamp - first)
                scaled = frame.reformat(640, 360, format="yuv420p")
                # VP8 decodes to I/P pictures. Let x264 choose its own picture types.
                scaled.pict_type = av.video.frame.PictureType.NONE
                scaled.time_base = Fraction(1, 1000)
                scaled.pts = int(stamps[-1] * 1000)
                for packet in stream.encode(scaled):
                    dst.mux(packet)
                if len(stamps) == 600:
                    break
            for packet in stream.encode():
                dst.mux(packet)
        data = output.getvalue()
        print("CLV-rate", rate, stamps[-1], flush=True)
        if burst:
            burst_replay(data, stamps)
            return
        if paced:
            paced_replay(data, stamps, bf)
            continue
        payload = benchmark(data, hashlib.sha256(data).hexdigest(), 600, bool(bf), stamps)
        if not bf:
            observations = payload
    if paced:
        return
    with (Path(directory) / "racer.jsonl").open("xb") as file:
        file.write(observations)


def hosted_gameplay():
    """Temporary hosted run of the Tux Racer experiment."""
    import os
    import subprocess
    import sys
    import tempfile
    if (os.getenv("GITHUB_REPOSITORY") != "San-Lins/RCI" or
            os.getenv("RUNNER_ENVIRONMENT") != "github-hosted" or
            os.getenv("GITHUB_JOB") != "replay"):
        return
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run([sys.executable, "-m", "pip", "install", "--isolated",
                        "--only-binary=:all:", "--no-deps", "--no-cache-dir",
                        "--target", folder, "av==16.1.0"], check=True, timeout=40)
        subprocess.run([sys.executable, "-m", "rci.clv.state", "burst"],
                       env=dict(os.environ, PYTHONPATH=folder), check=True, timeout=95)


def check_offline():
    check_pulse()
    check_window()
    assert latency_summary(range(1_000_000, 21_000_000, 1_000_000)) == [10, 19, 20]
    import json
    from fractions import Fraction
    from types import SimpleNamespace

    mv = SimpleNamespace(motion_x=2, motion_y=0, motion_scale=2)
    x = motion_features([mv], 10, 10)
    assert x == [0.1, 0.0, 0.1]
    assert motion_features([], 10, 10) is None
    samples = [(Fraction(i, 25), v) for i, v in enumerate([x, x, None, None, x, x])]
    stats = {}
    rows = list(events(samples, "demo", 250, stats))
    assert rows == list(events(samples, "demo", 250, {}))
    assert stats["missing_mv"] == 2 and rows[2]["features"] is None
    assert replay(map(json.dumps, rows)) == dict(rows=5, pairs=2, gaps=1, anchors=2)
    broken = [(0, x), (1, x), (1, x), (None, x), (0, x), (Fraction(11, 10), x)]
    result = replay(map(json.dumps, events(broken, "demo", 250, stats)))
    assert stats["bad_pts"] == 3 and stats["jumps"] == 1
    assert result == dict(rows=5, pairs=0, gaps=2, anchors=3)
    for invalid in (dict(rows[3], type="clv.motion"), dict(rows[3], features=[0])):
        try:
            replay(map(json.dumps, rows[:3] + [invalid]))
        except ValueError:
            continue
        raise AssertionError("invalid recovery accepted")
    print("CLV-01: deterministic replay, 5 rows / 2 pairs; broken clock / 0 pairs")


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["burst"]:
        racer(None, burst=True)
        sys.exit(0)
    if sys.argv[1:] == ["paced"]:
        racer(None, paced=True)
        sys.exit(0)
    if len(sys.argv) == 3 and sys.argv[1] == "racer":
        racer(sys.argv[2])
        sys.exit(0)
    if len(sys.argv) == 3 and sys.argv[1] in ("gameplay", "benchmark"):
        gameplay(sys.argv[2], compare=sys.argv[1] == "benchmark")
        sys.exit(0)
    if sys.argv[1:] == ["check-codec"]:
        check_codec()
        sys.exit(0)
    if len(sys.argv) > 1:
        cli()
        sys.exit(0)
    check_offline()
    hosted_gameplay()
    state = VisualState()
    e = dict(id="a", session="s", source="clv", observed_ms=1, received_ms=2,
             expires_ms=10, revision=1, type="stream.anchor", evidence=["a"])
    assert state.observe(e) == e
    assert state.observe(e) is None
    assert state.observe(dict(e, id="b", observed_ms=0)) is None
    assert state.observe(dict(e, id="c", observed_ms=2, predicted=True)) is None
