"""Instantané macro en temps réel à partir de séries publiques officielles.
Ne jamais utiliser ces données révisables pour rejouer une date historique.
Les seuils sont des hypothèses de prudence, pas un modèle de prévision validé.
"""
import calendar
import csv
import io
import json
import math
from datetime import date, datetime, timedelta, timezone
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from concurrent.futures import ThreadPoolExecutor

ECB="https://data-api.ecb.europa.eu/service/data/"
ECB_PAGE="https://data.ecb.europa.eu/data/datasets/"
BLS="https://api.bls.gov/publicAPI/v2/timeseries/data/"
FRED="https://fred.stlouisfed.org/graph/fredgraph.csv"

def request(url):
    with urlopen(Request(url,headers={"User-Agent":"NicoPaperTrading/1.0","Accept":"*/*"}),timeout=10) as r:
        # Pas de téléchargements arbitrairement volumineux.
        raw=r.read(3_000_001)
        if len(raw)>3_000_000: raise ValueError("Réponse trop grande")
        return raw.decode("utf-8-sig")

def period_end(period):
    if len(period)==7 and period[5]=="Q":
        year=int(period[:4]);month=int(period[-1])*3
        return date(year,month,calendar.monthrange(year,month)[1])
    if len(period)==7:
        year=int(period[:4]);month=int(period[5:])
        return date(year,month,calendar.monthrange(year,month)[1])
    return date.fromisoformat(period)

def month_key(d,offset=0):
    m=d.year*12+d.month-1+offset
    return f"{m//12:04d}-{m%12+1:02d}"

def quarter_key(d,offset=0):
    q=d.year*4+(d.month-1)//3+offset
    return f"{q//4:04d}-Q{q%4+1}"

def series_clean(raw,day):
    out={}
    for k,v in raw.items():
        try:
            end=period_end(k)
            x=float(v)
            if end<=day and math.isfinite(x):
                out[k]=x
        except (ValueError,TypeError,OverflowError):
            continue
    return out

def bls(series):
    payload=json.loads(request(BLS+series))
    if payload.get("status")!="REQUEST_SUCCEEDED":raise ValueError("BLS indisponible")
    rows=payload["Results"]["series"]
    if len(rows)!=1 or rows[0]["seriesID"]!=series:raise ValueError("Série BLS inattendue")
    return {f"{r['year']}-{r['period'][1:]}":r["value"] for r in rows[0]["data"]
            if r["period"]!="M13" and r["period"].startswith("M")}

def ecb(series,day):
    dataset,key=series.split(".",1)
    query=urlencode({"format":"csvdata","startPeriod":str(day.year-2),"endPeriod":str(day.year)})
    rows=csv.DictReader(io.StringIO(request(ECB+dataset+"/"+key+"?"+query)))
    if not {"TIME_PERIOD","OBS_VALUE"}<=set(rows.fieldnames or []):raise ValueError("CSV BCE inattendu")
    return {r["TIME_PERIOD"]:r["OBS_VALUE"] for r in rows}

def fred(series,day,quarterly=False):
    params=urlencode({"id":series,"cosd":(day-timedelta(days=800)).isoformat(),"coed":day.isoformat()})
    try:
        raw=request(FRED+"?"+params)
    except Exception:
        raw=request(FRED+"?"+urlencode({"id":series}))
    rows=csv.DictReader(io.StringIO(raw))
    if series not in (rows.fieldnames or []):raise ValueError("CSV FRED inattendu")
    out={}
    for r in rows:
        try:
            d=date.fromisoformat(r.get("observation_date") or r["DATE"])
            out[quarter_key(d) if quarterly else d.isoformat()]=r[series]
        except (ValueError,KeyError,TypeError):continue
    return out

