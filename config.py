"""Paramètres du simulateur (hypothèses à valider par backtest)."""
CAPITAL = 20_000.0
MAX_POSITIONS = 8
MAX_NEW_PER_WEEK = 2
FIRST_ENTRY_MAX = 1
MAX_LINE_EUR = 2500.0
MAX_WEIGHT = MAX_LINE_EUR / CAPITAL
MIN_CASH = 0.05
STOP_ATR_MULT = 2.0
MAX_RISK_EUR = 100.0
MAX_TOTAL_RISK_EUR = 400.0
MIN_SCORE = 80
EXIT_SCORE = 55
TARGET_ANNUAL = 0.20
DD_STOP = 0.10
FEE = 0.001
WEIGHTS = {"technical": 0.35, "fundamental": 0.35, "consensus": 0.15, "momentum": 0.15}
# Les ETF n'ont pas de bilan ni de consensus de société. Score provisoire distinct.
ETF_WEIGHTS = {"technical": 0.70, "momentum": 0.30}
ETF_TICKERS = {"IWDA.AS", "VWCE.DE", "CSPX.AS", "EUNL.DE"}
WATCHLIST = [
    "AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "JNJ", "V", "COST",
    "ASML.AS", "MC.PA", "OR.PA", "SAP.DE", "SU.PA", "AIR.PA", "ABI.BR", "UCB.BR",
    *sorted(ETF_TICKERS),
]
# Proxies d'indices à vérifier auprès du fournisseur (même devise que les titres).
BENCHMARK_US = "SPY"
BENCHMARK_EU = "EXSA.DE"
BENCHMARK_WORLD = "IWDA.AS"
