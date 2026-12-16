"""Offline checks for the fixed 6.6 strategies, with synthetic prices only."""
import os
os.environ.setdefault("OMP_NUM_THREADS", "1")
import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd

from core import indicators, make_signal, frozen_gradient, ml_features
from models66 import MINUTE, NAMES, OHLC, _ml, _rientro, attach_forest, strategies


def bars(n=1650):
    c = 1.15 + np.random.default_rng(42).integers(-6, 7, n).cumsum() / 100_000
    return pd.DataFrame(dict(
        datetime=pd.date_range("2025-01-02", periods=n, freq="min", tz="UTC"),
        open=c, high=c+.00003, low=c-.00003, close=c,
    ))


class Models(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.allbars = bars()
        cls.cut = cls.allbars.datetime.iloc[1450]
        cls.exp = attach_forest(frozen_gradient(cls.allbars, cls.cut), cls.allbars)
        cls.raw = cls.allbars.tail(120)
        cls.slot = cls.raw.datetime.iloc[-1] + MINUTE
        cls.z = ml_features(cls.raw, False)[0]

    def test_training_censors_future_prices(self):
        changed = self.allbars.copy()
        changed.loc[changed.datetime >= self.cut, OHLC] *= 2
        exp2 = attach_forest(frozen_gradient(changed, self.cut), changed)
        self.assertEqual(self.exp["id"], exp2["id"])
        for algo in ("forest", "model"):
            x = self.z[self.exp["cols"]]
            np.testing.assert_array_equal(self.exp[algo].predict_proba(x),
                                          exp2[algo].predict_proba(x))

    def test_matches_frozen_gradient_and_ema(self):
        expected = self.exp["model"].predict_proba(self.z[self.exp["cols"]].tail(1))[0, 1]
        with patch.object(self.exp["forest"], "fit", side_effect=AssertionError):
            a = strategies(self.raw, self.z, self.exp, self.slot)
        self.assertEqual(set(a), set(NAMES))
        self.assertEqual(a["gb"][1], expected)
        self.assertEqual(a["ema"][0], make_signal(indicators(self.raw).iloc[-1])[0])
        self.assertTrue(0 <= a["rf"][1] <= 1)
        # Replacing evaluation-only fields must not change any decision.
        z = self.z.assign(next_delta=99., target_time=self.slot + MINUTE)
        self.assertEqual(a, strategies(self.raw, z, self.exp, self.slot))

    def test_inconsistent_training_prices(self):
        alt = self.allbars.copy()
        alt.loc[100, OHLC] += .001
        with self.assertRaises(ValueError):
            attach_forest(self.exp.copy(), alt)

    def test_61_bars_allow_ml_but_not_rientro(self):
        data = self.raw.tail(61)
        out = strategies(data, ml_features(data, False)[0], self.exp, self.slot)
        self.assertIsNotNone(out["gb"][1])
        self.assertIsNotNone(out["rf"][1])
        self.assertEqual(out["rientro"], ("WAIT", None))

    def test_rientro_opposes_breakout(self):
        # Rising 60-bar mean, touch of the 15-bar mean, confirmed up-break.
        c = np.r_[np.arange(100, 165), 158, 166].astype(float)
        arr = np.repeat(c[:, None], 4, axis=1)
        arr[-2, 2] = 157
        self.assertEqual(_rientro(arr), "SELL")
        self.assertEqual(_rientro(300 - arr[:, [0, 2, 1, 3]]), "BUY")
        self.assertEqual(_rientro(arr[1:]), "WAIT")
        # A tie at the previous high is not a breakout.
        arr[-2, 1] = 166
        self.assertEqual(_rientro(arr), "WAIT")

    def test_flat_last_move(self):
        data = self.raw.copy()
        data.loc[data.index[-1], OHLC] = data.iloc[-2].close
        a = strategies(data, ml_features(data, False)[0], self.exp, self.slot)
        self.assertEqual(a["momentum"], ("WAIT", None))
        self.assertEqual(a["inversione"], ("WAIT", None))

    def test_stale_gap_and_future(self):
        for raw, slot in [
                (self.raw, self.slot + MINUTE),
                (self.raw, self.slot - MINUTE),
                (self.raw.drop(self.raw.index[-4]), self.slot),
                (self.raw.tail(60), self.slot)]:
            out = strategies(raw, self.z, self.exp, slot)
            self.assertEqual(set(out.values()), {("WAIT", None)})

    def test_thresholds(self):
        class Fake:
            def predict_proba(self, x):
                return np.array([[1-score, score]])
        for score, expected in ((.6, "BUY"), (.5999, "WAIT"), (.4, "SELL"), (.4001, "WAIT")):
            self.assertEqual(_ml(Fake(), None), (expected, score))
