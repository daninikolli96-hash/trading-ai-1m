"""Confronto 6.6. Una decisione per strategia, identica alle tre scadenze.

I due modelli stimano la direzione a un minuto, con lo stesso campione
di addestramento. Il punteggio grezzo non è affidabilità misurata.
La persistenza e la pausa di cinque minuti per il rientro sono esterne.
"""
import hashlib
import numpy as np
import pandas as pd

from core import indicators, make_signal, ml_features

MINUTE = pd.Timedelta(minutes=1)
OHLC = ["open", "high", "low", "close"]
NAMES = ("gb", "rf", "ema", "rientro", "inversione", "momentum")


def attach_forest(exp, raw):
    """Fit once, only on closed candles included by frozen_gradient."""
    from sklearn.ensemble import RandomForestClassifier

    past = raw[raw.datetime + MINUTE <= exp["cutoff"]]
    canonical = past.sort_values("datetime")[["datetime", *OHLC]]
    digest = hashlib.sha256(pd.util.hash_pandas_object(
        canonical, index=False
    ).values.tobytes()).hexdigest()[:16]
    if digest != exp["id"]:
        raise ValueError("Le candele di addestramento sono cambiate")
    data, cols = ml_features(past)
    fit = data[data.next_delta != 0]
    y = (fit.next_delta > 0).astype(int)
    if (cols != exp["cols"] or len(fit) != exp["n"] or len(fit) < 1000
            or y.nunique() != 2 or (fit.target_time + MINUTE > exp["cutoff"]).any()):
        raise ValueError("Campione incoerente fra i modelli")
    forest = RandomForestClassifier(
        n_estimators=100, max_depth=5, min_samples_leaf=40, random_state=42, n_jobs=1
    )
    exp["forest"] = forest.fit(fit[cols], y)
    return exp


def _rientro(prices):
    """Confronto135, analisi/regola.py con il segno invertito da durate.trial.

    prices contiene OHLC validi e contigui, con l'ultima candela chiusa.
    Scale by 1e8 before the integer comparisons to preserve exact equality.
    """
    if len(prices) < 67:
        return "WAIT"
    bars = prices[-67:]
    if bars.max() > 1e6 or not np.allclose(bars, bars.round(8), rtol=0, atol=1e-10):
        return "WAIT"
    _, high, low, c = np.rint(bars * 100_000_000).astype(np.int64).T
    # The moving averages end BEFORE the pullback and the breakout.
    s15 = c[-17:-2].sum()
    s60 = c[-62:-2].sum()
    older = c[-67:-7].sum()
    if (4*s15 > s60 > older and c[-2] < c[-3] and 15*low[-2] <= s15
            and 60*c[-2] > s60 and c[-1] > high[-2] and 15*c[-1] > s15):
        return "SELL"
    if (4*s15 < s60 < older and c[-2] > c[-3] and 15*high[-2] >= s15
            and 60*c[-2] < s60 and c[-1] < low[-2] and 15*c[-1] < s15):
        return "BUY"
    return "WAIT"


def _ml(model, x):
    if model is None:
        return ("WAIT", None)
    value = float(model.predict_proba(x)[0, 1])
    if not 0 <= value <= 1:
        return ("WAIT", None)
    side = "BUY" if value >= .60 else "SELL" if value <= .40 else "WAIT"
    return (side, value)


def strategies(raw, z, exp, slot):
    """Only call with closed M1 bars and features as of slot. No fitting here."""
    waits = dict.fromkeys(NAMES, ("WAIT", None))
    slot = pd.Timestamp(slot)
    if (len(raw) < 61 or slot != slot.floor("min")
            or raw.datetime.iloc[-1] != slot - MINUTE
            or not raw.datetime.diff().iloc[1:].eq(MINUTE).all()
            or ("cutoff" in exp and exp["cutoff"] > slot)):
        return waits
    prices = raw[OHLC].to_numpy(dtype=float)
    if (not np.isfinite(prices).all() or (prices <= 0).any()
            or (prices[:, 1] < prices.max(axis=1)).any()
            or (prices[:, 2] > prices.min(axis=1)).any()):
        return waits
    # Only the training feature names reach the two estimators. In particular,
    # never pass the evaluation labels next_delta and target_time.
    gb = rf = ("WAIT", None)
    if not z.empty and z.datetime.iloc[-1] == slot - MINUTE:
        x = z[exp["cols"]].tail(1)
        if np.isfinite(x.to_numpy()).all():
            gb = _ml(exp["model"], x)
            rf = _ml(exp.get("forest"), x)
    move = prices[-1, 3] - prices[-2, 3]
    follow = "BUY" if move > 0 else "SELL" if move < 0 else "WAIT"
    reverse = {"BUY": "SELL", "SELL": "BUY", "WAIT": "WAIT"}[follow]
    return {
        "gb": gb,
        "rf": rf,
        "ema": (make_signal(indicators(raw).iloc[-1])[0], None),
        "rientro": (_rientro(prices), None),
        "inversione": (reverse, None),
        "momentum": (follow, None),
    }
