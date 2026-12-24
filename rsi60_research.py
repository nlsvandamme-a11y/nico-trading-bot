"""Diagnostic isolé : RSI > 60, pondération 80/20, stop initial plafonné à 10%.
Aucune écriture du portefeuille ni publication des cours. Sans archives datées,
seule une approximation technique/momentum est permise, pas le score 80/20 complet.
"""
from contextlib import contextmanager, ExitStack
from datetime import date
from pathlib import Path
from unittest.mock import patch
import argparse, json, math
import backtest as bt
import config, scoring, indicators, portfolio as pf, weekend_run as wr

# Décomposition choisie avant de consulter les résultats : 65+15 technique,
# 15+5 fondamentale. ETF : inchangé dans le test complet.
FULL_WEIGHTS = {"technical": .65, "momentum": .15, "fundamental": .15, "consensus": .05}
PROXY_WEIGHTS = {"technical": .65/.80, "momentum": .15/.80}

def trend(f):
    return f["price"] > f["sma20"] > f["sma40"] and f["rsi"] > 60 and f["macd_hist"] > 0

def tech(f):
    if not f: return None
    r=f["rsi"]
    return (15*(f["price"]>f["sma20"])+15*(f["sma20"]>f["sma40"])+
            10*(f["price"]>f["sma40"])+(20 if r>60 else 10 if 45<=r<=60 else 0)+
            15*(f["macd_hist"]>0)+15*(f["price"]>f["high20"])+10*(f["volume_ratio"]>=1.2))

def capped(row):
    # Le plafonnement concerne le risque initial, pas le stop suiveur ultérieur.
    f=dict(row["f"])
    if pf.valid_price(f.get("price_eur")) and pf.valid_price(f.get("atr_eur")):
        f["atr_eur"]=min(f["atr_eur"],.10*f["price_eur"]/config.STOP_ATR_MULT)
    return {**row,"f":f}

def cap_at_open(orders, prices):
    out=[]
    for o in orders:
        if o["side"]=="BUY" and pf.valid_price(prices.get(o["ticker"])) and pf.valid_price(o.get("risk_distance")):
            px=prices[o["ticker"]]
            dist=min(o["risk_distance"],.10*px)
            o={**o,"risk_distance":dist,"stop":px-dist}
        out.append(o)
    return out

@contextmanager
def variant(archives=None):
    original_prepared=indicators.prepared_at
    original_filter=wr.entry_filter_reason
    original_build=wr.build_portfolio
    original_execute=pf.execute
    original_score=scoring.global_score
    def prepared_at(prepared,cutoff,base_lengths=(20,),research_pullback=False):
        f=original_prepared(prepared,cutoff,base_lengths,research_pullback)
        if f is not None and f["rsi"]>70 and trend(f):
            f["target"]=indicators.chart_target(prepared[0].loc[:str(cutoff)],base_lengths)
        return f
    def global_score(tech,fund,cons,momentum=None,etf=False):
        # Dans le rejeu sans archives, backtest.rank_at appelle score avec
        # etf=True pour tous les titres. Ne pas inventer les notes manquantes.
        # Avec archives, les ETF gardent leur pondération opérationnelle.
        return original_score(tech,fund,cons,momentum,etf)
    with ExitStack() as st:
        for obj,name,val in [
            (scoring,"trend_ok",trend),(scoring,"technical_score",tech),
            (indicators,"prepared_at",prepared_at),
            (wr,"entry_filter_reason",lambda r,prefilter=False:original_filter(capped(r),prefilter)),
            (wr,"build_portfolio",lambda rows:original_build([capped(r) for r in rows])),
            (pf,"execute",lambda state,orders,prices,day=None,fx_rates=None:original_execute(state,cap_at_open(orders,prices),prices,day,fx_rates)),
            (config,"WEIGHTS",FULL_WEIGHTS),
            (config,"ETF_WEIGHTS",PROXY_WEIGHTS if archives is None else config.ETF_WEIGHTS),
            (scoring,"global_score",global_score),
        ]:st.enter_context(patch.object(obj,name,val))
        yield

