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
    rt = Runtime()
    low = dict(id="a", session="s", source="clv", observed_ms=1, received_ms=2,
               expires_ms=10, revision=1, type="stamina.low")
    assert rt.ingest(low, 2) == ["speak"]
    assert rt.accept_result("a", 3)
    assert rt.ingest(dict(low, id="b", type="stream.gap", revision=2), 4) == ["stop"]
    assert not rt.accept_result("a", 5)
