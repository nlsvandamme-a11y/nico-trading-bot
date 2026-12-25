"""Comparaison de stops fixes, étude de signaux (pas portefeuille ni ordres).
Même univers, fenêtres, données et signaux que pre_rally_patterns_research.
Objectif +20%, sortie totale à la cible, au stop, ou à la fin de l'horizon.
"""
import argparse,json
from pathlib import Path
import numpy as np
import pandas as pd
import backtest as bt
import config, indicators as ind, weekend_run as wr
import pre_rally_patterns_research as pre

STOPS=(.10,.125,.15,.20)
FEE=.001
GROUPS=("Sans filtre","RSI>60","ATR>5%","RSI>60 + ATR>5%","Volume >=150%","Bougie haussiere >=3%")
HORIZONS=(13,26)

def signals(frame,benchmark):
    w=pre.weekly(frame);c=w.Close
    r=ind.rsi(c);a=ind.atr(w)/c
    ref=pre.weekly(benchmark).Close.reindex(w.index)
    rel=c/c.shift(13)-ref/ref.shift(13)
    v=w.Volume/w.Volume.shift().rolling(20).mean()
    ok=c.notna().rolling(53).sum().eq(53)&np.isfinite(r)&np.isfinite(a)&np.isfinite(rel)&np.isfinite(v)
    flags=pd.DataFrame({"Sans filtre":True,"RSI>60":r>60,"ATR>5%":a>.05,"RSI>60 + ATR>5%":(r>60)&(a>.05),
                        "Volume >=150%":v>=1.5,"Bougie haussiere >=3%":c/w.Open>=1.03},index=w.index)
    return flags.loc[ok & (w.index>=pre.START) & (w.index<=pre.END)]

def outcomes(path):
    # Colonnes Open,High,Low,Close; prix relatif au premier Open.
    px=path[0,0];o,h,l,c=path.T/px
    target=np.flatnonzero(h>=1.2)
    first_target=int(target[0]) if len(target) else len(o)
    results=[]
    for stop in STOPS:
        stops=np.flatnonzero(l<=1-stop)
        first_stop=int(stops[0]) if len(stops) else len(o)
        # En cas d'ambiguité intrajournalière, stop prioritaire sauf cible
        # dépassée dès l'ouverture. Stop à l'ouverture si gap défavorable.
        if first_target<len(o) and (first_target<first_stop or (first_target==first_stop and o[first_target]>=1.2)):
            kind="target";exit_ratio=1.2
        elif first_stop<len(o):
            kind="stop";exit_ratio=min(1-stop,float(o[first_stop]))
        else:
            kind="expiry";exit_ratio=float(c[-1])
        net=exit_ratio*(1-FEE)/(1+FEE)-1
        results.append((kind,net))
    return results

def collect(hist,selected):
    buckets={}
    for i,t in enumerate(selected):
        f=hist[t];flags=signals(f,hist[wr.benchmark_ticker(t)])
        dates=f.index.to_numpy(dtype="datetime64[D]")
        values=f[["Open","High","Low","Close"]].to_numpy(dtype=float)
        for dt,flagrow in zip(flags.index,flags.to_numpy(dtype=bool)):
            day=dt.to_datetime64().astype("datetime64[D]")
            j=int(np.searchsorted(dates,day,side="right"))
            if j>=len(dates) or (dates[j]-day)>np.timedelta64(7,"D"):continue
            groups=[g for g,v in zip(GROUPS,flagrow) if v]
            bound=pre.SPLIT-pd.Timedelta(days=1) if dt<pre.SPLIT else pre.END
            period="discovery" if dt<pre.SPLIT else "validation"
            for h in HORIZONS:
                end=dt+pd.Timedelta(weeks=h)
                if end>bound:continue
                last=end.to_datetime64().astype("datetime64[D]")
                k=int(np.searchsorted(dates,last,side="right"))
                if k-j<h*3 or (last-dates[k-1])>np.timedelta64(5,"D") or (np.diff(dates[j:k])>np.timedelta64(10,"D")).any():continue
                result=outcomes(values[j:k])
                for group in groups:
                    for stop,(kind,net) in zip(STOPS,result):
                        for split in (period,str(dt.year)):
                            key=(split,h,group,stop)
                            buckets.setdefault(key,[]).append((kind,net))
        if (i+1)%100==0:print("PROGRESS",i+1,flush=True)
    return buckets

