"""Scores expérimentaux. Données absentes : jamais de note inventée."""
import math
import config

def _clip(x, lo=0.0, hi=100.0):
    return max(lo, min(hi, x))

def valid(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)

def technical_score(f):
    if not f: return None
    r = f["rsi"]
    return (
        15*(f["price"] > f["sma20"]) + 15*(f["sma20"] > f["sma40"]) +
        10*(f["price"] > f["sma40"]) +
        (20 if 50 <= r <= 70 else 10 if 45 <= r < 50 or 70 < r <= 75 else 0) +
        15*(f["macd_hist"] > 0) + 15*(f["price"] > f["high20"]) +
        10*(f["volume_ratio"] >= 1.2)
    )

def trend_ok(f):
    return f["price"] > f["sma20"] > f["sma40"] and 50 <= f["rsi"] <= 70 and f["macd_hist"] > 0

def fundamental_score(info):
    if not info: return None
    pts = []
    pe = info.get("trailingPE")
    if not valid(pe): pe = info.get("forwardPE")
    if valid(pe):
        pts.append(0 if pe <= 0 else 100 if pe <= 18 else 70 if pe <= 28 else 40 if pe <= 40 else 10)
    roe = info.get("returnOnEquity")
    if valid(roe): pts.append(_clip(roe * 500))
    de = info.get("debtToEquity")
    if valid(de) and de >= 0:
        pts.append(100 if de < 50 else 70 if de < 100 else 40 if de < 200 else 10)
    g = info.get("revenueGrowth")
    if valid(g): pts.append(_clip(g * 600))
    m = info.get("profitMargins")
    if valid(m): pts.append(_clip(m * 400))
    return sum(pts) / len(pts) if len(pts) >= 3 else None

def consensus_score(c, price):
    if not c or not valid(price) or price <= 0: return None
    target, rating = c.get("target"), c.get("rating")
    # Les deux composantes sont requises pour que le score reste comparable.
    if not valid(target) or target <= 0 or not valid(rating) or not 1 <= rating <= 5: return None
    return (_clip((target/price-1)*400) + _clip((5-rating)/4*100))/2

def momentum_score(f, benchmark):
    if not f or not benchmark: return None
    # +20 points de pourcentage de surperformance = 100, égalité = 50.
    relative = ((f["perf_3m"]-benchmark["perf_3m"]) + (f["perf_6m"]-benchmark["perf_6m"]))/2
    return _clip(50 + relative*250)

def global_score(tech, fund, cons, momentum=None, etf=False):
    parts = {"technical": tech, "fundamental": fund, "consensus": cons, "momentum": momentum}
    weights = config.ETF_WEIGHTS if etf else config.WEIGHTS
    if not all(valid(parts[k]) for k in weights): return None
    return sum(weight * parts[k] for k, weight in weights.items())
