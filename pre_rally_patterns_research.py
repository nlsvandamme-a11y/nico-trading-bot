"""Étude d'événements haussiers, distincte du robot et sans ordres.
Chaque vendredi: caractéristiques connues à cette date, entrée à l'ouverture
suivante, cible +20% dans les 13/26 semaines, avec et sans stop initial -10%.
Découverte 2023-24 (horizons purgés au 31/12/24), vérification 2025-26.
"""
from datetime import date
from pathlib import Path
import argparse, json
import numpy as np
import pandas as pd
import backtest as bt
import config, indicators as ind, weekend_run as wr
import monthly_filter_research as mf

START=pd.Timestamp("2023-01-01")
SPLIT=pd.Timestamp("2025-01-01")
END=pd.Timestamp("2026-11-30")
HORIZONS=(13,26)
PRICE_COLS=["Open","High","Low","Close"]

def weekly(frame):
    return frame.resample("W-FRI").agg({"Open":"first","High":"max","Low":"min","Close":"last","Volume":"sum"})

def features(frame, benchmark):
    w=weekly(frame);c=w.Close;o=w.Open;hi=w.High;lo=w.Low
    mm10=c.rolling(10).mean();mm20=c.rolling(20).mean();mm40=c.rolling(40).mean()
    r=ind.rsi(c);mac=ind.macd_hist(c);atr=ind.atr(w)
    perf13=c/c.shift(13)-1
    bench=weekly(benchmark).Close.reindex(w.index)
    rel=perf13-(bench/bench.shift(13)-1)
    vol=w.Volume/w.Volume.shift().rolling(20).mean()
    high13=hi.shift().rolling(13).max(); high26=hi.shift().rolling(26).max()
    high52=hi.shift().rolling(52).max()
    width4=hi.shift().rolling(4).max()/lo.shift().rolling(4).min()-1
    width12=hi.shift(5).rolling(12).max()/lo.shift(5).rolling(12).min()-1
    range_pct=(hi-lo)/c
    compact=range_pct.shift().rolling(4).mean()<.75*range_pct.shift(5).rolling(12).mean()
    months=frame.Close.groupby(frame.index.to_period("M")).last()
    previous=(w.index.to_period("M")-1)
    rising=months.diff().gt(0)
    m1=(rising & rising.shift(1,fill_value=False) & rising.shift(2,fill_value=False)).reindex(previous).fillna(False).to_numpy(dtype=bool)
    m2=((months>months.rolling(5).mean()) & (months.rolling(5).mean()>months.rolling(10).mean())).reindex(previous).fillna(False).to_numpy(dtype=bool)
    m3=months.gt(months.shift().rolling(6).max()).reindex(previous).fillna(False).to_numpy(dtype=bool)
    trend=(c>mm20)&(mm20>mm40)
    signals={
      "RSI>50":r>50,"RSI>55":r>55,"RSI>60":r>60,"RSI>65":r>65,"RSI>70":r>70,
      "RSI 55-65":(r>=55)&(r<=65),"RSI en hausse sur 3 semaines":r>r.shift(3),
      "Cours>MM10>MM20":(c>mm10)&(mm10>mm20),
      "Cours>MM20>MM40":trend,"MM20 montante 4 semaines":mm20>mm20.shift(4),
      "MM40 montante 4 semaines":mm40>mm40.shift(4),
      "Franchissement MM20":(c>mm20)&(c.shift()<=mm20.shift()),
      "MACD histogramme positif":mac>0,"MACD en acceleration":mac>mac.shift(2),
      "Cassure plus haut 13 semaines":c>high13,"Cassure plus haut 26 semaines":c>high26,
      "Proche sommet 52 semaines (5%)":c>=.95*high52,
      "Volume relatif >=1.3":vol>=1.3,"Volume relatif >=1.5":vol>=1.5,
      "Surperformance indice 13 semaines >5 points":rel>.05,
      "Performance 13 semaines >10%":perf13>.10,
      "Contraction volatilite 4 semaines":compact,
      "Consolidation 4 semaines amplitude <=10%":width4<=.10,
      "Consolidation 4 semaines plus etroite":width4<.65*width12,
      "Cloture dans quart haut de la bougie":(c-lo)>=.75*(hi-lo),
      "Bougie haussiere >=3%":c/o>=1.03,
      "ATR hebdo <=5%":atr/c<=.05,
      "ATR hebdo >5%":atr/c>.05,
      "3 mois consecutifs haussiers":m1,"Cours>MM5>MM10 mensuelles":m2,
      "Cassure des 6 mois precedents":m3,
      "3 filtres mensuels":m1&m2&m3,
      "Au moins 2 filtres mensuels":(m1.astype(int)+m2.astype(int)+m3.astype(int))>=2,
      "Tendance RSI60 MACD":trend&(r>60)&(mac>0),
      "Tendance RSI60 MACD et 3 mensuels":trend&(r>60)&(mac>0)&m1&m2&m3,
      "Cassure 13s + volume":(c>high13)&(vol>=1.3),
      "Cassure 13s + contraction":(c>high13)&compact,
      "Cassure 26s + force relative":(c>high26)&(rel>.05),
      "Tendance + force relative":trend&(rel>.05),
      "Tendance + contraction":trend&compact,
      "Reprise MM20 + RSI en hausse":(c>mm20)&(c.shift()<=mm20.shift())&(r>r.shift(3)),
      "RSI60 + force relative + volume":(r>60)&(rel>.05)&(vol>=1.3),
      "RSI60 + ATR >5%":(r>60)&(atr/c>.05),
    }
    out=pd.DataFrame(signals,index=w.index).fillna(False).astype(bool)
    # Proxy des conditions chartistes du robot, sans score/filtre macro/fondamental.
    strict=pd.Series(False,index=w.index)
    target_ok=pd.Series(False,index=w.index)
    for stamp in out.index[(out["Tendance RSI60 MACD"]) & (out.index>=START) & (out.index<=END)]:
        goal=ind.chart_target(w.loc[:stamp])
        target_ok.loc[stamp]=bool(goal and goal["upside"]>.20)
    strict=target_ok&out["3 filtres mensuels"]
    out["Tendance RSI60 MACD + objectif chartiste >20%"]=target_ok
    out["Tendance RSI60 MACD + objectif >20% + 3 mensuels"]=strict
    complete=c.notna().rolling(53).sum().eq(53)&np.isfinite(r)&np.isfinite(atr)&np.isfinite(rel)&np.isfinite(vol)
    vals=pd.DataFrame({"rsi":r,"rel13":rel,"volume_ratio":vol,"atr_pct":atr/c,"perf13":perf13,"mm20_distance":c/mm20-1},index=w.index)
    return w,out.loc[complete],vals

