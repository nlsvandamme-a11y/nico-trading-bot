"""Verifie les cles de controle des ISIN et que toute la watchlist a une fiche."""
import config
from companies import COMPANIES, isin_ok

bad = [t for t, (_, isin, _) in COMPANIES.items() if not isin_ok(isin)]
missing = [t for t in config.WATCHLIST if t not in COMPANIES]
print("ISIN invalides :", bad or "aucun")
print("Titres sans fiche :", missing or "aucun")
assert not bad and not missing