def summarize(rows,stop):
    r=np.array([v[1] for v in rows]);st=np.array([v[0]=="stop" for v in rows])
    tp=np.array([v[0]=="target" for v in rows]);n=len(r)
    return {"n":n,"target_rate":float(tp.mean()),"stop_rate":float(st.mean()),
            "expiry_rate":float((~(st|tp)).mean()),"positive_rate":float((r>0).mean()),
            "mean_net_return":float(r.mean()),"median_net_return":float(np.median(r)),
            "mean_stop_loss":float(r[st].mean()) if st.any() else None,
            "worst_net_return":float(r.min()),
            "mean_profit_per_100_eur_initial_risk":float(100*r.mean()/stop),
            "p10_net_return":float(np.percentile(r,10))}

def self_test():
    path=np.array([[100,102,98,100],[100,101,87,93],[94,122,92,120.]])
    results=outcomes(path)
    assert [r[0] for r in results]==["stop","stop","target","target"]
    # Gap au-delà du stop: perte non plafonnée.
    gap=np.array([[100,102,98,100],[75,90,70,80.]])
    assert outcomes(gap)[0][1]<-.25
    both=np.array([[100,121,89,110.]])
    assert outcomes(both)[0][0]=="stop"
    gap_up=np.array([[100,102,98,100],[125,130,80,120.]])
    assert outcomes(gap_up)[0][0]=="target"
    assert outcomes(np.array([[100,105,98,104.]]))[0][0]=="expiry"
    # Signaux identiques à la première étude sur un exemple sans fuite future.
    dates=pd.bdate_range("2021-01-04",periods=800)
    c=np.linspace(50,100,len(dates))+np.sin(np.arange(len(dates))/10)
    f=pd.DataFrame({"Open":c,"High":c*1.01,"Low":c*.99,"Close":c,"Volume":1000.},index=dates)
    _,old,_=pre.features(f,f)
    new=signals(f,f)
    assert new["RSI>60"].equals(old.loc[new.index,"RSI>60"])
    assert new["ATR>5%"].equals(old.loc[new.index,"ATR hebdo >5%"])
    print("Assertions : stops, gaps, échéance et concordance des indicateurs OK",flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--self-test",action="store_true");p.add_argument("--output",type=Path,default=Path("wider_stops_result.json"))
    a=p.parse_args();self_test()
    if a.self_test:return
    requested=[t for t in config.WATCHLIST if t not in config.ETF_TICKERS]
    hist,selected,excluded=bt.download_history(requested,pre.START.date(),pre.END.date(),allow_partial=True)
    print("COVERAGE",len(selected),len(requested),flush=True)
    buckets=collect(hist,selected);out=[]
    for (period,h,group,stop),vals in sorted(buckets.items()):
        row={"period":period,"horizon_weeks":h,"pattern":group,"stop":stop,**summarize(vals,stop)}
        if period in ("discovery","validation","2025","2026"):print("STOP_RESULT",json.dumps(row,ensure_ascii=False,allow_nan=False),flush=True)
        out.append(row)
    result={"source":"Yahoo Finance OHLCV ajuste en devise locale","coverage":{"requested":len(requested),"included":len(selected),"excluded":excluded},
            "results":out,"limits":["Observations chevauchantes non indépendantes, indice de composition actuelle, univers incomplet, absence de données fondamentales ou macro.",
            "Échantillon 2025-26 déjà observé; comparaison exploratoire. Sortie totale à +20% dans cette expérience, pas la demi-sortie du robot ni sa gestion du portefeuille.",
            "Frais 0,1% par ordre; ni fiscalité, ni change, ni spread, ni taille entière; exécutions approximatives, stop potentiellement dépassé en cas de gap.",
            "Profit par 100 EUR de risque initial calculé à taille fractionnaire équivalente, risque théorique non garanti et sans effet portefeuille. Aucun ordre réel."]}
    a.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    print("RESULT_READY",flush=True)

if __name__=="__main__":main()
