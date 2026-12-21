"""Indicateurs calculés uniquement sur des bougies hebdomadaires terminées."""
from datetime import date, timedelta
import math
import numpy as np
import pandas as pd

def last_closed_friday(today=None):
    """Le samedi et le lundi utilisent le même vendredi. Le vendredi, prudence."""
    today = today or date.today()
    return today - timedelta(days=(today.weekday() - 4) % 7 or 7)

def weekly_bars(df, cutoff):
    if df is None or df.empty:
        return None
    cols = ["Open", "High", "Low", "Close", "Volume"]
    df = df[cols].copy()
    # L'index de Yahoo est exprimé dans le fuseau de la place boursière.
    df.index = pd.DatetimeIndex(df.index).tz_localize(None).normalize()
    df = df.sort_index().loc[lambda d: ~d.index.duplicated(keep="last")]
    df = df.loc[:pd.Timestamp(cutoff)].dropna(subset=cols[:4])
    if df.empty:
        return None
    result = df.resample("W-FRI").agg({"Open":"first", "High":"max", "Low":"min", "Close":"last", "Volume":"sum"})
    # Une semaine sans séance ne doit jamais être simulée par un prix.
    return result.loc[:pd.Timestamp(cutoff)].dropna(subset=cols[:4])

def sma(s, n): return s.rolling(n).mean()

def rsi(s, n=14):
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1/n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1/n, adjust=False, min_periods=n).mean()
    out = 100 - 100/(1 + up / dn.replace(0, np.nan))
    return out.mask((dn == 0) & (up > 0), 100).mask((dn == 0) & (up == 0), 50)

def macd_hist(s):
    line = s.ewm(span=12, adjust=False).mean() - s.ewm(span=26, adjust=False).mean()
    return line - line.ewm(span=9, adjust=False).mean()

def atr(df, n=14):
    pc = df["Close"].shift()
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1/n, adjust=False, min_periods=n).mean()

def technical_features(df, cutoff=None, base_lengths=(13,20,26)):
    cutoff = cutoff or last_closed_friday()
    w = weekly_bars(df, cutoff)
    if w is None or len(w) < 53 or w.index[-1].date() != cutoff:
        return None
    # Comparaisons sur un nombre de semaines calendaires, sans masquer les données manquantes.
    if len(w.tail(53)) != 53 or not (w.tail(53).index.to_series().diff().dropna() == pd.Timedelta(days=7)).all():
        return None
    c = w["Close"]
    last = float(c.iloc[-1])
    feats = {
        "price": last, "sma20": float(sma(c, 20).iloc[-1]),
        "sma40": float(sma(c, 40).iloc[-1]), "rsi": float(rsi(c).iloc[-1]),
        "macd_hist": float(macd_hist(c).iloc[-1]), "atr": float(atr(w).iloc[-1]),
        "perf_3m": float(last / c.iloc[-14] - 1), "perf_6m": float(last / c.iloc[-27] - 1),
        "perf_12m": float(last / c.iloc[-53] - 1),
        "high20": float(w["High"].iloc[-21:-1].max()),
        "volume_ratio": float(w["Volume"].iloc[-1] / w["Volume"].iloc[-21:-1].mean()) if w["Volume"].iloc[-21:-1].mean()>0 else 0.0,
    }
    if last<=0 or not all(math.isfinite(v) for v in feats.values()):return None
    feats["bollinger"]=bollinger_features(c)
    feats["target"]=chart_target(w,base_lengths)
    return feats

def bollinger_features(c):
    mid=c.rolling(20).mean()
    sd=c.rolling(20).std(ddof=0)
    upper=mid+2*sd
    lower=mid-2*sd
    width=(upper-lower)/mid
    recent=width.iloc[-53:-1].dropna()
    if len(recent)<20 or not np.isfinite(width.iloc[-1]):
        return None
    compressed=bool(width.iloc[-4:-1].min()<=recent.quantile(.25))
    expanding=bool(width.iloc[-1]>width.iloc[-2] and upper.iloc[-1]>upper.iloc[-2])
    return {"upper":float(upper.iloc[-1]),"lower":float(lower.iloc[-1]),
            "width":float(width.iloc[-1]),"compressed":compressed,"expanding":expanding,
            "bullish":bool(compressed and expanding and c.iloc[-1]>=mid.iloc[-1]+sd.iloc[-1])}

