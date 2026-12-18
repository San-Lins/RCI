"""Offline, one runtime per session. Actions simulate audio commands."""


class Runtime:
    def __init__(self):
        self.session = None
        self.order = (-1, -1)
        self.seen = set()
        self.active = None
        self.gap = False

    def stop(self):
        if self.active is None:
            return []
        self.active = None
        return ["stop"]

    def tick(self, now_ms):
        return self.stop() if self.active and now_ms >= self.active["expires_ms"] else []

    def accept_result(self, basis_id, now_ms):
        return bool(self.active and self.active["id"] == basis_id and now_ms < self.active["expires_ms"])

    def ingest(self, event, now_ms):
        actions = self.tick(now_ms)
        e = event
        if e["source"] != "clv" or e.get("predicted") or e.get("kind") == "prediction":
            return actions
        if self.session not in (None, e["session"]) or e["id"] in self.seen:
            return actions
        order = (e["observed_ms"], e["revision"])
        if order <= self.order or not e["observed_ms"] <= e["received_ms"] <= now_ms:
            return actions
        kind = e["type"]
        if kind != "stream.gap" and now_ms >= e["expires_ms"]:
            return actions
        if self.gap and kind != "stream.anchor":
            return actions
        self.session, self.order = e["session"], order
        self.seen.add(e["id"])
        self.gap = kind == "stream.gap"
        if kind in ("stream.gap", "stamina.recovered"):
            actions.extend(self.stop())
        elif kind == "stamina.low":
            if self.active is None:
                actions.append("speak")
            self.active = dict(e)
        return actions


class _PlaybackSimulation:
    """Serialized virtual callbacks. Each pull hands off one indivisible block.

    A low-to-low refresh keeps the same spoken warning. Only synthesis
    results based on the latest observation may add more blocks.
    """

    def __init__(self, runtime, capacity=16):
        from collections import deque

        self.runtime = runtime
        self.pending = deque()
        self.capacity = capacity
        self.stops = []

    def advance(self, now_ms, event=None):
        actions = (self.runtime.tick(now_ms) if event is None
                   else self.runtime.ingest(event, now_ms))
        if "stop" in actions:
            self.stops.append((now_ms, len(self.pending)))
            self.pending.clear()
        return actions

    def submit(self, basis_id, block, now_ms):
        if not self.runtime.accept_result(basis_id, now_ms):
            return False
        if len(self.pending) >= self.capacity:
            return False
        self.pending.append(block)
        return True

    def pull(self, now_ms, *, check_deadline=True):
        # Disable only for the delayed scheduler control experiment.
        if check_deadline:
            self.advance(now_ms)
        return self.pending.popleft() if self.pending else None


class _SpeechSimulation(_PlaybackSimulation):
    """Model a device that optionally discards blocks before their first sample."""

    def __init__(self, runtime, block_ms, *, flush=False):
        super().__init__(runtime)
        self.block_ms = block_ms
        self.flush = flush
        self.last_callback = None
        self.intervals = []
        self.busy_until = 0
        self.claim_end = None
        self.candidate = None

    def advance(self, now_ms, event=None):
        previous = self.runtime.order
        active = self.runtime.active
        actions = super().advance(now_ms, event)
        if self.flush and "stop" in actions and self.busy_until > now_ms:
            # At a block boundary the stop precedes the next sample.
            self.busy_until = now_ms + (self.busy_until - now_ms) % self.block_ms
            if self.claim_end is not None and self.claim_end > self.busy_until:
                self.claim_end = None
        # Only accepted observations move order. A tick alone proves no recovery.
        if self.runtime.order != previous:
            kind = event["type"]
            if kind in ("stream.gap", "stamina.low"):
                self.candidate = None
            if (kind == "stamina.recovered" and "stop" in actions
                    and active and now_ms < active["expires_ms"]
                    and self.claim_end is not None):
                # An in-flight claim will finish even after the software stop.
                self.candidate = (event["id"], event["expires_ms"], self.busy_until)
        if "stop" in actions:
            self.claim_end = None
        return actions

    def take_correction(self, now_ms):
        """Consume the recovery evidence once, without issuing a v1 action."""
        if self.candidate and now_ms < self.candidate[2]:
            return None
        candidate, self.candidate = self.candidate, None
        if candidate and now_ms < candidate[1]:
            return candidate[0]
        return None

    def render(self, now_ms):
        if now_ms < self.busy_until:
            raise ValueError("previous block still playing")
        return self._handoff(now_ms)

    def adaptive_refill(self, now_ms):
        """Use only completed callback intervals, never future timestamps."""
        if self.last_callback is not None:
            self.intervals.append(now_ms - self.last_callback)
            self.intervals = self.intervals[-3:]
        self.last_callback = now_ms
        worst = max(self.intervals, default=self.block_ms)
        blocks = (worst + self.block_ms - 1) // self.block_ms
        depth = min(4, max(2, blocks + 1))
        self.refill(now_ms, depth)
        return depth

    def refill(self, now_ms, depth):
        """Fill whole free slots. Depth includes the block currently playing."""
        self.advance(now_ms)
        while self.busy_until <= now_ms + (depth - 1) * self.block_ms:
            if self._handoff(now_ms) is None:
                break

    def _handoff(self, now_ms):
        block = self.pull(now_ms)
        if block is not None:
            self.busy_until = max(now_ms, self.busy_until) + self.block_ms
            if block == "claim_end" and self.claim_end is None:
                self.claim_end = self.busy_until
        return block


class _ReceiptSimulation(_SpeechSimulation):
    """Wait for a device report before assuming a stopped claim was audible.

    The device reports the final retained block boundary, including any
    currently playing block. Without a report, reserve the original device
    interval and suppress speculative corrections. Per-session IDs are unique.
    """

    def __init__(self, runtime, block_ms):
        super().__init__(runtime, block_ms)
        self.waiting = None

    def advance(self, now_ms, event=None):
        claim_end = self.claim_end
        actions = super().advance(now_ms, event)
        if self.candidate is None:
            self.waiting = None
        elif "stop" in actions:
            self.waiting = (self.candidate[0], now_ms, claim_end)
        return actions

    def acknowledge(self, recovery_id, retained_until, now_ms):
        if not self.waiting or recovery_id != self.waiting[0]:
            return False
        _, stopped, claim_end = self.waiting
        _, expires, original_end = self.candidate
        if (now_ms < stopped or not min(stopped, original_end) <= retained_until <= original_end
                or (original_end - retained_until) % self.block_ms):
            return False
        self.waiting = None
        self.busy_until = retained_until
        if retained_until < claim_end or now_ms >= expires:
            self.candidate = None
        else:
            self.candidate = (recovery_id, expires, max(retained_until, now_ms))
        return True

    def take_correction(self, now_ms):
        if self.waiting:
            if now_ms >= self.candidate[1]:
                self.waiting = self.candidate = None
            return None
        return super().take_correction(now_ms)


