"""V8: exploratory research only. 2021-25 already observed, not independent validation."""
import argparse
import json
from pathlib import Path
import config
import backtest
import research

def settings(line, cap, upside, risk, total):
    return dict(MAX_LINE_EUR=line, MAX_POSITIONS=cap, MAX_BONUS_POSITIONS=0,
                MAX_WEIGHT=line/config.CAPITAL, MIN_TECH_UPSIDE=upside,
                MAX_RISK_EUR=risk, MAX_TOTAL_RISK_EUR=total)

VARIANTS = [("V7", {}),
            ("V7 potentiel 10%", {"MIN_TECH_UPSIDE": .10})]
for line, cap in [(2000,10),(2500,8),(4000,5)]:
    for upside in (.10,.15):
        for risk,total in [(100,400),(150,800)]:
            VARIANTS.append((f"{line} EUR / {cap} / potentiel {upside:.0%} / risque {risk}-{total}",
                             settings(line,cap,upside,risk,total)))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--demo",action="store_true")
    p.add_argument("--allow-partial",action="store_true")
    a=p.parse_args()
    universe=list(config.DEMO_WATCHLIST if a.demo else config.WATCHLIST)
    requested=len(universe)
    start,end=research.PERIODS[0][1],research.PERIODS[-1][2]
    if a.demo:
        hist=backtest.synthetic_data(universe,start,end)
    else:
        hist,universe,_=backtest.download_history(universe,start,end,a.allow_partial)
    rows=research.run_variants(hist,universe,variants=VARIANTS,synthetic=a.demo)
    meta=dict(universe_size=len(universe),requested=requested,synthetic=a.demo)
    report=research.markdown(rows,research.choose(rows),meta)
    report=report.replace("Recherche NICO : assouplissement des filtres","Recherche NICO V8 : tailles et risque")
    report="**Exploration uniquement : 2021-2025 déjà observé. Aucune validation indépendante.**\n\n"+report
    Path("v8_summary.md").write_text(report,encoding="utf-8")
    Path("v8_result.json").write_text(json.dumps(dict(meta=meta,variantes=rows),ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(report)

if __name__=="__main__":
    main()