def label(frame, cutoff, horizon, bound=END):
    limit=cutoff+pd.Timedelta(weeks=horizon)
    if limit>bound:return None
    j=frame.index.searchsorted(cutoff,side="right")
    k=frame.index.searchsorted(limit,side="right")
    if k<=j:return None
    s=frame.iloc[j:k]
    if (s.index[0]-cutoff).days>7 or (limit-s.index[-1]).days>5:return None
    if len(s)<horizon*3 or (s.index.to_series().diff().dropna().dt.days>10).any():return None
    px=float(s.Open.iloc[0]); highs=s.High.to_numpy(); lows=s.Low.to_numpy(); opens=s.Open.to_numpy()
    a=np.flatnonzero(highs>=px*1.20);b=np.flatnonzero(lows<=px*.90)
    hit=len(a)>0
    before=bool(hit and (not len(b) or a[0]<b[0] or (a[0]==b[0] and opens[a[0]]>=px*1.20)))
    return {"hit":bool(hit),"before_stop":before,"days_to_target":int((s.index[a[0]]-s.index[0]).days) if hit else None,
            "entry_date":s.index[0].date().isoformat(),"max_gain":float(highs.max()/px-1)}

def collect(hist,selected):
    records={h:[] for h in HORIZONS}
    charts={}
    for i,t in enumerate(selected):
        f=hist[t];w,flags,vals=features(f,hist[wr.benchmark_ticker(t)])
        for cutoff,flagsrow in flags.loc[START:END].iterrows():
            # Train: aucune étiquette dont la fenêtre dépasse la séparation.
            bound=SPLIT-pd.Timedelta(days=1) if cutoff<SPLIT else END
            for h in HORIZONS:
                y=label(f,cutoff,h,bound)
                if y is None:continue
                records[h].append({"ticker":t,"cutoff":cutoff,"year":cutoff.year,**y,**flagsrow.to_dict(),**vals.loc[cutoff].to_dict()})
        if (i+1)%100==0:print("Titres traites",i+1,flush=True)
    return {h:pd.DataFrame(rows) for h,rows in records.items()}

