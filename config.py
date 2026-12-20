"""Paramètres du simulateur (hypothèses à valider par backtest)."""
import universe

CAPITAL = 20_000.0
MAX_POSITIONS = 10
MAX_BONUS_POSITIONS = 0
MIN_TECH_UPSIDE = 0.20
TAKE_PROFIT = 0.20
QUARTER_DAYS = 91
QUARTER_TARGET = (1.20 ** 0.25) - 1
MIN_ORDER_QTY = 2
MAX_NEW_PER_WEEK = 2
FIRST_ENTRY_MAX = 2
MAX_LINE_EUR = 2000.0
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
LEGACY_ETF_TICKERS = {"IWDA.AS", "VWCE.DE", "CSPX.AS", "EUNL.DE"}
ETF_TICKERS = LEGACY_ETF_TICKERS | {"PSP5.PA","PUST.PA","CACC.PA"}
BASE_WATCHLIST = [
    "AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "JNJ", "V", "COST",
    "ASML.AS", "MC.PA", "OR.PA", "SAP.DE", "SU.PA", "AIR.PA", "ABI.BR", "UCB.BR",
    *sorted(LEGACY_ETF_TICKERS),
]
# Watchlist élargie, mêmes devises et titres ordinaires liquides. ISIN dans instruments.json.
# EUNL et IWDA sont deux cotations de la même part : une seule ligne autorisée.
LEGACY_WATCHLIST = BASE_WATCHLIST + [
    "TTE.PA","SAN.PA","BNP.PA","CS.PA","DG.PA","BN.PA","AI.PA","ENGI.PA",
    "SAF.PA","SGO.PA","ORA.PA","EL.PA",
    "JPM","MA","KO","PEP","PFE","CSCO","C","CME","CL","PNC",
]
WATCHLIST = list(universe.members())
# Démo courte déterministe, historique des anciens titres pour comparaison.
DEMO_WATCHLIST = sorted(set(LEGACY_WATCHLIST) & set(WATCHLIST)) + ["PSP5.PA","PUST.PA","CACC.PA"]
SAME_SHARE_CLASS = {"EUNL.DE":"IWDA.AS",**universe.issuer_groups()}
MIN_SCAN_COVERAGE = .85
BENCHMARK_NDX = "QQQ"
BENCHMARK_CAC = "^FCHI"
ETF_BENCHMARKS = {"PSP5.PA":"SPY5.PA","PUST.PA":"CNDX.AS","CACC.PA":"^FCHI"}
# Proxies d'indices à vérifier auprès du fournisseur (même devise que les titres).
BENCHMARK_US = "SPY"
BENCHMARK_EU = "EXSA.DE"
BENCHMARK_WORLD = "IWDA.AS"
