"""Comparaison passive ETF MSCI World PEA (CW8.PA), sans operation reelle."""
from datetime import date
from pathlib import Path
import json, math
import numpy as np
import pandas as pd
import data
from adaptive_sizing_research import WINDOWS

TICKER="CW8.PA"
ISIN="LU1681043599"
CAPITAL=20000.
FEE=.001

def measure(raw,start,end,whole):
    if raw is None or raw.empty:raise ValueError("Cours CW8 indisponibles")
    frame=raw[["Open","Close"]].copy()
    frame.index=pd.DatetimeIndex(frame.index).tz_localize(None).normalize()
    frame=frame.sort_index().loc[str(start):str(end)]
    if frame.empty or frame.index.has_duplicates or not np.isfinite(frame).all().all() or (frame<=0).any().any():
        raise ValueError("Historique CW8 invalide")
    if (frame.index[0].date()-start).days>5 or (end-frame.index[-1].date()).days>5:
        raise ValueError("Couverture insuffisante")
    entry=float(frame.Open.iloc[0]);last=float(frame.Close.iloc[-1])
    qty=CAPITAL/(entry*(1+FEE))
    if whole:qty=math.floor(qty)
    cash=max(0.,CAPITAL-qty*entry*(1+FEE));values=cash+qty*frame.Close.to_numpy(float)
    eq=np.r_[CAPITAL,values];final=float(eq[-1]);mdd=float(np.min(eq/np.maximum.accumulate(eq)-1))
    years=(end-start).days/365.25
    return {"start":str(start),"end":str(end),"first_session":str(frame.index[0].date()),"last_session":str(frame.index[-1].date()),
            "entry_eur":entry,"final_price_eur":last,"shares":qty,"whole_shares":whole,"cash_eur":cash,
            "sessions":len(frame),"final_eur":round(final,2),"net_return":final/CAPITAL-1,
            "annualized_return":(final/CAPITAL)**(1/years)-1,"max_drawdown":mdd}

def main():
    raw=data.fetch_histories([TICKER],start="2017-12-28",end="2026-12-01").get(TICKER)
    rows=[];errors={}
    for name,(start,end) in WINDOWS.items():
        try:
            for whole in (False,True):
                row={"window":name,**measure(raw,start,end,whole)}
                rows.append(row);print("WORLD_RESULT",json.dumps(row,allow_nan=False),flush=True)
        except Exception as exc:
            errors[name]=str(exc);print("WORLD_ERROR",name,str(exc),flush=True)
    Path("world_benchmark.json").write_text(json.dumps({"ticker":TICKER,"isin":ISIN,"source":"Yahoo Finance adjusted quotes EUR","results":rows,"errors":errors,
                   "limitations":["Investissement a la premiere ouverture, valorisation a la derniere cloture, capital 20k reinitialise par fenetre, frais entree 0.1%; pas de vente ni fiscalite. Parts entieres avec cash residuel ou fraction ideale pour exposition 100%. ETF a capitalisation, frais de fonds deja dans le cours; prix de bourse et VL du fonds peuvent differer.","Drawdown sur clotures, meme convention que le robot. Aucun ordre reel."]},indent=2))
    if not rows:raise RuntimeError("Aucune fenetre ETF valide")
if __name__=="__main__":main()
