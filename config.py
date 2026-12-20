"""Configuration de NICO TRADING BOT."""

CAPITAL = 20_000.0          # capital virtuel en EUR
MAX_POSITIONS = 8
MAX_WEIGHT = 0.15           # max 15 % du capital par ligne
MIN_CASH = 0.05             # on garde au moins 5 % de cash
STOP_ATR_MULT = 2.0         # stop-loss = prix - 2 x ATR
MIN_SCORE = 60              # score global minimal pour entrer
TARGET_ANNUAL = 0.20        # objectif de travail, aucune garantie

# Poids du score global (renormalises si une source manque)
WEIGHTS = {"technical": 0.40, "fundamental": 0.30, "consensus": 0.30}

# Univers de depart (a elargir) : Monde = US + Europe
WATCHLIST = [
    # US
    "AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "JNJ", "V", "COST",
    # Europe
    "ASML.AS", "MC.PA", "OR.PA", "SAP.DE", "SU.PA", "AIR.PA", "ABI.BR", "UCB.BR",
    # ETF
    "IWDA.AS", "VWCE.DE", "CSPX.AS", "EUNL.DE",
]
