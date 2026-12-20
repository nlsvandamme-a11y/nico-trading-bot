"""Indicateurs techniques (pandas pur, sans dependance exotique)."""
import math

import numpy as np
import pandas as pd


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n).mean()


def rsi(s: pd.Series, n: int = 14) -> pd.Series:
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def macd_hist(s: pd.Series) -> pd.Series:
    line = s.ewm(span=12, adjust=False).mean() - s.ewm(span=26, adjust=False).mean()
    return line - line.ewm(span=9, adjust=False).mean()


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df["Close"].shift()
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def technical_features(df: pd.DataFrame) -> dict | None:
    """df : colonnes Open High Low Close Volume, au moins ~220 seances."""
    if df is None:
        return None
    df = df.dropna(subset=["Open", "High", "Low", "Close"])  # Yahoo renvoie parfois des lignes vides
    if len(df) < 210:
        return None
    c = df["Close"]
    last = float(c.iloc[-1])
    feats = {
        "price": last,
        "sma50": float(sma(c, 50).iloc[-1]),
        "sma200": float(sma(c, 200).iloc[-1]),
        "rsi": float(rsi(c).iloc[-1]),
        "macd_hist": float(macd_hist(c).iloc[-1]),
        "atr": float(atr(df).iloc[-1]),
        "perf_6m": float(last / c.iloc[-126] - 1),
        "perf_1m": float(last / c.iloc[-21] - 1),
        "dist_high_52w": float(last / c.iloc[-252:].max() - 1),
    }
    if not all(math.isfinite(v) for v in feats.values()):
        return None  # donnees incompletes : on ecarte le titre plutot que d'inventer un score
    return feats


def chart_series(df: pd.DataFrame, n: int = 180) -> dict | None:
    """Derniers cours + moyennes mobiles 50 et 200 jours, pour le graphique de l'appli."""
    if df is None:
        return None
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    if len(df) < 210:
        return None
    c = df["Close"]
    tail = pd.DataFrame({"close": c, "sma50": sma(c, 50), "sma200": sma(c, 200)}).iloc[-n:]
    if tail.isna().any().any():
        return None
    return {"dates": [d.strftime("%Y-%m-%d") for d in tail.index],
            "close": [round(float(v), 2) for v in tail["close"]],
            "sma50": [round(float(v), 2) for v in tail["sma50"]],
            "sma200": [round(float(v), 2) for v in tail["sma200"]]}