def weekly_chart(df, cutoff, count=36):
    """Série indexée (base 100 à la première clôture affichée).
    Moyennes calculées avant la découpe; aucune bougie postérieure au signal.
    """
    w=weekly_bars(df,cutoff)
    if w is None or len(w)<40 or w.index[-1].date()!=cutoff:
        return []
    w=w.copy()
    w["mm20"]=sma(w.Close,20)
    w["mm40"]=sma(w.Close,40)
    w=w.tail(count)
    base=float(w.Close.iloc[0])
    if not math.isfinite(base) or base<=0:return []
    out=[]
    for stamp,r in w.iterrows():
        item={"date":stamp.date().isoformat()}
        for name,col in (("open","Open"),("high","High"),("low","Low"),("close","Close"),("mm20","mm20"),("mm40","mm40")):
            value=float(r[col])
            item[name]=round(value/base*100,4) if math.isfinite(value) else None
        out.append(item)
    return out

def chart_target(weekly,base_lengths=(20,)):
    """Objectif chartiste déterministe, ni prévision ni objectif d'analyste.
    Résistance déjà confirmée ou projection de la hauteur d'une consolidation
    de 20 semaines. Les bougies après la clôture du signal sont interdites.
    """
    if weekly is None or len(weekly)<53:return None
    w=weekly.tail(104)
    h=w.High.to_numpy(dtype=float);l=w.Low.to_numpy(dtype=float);c=w.Close.to_numpy(dtype=float)
    if not (np.isfinite(h).all() and np.isfinite(l).all() and np.isfinite(c).all() and
            (l>0).all() and (h>=c).all() and (l<=c).all()):return None
    last=float(c[-1])
    # Sommet confirmé par deux semaines de part et d'autre, avant la bougie signal.
    peaks=[float(h[i]) for i in range(2,len(h)-3)
           if h[i]>=max(h[i-2:i]) and h[i]>=max(h[i+1:i+3]) and h[i]>min(h[i-2:i+3])]
    overhead=min((v for v in peaks if v>last*1.005),default=None)
    # Cassures de bases prédéfinies. La production conserve uniquement 20 semaines.
    # En recherche, plusieurs horizons sont permis, sans ignorer la première
    # résistance rencontrée et sans retenir opportunément l'objectif le plus élevé.
    projected=[]
    for n in base_lengths:
        if n not in (13,20,26) or len(w)<n+1:continue
        base_h=h[-n-1:-1];base_l=l[-n-1:-1]
        top=float(max(base_h));bottom=float(min(base_l));height=top-bottom
        def contacts(values,bound):
            hits=[i for i,v in enumerate(values) if abs(v-bound)<=height*.05]
            return len(hits)>=2 and hits[-1]-hits[0]>=3
        if (height>0 and .10<=height/bottom<=.60 and top<last<=top*1.05
                and contacts(base_h,top) and contacts(base_l,bottom)):
            target=top+height
            if overhead is not None:target=min(target,overhead)
            if target>last:
                method="Cassure de consolidation (projection de hauteur)" if n==20 else f"Cassure de consolidation {n} semaines (projection de hauteur)"
                projected.append({"method":method,"target_local":target,"upside":target/last-1,
                                  "resistance":top,"support":bottom,"horizon":"4–24 semaines, hypothèse"})
    if len(base_lengths)>1:
        # Extensions uniquement sur un mouvement confirmé et un repli identifiable.
        pivh=[i for i in range(2,len(h)-3) if h[i]>=max(h[i-2:i]) and h[i]>=max(h[i+1:i+3])]
        pivl=[i for i in range(2,len(l)-3) if l[i]<=min(l[i-2:i]) and l[i]<=min(l[i+1:i+3])]
        for b in reversed(pivh):
            aa=[i for i in pivl if b-26<=i<b]
            cc=[i for i in pivl if b<i<len(h)-1]
            if not aa or not cc:continue
            a,ci=aa[-1],cc[-1]
            impulse=h[b]-l[a]
            if impulse<=0 or not .236<=(h[b]-l[ci])/impulse<=.786 or last<=h[b]:continue
            target=float(l[ci]+1.618*impulse)
            if overhead is not None:target=min(target,overhead)
            if target>last:
                projected.append(dict(method="Extension Fibonacci 161,8 %",target_local=target,upside=target/last-1,resistance=float(h[b]),support=float(l[ci]),horizon="4–24 semaines, hypothèse"))
            break
        # Canal parallèle estimé sur 26 semaines, avec tendance et contacts.
        x=np.arange(26); y=c[-27:-1]
        slope,intercept=np.polyfit(x,y,1)
        residual=y-(intercept+slope*x)
        upper=float(np.max(residual));lower=float(np.min(residual))
        width=upper-lower
        if slope>0 and width>0 and np.corrcoef(x,y)[0,1]>.7:
            hits=np.flatnonzero(residual>=upper-.15*width)
            if len(hits)>=2 and hits[-1]-hits[0]>=3:
                target=float(intercept+slope*30+upper)
                if overhead is not None:target=min(target,overhead)
                if target>last:
                    projected.append(dict(method="Canal haussier, projection 4 semaines",target_local=target,upside=target/last-1,resistance=target,support=float(intercept+slope*26+lower),horizon="4 semaines, hypothèse"))
    if projected:return min(projected,key=lambda r:r["target_local"])
    if overhead is not None:
        return {"method":"Retour vers la prochaine résistance historique",
                "target_local":overhead,"upside":overhead/last-1,
                "resistance":overhead,"support":None,"horizon":"4–24 semaines, hypothèse"}
    return None