def self_test():
    f={"price":100,"sma20":95,"sma40":90,"rsi":60,"macd_hist":1,"high20":99,"volume_ratio":1.3}
    assert not trend(f) and trend({**f,"rsi":60.01}) and trend({**f,"rsi":82})
    assert tech({**f,"rsi":82})==100
    assert math.isclose(sum(FULL_WEIGHTS.values()),1)
    assert math.isclose(sum(PROXY_WEIGHTS.values()),1)
    for atr,expected in [(2,2),(15,5)]:
        row={"f":{"price_eur":100,"atr_eur":atr}}
        with patch.object(config,"STOP_ATR_MULT",2):
            assert capped(row)["f"]["atr_eur"]==expected
            assert row["f"]["atr_eur"]==atr
    order={"side":"BUY","ticker":"X","risk_distance":10,"stop":90}
    assert cap_at_open([order],{"X":80})[0]["risk_distance"]==8
    assert cap_at_open([order],{"X":120})[0]["risk_distance"]==10
    assert order["risk_distance"]==10
    old=scoring.trend_ok
    with variant():
        assert scoring.trend_ok is trend
        assert math.isclose(scoring.global_score(100,None,None,0,etf=True),81.25)
    assert scoring.trend_ok is old

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--yahoo",action="store_true")
    source.add_argument("--demo",action="store_true")
    source.add_argument("--self-test",action="store_true")
    parser.add_argument("--scores",type=Path)
    parser.add_argument("--output",type=Path,default=Path("rsi60_result.json"))
    args=parser.parse_args()
    self_test()
    print("Assertions RSI, poids et stop : OK",flush=True)
    if args.self_test:return
    start,end=date(2021,1,1),date(2025,12,31)
    requested=[t for t in config.WATCHLIST if t not in config.ETF_TICKERS]
    if args.demo:
        requested=[t for t in config.DEMO_WATCHLIST if t in requested]
        hist=bt.synthetic_data(requested,start,end)
        selected,excluded=requested,{}
    else:
        hist,selected,excluded=bt.download_history(requested,start,end,allow_partial=True)
    archives=bt.load_archives(args.scores)
    print(f"Couverture commune : {len(selected)}/{len(requested)}",flush=True)
    ref=bt.replay(hist,selected,start,end,archives,synthetic=args.demo)
    print("Référence terminée",flush=True)
    with variant(archives):
        new=bt.replay(hist,selected,start,end,archives,synthetic=args.demo)
    keys=("final_eur","net_return","annualized_return","max_drawdown","executed_buys",
          "closed_trades","win_rate","partial_exits","avg_exposure","annual_returns","weeks_with_candidates",
          "scores_missing","benchmarks_total_return_eur","calendar_years_target_met")
    result={"start":str(start),"end":str(end),"scope":"Actions uniquement S&P 500 / Nasdaq-100 / CAC 40","data":"FICTIF" if args.demo else "Yahoo Finance OHLCV",
            "model":"ARCHIVES_POINT_IN_TIME" if archives is not None else "PROXY_TECHNIQUE_MOMENTUM_SANS_FONDAMENTAUX",
            "coverage":{"requested":len(requested),"included":len(selected),"excluded":excluded},
            "variant_full_weights":FULL_WEIGHTS,"variant_proxy_weights":PROXY_WEIGHTS,
            "rsi":"strictement supérieur à 60, sans plafond",
            "stop":"min(2 ATR, 10% du prix à l'entrée), frais et gaps non plafonnés",
            "baseline_v7_proxy":{k:ref[k] for k in keys},
            "rsi60_variant":{k:new[k] for k in keys},
            "limitations":ref["limitations"]+[
                "Sans archives fondamentales et consensus historiques, les points de score 20% sont absents, pas simulés. Le proxy renormalise 65/15, contre 35/15 en V7.",
                "Pas d'archives macro : cadence prudente identique. Aucun réglage d'après les résultats."
            ]}
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),flush=True)

if __name__=="__main__":main()