EUROSTAT="https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
def eurostat_series(dataset,filters,day):
    params={"lang":"EN",**filters,"sinceTimePeriod":str(day.year-1)}
    payload=json.loads(request(EUROSTAT+dataset+"?"+urlencode(params)))
    ids=payload["id"];sizes=payload["size"]
    if "time" not in ids or any(n!=1 for k,n in zip(ids,sizes) if k!="time"):
        raise ValueError("Plusieurs séries Eurostat au lieu d'une")
    # Vérifier que les dimensions demandées ont bien été respectées.
    for k,v in filters.items():
        categories=payload["dimension"][k]["category"]["index"]
        if set(categories)!={v}:raise ValueError("Filtre Eurostat inattendu")
    index=payload["dimension"]["time"]["category"]["index"]
    if isinstance(index,list):index={k:i for i,k in enumerate(index)}
    values=payload["value"]
    out={}
    for key,i in index.items():
        value=values.get(str(i)) if isinstance(values,dict) else values[i]
        if value is not None:out[key]=value
    return out

SPECS={
    "us_inflation":("USA","Inflation IPC (sur 1 an)","BLS","https://data.bls.gov/timeseries/CUUR0000SA0","month_yoy"),
    "us_unemployment":("USA","Chômage","BLS","https://data.bls.gov/timeseries/LNS14000000","month"),
    "us_rate":("USA","Taux Fed effectif","Federal Reserve via FRED","https://fred.stlouisfed.org/series/DFF","day"),
    "us_growth":("USA","Croissance PIB réel (sur 1 an)","BEA via FRED","https://fred.stlouisfed.org/series/GDPC1","quarter_yoy"),
    "eu_inflation":("Zone euro","Inflation IPCH (sur 1 an)","Eurostat via BCE",ECB_PAGE+"HICP/HICP.M.U2.N.000000.4D0.ANR","month"),
    "eu_unemployment":("Zone euro","Chômage (zone euro 21)","Eurostat via BCE",ECB_PAGE+"LFSI/LFSI.M.I10.S.UNEHRT.TOTAL0.15_74.T","month"),
    "eu_rate":("Zone euro","Taux de dépôt BCE","ECB statistics",ECB_PAGE+"FM/FM.B.U2.EUR.4F.KR.DFR.LEV","day"),
    "eu_growth":("Zone euro","Croissance PIB réel (sur 1 an, zone euro 21)","Eurostat via BCE",ECB_PAGE+"MNA/MNA.Q.Y.I10.W2.S1.S1.B.B1GQ._Z._Z._Z.EUR.LR.GY","quarter"),
}

def load_series(key,day):
    if key=="us_inflation":return bls("CUUR0000SA0")
    if key=="us_unemployment":return bls("LNS14000000")
    if key=="us_rate":return fred("DFF",day)
    if key=="us_growth":return fred("GDPC1",day,quarterly=True)
    spec=SPECS[key]
    # Eurostat direct : seconde route indépendante de l'API BCE.
    alternative={
        "eu_inflation":("prc_hicp_minr",{"freq":"M","geo":"EA21","coicop18":"TOTAL","unit":"RCH_A"}),
        "eu_unemployment":("une_rt_m",{"freq":"M","geo":"EA21","sex":"T","age":"Y15-74","s_adj":"SA","unit":"PC_ACT"}),
        "eu_growth":("namq_10_gdp",{"freq":"Q","geo":"EA21","na_item":"B1GQ","s_adj":"SCA","unit":"CLV_PCH_SM"}),
    }
    try:
        if key=="eu_rate":
            raw=fred("ECBDFR",day)
            if raw:return raw,"BCE via FRED","https://fred.stlouisfed.org/series/ECBDFR"
        else:
            dataset,filters=alternative[key]
            raw=eurostat_series(dataset,filters,day)
            if raw:return raw,"Eurostat","https://ec.europa.eu/eurostat/databrowser/view/"+dataset+"/default/table"
    except Exception:
        pass
    return ecb(spec[3].rsplit("/",1)[1],day)