def rate(count,den):return round(float(count/den),5) if den else None
def overall(d):
    return {"n":len(d),"tickers":int(d.ticker.nunique()),"hit_count":int(d.hit.sum()),
            "unique_hit_tickers":int(d.loc[d.hit,"ticker"].nunique()),"hit_rate":rate(d.hit.sum(),len(d)),
            "before_stop_count":int(d.before_stop.sum()),"before_stop_rate":rate(d.before_stop.sum(),len(d)),
            "unique_before_stop_tickers":int(d.loc[d.before_stop,"ticker"].nunique())}
def stats(d,key):
    s=d.loc[d[key]];a=overall(s);base=overall(d)
    a.update({"hit_lift":round(a["hit_rate"]/base["hit_rate"],3) if a["hit_rate"] is not None and base["hit_rate"] else None,
              "stop_lift":round(a["before_stop_rate"]/base["before_stop_rate"],3) if a["before_stop_rate"] is not None and base["before_stop_rate"] else None,
              "pct_of_winners":rate(a["hit_count"],base["hit_count"]),
              "pct_of_nonwinners":rate(a["n"]-a["hit_count"],base["n"]-base["hit_count"])})
    return a

def sample(d,key,h,hist):
    # Six titres distincts, sélection déterministe : 3 premiers et 3 derniers
    # par date parmi les cas réussis de validation ; pas les plus fortes hausses.
    hits=d.loc[d[key]&d.before_stop].sort_values(["cutoff","ticker"])
    if hits.empty:return []
    picked=pd.concat([hits.drop_duplicates("ticker").head(3),hits.iloc[::-1].drop_duplicates("ticker").head(3)]).drop_duplicates("ticker")
    out=[]
    for _,r in picked.iterrows():
        cutoff=r.cutoff;t=r.ticker
        w=weekly(hist[t]);pre=w.loc[:cutoff].tail(26);post=w.loc[cutoff+pd.Timedelta(days=1):cutoff+pd.Timedelta(weeks=h)]
        base=float(pre.Close.iloc[0])
        candles=[]
        for stamp,q in pd.concat([pre,post]).iterrows():
            if pd.isna(q.Close):continue
            candles.append({"date":stamp.date().isoformat(),**{k.lower():round(float(q[k]/base*100),3) for k in PRICE_COLS}})
        out.append({"ticker":t,"signal":cutoff.date().isoformat(),"entry":r.entry_date,"days_to_target":int(r.days_to_target),"rsi":round(float(r.rsi),2),"relative_strength_13w":round(float(r.rel13),4),"volume_ratio":round(float(r.volume_ratio),3),"candles_base100":candles})
    return out

