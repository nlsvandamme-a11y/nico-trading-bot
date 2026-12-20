"""Indicateurs calculés uniquement sur des bougies hebdomadaires terminées."""
from datetime import date, timedelta
import math
import numpy as np
import pandas as pd

def last_closed_friday(today=None):
    """Le samedi et le lundi utilisent le même vendredi. Le vendredi, prudence."""
    today = today or date.today()
    return today - timedelta(days=(today.weekday() - 4) % 7 or 7)

def weekly_bars(df, cutoff):
    if df is None or df.empty:
        return None
    cols = ["Open", "High", "Low", "Close", "Volume"]
    df = df[cols].copy()
    # L'index de Yahoo est exprimé dans le fuseau de la place boursière.
    df.index = pd.DatetimeIndex(df.index).tz_localize(None).normalize()
    df = df.sort_index().loc[lambda d: ~d.index.duplicated(keep="last")]
    df = df.loc[:pd.Timestamp(cutoff)].dropna(subset=cols[:4])
    if df.empty:
        return None
    result = df.resample("W-FRI").agg({"Open":"first", "High":"max", "Low":"min", "Close":"last", "Volume":"sum"})
    # Une semaine sans séance ne doit jamais être simulée par un prix.
    return result.loc[:pd.Timestamp(cutoff)].dropna(subset=cols[:4])

def sma(s, n): return s.rolling(n).mean()

def rsi(s, n=14):
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1/n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1/n, adjust=False, min_periods=n).mean()
    out = 100 - 100/(1 + up / dn.replace(0, np.nan))
    return out.mask((dn == 0) & (up > 0), 100).mask((dn == 0) & (up == 0), 50)

def macd_hist(s):
    line = s.ewm(span=12, adjust=False).mean() - s.ewm(span=26, adjust=False).mean()
    return line - line.ewm(span=9, adjust=False).mean()

def atr(df, n=14):
    pc = df["Close"].shift()
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1/n, adjust=False, min_periods=n).mean()

def technical_features(df, cutoff=None):
    cutoff = cutoff or last_closed_friday()
    w = weekly_bars(df, cutoff)
    if w is None or len(w) < 53 or w.index[-1].date() != cutoff:
        return None
    # Comparaisons sur un nombre de semaines calendaires, sans masquer les données manquantes.
    if len(w.tail(53)) != 53 or not (w.tail(53).index.to_series().diff().dropna() == pd.Timedelta(days=7)).all():
        return None
    c = w["Close"]
    last = float(c.iloc[-1])
    feats = {
        "price": last, "sma20": float(sma(c, 20).iloc[-1]),
        "sma40": float(sma(c, 40).iloc[-1]), "rsi": float(rsi(c).iloc[-1]),
        "macd_hist": float(macd_hist(c).iloc[-1]), "atr": float(atr(w).iloc[-1]),
        "perf_3m": float(last / c.iloc[-14] - 1), "perf_6m": float(last / c.iloc[-27] - 1),
        "perf_12m": float(last / c.iloc[-53] - 1),
        "high20": float(w["High"].iloc[-21:-1].max()),
        "volume_ratio": float(w["Volume"].iloc[-1] / w["Volume"].iloc[-21:-1].mean()) if w["Volume"].iloc[-21:-1].mean()>0 else 0.0,
    }
    return feats if last > 0 and all(math.isfinite(v) for v in feats.values()) else None

def weekly_chart(df, cutoff, count=36):
    """Série indexée (base 100 à la première clôture affichée).
    Moyennes calculées avant la découpe; aucune bougie postérieure au signal.
    """
    w=weekly_bars(df,cutoff)
    if w is None or len(w)<40 or w.index[-1].date()!=cutoff:
        return []
    w=w.copy()
    w["mm20"]=sma(w.Close,20)
    w["mm40"]=sma(w.Close,40)
    w=w.tail(count)
    base=float(w.Close.iloc[0])
    if not math.isfinite(base) or base<=0:return []
    out=[]
    for stamp,r in w.iterrows():
        item={"date":stamp.date().isoformat()}
        for name,col in (("open","Open"),("high","High"),("low","Low"),("close","Close"),("mm20","mm20"),("mm40","mm40")):
            value=float(r[col])
            item[name]=round(value/base*100,4) if math.isfinite(value) else None
        out.append(item)
    return out