class _ProgressSimulation(_ReceiptSimulation):
    """Fallback using a per-utterance count of completed, not submitted, blocks.

    Assumes FIFO playback, tail-only cancellation and a bounded device drain.
    Progress never shortens the reserved device interval.
    """

    def __init__(self, runtime, block_ms):
        super().__init__(runtime, block_ms)
        self.utterance = None
        self.delivered = 0
        self.marker = None
        self.snapshot = (-1, 0)

    def advance(self, now_ms, event=None):
        actions = super().advance(now_ms, event)
        if "speak" in actions:
            self.utterance = event["id"]
            self.delivered = 0
            self.marker = None
            self.snapshot = (-1, 0)
        return actions

    def _handoff(self, now_ms):
        block = super()._handoff(now_ms)
        if block is not None:
            self.delivered += 1
            if block == "claim_end" and self.marker is None:
                self.marker = self.delivered
        return block

    def progress(self, utterance, completed, sampled_ms, now_ms):
        if not self.waiting or utterance != self.utterance or self.marker is None:
            return False
        _, stopped, claim_end = self.waiting
        _, expires, drain = self.candidate
        previous_ms, previous_count = self.snapshot
        if (not stopped <= sampled_ms <= now_ms < expires
                or sampled_ms <= previous_ms or type(completed) is not int
                or not previous_count <= completed <= self.delivered
                or (completed >= self.marker and sampled_ms < claim_end)
                or (completed == self.delivered and sampled_ms < drain)):
            return False
        self.snapshot = (sampled_ms, completed)
        if completed < self.marker and sampled_ms >= drain:
            # The reserved interval has elapsed and the device confirms a short prefix.
            self.candidate = self.waiting = None
        return True

    def take_correction(self, now_ms):
        if (self.waiting and self.marker is not None and self.snapshot[1] >= self.marker
                and now_ms >= max(self.candidate[2], self.snapshot[0])):
            self.waiting = None
        return super().take_correction(now_ms)


class _SequencedProgress(_ProgressSimulation):
    """Trust per-utterance FIFO counts, not the device clock.

    A local delivery bound is needed only to conclude a short prefix is final.
    Without that bound incomplete counts remain unknown.
    """

    def __init__(self, runtime, block_ms, *, delivery_bound_ms=None):
        super().__init__(runtime, block_ms)
        self.delivery_bound_ms = delivery_bound_ms
        self.last_sequence = -1

    def advance(self, now_ms, event=None):
        actions = super().advance(now_ms, event)
        if "speak" in actions:
            self.last_sequence = -1
        return actions

    def report(self, utterance, sequence, completed, now_ms):
        if not self.waiting or utterance != self.utterance or self.marker is None:
            return False
        _, stopped, claim_end = self.waiting
        _, expires, drain = self.candidate
        prior_time, prior_count = self.snapshot
        if (type(sequence) is not int or sequence <= self.last_sequence
                or type(completed) is not int or not prior_count <= completed <= self.delivered
                or not max(stopped, prior_time) <= now_ms < expires
                or (completed >= self.marker and now_ms < claim_end)
                or (completed == self.delivered and now_ms < drain)):
            return False
        self.last_sequence = sequence
        self.snapshot = (now_ms, completed)
        if (completed < self.marker and self.delivery_bound_ms is not None
                and now_ms - self.delivery_bound_ms >= drain):
            self.candidate = self.waiting = None
        return True