def prepare_weekly(df, end):
    """Séries causales calculées une seule fois pour le rejeu historique.
    Aucune moyenne centrée, aucune information après la date du signal.
    """
    w=weekly_bars(df,end)
    if w is None or w.empty:return None
    c=w.Close
    tab=pd.DataFrame({"price":c,"sma20":sma(c,20),"sma40":sma(c,40),
                      "rsi":rsi(c),"macd_hist":macd_hist(c),"atr":atr(w),
                      "perf_3m":c/c.shift(13)-1,"perf_6m":c/c.shift(26)-1,
                      "perf_12m":c/c.shift(52)-1,"high20":w.High.shift(1).rolling(20).max(),
                      "volume_ratio":w.Volume/w.Volume.shift(1).rolling(20).mean()},index=w.index)
    vol=w.Volume.shift(1).rolling(20).mean()
    tab.loc[vol==0,"volume_ratio"]=0
    tab["complete"]=w.index.to_series().diff().eq(pd.Timedelta(days=7)).rolling(52).sum().eq(52)
    return w,tab

def prepared_at(prepared,cutoff,base_lengths=(13,20,26),research_pullback=False):
    if prepared is None:return None
    w,table=prepared;stamp=pd.Timestamp(cutoff)
    if stamp not in table.index:return None
    row=table.loc[stamp]
    if not row["complete"]:return None
    f={k:float(v) for k,v in row.items() if k!="complete"}
    if f["price"]<=0 or not all(math.isfinite(v) for v in f.values()):return None
    # Une projection n'est utile au rejeu d'entrée que si la tendance obligatoire
    # est déjà validée. Les sorties et le score n'utilisent pas la projection.
    trend=f["price"]>f["sma20"]>f["sma40"] and 50<=f["rsi"]<=70 and f["macd_hist"]>0
    if research_pullback:
        i=table.index.get_loc(stamp)
        pullback=False
        if i>0:
            previous=table.iloc[i-1]
            # Reprise après repli : MM20 au-dessus de MM40 et montante,
            # clôture précédemment sous MM20, puis franchissement confirmé,
            # RSI et histogramme MACD en amélioration. Pas de bougie future.
            pullback=bool(previous["complete"] and
                f["price"]>f["sma20"]>f["sma40"] and
                f["sma20"]>previous["sma20"] and previous["price"]<=previous["sma20"] and
                45<=f["rsi"]<=70 and f["rsi"]>previous["rsi"] and
                f["macd_hist"]>previous["macd_hist"])
        f["research_pullback"]=pullback
    f["bollinger"]=bollinger_features(w.loc[:stamp].Close)
    f["target"]=chart_target(w.loc[:stamp],base_lengths) if trend or f.get("research_pullback") else None
    return f
