"""离线合成联调。仓库根目录运行 python -m rci.replay。"""
import unittest

from rci.runtime import Runtime
from rci.clv.state import VisualState
from rci.clv.jepa.predictor import Predictor


def observation(i, kind, value):
    t = 100 * i
    return dict(id=f"e{i}", session="demo", source="clv", type=kind,
                observed_ms=t, received_ms=t+5, expires_ms=t+500,
                revision=i, confidence=1.0, evidence=[f"demo/roi/{t}"],
                features=[float(value)])


class Replay(unittest.TestCase):
    def test_late_observation_and_expiry(self):
        runtime = Runtime()
        low = observation(1, "stamina.low", 0.2)
        self.assertEqual(runtime.ingest(low, 105), ["speak"])
        self.assertEqual(runtime.ingest(low, 110), [])
        self.assertEqual(runtime.ingest(observation(3, "stamina.recovered", 0.9), 305), ["stop"])
        self.assertFalse(runtime.accept_result(low["id"], 306))
        late = observation(2, "stamina.low", 0.1)
        late["received_ms"] = 310
        self.assertEqual(runtime.ingest(late, 310), [])
        self.assertEqual(runtime.ingest(observation(4, "stamina.low", 0.2), 901), [])

    def test_observations_control_speech(self):
        for enabled in (False, True):
            with self.subTest(prediction=enabled):
                model = Predictor() if enabled else None
                vision, runtime = VisualState(model), Runtime()

                def deliver(event):
                    actual = vision.observe(event)
                    self.assertIsNotNone(actual)
                    return runtime.ingest(actual, event["received_ms"])

                anchor = observation(1, "stream.anchor", 0.8)
                low = observation(2, "stamina.low", 0.2)
                recovery = observation(3, "stamina.recovered", 0.9)
                self.assertEqual(deliver(anchor), [])
                self.assertEqual(deliver(low), ["speak"])
                if enabled:
                    # 只使用已到达的两个样本。生产环境应在感知路径外执行。
                    model.update(anchor["features"], low["features"])
                    self.assertEqual(len(vision.predict()), 1)
                self.assertEqual(deliver(recovery), ["stop"])
                self.assertIsNone(vision.observe(dict(low, received_ms=350)))
                self.assertEqual(deliver(observation(4, "stream.gap", 0)), [])
                self.assertIsNone(vision.observe(observation(5, "stamina.low", 0.1)))
                self.assertEqual(deliver(observation(6, "stream.anchor", 0.7)), [])
                self.assertEqual(deliver(observation(7, "stamina.low", 0.1)), ["speak"])


if __name__ == "__main__":
    unittest.main()