def _pcm_stream(events, clips, rate, duration_ms, marks):
    """Offline mono s16le. Consume each yielded block before requesting the next.

    Events arrive in received_ms order. Sink completion is not speaker feedback.
    """
    rt = Runtime()
    events = iter(events)
    event = next(events, None)
    claim, advice, correction = clips
    warning = claim + advice
    audio, offset, mode = b"", 0, None
    confirmed = False
    correction_until = 0
    for ms in range(0, duration_ms, 10):
        start = ms * rate // 1000
        end = min(ms + 10, duration_ms) * rate // 1000
        if rt.tick(ms):
            audio, mode, confirmed = b"", None, False
            marks.append(("expired", start))
        if mode == "correction" and ms >= correction_until:
            audio, mode = b"", None
            marks.append(("correction_expired", start))
        while event is not None and event["received_ms"] <= ms:
            before = rt.order
            actions = rt.ingest(event, ms)
            kind = event["type"]
            if rt.order != before and kind == "stream.gap":
                audio, mode, confirmed = b"", None, False
                marks.append(("gap", start))
            elif "speak" in actions:
                audio, offset, mode, confirmed = warning, 0, "warning", False
                marks.append(("warning", start))
            elif "stop" in actions:
                audio, mode = b"", None
                marks.append(("stop", start))
                if confirmed and kind == "stamina.recovered":
                    audio, offset, mode = correction, 0, "correction"
                    correction_until = event["expires_ms"]
                confirmed = False
            event = next(events, None)

        size = 2 * (end - start)
        chunk = audio[offset:offset + size]
        if chunk and not offset and mode == "correction":
            marks.append(("correction", start))
        yield chunk.ljust(size, b"\0")
        # Mark only bytes accepted by the sink, including partial final blocks.
        if chunk:
            if mode == "warning" and offset < len(claim) <= offset + len(chunk):
                confirmed = True
                marks.append(("claim_end", start + (len(claim) - offset) // 2))
            offset += len(chunk)
            if offset == len(audio):
                marks.append((mode + "_end", start + len(chunk) // 2))
                audio, mode = b"", None


def _audio_event(key, kind, ms, ttl=15000):
    return dict(id=key, type=kind, session="pcm-demo", source="clv",
                observed_ms=ms, received_ms=ms, revision=ms, expires_ms=ms + ttl,
                confidence=1.0, evidence=[f"demo/{ms}"])


def _speech_demo(path):
    """python3 -m rci.runtime --speech-demo new.wav (requires espeak-ng)."""
    import subprocess
    import tempfile
    import wave
    from pathlib import Path

    clips = []
    rates = set()
    with tempfile.TemporaryDirectory() as folder:
        for i, phrase in enumerate(("体力不足。", "建议停下来休息一下。", "体力已经恢复了。")):
            src = Path(folder) / f"{i}.wav"
            subprocess.run(["espeak-ng", "-v", "cmn", "-s", "195", "-w", str(src), phrase],
                           check=True)
            with wave.open(str(src), "rb") as wav:
                if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
                    raise ValueError("expected mono s16le")
                rates.add(wav.getframerate())
                clips.append(wav.readframes(wav.getnframes()))
    if len(rates) != 1 or not all(map(any, clips)):
        raise ValueError("empty speech or mixed sample rates")
    rate = rates.pop()
    claim, advice, correction = clips
    recovery = (len(claim) // 2 * 1000 + rate - 1) // rate + 250
    events = [_audio_event("low", "stamina.low", 0),
              _audio_event("ok", "stamina.recovered", recovery)]
    duration = recovery + len(correction) * 500 // rate + 200
    marks = []
    with open(path, "xb") as file, wave.open(file, "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        for chunk in _pcm_stream(events, clips, rate, duration, marks):
            out.writeframesraw(chunk)
    with wave.open(str(path), "rb") as check:
        data = check.readframes(check.getnframes())
    cut = ((recovery + 9) // 10 * 10) * rate // 1000
    expected = (claim + advice)[:2 * cut] + correction
    if not len(claim) < 2 * cut < len(claim + advice) or data != expected.ljust(
            2 * (duration * rate // 1000), b"\0"):
        raise ValueError("unexpected PCM splice")
    print(f"speech_demo rate={rate} recovery_ms={recovery} frames={len(data)//2} marks={marks}")


class _AsyncSpeech:
    """One control thread. Each pull commits one block to a synchronous sink.

    Up to two jobs may run, with one replaceable request held by the caller.
    Refreshing the same low condition preserves its spoken text.
    """

    def __init__(self, pool, synth):
        self.runtime = Runtime()
        self.pool, self.synth = pool, synth
        self.retired = []
        self.job = self.phase = None
        self.audio = b""
        self.offset = 0
        self.confirmed = False
        self.deadline = 0
        self.discarded = 0
        self.failures = 0

    def _reset(self, phase=None):
        if self.job is not None:
            self.retired.append(self.job)
        self.job = None
        self.phase = phase
        self.audio = b""
        self.offset = 0
        self.confirmed = False

    def step(self, ms, samples, events=()):
        rt = self.runtime
        if rt.tick(ms) or (self.phase == "correction" and ms >= self.deadline):
            self._reset()
        for event in events:
            previous = rt.order
            actions = rt.ingest(event, ms)
            if previous == rt.order:
                continue
            if event["type"] == "stream.gap":
                self._reset()
            elif "speak" in actions:
                self._reset("claim")
            elif "stop" in actions:
                self._reset("correction" if self.confirmed else None)
                self.deadline = event["expires_ms"]

        # Never await cancelled work on the observation path.
        pending = [job for job in self.retired if not job.done()]
        self.discarded += len(self.retired) - len(pending)
        self.retired = pending
        if self.phase and not self.audio and self.job is None and len(pending) < 2:
            self.job = self.pool.submit(self.synth, self.phase)
        if self.job is not None and self.job.done():
            job, self.job = self.job, None
            try:
                self.audio = job.result()
                if not isinstance(self.audio, bytes) or not self.audio or len(self.audio) % 2:
                    raise ValueError("invalid s16le")
            except Exception:
                self.failures += 1
                self.audio = b""
                self.phase = None

        size = 2 * samples
        chunk = self.audio[self.offset:self.offset + size]
        emitted = self.phase if chunk else None
        if chunk:
            self.offset += len(chunk)
            if self.offset == len(self.audio):
                if self.phase == "claim":
                    self.confirmed = True
                    self.phase = "advice"
                else:
                    self.phase = None
                self.audio = b""
                self.offset = 0
        return emitted, chunk.ljust(size, b"\0")


def _mandarin_pcm(phase):
    import io
    import subprocess
    import wave

    text = {"claim": "体力不足。", "advice": "建议停下来休息一下。",
            "correction": "体力已经恢复了。"}[phase]
    data = subprocess.check_output(
        ["espeak-ng", "-v", "cmn", "-s", "195", "--stdout", text], timeout=5)
    with wave.open(io.BytesIO(data), "rb") as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, 22050):
            raise ValueError("expected 22050 Hz mono s16le")
        return wav.readframes(wav.getnframes())


def _async_demo(path):
    """Paced WAV sink. The observation clock is the output sample timeline."""
    from concurrent.futures import ThreadPoolExecutor
    import time
    import wave

    marks = {}
    observed = 0
    with ThreadPoolExecutor(max_workers=2) as pool, open(path, "xb") as f, wave.open(f, "wb") as out:
        out.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
        player = _AsyncSpeech(pool, _mandarin_pcm)
        start = time.monotonic()
        for ms in range(0, 12000, 10):
            time.sleep(max(0, start + ms / 1000 - time.monotonic()))
            kind = "clv.motion"
            if not ms:
                kind = "stamina.low"
            elif "advice" in marks and ms == marks["advice"] + 100:
                kind = "stamina.recovered"
                marks["stop"] = ms
            event = _audio_event(str(ms), kind, ms)
            samples = (ms + 10) * 22050 // 1000 - ms * 22050 // 1000
            phase, block = player.step(ms, samples, [event])
            observed += int(player.runtime.order[0] == ms)
            if phase:
                if "stop" in marks and phase != "correction":
                    raise AssertionError("stale speech")
                marks.setdefault(phase, ms)
            out.writeframesraw(block)
            if "correction" in marks and player.phase is None:
                break
        if (player.failures or list(marks) != ["claim", "advice", "stop", "correction"]
                or player.phase is not None or observed != ms // 10 + 1):
            raise AssertionError((marks, player.failures, observed))
    with wave.open(str(path), "rb") as check:
        check.setpos(marks["correction"] * 22050 // 1000)
        suffix = check.readframes(check.getnframes())
    expected = _mandarin_pcm("correction")
    if not any(expected) or suffix != expected.ljust(len(suffix), b"\0"):
        raise AssertionError("correction PCM mismatch")
    print(f"async_demo observed={observed} marks_ms={marks}")


if __name__ == "__main__":
    import sys
    import unittest

    if len(sys.argv) == 3 and sys.argv[1] == "--async-demo":
        _async_demo(sys.argv[2])
        raise SystemExit(0)
    if len(sys.argv) == 3 and sys.argv[1] == "--speech-demo":
        _speech_demo(sys.argv[2])
        raise SystemExit(0)

    class RuntimeClockTests(unittest.TestCase):
        """One synthetic session. Only explicit ticks advance idle playback."""

        def setUp(self):
            self.rt = Runtime()
            self.now = 0
            self.low = dict(id="low", session="demo", source="clv", type="stamina.low",
                            observed_ms=10, received_ms=12, expires_ms=100,
                            revision=1, confidence=1.0, evidence=["demo/10"])
            self.assertEqual(self.at(12, self.low), ["speak"])
            self.assertTrue(self.rt.accept_result("low", self.now))

        def at(self, ms, event=None):
            self.assertGreaterEqual(ms, self.now)
            self.now = ms
            if event is None:
                return self.rt.tick(ms)
            return self.rt.ingest(event, ms)

        def event(self, key, kind, ms):
            return dict(self.low, id=key, type=kind, observed_ms=ms, received_ms=ms,
                        revision=ms, expires_ms=ms + 100, evidence=[f"demo/{ms}"])

        def test_idle_deadline(self):
            self.assertEqual(self.at(99), [])
            self.assertTrue(self.rt.accept_result("low", 99))
            self.assertFalse(self.rt.accept_result("low", 100))
            self.assertEqual(self.at(100), ["stop"])
            self.assertEqual(self.at(100), [])
            self.assertEqual(self.at(500), [])
            self.assertFalse(self.rt.accept_result("low", self.now))

        def test_recovery_and_late_result_during_next_alert(self):
            self.assertEqual(self.at(15, self.low), [])
            recovered = self.event("ok", "stamina.recovered", 30)
            self.assertEqual(self.at(30, recovered), ["stop"])
            self.assertEqual(self.at(31, recovered), [])
            late = self.event("late", "stamina.low", 20)
            late["received_ms"] = 32
            self.assertEqual(self.at(32, late), [])
            self.assertFalse(self.rt.accept_result("low", self.now))
            self.assertEqual(self.at(40, self.event("new", "stamina.low", 40)), ["speak"])
            self.assertFalse(self.rt.accept_result("low", 41))
            self.assertTrue(self.rt.accept_result("new", 41))
            self.assertEqual(self.at(100), [])
            self.assertEqual(self.at(140), ["stop"])

        def test_recovery_at_deadline(self):
            recovered = self.event("ok", "stamina.recovered", 100)
            self.assertEqual(self.at(100, recovered), ["stop"])
            self.assertEqual(self.at(100), [])
            self.assertFalse(self.rt.accept_result("low", self.now))

        def test_gap_requires_anchor(self):
            gap = self.event("gap", "stream.gap", 20)
            self.assertEqual(self.at(20, gap), ["stop"])
            self.assertEqual(self.at(21, gap), [])
            self.assertEqual(self.at(30, self.event("blocked", "stamina.low", 30)), [])
            self.assertEqual(self.at(40, self.event("anchor", "stream.anchor", 40)), [])
            self.assertFalse(self.rt.accept_result("low", self.now))
            self.assertEqual(self.at(50, self.event("fresh", "stamina.low", 50)), ["speak"])
            self.assertEqual(self.at(150), ["stop"])
            self.assertEqual(self.at(151), [])

        def test_refresh_replaces_basis_without_repeating_speech(self):
            self.assertEqual(self.at(50, self.event("update", "stamina.low", 50)), [])
            self.assertFalse(self.rt.accept_result("low", self.now))
            self.assertTrue(self.rt.accept_result("update", self.now))
            self.assertEqual(self.at(100), [])
            self.assertEqual(self.at(160), ["stop"])
            self.assertEqual(self.at(161), [])

        def test_delayed_scheduler_with_backlog(self):
            # 10 ms blocks, expiry 100, next scheduler tick 135.
            for guarded in (False, True):
                with self.subTest(check_deadline=guarded):
                    player = _PlaybackSimulation(Runtime())
                    self.assertEqual(player.advance(12, self.low), ["speak"])
                    for i in range(16):
                        self.assertTrue(player.submit("low", i, 15))
                    self.assertFalse(player.submit("low", 16, 15))
                    played = []
                    for ms in sorted([*range(20, 161, 10), 135]):
                        if ms == 135:
                            player.advance(ms)
                            continue
                        block = player.pull(ms, check_deadline=guarded)
                        if block is not None:
                            played.append((ms, block))
                    self.assertEqual(played[:8], [(20 + 10*i, i) for i in range(8)])
                    stale = [ms for ms, _ in played if ms >= 100]
                    self.assertEqual(stale, [] if guarded else [100, 110, 120, 130])
                    self.assertEqual(player.stops, [(100, 8)] if guarded else [(135, 4)])
                    self.assertFalse(player.pending)
                    print(f"guard={guarded} stale_blocks={len(stale)} "
                          f"flush_delay_ms={player.stops[0][0] - 100} "
                          f"discarded={player.stops[0][1]}")

        def test_recovery_mid_block_and_late_audio(self):
            player = _PlaybackSimulation(self.rt)
            for block in ("first", "second", "third"):
                self.assertTrue(player.submit("low", block, 15))
            self.assertEqual(player.pull(20), "first")
            # The first block is already outside the queue until 30 ms.
            recovered = self.event("ok", "stamina.recovered", 23)
            self.assertEqual(player.advance(23, recovered), ["stop"])
            self.assertEqual(player.advance(24, recovered), [])
            self.assertEqual(player.stops, [(23, 2)])
            self.assertIsNone(player.pull(30))
            fresh = self.event("new", "stamina.low", 35)
            self.assertEqual(player.advance(35, fresh), ["speak"])
            self.assertFalse(player.submit("low", "late", 36))
            self.assertTrue(player.submit("new", "fresh", 37))
            self.assertEqual(player.pull(40), "fresh")
            self.assertIsNone(player.pull(50))

        def test_gap_flushes_before_anchor(self):
            player = _PlaybackSimulation(self.rt)
            self.assertTrue(player.submit("low", "queued", 15))
            self.assertEqual(player.advance(20, self.event("g", "stream.gap", 20)), ["stop"])
            self.assertFalse(player.submit("low", "late", 21))
            player.advance(30, self.event("a", "stream.anchor", 30))
            self.assertIsNone(player.pull(40))
            self.assertEqual(player.stops, [(20, 1)])

        def test_expiry_and_restart_in_one_callback(self):
            player = _PlaybackSimulation(self.rt)
            self.assertTrue(player.submit("low", "old", 15))
            new = self.event("new", "stamina.low", 100)
            self.assertEqual(player.advance(100, new), ["stop", "speak"])
            self.assertEqual(player.stops, [(100, 1)])
            self.assertFalse(player.submit("low", "late", 101))
            self.assertTrue(player.submit("new", "fresh", 102))
            self.assertEqual(player.pull(110), "fresh")

        def test_block_phase_sweep(self):
            from math import ceil

            for size in (5, 10, 20, 40):
                for recovery in (False, True):
                    tails, delays = [], []
                    for phase in range(size):
                        player = _SpeechSimulation(Runtime(), size)
                        invalid = 60 + phase
                        low = dict(self.low, expires_ms=100 if recovery else invalid)
                        self.assertEqual(player.advance(12, low), ["speak"])
                        for i in range(4):
                            self.assertTrue(player.submit("low", i, 15))
                        self.assertEqual(player.render(60 - size), 0)
                        if phase:
                            self.assertEqual(player.render(60), 1)
                        if recovery:
                            event = self.event("ok", "stamina.recovered", invalid)
                            self.assertEqual(player.advance(invalid, event), ["stop"])
                        boundary = 60 + size if phase else 60
                        self.assertIsNone(player.render(boundary))
                        self.assertEqual(len(player.stops), 1)
                        tails.append(max(0, player.busy_until - invalid))
                        delays.append(player.stops[0][0] - invalid)
                    self.assertEqual(sorted(tails), list(range(size)))
                    self.assertEqual(delays, [0] * size if recovery else tails)
                    print(f"block_ms={size} recovery={recovery} n={len(tails)} "
                          f"tail_mean_ms={sum(tails)/size} "
                          f"tail_p95_ms={sorted(tails)[ceil(.95*size)-1]} "
                          f"tail_max_ms={max(tails)} flush_max_ms={max(delays)}")

        def test_claim_completion_controls_correction(self):
            # With an intro, the claim is handed off at 30 ms only if still valid
            # in this replay (recovery wins the tie at 30).
            for marker, when, expected in (("intro", 29, None), ("intro", 30, None),
                                           ("intro", 35, "ok"), ("claim_end", 29, "ok"),
                                           ("claim_end", 30, "ok"), ("claim_end", 35, "ok")):
                with self.subTest(marker=marker, recovery=when):
                    player = _SpeechSimulation(Runtime(), 10)
                    player.advance(12, self.low)
                    player.submit("low", marker, 15)
                    player.submit("low", "claim_end", 16)
                    self.assertEqual(player.render(20), marker)
                    if when > 30:
                        self.assertEqual(player.render(30), "claim_end")
                    recovered = self.event("ok", "stamina.recovered", when)
                    self.assertEqual(player.advance(when, recovered), ["stop"])
                    self.assertEqual(player.advance(when, recovered), [])
                    ready = max(when, player.busy_until)
                    if when < ready:
                        self.assertIsNone(player.take_correction(when))
                    self.assertEqual(player.take_correction(ready), expected)
                    self.assertIsNone(player.take_correction(ready + 1))

        def test_no_stale_or_unverified_correction(self):
            for reason in ("expiry", "gap", "prediction", "new_low", "late", "gap_after"):
                with self.subTest(reason=reason):
                    player = _SpeechSimulation(Runtime(), 10)
                    player.advance(12, self.low)
                    player.submit("low", "claim_end", 15)
                    player.render(20)
                    recovered = self.event("ok", "stamina.recovered", 35)
                    if reason == "expiry":
                        player.advance(100)
                    elif reason == "gap":
                        player.advance(35, self.event("g", "stream.gap", 35))
                    elif reason == "prediction":
                        player.advance(35, dict(recovered, predicted=True))
                    else:
                        player.advance(35, recovered)
                        if reason != "late":
                            kind = "stamina.low" if reason == "new_low" else "stream.gap"
                            player.advance(40, self.event("change", kind, 40))
                    self.assertIsNone(player.take_correction(135 if reason == "late" else 100))

        def test_device_depth_and_callback_jitter(self):
            schedules = {"steady": range(20, 100, 10),
                         "jitter": (20, 32, 40, 57, 60, 83, 90)}
            for name, callbacks in schedules.items():
                for depth in (1, 2, 4):
                    tails, gaps = [], []
                    for recovery in range(60, 90):
                        p = _SpeechSimulation(Runtime(), 10)
                        p.advance(12, self.low)
                        for i in range(16):
                            self.assertTrue(p.submit("low", "claim_end" if not i else i, 15))
                        missing = 0
                        for ms in range(20, recovery):
                            if ms in callbacks:
                                p.refill(ms, depth)
                            missing += int(ms >= p.busy_until)
                        # Perception wins ties with device callbacks.
                        event = self.event("ok", "stamina.recovered", recovery)
                        self.assertEqual(p.advance(recovery, event), ["stop"])
                        self.assertFalse(p.pending)
                        end = p.busy_until
                        ready = max(end, recovery)
                        self.assertLessEqual(ready - recovery, depth * 10)
                        for ms in range(recovery, ready + 1):
                            if ms in callbacks:
                                p.refill(ms, depth)
                            self.assertEqual(p.busy_until, end)
                            self.assertEqual(p.take_correction(ms), "ok" if ms == ready else None)
                        self.assertIsNone(p.take_correction(ready + 1))
                        tails.append(ready - recovery)
                        gaps.append(missing)
                    if name == "steady":
                        self.assertEqual(max(gaps), 0)
                        self.assertEqual(max(tails), depth * 10 - 1)
                    elif depth == 4:
                        self.assertEqual(max(gaps), 0)
                    else:
                        self.assertGreater(max(gaps), 0)
                    print(f"device={name} depth={depth} n={len(tails)} "
                          f"tail_max_ms={max(tails)} gap_max_ms={max(gaps)} "
                          f"runs_with_gap={sum(g > 0 for g in gaps)}")

        def test_correction_cancelled_during_device_drain(self):
            for change in ("stream.gap", "stamina.low", "timeout"):
                p = _SpeechSimulation(Runtime(), 10)
                p.advance(12, self.low)
                for block in ("intro", "claim_end", "last"):
                    p.submit("low", block, 15)
                p.refill(20, 3)
                event = self.event("ok", "stamina.recovered", 25)
                if change == "timeout":
                    event["expires_ms"] = 50
                self.assertEqual(p.advance(25, event), ["stop"])
                self.assertIsNone(p.take_correction(26))
                if change != "timeout":
                    p.advance(30, self.event("next", change, 30))
                self.assertFalse(p.submit("low", "stale", 31))
                self.assertIsNone(p.take_correction(50))

        def test_expiry_wins_recovery_tie_in_either_order(self):
            for tick_first in (True, False):
                p = _SpeechSimulation(Runtime(), 10)
                p.advance(12, self.low)
                p.submit("low", "claim_end", 15)
                p.refill(20, 1)
                if tick_first:
                    p.advance(100)
                p.advance(100, self.event("ok", "stamina.recovered", 100))
                self.assertEqual(p.stops, [(100, 0)])
                self.assertIsNone(p.take_correction(100))

        def test_adaptive_window_forgets_a_stall(self):
            p = _SpeechSimulation(Runtime(), 10)
            self.assertEqual([p.adaptive_refill(t) for t in (20, 31, 60, 70, 80, 90)],
                             [2, 3, 4, 4, 4, 2])

        def _device_trial(self, callbacks, depth, flush, recovery):
            p = _SpeechSimulation(Runtime(), 10, flush=flush)
            p.advance(12, dict(self.low, expires_ms=200))
            for i in range(16):
                self.assertTrue(p.submit("low", "claim_end" if i == 6 else i, 15))
            played = 0
            for ms in range(20, recovery):
                if ms in callbacks:
                    if depth == "auto":
                        p.adaptive_refill(ms)
                    else:
                        p.refill(ms, depth)
                played += int(ms < p.busy_until)
            missing = recovery - 20 - played
            event = self.event("ok", "stamina.recovered", recovery)
            self.assertEqual(p.advance(recovery, event), ["stop"])
            self.assertFalse(p.pending)
            tail = max(0, p.busy_until - recovery)
            self.assertLessEqual(tail, 9 if flush else 39)
            # Independent playback count: the seventh block carries the claim.
            heard = played + tail >= 70
            if tail:
                self.assertIsNone(p.take_correction(recovery + tail - 1))
            result = p.take_correction(recovery + tail)
            self.assertEqual(result, "ok" if heard else None)
            self.assertIsNone(p.take_correction(recovery + tail + 1))
            return missing, tail, heard

        def _schedules(self):
            return {
                "steady": range(20, 140, 10),
                "mild": (20, 32, 40, 52, 60, 72, 80, 92, 100, 112, 120, 132),
                "burst": (20, 30, 40, 50, 60, 92, 100, 110, 120, 130),
                "repeat": (20, 30, 55, 65, 90, 100, 125, 135),
            }

        def test_adaptive_and_fixed_on_identical_callbacks(self):
            schedules = self._schedules()
            for depth in (2, 4, "auto"):
                for flush in (False, True):
                    rows = []
                    for name, callbacks in schedules.items():
                        with self.subTest(depth=depth, flush=flush, schedule=name):
                            batch = [self._device_trial(callbacks, depth, flush, t)
                                     for t in range(60, 140)]
                            rows.extend(batch)
                            if name == "steady":
                                self.assertFalse(any(row[0] for row in batch))
                            print(f"trace={name} depth={depth} flush={flush} "
                                  f"gap_runs={sum(row[0] > 0 for row in batch)}")
                    self.assertEqual(len(rows), 320)
                    gaps, tails, heard = zip(*rows)
                    print(f"policy={depth} flush={flush} n={len(rows)} "
                          f"gap_runs={sum(g > 0 for g in gaps)} gap_max={max(gaps)} "
                          f"tail_mean={sum(tails)/len(rows):.3f} "
                          f"tail_p95={sorted(tails)[303]} tail_max={max(tails)} "
                          f"corrections={sum(heard)}")

        def _stopped_player(self, callbacks, recovery, player=_ReceiptSimulation):
            p = player(Runtime(), 10)
            p.advance(12, dict(self.low, expires_ms=200))
            for i in range(16):
                self.assertTrue(p.submit("low", "claim_end" if i == 6 else i, 15))
            for ms in range(20, recovery):
                if ms in callbacks:
                    p.refill(ms, 4)
                self.assertGreater(p.busy_until, ms)
            event = self.event("ok", "stamina.recovered", recovery)
            self.assertEqual(p.advance(recovery, event), ["stop"])
            self.assertFalse(p.pending)
            return p

        def test_receipt_fault_matrix(self):
            for mode in (0, 5, 15, 30, "failed", "lost"):
                tails, waits, missed = [], [], 0
                for callbacks in self._schedules().values():
                    for t in range(60, 140):
                        p = self._stopped_player(callbacks, t)
                        execute = t + (mode if isinstance(mode, int) else 0)
                        report = execute + 5
                        # No underruns. Only blocks started before execution survive.
                        ends = range(30, p.busy_until + 1, 10)
                        end = max(e for e in ends if mode == "failed" or e - 10 < execute)
                        tails.append(end - t)
                        heard = end >= 90
                        ready = max(end, report)
                        self.assertIsNone(p.take_correction(report - 1))
                        if mode != "lost":
                            self.assertTrue(p.acknowledge("ok", end, report))
                            self.assertFalse(p.acknowledge("ok", end, report))
                            if ready > report:
                                self.assertIsNone(p.take_correction(ready - 1))
                        result = p.take_correction(ready)
                        self.assertEqual(result, "ok" if heard and mode != "lost" else None)
                        if result:
                            waits.append(ready - t)
                        elif heard:
                            missed += 1
                        self.assertIsNone(p.take_correction(t + 100))
                        self.assertIsNone(p.waiting)
                self.assertEqual(len(tails), 320)
                print(f"receipt={mode} n={len(tails)} tail_mean={sum(tails)/320:.3f} "
                      f"tail_p95={sorted(tails)[303]} tail_max={max(tails)} "
                      f"corrections={len(waits)} missed={missed} "
                      f"max_wait={max(waits, default=None)}")

        def test_old_report_cannot_shorten_new_audio(self):
            p = self._stopped_player(self._schedules()["steady"], 81)
            self.assertFalse(p.acknowledge("ok", 85, 82))
            self.assertFalse(p.acknowledge("other", 90, 82))
            p.advance(83, self.event("new", "stamina.low", 83))
            self.assertTrue(p.submit("new", "fresh", 84))
            p.refill(90, 4)
            self.assertEqual(p.busy_until, 130)
            self.assertFalse(p.acknowledge("ok", 90, 91))
            self.assertEqual(p.busy_until, 130)
            self.assertIsNone(p.take_correction(130))

        def test_report_at_expiry_cannot_restore_correction(self):
            p = self._stopped_player(self._schedules()["steady"], 81)
            self.assertTrue(p.acknowledge("ok", 90, 181))
            self.assertIsNone(p.take_correction(181))

        def test_progress_after_lost_receipts(self):
            for period in (0, 10, 30, 60, 120):
                waits = []
                required = missed = false = unknown = 0
                for callbacks in self._schedules().values():
                    for t in range(60, 140):
                        p = self._stopped_player(callbacks, t, _ProgressSimulation)
                        # Independent device: playback starts at 20, no underruns.
                        # Stop wins ties. A started block still runs to completion.
                        finishes = [start + 10 for start in range(20, t, 10)]
                        heard = len(finishes) >= 7
                        required += heard
                        emitted = False
                        for now in range(t, t + 100):
                            sample = now - 5
                            if period and sample >= t and sample % period == 0:
                                count = sum(end <= sample for end in finishes)
                                p.progress("low", count, sample, now)
                            result = p.take_correction(now)
                            if result is not None:
                                self.assertEqual(result, "ok")
                                self.assertFalse(emitted)
                                self.assertGreaterEqual(now, finishes[-1])
                                waits.append(now - t)
                                emitted = True
                        unknown += int(p.waiting is not None)
                        missed += int(heard and not emitted)
                        false += int(emitted and not heard)
                        self.assertIsNone(p.take_correction(t + 100))
                self.assertEqual(required, 236)
                self.assertEqual(false, 0)
                if not period:
                    self.assertEqual((missed, unknown), (236, 320))
                elif period <= 30:
                    self.assertEqual((missed, unknown), (0, 0))
                waits.sort()
                p95 = waits[(95 * len(waits) - 1) // 100] if waits else None
                print(f"progress_ms={period} n=320 recovered={len(waits)} "
                      f"missed={missed} false={false} unknown={unknown} p95_ms={p95}")

        def test_progress_order_and_late_receipt(self):
            p = self._stopped_player(self._schedules()["steady"], 81, _ProgressSimulation)
            self.assertFalse(p.progress("other", 7, 90, 95))
            self.assertFalse(p.progress("low", 7, 89, 95))
            self.assertFalse(p.progress("low", 7, 100, 95))
            self.assertTrue(p.progress("low", 7, 90, 95))
            self.assertFalse(p.progress("low", 7, 90, 96))
            self.assertFalse(p.progress("low", 6, 91, 97))
            self.assertFalse(p.progress("low", 11, 92, 98))
            self.assertIsNone(p.take_correction(99))
            self.assertTrue(p.acknowledge("ok", 90, 100))
            self.assertEqual(p.take_correction(100), "ok")
            self.assertIsNone(p.take_correction(120))

        def test_progress_cancelled_by_new_evidence(self):
            for kind in ("stamina.low", "stream.gap"):
                p = self._stopped_player(self._schedules()["steady"], 81, _ProgressSimulation)
                self.assertTrue(p.progress("low", 7, 90, 95))
                p.advance(96, self.event("next", kind, 96))
                self.assertFalse(p.progress("low", 7, 100, 105))
                self.assertIsNone(p.take_correction(120))

        def test_sequence_isolation_and_expiry(self):
            p = self._stopped_player(self._schedules()["steady"], 81, _SequencedProgress)
            self.assertFalse(p.report("other", 1, 7, 95))
            self.assertFalse(p.report("low", 1, 7, 89))
            self.assertTrue(p.report("low", 2, 7, 95))
            self.assertFalse(p.report("low", 2, 7, 96))
            self.assertFalse(p.report("low", 1, 7, 97))
            self.assertFalse(p.report("low", 3, 6, 98))
            self.assertIsNone(p.take_correction(99))
            p.advance(100, self.event("next", "stamina.low", 100))
            self.assertFalse(p.report("low", 4, 7, 105))
            self.assertIsNone(p.take_correction(120))
            q = self._stopped_player(self._schedules()["steady"], 81, _SequencedProgress)
            self.assertFalse(q.report("low", 1, 7, 181))
            self.assertIsNone(q.take_correction(181))

        def test_progress_channel_faults(self):
            from copy import copy

            # No callbacks after recovery. Only scalar/tuple fields change on each copy.
            cases = [(t, self._stopped_player(cb, t, _SequencedProgress))
                     for cb in self._schedules().values() for t in range(60, 140)]
            for fault, lost, delays, offset in (
                    ("clean", 0, (5,), 0), ("drop1", 1, (5,), 0),
                    ("drop2", 2, (5,), 0), ("reorder", 0, (45, 5), 0),
                    ("fast", 0, (5,), 12), ("slow", 0, (5,), -12),
                    ("mixed", 1, (45, 5), 12)):
                for sequenced in (False, True):
                    waits = []
                    missed = false = unknown = 0
                    for t, base in cases:
                        # Blocks start at 20, 30, ... Stop wins a tie at 80.
                        heard = t > 80
                        for phase in range(30):
                            p = copy(base)
                            p.delivery_bound_ms = 45
                            events = [(p.busy_until, -1, 0, 0)]
                            first = t + (phase - t) % 30
                            for seq, sample in enumerate(range(first, t + 100, 30)):
                                arrival = sample + delays[seq % len(delays)]
                                if seq < lost or arrival >= t + 100:
                                    continue
                                count = min((sample - 20) // 10, (t - 21) // 10 + 1)
                                events.append((arrival, seq, count, sample + offset))
                            emitted = False
                            for now, seq, count, stamp in sorted(events):
                                if seq >= 0:
                                    if sequenced:
                                        p.report("low", seq, count, now)
                                    else:
                                        p.progress("low", count, stamp, now)
                                if p.take_correction(now) is not None:
                                    self.assertFalse(emitted)
                                    self.assertGreaterEqual(now, base.busy_until)
                                    emitted = True
                                    waits.append(now - t)
                            unknown += int(p.waiting is not None)
                            missed += int(heard and not emitted)
                            false += int(not heard and emitted)
                            self.assertIsNone(p.take_correction(t + 100))
                    self.assertEqual(false, 0)
                    self.assertEqual(len(waits) + missed, 7080)
                    if sequenced and fault in ("clean", "drop1", "fast", "slow", "reorder"):
                        self.assertEqual(missed, 0)
                    waits.sort()
                    p95 = waits[(95 * len(waits) - 1) // 100] if waits else None
                    print(f"channel={fault} seq={sequenced} n=9600 missed={missed} "
                          f"false={false} unknown={unknown} p95_ms={p95}")

        def test_pcm_boundary_and_stop(self):
            clips = (b"aa" * 25, b"bb" * 50, b"cc" * 17)
            for when in (19, 21, 30, 31):
                marks = []
                low = _audio_event("low", "stamina.low", 0)
                ok = _audio_event("ok", "stamina.recovered", when)
                data = b"".join(_pcm_stream([low, ok, ok], clips, 1000, 100, marks))
                cut = (when + 9) // 10 * 10
                prefix = (clips[0] + clips[1])[:2 * cut]
                expected = prefix + (clips[2] if cut >= 25 else b"")
                self.assertEqual(data, expected.ljust(200, b"\0"))
                self.assertEqual(marks.count(("stop", cut)), 1)
                self.assertEqual(("claim_end", 25) in marks, cut >= 25)
                self.assertEqual(("correction_end", cut + 17) in marks, cut >= 25)

        def test_pcm_gap_expiry_and_new_warning(self):
            clips = (b"aa" * 10, b"bb" * 90, b"cc" * 100)
            low = _audio_event("low", "stamina.low", 0)
            ok = _audio_event("ok", "stamina.recovered", 20)
            gap = _audio_event("gap", "stream.gap", 35)
            new = _audio_event("new", "stamina.low", 35)
            for events, expected in (
                    ([low, gap], b"aa"*10 + b"bb"*30),
                    ([dict(low, expires_ms=35)], b"aa"*10 + b"bb"*30),
                    ([low, ok, gap], b"aa"*10 + b"bb"*10 + b"cc"*20),
                    ([low, dict(ok, expires_ms=35)], b"aa"*10 + b"bb"*10 + b"cc"*20),
                    ([low, ok, new], b"aa"*10 + b"bb"*10 + b"cc"*20 + b"aa"*10 + b"bb"*10)):
                data = b"".join(_pcm_stream(events, clips, 1000, 60, []))
                self.assertEqual(data, expected.ljust(120, b"\0"))

        def test_pcm_fractional_blocks(self):
            chunks = list(_pcm_stream([], (b"", b"", b""), 22050, 1003, []))
            self.assertEqual(len(chunks), 101)
            self.assertEqual(sum(map(len, chunks)), 2 * (1003 * 22050 // 1000))

        def test_mandarin_wav(self):
            import shutil
            import tempfile
            from pathlib import Path
            import os
            import subprocess
            if (os.getenv("RUNNER_ENVIRONMENT") == "github-hosted"
                    and not shutil.which("espeak-ng")):
                with tempfile.TemporaryDirectory() as folder:
                    root = Path(folder)
                    plan = subprocess.check_output(
                        ["apt-get", "-s", "--no-install-recommends", "install", "espeak-ng"],
                        text=True, env=dict(os.environ, LC_ALL="C"))
                    packages = [line.split()[1] for line in plan.splitlines() if line.startswith("Inst ")]
                    subprocess.run(["apt-get", "download", *packages], cwd=root, check=True, timeout=120)
                    for package in root.glob("*.deb"):
                        subprocess.run(["dpkg-deb", "-x", package, root], check=True)
                    lib = next(root.glob("usr/lib/*/espeak-ng-data")).parent
                    os.environ["LD_LIBRARY_PATH"] = f"{lib}:{lib}/pulseaudio"
                    os.environ["ESPEAK_DATA_PATH"] = str(lib)
                    os.environ["PATH"] = str(root / "usr/bin") + ":" + os.environ["PATH"]
                    _speech_demo(root / "demo.wav")
                    _async_demo(root / "async.wav")
                return
            if not shutil.which("espeak-ng"):
                self.skipTest("optional espeak-ng unavailable")
            with tempfile.TemporaryDirectory() as folder:
                _speech_demo(Path(folder) / "demo.wav")
                _async_demo(Path(folder) / "async.wav")

        def test_blocked_synthesis_does_not_block_observations(self):
            from concurrent.futures import ThreadPoolExecutor
            from threading import Event

            started, release = Event(), Event()

            def synth(phase):
                if not started.is_set():
                    started.set()
                    if not release.wait(5):
                        raise TimeoutError
                    return b"oo" * 10
                return b"nn" * 20

            with ThreadPoolExecutor(max_workers=2) as pool:
                p = _AsyncSpeech(pool, synth)
                try:
                    p.step(0, 10, [_audio_event("old", "stamina.low", 0)])
                    old = p.job
                    self.assertTrue(started.wait(2))
                    for ms in range(1, 101):
                        kind = "stamina.recovered" if ms == 50 else "clv.motion"
                        self.assertEqual(p.step(ms, 1, [_audio_event(str(ms), kind, ms)]),
                                         (None, bytes(2)))
                        self.assertEqual(p.runtime.order[0], ms)
                    self.assertFalse(old.done())
                    _, first = p.step(101, 10, [_audio_event("new", "stamina.low", 101)])
                    if p.job is not None:
                        p.job.result(timeout=2)
                        _, first = p.step(102, 10)
                    self.assertEqual(first, b"nn" * 10)
                finally:
                    release.set()
                self.assertEqual(old.result(timeout=2), b"oo" * 10)
                self.assertEqual(p.step(103, 10), ("claim", b"nn" * 10))
                self.assertEqual(p.discarded, 1)

        def test_saturation_expiry_and_gap(self):
            from concurrent.futures import Future
            from unittest.mock import Mock

            pool = Mock()
            pool.submit.side_effect = lambda *_: Future()
            p = _AsyncSpeech(pool, None)
            for ms in range(10):
                kind = "stamina.low" if ms % 2 == 0 else "stamina.recovered"
                p.step(ms, 1, [_audio_event(str(ms), kind, ms)])
            self.assertEqual(pool.submit.call_count, 2)
            p.step(10, 1, [_audio_event("last", "stamina.low", 10, 5)])
            p.retired[0].set_result(b"oo")
            p.step(11, 1)
            job = p.job
            self.assertEqual(pool.submit.call_count, 3)
            job.set_result(b"xx")
            self.assertEqual(p.step(15, 1), (None, bytes(2)))
            p.step(16, 1, [_audio_event("next", "stamina.low", 16)])
            p.job.set_result(b"xx")
            gap = _audio_event("gap", "stream.gap", 17)
            self.assertEqual(p.step(17, 1, [gap]), (None, bytes(2)))

        def test_late_advice_and_interrupted_correction(self):
            from concurrent.futures import Future
            from unittest.mock import Mock

            pool = Mock()
            pool.submit.side_effect = lambda *_: Future()
            p = _AsyncSpeech(pool, None)
            p.step(0, 1, [_audio_event("low", "stamina.low", 0)])
            p.job.set_result(b"aa")
            self.assertEqual(p.step(1, 1), ("claim", b"aa"))
            p.step(2, 1)
            advice = p.job
            ok = _audio_event("ok", "stamina.recovered", 3)
            p.step(3, 1, [ok, ok])
            advice.set_result(b"bb")
            p.job.set_result(b"cccc")
            self.assertEqual(p.step(4, 1), ("correction", b"cc"))
            new = _audio_event("new", "stamina.low", 5)
            self.assertEqual(p.step(5, 1, [new]), (None, bytes(2)))
            p.job.set_exception(RuntimeError("offline"))
            self.assertEqual(p.step(6, 1), (None, bytes(2)))
            self.assertEqual(p.failures, 1)

    unittest.main(verbosity=2)
