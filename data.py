"""Acces aux donnees : Yahoo Finance (gratuit) + consensus Zonebourse saisi a la main.

Zonebourse n'a pas d'API publique : on lit un fichier consensus.json que tu peux
remplir (ou qu'on automatisera plus tard si c'est autorise). Format :
{"ASML.AS": {"target": 850, "rating": 1.8}, ...}   (rating : 1 = achat fort, 5 = vente)
"""
import json
import pathlib

import numpy as np
import pandas as pd


def fetch_history(ticker: str) -> pd.DataFrame | None:
    import yfinance as yf
    df = yf.Ticker(ticker).history(period="2y", auto_adjust=True)
    return df if not df.empty else None


def fetch_info(ticker: str) -> dict | None:
    import yfinance as yf
    try:
        return yf.Ticker(ticker).info
    except Exception:
        return None


def load_consensus(path="consensus.json") -> dict:
    p = pathlib.Path(path)
    return json.loads(p.read_text()) if p.exists() else {}


def synthetic_history(seed: int, drift: float = 0.0004, n: int = 500) -> pd.DataFrame:
    """Donnees fictives pour tester le moteur hors-ligne."""
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(drift, 0.012, n)))
    idx = pd.bdate_range(end="2026-12-18", periods=n)
    hi, lo = close * 1.01, close * 0.99
    return pd.DataFrame({"Open": close, "High": hi, "Low": lo, "Close": close, "Volume": 1e6}, index=idx)
