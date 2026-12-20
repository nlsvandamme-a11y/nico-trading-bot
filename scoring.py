"""Scores 0-100 : technique, fondamental, consensus, puis score global."""
import config


def _clip(x, lo=0.0, hi=100.0):
    return max(lo, min(hi, x))


def technical_score(f: dict | None):
    if not f:
        return None
    s = 0.0
    # Tendance (40 pts)
    if f["price"] > f["sma50"]:
        s += 15
    if f["sma50"] > f["sma200"]:
        s += 15
    if f["price"] > f["sma200"]:
        s += 10
    # Momentum (35 pts) : RSI sain entre 45 et 65, penalise la surchauffe
    r = f["rsi"]
    s += 15 if 45 <= r <= 65 else 8 if 35 <= r < 45 or 65 < r <= 72 else 0
    s += 10 if f["macd_hist"] > 0 else 0
    s += _clip(f["perf_6m"] * 100, 0, 10)
    # Pas trop loin du plus haut (25 pts)
    s += _clip(25 + f["dist_high_52w"] * 100, 0, 25)
    return _clip(s)


def fundamental_score(info: dict | None):
    """info : dict style yfinance (trailingPE, returnOnEquity, debtToEquity, revenueGrowth, profitMargins)."""
    if not info:
        return None
    pts, got = 0.0, 0
    pe = info.get("trailingPE") or info.get("forwardPE")
    if pe:
        pts += 100 if 0 < pe <= 18 else 70 if pe <= 28 else 40 if pe <= 40 else 10
        got += 1
    roe = info.get("returnOnEquity")
    if roe is not None:
        pts += _clip(roe * 100 * 5, 0, 100)  # 20 % de ROE = 100
        got += 1
    de = info.get("debtToEquity")
    if de is not None:
        pts += 100 if de < 50 else 70 if de < 100 else 40 if de < 200 else 10
        got += 1
    g = info.get("revenueGrowth")
    if g is not None:
        pts += _clip(g * 100 * 6, 0, 100)  # 16 % de croissance ~ 100
        got += 1
    m = info.get("profitMargins")
    if m is not None:
        pts += _clip(m * 100 * 4, 0, 100)  # 25 % de marge = 100
        got += 1
    return pts / got if got >= 2 else None


def consensus_score(c: dict | None, price: float | None):
    """c : {'target': float, 'rating': 1..5 (1 = fort achat)} (saisi ou importe)."""
    if not c or not price:
        return None
    parts = []
    if c.get("target"):
        upside = c["target"] / price - 1
        parts.append(_clip(upside * 100 * 4, 0, 100))  # +25 % = 100
    if c.get("rating"):
        parts.append(_clip((5 - c["rating"]) / 4 * 100, 0, 100))
    return sum(parts) / len(parts) if parts else None


def global_score(tech, fund, cons):
    parts = {"technical": tech, "fundamental": fund, "consensus": cons}
    avail = {k: v for k, v in parts.items() if v is not None}
    if "technical" not in avail:
        return None
    tw = sum(config.WEIGHTS[k] for k in avail)
    return sum(config.WEIGHTS[k] * v for k, v in avail.items()) / tw
