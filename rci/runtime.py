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


if __name__ == "__main__":
    import unittest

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

    unittest.main(verbosity=2)
