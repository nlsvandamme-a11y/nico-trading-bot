"""Yahoo Finance via yfinance ; consensus Zonebourse uniquement si daté et fourni légalement."""
import json
import pathlib
from functools import lru_cache
import numpy as np
import pandas as pd

@lru_cache(maxsize=256)
def fetch_history(ticker):
    import yfinance as yf
    try:
        df = yf.Ticker(ticker).history(period="2y", auto_adjust=True)
        return df if not df.empty else None
    except Exception:
        return None

@lru_cache(maxsize=256)
def fetch_info(ticker):
    import yfinance as yf
    try:
        return yf.Ticker(ticker).info
    except Exception:
        return None

def load_consensus(path="consensus.json"):
    p = pathlib.Path(path)
    return json.loads(p.read_text()) if p.exists() else {}

def synthetic_history(seed, drift=0.0004, n=500):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(drift, 0.012, n)))
    idx = pd.bdate_range(end="2026-12-18", periods=n)
    return pd.DataFrame({"Open":close,"High":close*1.01,"Low":close*0.99,"Close":close,"Volume":1e6}, index=idx)

def session_prices(hist, session):
    """Prix d'une session explicitement demandée, jamais la dernière ligne par défaut."""
    if hist is None: return None
    rows = hist.loc[pd.DatetimeIndex(hist.index).date == session]
    if len(rows) != 1: return None
    row = rows.iloc[0]
    if not all(np.isfinite(row[k]) and row[k] > 0 for k in ("Open","Close","Low","High")): return None
    if row.Low>min(row.Open,row.Close) or row.High<max(row.Open,row.Close):return None
    return dict(open=float(row.Open), close=float(row.Close), low=float(row.Low), high=float(row.High))

def fx_rate(currency, as_of, demo=False):
    """EUR par unité de devise. Dernier fixing journalier disponible avant/as-of.
    Pour les achats du lundi, on utilise le dernier fixing de vendredi (approximation).
    """
    if currency == "EUR": return 1.0
    if currency != "USD": return None
    if demo: return 0.92  # hypothèse explicitement fictive
    hist = fetch_history("EURUSD=X")
    if hist is None: return None
    rows = hist.loc[pd.DatetimeIndex(hist.index).date <= as_of]
    if rows.empty or (as_of - rows.index[-1].date()).days > 4: return None
    val = float(rows.Close.iloc[-1])
    return 1 / val if np.isfinite(val) and val > 0 else None