def analyze(records,hist):
    output={}
    nonflags={"ticker","cutoff","year","hit","before_stop","days_to_target","entry_date","max_gain","rsi","rel13","volume_ratio","atr_pct","perf13","mm20_distance"}
    for h,d in records.items():
        if d.empty:raise ValueError("Aucune observation")
        train=d[d.year<=2024];val=d[d.year>=2025]
        subsets={"discovery":train,"validation":val,"2025":val[val.year==2025],"2026":val[val.year==2026]}
        bases={k:overall(s) for k,s in subsets.items()}
        print("BASE",h,json.dumps(bases),flush=True)
        flags=[k for k in d if k not in nonflags]
        rows=[{"pattern":k,**{name:stats(s,k) for name,s in subsets.items()}} for k in flags]
        eligible=[r for r in rows if r["discovery"]["n"]>=500 and r["discovery"]["tickers"]>=30]
        top_raw=sorted(eligible,key=lambda a:a["discovery"]["hit_lift"],reverse=True)[:8]
        top_stop=sorted(eligible,key=lambda a:a["discovery"]["stop_lift"],reverse=True)[:8]
        common=sorted(eligible,key=lambda a:a["discovery"]["pct_of_winners"],reverse=True)[:6]
        controls=[r for r in rows if r["pattern"] in ("RSI>60","Cours>MM20>MM40","3 filtres mensuels","Tendance RSI60 MACD","Tendance RSI60 MACD + objectif chartiste >20%","Tendance RSI60 MACD + objectif >20% + 3 mensuels")]
        # Robustesse descriptive : une observation par titre/4 semaines, sans optimiser la phase.
        thin=val[((val.cutoff-pd.Timestamp("2023-01-06")).dt.days//7)%4==0]
        thin_results={r["pattern"]:stats(thin,r["pattern"]) for r in top_stop}
        example=sample(val,top_stop[0]["pattern"],h,hist) if top_stop else []
        for name,group in [("TOP_RAW",top_raw),("TOP_STOP",top_stop),("COMMON",common),("CONTROLS",controls)]:
            for a in group:
                print(name,h,json.dumps(a,ensure_ascii=False,allow_nan=False),flush=True)
        print("EXAMPLES",h,json.dumps([{k:v for k,v in e.items() if k!="candles_base100"} for e in example]),flush=True)
        output[str(h)]={"baselines":bases,"all_patterns":rows,"top_raw_discovery":top_raw,"top_stop_discovery":top_stop,"common_winner_traits":common,"four_week_subsample_validation_base":overall(thin),"four_week_subsample_validation_top_stop":thin_results,"examples":example}
    return output

def self_test():
    dates=pd.bdate_range("2024-01-08",periods=90)
    f=pd.DataFrame({"Open":100.,"High":101.,"Low":99.,"Close":100.,"Volume":1000.},index=dates)
    cut=pd.Timestamp("2024-01-05")
    f.loc[dates[5],"High"]=121
    assert label(f,cut,13)["before_stop"]
    f.loc[dates[5],"Low"]=89
    assert label(f,cut,13)["hit"] and not label(f,cut,13)["before_stop"]
    f.loc[dates[5],"Low"]=99;f.loc[dates[2],"Low"]=89
    assert not label(f,cut,13)["before_stop"]
    assert label(f,cut,26,cut+pd.Timedelta(weeks=13)) is None
    # Une manipulation après le cutoff ne modifie aucun indicateur à sa date.
    dates=pd.bdate_range("2021-01-04",periods=800)
    c=np.linspace(50,100,len(dates))+np.sin(np.arange(len(dates))/10)
    f=pd.DataFrame({"Open":c,"High":c*1.01,"Low":c*.99,"Close":c,"Volume":1000.},index=dates)
    cutoff=pd.Timestamp("2023-01-06");g=f.copy();g.loc[g.index>cutoff,PRICE_COLS]*=2
    _,a,x=features(f,f);_,b,y=features(g,f)
    assert a.loc[cutoff].equals(b.loc[cutoff]) and x.loc[cutoff].equals(y.loc[cutoff])
    print("Tests : pas de fuite temporelle, stop conservateur, horizon complet : OK",flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group(required=True);mode.add_argument("--yahoo",action="store_true");mode.add_argument("--self-test",action="store_true")
    p.add_argument("--output",type=Path,default=Path("pre_rally_patterns_result.json"))
    a=p.parse_args();self_test()
    if a.self_test:return
    requested=[t for t in config.WATCHLIST if t not in config.ETF_TICKERS]
    hist,selected,excluded=bt.download_history(requested,START.date(),END.date(),allow_partial=True)
    print("COVERAGE",len(selected),len(requested),flush=True)
    records=collect(hist,selected)
    out={"source":"Yahoo Finance OHLCV ajuste, devise locale","coverage":{"requested":len(requested),"included":len(selected),"excluded":excluded},
         "discovery":"2023-2024","validation":"2025-2026 au 30 novembre","results":analyze(records,hist),
         "limitations":["Compositions actuelles des indices : biais de survivance et historique incomplet; Nasdaq-100, pas toute la cote Nasdaq.",
         "Observations titre-vendredi se chevauchent et ne sont pas indépendantes; aucune prétention de significativité ni performance portefeuille.",
         "Cours ajustés, devise locale, pas de frais ni change ni liquidité; toucher la cible intrajournalière ne garantit pas une exécution réelle.",
         "Stop fixe de 10% pour comparaison, différent du stop ATR et de la sortie partielle du robot. Si cible et stop le même jour, stop prioritaire sauf ouverture au-dessus de la cible.",
         "Sélection des critères uniquement sur 2023-24; 2025-26 déjà explorés dans des études antérieures, donc validation temporelle descriptive, pas test prospectif vierge.",
         "Pas de données historiques fondamentales, macro, ni événements de publication: analyse graphique seulement. Aucune modification du robot."]}
    a.output.write_text(json.dumps(out,ensure_ascii=False,indent=2,allow_nan=False))
    for h,f in records.items():f.to_csv(a.output.with_name(f"pre_rally_observations_{h}w.csv.gz"),index=False,compression="gzip")
    print("RESULT_READY",flush=True)

if __name__=="__main__":main()
