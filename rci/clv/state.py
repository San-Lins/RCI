"""Single-session visual observations with optional out-of-band prediction."""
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


if __name__ == "__main__":
    state = VisualState()
    e = dict(id="a", session="s", source="clv", observed_ms=1, received_ms=2,
             expires_ms=10, revision=1, type="stream.anchor", evidence=["a"])
    assert state.observe(e) == e
    assert state.observe(e) is None
    assert state.observe(dict(e, id="b", observed_ms=0)) is None
    assert state.observe(dict(e, id="c", observed_ms=2, predicted=True)) is None