def measure(key,raw,day):
    region,label,source,url,kind=SPECS[key]
    base={"key":key,"region":region,"label":label,"source":source,"url":url,"unit":"%"}
    if isinstance(raw,tuple):
        raw,base["source"],base["url"]=raw
    s=series_clean(raw,day)
    if not s:return {**base,"available":False,"reason":"Aucune observation exploitable"}
    latest=max(s,key=period_end)
    date_latest=period_end(latest)
    quarter=kind.startswith("quarter")
    monthly=kind.startswith("month")
    stale=95 if monthly else 170 if quarter else 10
    if (day-date_latest).days>stale:
        return {**base,"available":False,"period":latest,"reason":"Observation périmée"}
    try:
        # Compare uniquement avec un mois exact, un trimestre exact, ou le fixing
        # antérieur disponible dans une fenêtre maximale de dix jours.
        if monthly:prev=month_key(date_latest,-3)
        elif quarter:prev=quarter_key(date_latest,-1)
        else:
            target=date_latest-timedelta(days=90)
            prev=max((k for k in s if period_end(k)<=target),key=period_end)
            if (target-period_end(prev)).days>10:raise ValueError()
        def value(k):
            if kind=="month_yoy":
                old=s[month_key(period_end(k),-12)]
                if old<=0 or s[k]<=0:raise ValueError()
                return 100*(s[k]/old-1)
            if kind=="quarter_yoy":
                old=s[quarter_key(period_end(k),-4)]
                if old<=0 or s[k]<=0:raise ValueError()
                return 100*(s[k]/old-1)
            return s[k]
        current=value(latest);previous=value(prev)
        if not (math.isfinite(current) and math.isfinite(previous)):raise ValueError()
        return {**base,"available":True,"period":latest,"value":round(current,2),
                "previous_period":prev,"change_pp":round(current-previous,2)}
    except (ValueError,KeyError,ZeroDivisionError,OverflowError):
        return {**base,"available":False,"period":latest,"reason":"Comparaison historique indisponible"}

def classify(rows):
    by_key={r["key"]:r for r in rows}
    statuses={}
    for region in ("eu","us"):
        flags=[];missing=[];support=[]
        for kind in ("inflation","unemployment","rate","growth"):
            r=by_key.get(region+"_"+kind,{})
            if not r.get("available"):
                missing.append(kind);continue
            val,delta=r["value"],r["change_pp"]
            if kind=="inflation":
                if val<0 or (val>=3 and delta>=.5):flags.append("inflation défavorable")
                support.append(0<=val<=3.5 and delta<.5)
            elif kind=="unemployment":
                if delta>=.3:flags.append("chômage en hausse")
                support.append(delta<.3)
            elif kind=="rate":
                if delta>=.25:flags.append("taux en hausse")
                support.append(delta<.25)
            else:
                if val<0:flags.append("PIB réel en recul sur un an")
                support.append(val>0)
        status="défavorable" if len(flags)>=2 else "favorable" if not missing and not flags and all(support) else "neutre"
        statuses[region]={"status":status,"signals":flags,"missing":missing}
    vals=[r["status"] for r in statuses.values()]
    status="défavorable" if "défavorable" in vals else "favorable" if all(v=="favorable" for v in vals) else "neutre"
    return status,statuses

def context(day,fetch=load_series):
    # Un appel historique pourrait réutiliser une révision future. Interdit en production.
    if day!=datetime.now(timezone.utc).date() and fetch is load_series:
        return {"status":"non renseigné","summary":"Instantané du jour uniquement ; aucune reconstitution rétroactive."}
    def read(key):
        try:return measure(key,fetch(key,day),day)
        except Exception as exc:
            region,label,source,url,_=SPECS[key]
            return {"key":key,"region":region,"label":label,"source":source,"url":url,"available":False,
                    "reason":"Source indisponible ("+type(exc).__name__+")"}
    with ThreadPoolExecutor(max_workers=4) as executor:
        rows=list(executor.map(read,SPECS))
    status,regions=classify(rows)
    count=sum(bool(r.get("available")) for r in rows)
    return {"date":day.isoformat(),"status":status,"source":"https://data.ecb.europa.eu/",
            "mode":"automatique","summary":f"Filtre expérimental : {count}/8 indicateurs disponibles. Zone euro : {regions['eu']['status']} ; USA : {regions['us']['status']}.",
            "indicators":rows,"regions":regions,"available_count":count}

if __name__=="__main__":
    print(json.dumps(context(datetime.now(timezone.utc).date()),ensure_ascii=False,indent=2,allow_nan=False))
