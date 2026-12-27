"""Flux gratuits autorisés, usage privé. Aucun scraping de sites financiers.
Les réponses brutes ne sont jamais journalisées ni publiées. Quotas conservateurs.
"""
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode, quote
from urllib.request import urlopen, Request
import json, math, time
import pandas as pd
import data, config, universe, weekend_run as wr

COLS=['Open','High','Low','Close','Volume']
class FeedError(Exception): pass

def api_json(url,params):
    try:
        req=Request(url+'?'+urlencode(params),headers={'User-Agent':'NICO-private-paper/1','Accept':'application/json'})
        with urlopen(req,timeout=45) as r:
            return json.load(r)
    except Exception:
        # Never log the URL, payload, headers or secret, including exception chains.
        raise FeedError('Réponse API indisponible') from None

def parse_rows(rows,adjust=False):
    if not isinstance(rows,list) or not rows:return None
    try:
        out=[]
        for r in rows:
            d=pd.Timestamp(r.get('date',r.get('datetime'))).normalize().tz_localize(None)
            if pd.isna(d):return None
            close=float(r['close']);factor=float(r['adjusted_close'])/close if adjust and 'adjusted_close' in r else 1.
            if not math.isfinite(factor) or factor<=0:return None
            v=float(r.get('volume') or 0.)
            out.append((d,*[float(r[k])*factor for k in ('open','high','low','close')],v))
        df=pd.DataFrame(out,columns=['date',*COLS]).set_index('date').sort_index()
        return df if data.valid_history(df) else None
    except (ValueError,TypeError,KeyError,OverflowError,ZeroDivisionError):return None

def frame_rows(df):
    return [{'date':str(t.date()),**{k.lower():float(r[k]) for k in COLS}} for t,r in df.iterrows()]

def combine(old,new):
    """Garde l'amorce plus ancienne seulement si les historiques concordent.
    Recalibre l'ancienne série sur l'ajustement nouveau; jamais de remplissage.
    """
    if old is None or old.empty:return new
    common=old.index.intersection(new.index)
    if len(common)<5:return new
    ratio=(new.loc[common,'Close']/old.loc[common,'Close']).tail(20)
    factor=float(ratio.median())
    if not math.isfinite(factor) or factor<=0 or (ratio/factor-1).abs().max()>.01:return new
    prefix=old.loc[old.index<new.index[0]].copy()
    prefix[COLS[:4]]*=factor
    return pd.concat([prefix,new]).sort_index()

def us_symbol(t):
    # Classes A/B cotées aux États-Unis. Pas de changement silencieux de place.
    return {'BRK-B':'BRK.B','BF-B':'BF.B','EURUSD=X':'EUR/USD'}.get(t,t)

def europe(t):return t==config.BENCHMARK_CAC or t.endswith(('.PA','.AS','.BR','.DE'))
def eod_symbol(t):return 'FCHI.INDX' if t==config.BENCHMARK_CAC else t

def expected_last(t,cutoff):
    import exchange_calendars as xc
    cal=xc.get_calendar('XAMS' if t.endswith('.AS') else 'XPAR' if europe(t) else 'XNYS')
    return cal.date_to_session(pd.Timestamp(cutoff),direction='previous').date()

def fresh(df,t,cutoff):
    if not data.valid_history(df):return False
    try:
        expected=expected_last(t,cutoff)
        if df.index[-1].date()!=expected:return False
        # Aucune séance récente manquante (les jours sans bourse sont admis).
        import exchange_calendars as xc
        cal=xc.get_calendar('XAMS' if t.endswith('.AS') else 'XPAR' if europe(t) else 'XNYS')
        window=cal.sessions_in_range(pd.Timestamp(cutoff-timedelta(days=12)),pd.Timestamp(expected))
        return all(s.date() in set(df.index.date) for s in window)
    except Exception:return False

class FreeFeed:
    def __init__(self,box,td_key,eod_key,now=None,fetch=api_json,sleep=time.sleep):
        self.box=box; self.td_key=td_key;self.eod_key=eod_key;self.fetch=fetch;self.sleep=sleep
        self.now=now or datetime.now(timezone.utc); self.day=self.now.date()
        self.ledger=box.setdefault('quota',{}).setdefault(str(self.day),{'td':0,'eod':0})
        self.cache=box.setdefault('europe',{});self.in_memory={};self.last_batch=None
    def limit(self,source,count):
        max_=800 if source=='td' else 20
        if self.ledger[source]+count>max_:raise FeedError('Quota gratuit atteint')
        self.ledger[source]+=count
    def td(self,tickers,start,end):
        result={}; tickers=sorted(set(tickers))
        for i in range(0,len(tickers),7):
            chunk=tickers[i:i+7];self.limit('td',len(chunk))
            if self.last_batch is not None:
                self.sleep(max(0,61-(time.monotonic()-self.last_batch)))
            self.last_batch=time.monotonic()
            symbols=[us_symbol(t) for t in chunk]
            try:
                obj=self.fetch('https://api.twelvedata.com/time_series',{'symbol':','.join(symbols),'interval':'1day','start_date':str(start),'end_date':str(end),'outputsize':5000,'apikey':self.td_key})
            except FeedError:continue
            if not isinstance(obj,dict):continue
            for t,s in zip(chunk,symbols):
                item=obj if len(chunk)==1 else obj.get(s,{})
                if not isinstance(item,dict) or item.get('status')=='error':continue
                meta=item.get('meta',{})
                if t!='EURUSD=X' and (meta.get('currency')!='USD' or meta.get('symbol','').upper()!=s.upper()):continue
                if t=='EURUSD=X' and meta.get('symbol','').upper()!='EUR/USD':continue
                hist=parse_rows(item.get('values'))
                if hist is not None:result[t]=hist.loc[:pd.Timestamp(end)]
        return result
    def eod(self,t,end):
        self.limit('eod',1)
        start=self.day-timedelta(days=365)
        if start>end:return None
        try:
            obj=self.fetch('https://eodhd.com/api/eod/'+quote(eod_symbol(t),safe='.'),{'api_token':self.eod_key,'fmt':'json','from':str(start),'to':str(end),'period':'d'})
            return parse_rows(obj,adjust=True)
        except FeedError:return None
    def eu_hist(self,t):return parse_rows(self.cache.get(t))
    def stage(self,tickers,cutoff,seed=False,max_calls=19):
        # seed avant le démarrage : compléter d'abord les titres absents;
        # le week-end suivant, exiger une série arrêtée à la dernière séance.
        n=0
        for t in dict.fromkeys(tickers):
            if n>=max_calls or self.ledger['eod']>=20:break
            old=self.eu_hist(t)
            if seed and old is not None:continue
            if not seed and fresh(old,t,cutoff):continue
            hist=self.eod(t,cutoff);n+=1
            if hist is None:continue
            new=combine(old,hist)
            self.cache[t]=frame_rows(new)
        return n
    def fx_rate(self,currency,as_of,demo=False):
        if currency=='EUR':return 1.
        if currency!='USD' or demo:return None
        key=('fx',as_of)
        if key not in self.in_memory:
            h=self.td(['EURUSD=X'],as_of-timedelta(days=10),as_of).get('EURUSD=X')
            self.in_memory[key]=h
        h=self.in_memory[key]
        if h is None or h.empty:return None
        h=h.loc[:pd.Timestamp(as_of)]
        if h.empty or (as_of-h.index[-1].date()).days>4:return None
        return 1./float(h.Close.iloc[-1])
    def fetch_histories(self,tickers,*,start,end,**_):
        cutoff=date.fromisoformat(end)-timedelta(days=1)
        result={}
        us=sorted(t for t in tickers if not europe(t))
        for t,h in self.td(us,date.fromisoformat(start),cutoff).items():
            if fresh(h,t,cutoff):result[t]=h
        for t in sorted(set(tickers)-set(us)):
            h=self.eu_hist(t)
            if h is not None:h=h.loc[:pd.Timestamp(cutoff)]
            if fresh(h,t,cutoff):result[t]=h
        return result
    def session(self,t,day,demo,cutoff):
        if demo:raise FeedError('Source privée appelée en mode démonstration')
        currency='EUR' if europe(t) else 'USD'
        if europe(t):h=self.eod(t,day)
        else:h=self.td([t],day-timedelta(days=7),day).get(t)
        if h is None:return None
        raw=data.session_prices(h,day)
        a=self.fx_rate(currency,day-timedelta(days=1));b=self.fx_rate(currency,day)
        if not raw or a is None or b is None:return None
        return {'open':raw['open']*a,'low':raw['low']*a,'high':raw['high']*a,'close':raw['close']*b,'fx':a}

def eu_symbols(on,held):
    rows=universe.members(on)
    stocks=sorted(t for t,r in rows.items() if r['kind']=='stock' and europe(t))
    return list(dict.fromkeys(['DCAM.PA',config.BENCHMARK_CAC,*sorted(t for t in held if europe(t)),*stocks]))
