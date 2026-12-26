"""ETF de reserve : rejeu fictif causal des liquidites non investies, sans levier."""
from contextlib import contextmanager, ExitStack
from pathlib import Path
from unittest.mock import patch
from datetime import date
import argparse, hashlib, json, math
import numpy as np
import pandas as pd
import backtest as bt
import config, data, portfolio as pf
import rsi60_research as rsi
import monthly_filter_research as mf
from adaptive_sizing_research import adaptive_orders
from exposure_rally_research import KEYS
from continuous_world_research import START,END,CAPITAL,metrics,world

# Variantes fixees avant resultat. Meme regles de stock-picking que #15.
# Le filtre ETF conditionnel utilise seulement le dernier cours connu le vendredi.
SPECS=(
 ("robot_cash","none","portfolio"),
 ("world_reserve_global_guard","always","portfolio"),
 ("world_reserve_active_guard","always","active"),
 ("world_reserve_ma200_active_guard","trend","active"),
)

def prepare_etf(raw):
    if raw is None or raw.empty:raise ValueError("Cours CW8 absents")
    f=raw[["Open","Close"]].copy()
    f.index=pd.DatetimeIndex(f.index).tz_localize(None).normalize()
    f=f.sort_index()
    if f.empty or f.index.has_duplicates or not np.isfinite(f).all().all() or (f<=0).any().any():
        raise ValueError("Serie CW8 incorrecte")
    f["trend_ok"]=f.Close>f.Close.rolling(200,min_periods=200).mean()
    return f

def etf_value(state):
    return state.get("reserve_qty",0)*state.get("reserve_mark",0.)

def stock_only_equity(state,prices):
    # Valeur theorique de la poche active sans les gains/pertes ETF. Les frais
    # de tous les trades actions sont compris dans le cout ou le PnL realise.
    realised=sum(t.get("pnl",0.) for t in state["trades"] if t["side"]=="SELL")
    unrealised=sum(p["qty"]*(prices[t] if pf.valid_price(prices.get(t)) else p.get("last_price",p["entry"]))-p["cost"]
                   for t,p in state["positions"].items())
    return config.CAPITAL+realised+unrealised

def wants_etf(frame,cutoff,mode):
    if mode=="none":return False
    if mode=="always":return True
    known=frame.loc[:pd.Timestamp(cutoff)]
    return bool(not known.empty and known.trend_ok.iloc[-1])

def cash_for_pending(pending,day):
    # Ne pas utiliser les cours d'ouverture des actions encore inconnus
    # (en particulier cote USA), ni anticiper les ventes du jour.
    if date.fromisoformat(day).weekday()!=0:return 0.
    return sum(int(o["qty"])*float(o["reference_price"])*(1+pf.FEE)*1.03
               for o in pending if o["side"]=="BUY" and pf.valid_price(o.get("reference_price")))

def rebalance_reserve(state,open_price,wanted,buffer,day,etf_trades):
    """Ordre ETF a l'ouverture Europe. Parts entieres, 0.1% chaque transaction.
    Si une action va etre achetee, vendre le montant prevu (+3% de marge)
    AVANT son execution. Les ventes actions de la seance financent l'ETF
    seulement a la prochaine ouverture. Revalidation cash par le moteur."""
    if not pf.valid_price(open_price):return
    state["reserve_mark"]=open_price
    qty=state.get("reserve_qty",0);cash=state["cash"]
    if not wanted:sell=qty
    else:sell=min(qty,max(0,math.ceil((buffer-cash)/(open_price*(1-pf.FEE)))))
    if sell:
        fee=sell*open_price*pf.FEE
        state["cash"]+=sell*open_price-fee
        qty-=sell
        etf_trades.append({"date":day,"side":"SELL","qty":sell,"price":open_price,"fee":fee})
    # Pas de rachat le jour meme si on vient de vendre pour un ordre prevu.
    if wanted and not sell:
        buy=max(0,math.floor((state["cash"]-buffer)/(open_price*(1+pf.FEE))))
        if buy:
            fee=buy*open_price*pf.FEE
            state["cash"]-=buy*open_price+fee
            qty+=buy
            etf_trades.append({"date":day,"side":"BUY","qty":buy,"price":open_price,"fee":fee})
    state["reserve_qty"]=qty
    assert qty>=0 and state["cash"]>=-1e-7

@contextmanager
def reserve_engine(frame,mode,guard,trace,etf_trades):
    raw_equity=pf.equity;raw_plan=pf.plan_orders;raw_execute=pf.execute
    raw_open=pf.session_openings;raw_mark=pf.mark
    original_dd=config.DD_STOP
    def equity(state,prices):
        return raw_equity(state,prices)+(0. if state.get("_reserve_virtual_cash") else etf_value(state))
    def active_ok(state,prices):
        return stock_only_equity(state,prices)>state.get("stock_peak",config.CAPITAL)*(1-original_dd)
    def plan(state,picks,prices,ranked=None,entry_limit=None,day=None):
        state["reserve_wanted"]=wants_etf(frame,day,mode)
        # ETF revendable estimé en cash pour planifier. Aucun cash cree:
        # la valeur virtuelle est retiree avant toute execution.
        cash=state["cash"]
        state["cash"]=cash+etf_value(state);state["_reserve_virtual_cash"]=True
        try:
            if guard=="active":
                if not active_ok(state,prices):picks=[]
                with patch.object(config,"DD_STOP",1.):
                    return raw_plan(state,picks,prices,ranked,entry_limit,day)
            return raw_plan(state,picks,prices,ranked,entry_limit,day)
        finally:
            state["cash"]=cash;state.pop("_reserve_virtual_cash",None)
    def execute(state,orders,prices,day=None,fx_rates=None):
        assert not state.get("_reserve_virtual_cash")
        if guard!="active":return raw_execute(state,orders,prices,day,fx_rates)
        # La barriere de -10% s'applique a la poche actions (pas aux PnL ETF).
        # Le plafond de risque des lignes et l'absence de levier restent actifs.
        sells=[o for o in orders if o["side"]=="SELL"]
        buys=[o for o in orders if o["side"]=="BUY"]
        with patch.object(config,"DD_STOP",1.):
            out=raw_execute(state,sells,prices,day,fx_rates) if sells else []
            if buys and active_ok(state,prices):out+=raw_execute(state,buys,prices,day,fx_rates)
        return out
    def openings(state,pending,quotes,day):
        stamp=pd.Timestamp(day)
        if stamp in frame.index and mode!="none":
            rebalance_reserve(state,float(frame.at[stamp,"Open"]),
                              state.get("reserve_wanted",False),cash_for_pending(pending,day),day,etf_trades)
        trades=raw_open(state,pending,quotes,day)
        assert state["cash"]>=-1e-7 and state.get("reserve_qty",0)>=0
        return trades
    def mark(state,prices,day=None):
        stamp=pd.Timestamp(day)
        if stamp in frame.index and mode!="none":state["reserve_mark"]=float(frame.at[stamp,"Close"])
        val=raw_mark(state,prices,day)
        stock_eq=stock_only_equity(state,prices)
        state["stock_peak"]=max(state.get("stock_peak",config.CAPITAL),stock_eq)
        reserve=etf_value(state);cash=state["cash"];act=val-reserve-cash
        assert val>0 and cash>=-1e-7 and reserve>=0 and act>=-1e-7
        trace.append((day,round(val,2),cash,reserve,max(0.,act),stock_eq,
                      int(stock_eq<=state["stock_peak"]*(1-original_dd)),
                      int(val<=state["peak"]*(1-original_dd))))
        return val
    with ExitStack() as st:
        for name,fn in (("equity",equity),("plan_orders",plan),("execute",execute),("session_openings",openings),("mark",mark)):
            st.enter_context(patch.object(pf,name,fn))
        yield

def self_test():
    st=pf.new_state();tr=[]
    rebalance_reserve(st,100.,True,0.,"2018-01-02",tr)
    assert st["reserve_qty"]==199 and abs(st["cash"]-80.1)<1e-6
    assert abs(st["cash"]+etf_value(st)-19980.1)<1e-6
    rebalance_reserve(st,100.,True,5000.,"2018-01-08",tr)
    assert st["cash"]>=5000. and st["reserve_qty"]==149
    assert abs(st["cash"]+etf_value(st)-(19980.1-5.0))<1e-6
    rebalance_reserve(st,110.,False,0.,"2018-01-15",tr)
    assert st["reserve_qty"]==0 and st["cash"]>20000.
    assert abs(stock_only_equity(st,{})-config.CAPITAL)<1e-8
    st["positions"]["X"]={"qty":10,"entry":100.,"cost":1001.}
    assert abs(stock_only_equity(st,{"X":110.})-(config.CAPITAL+99.))<1e-8
    pending=[{"side":"BUY","qty":10,"reference_price":100.}]
    assert abs(cash_for_pending(pending,"2018-01-08")-1031.03)<1e-6
    assert cash_for_pending(pending,"2018-01-09")==0.
    dates=pd.bdate_range("2017-01-01",periods=220)
    f=prepare_etf(pd.DataFrame({"Open":np.arange(100,320),"Close":np.arange(100,320)},index=dates))
    cutoff=dates[210]
    assert wants_etf(f,cutoff,"trend")
    g=f.copy();g.loc[g.index>cutoff,"Close"]=1.
    assert wants_etf(prepare_etf(g),cutoff,"trend")
    print("Assertions financement causal, parts entieres, frais, risque actif, MM200 OK",flush=True)

def log(name,m):
    print("RESERVE_RESULT",json.dumps({"name":name,**m},ensure_ascii=False,allow_nan=False),flush=True)

def main():
    a=argparse.ArgumentParser();a.add_argument("--self-test",action="store_true");args=a.parse_args()
    self_test()
    if args.self_test:return
    requested=[t for t in config.WATCHLIST if t not in config.ETF_TICKERS]
    hist,selected,excluded=bt.download_history(requested,START,END,allow_partial=True)
    cov={"requested":len(requested),"included":len(selected),"excluded":excluded,"universe_sha256":hashlib.sha256("\n".join(sorted(selected)).encode()).hexdigest()}
    print("RESERVE_COVERAGE",json.dumps(cov,ensure_ascii=False),flush=True)
    idx=pd.bdate_range(START,END)
    raw=data.fetch_histories(["CW8.PA"],start="2017-01-01",end="2026-12-01").get("CW8.PA")
    frame=prepare_etf(raw)
    if len(frame.loc[:str(START)])<200:raise ValueError("Echauffement MM200 insuffisant")
    eqw,wmeta=world(raw,CAPITAL,idx);series={"world":eqw}
    out={"world":{**metrics(eqw,CAPITAL),**wmeta,"avg_exposure":float(((eqw-wmeta["cash_residue_eur"])/eqw).mean())}}
    log("world",out["world"])
    monthly={t:mf.monthly_signals(hist[t]) for t in selected}
    cache={};all_trades={}
    with rsi.variant(None),mf.annotate(monthly),mf.restrict_entries(),patch.object(config,"MAX_BONUS_POSITIONS",0),patch.object(config,"MIN_CASH",0.),patch.object(config,"MIN_TECH_UPSIDE",.10),patch.object(config,"TAKE_PROFIT",.10):
        for name,mode,guard in SPECS:
            trace=[];etf_trades=[]
            with bt.size_parameters(7500,4,750,2000),adaptive_orders(5000,True,True),reserve_engine(frame,mode,guard,trace,etf_trades):
                res=bt.replay(hist,selected,START,END,weekly_cache=cache,after_partial_only=True)
            tr=pd.DataFrame(trace,columns=["date","value","cash","etf","stocks","stock_only_equity","stock_dd_gate","global_dd_gate"])
            tr.index=pd.to_datetime(tr.date);v=tr.value
            assert v.index.equals(idx) and abs(float(v.iloc[-1])-res["final_eur"])<.02
            m={**{k:res[k] for k in KEYS},**metrics(v,CAPITAL),"mode":mode,"drawdown_guard":guard,
               "avg_exposure":float((1-tr.cash/v).mean()),"avg_stock_exposure":float((tr.stocks/v).mean()),
               "avg_etf_exposure":float((tr.etf/v).mean()),"avg_cash_exposure":float((tr.cash/v).mean()),
               "etf_fees_eur":round(sum(x["fee"] for x in etf_trades),2),"etf_trades":len(etf_trades),
               "stock_guard_days":int(tr.stock_dd_gate.sum()),"global_guard_days":int(tr.global_dd_gate.sum()),
               "end_cash_eur":round(float(tr.cash.iloc[-1]),2),"end_etf_eur":round(float(tr.etf.iloc[-1]),2)}
            assert abs(m["max_drawdown"]-res["max_drawdown"])<1e-8
            series[name]=v;out[name]=m;all_trades[name]=etf_trades;log(name,m)
            tr.drop(columns="date").to_csv("reserve_trace_"+name+".csv",index_label="date")
    pd.DataFrame(series).to_csv("reserve_equity.csv",index_label="date")
    Path("reserve_results.json").write_text(json.dumps({"start":str(START),"end":str(END),"source":"Yahoo Finance adjusted OHLCV","coverage":cov,"results":out,
        "limitations":["Fictif uniquement. CW8.PA historique ajustee comme proxy World: DCAM n'existait pas avant 2025.",
        "Pas de transfert entre enveloppes PEA/CTO ou courtiers dans le modele: un compte virtuel EUR avec produits de vente disponibles immediatement, sans marge. Contraintes de reglement et spread/fiscalite non inclus. Actions Europe et USA executees par le moteur existant.",
        "ETF vendu a l'ouverture Europe pour financer une quantite preplanifiee (prix de reference +3% de marge). Si cash insuffisant, taille reduite ou ordre refuse. Produit des ventes actions investi a l'ouverture ETF suivante.",
        "Frais 0.1% par ordre ETF et action. Parts entieres sur l'historique ajuste. Pas de levier, ni gain sur cash. Tendance ETF: dernier prix connu fin de semaine > MM200 jours, actualisee chaque semaine.",
        "Variante barriere globale: arret achats actions a -10% de la valorisation totale. Variante active: meme seuil mais PnL des seules actions, capital de base 20k; risque ETF distinct non borne par ce seuil. La barriere peut immobiliser les achats et n'assure pas une perte maximale.",
        "Univers actuel avec historiques complets, biais de survivance et selection, fondamentaux/macro absents, change approximatif. Parametres deja explores, pas de test prospectif."]},indent=2,ensure_ascii=False,allow_nan=False))
    Path("reserve_etf_trades.json").write_text(json.dumps(all_trades,indent=2,allow_nan=False))
    print("RESERVE_COMPLETE",flush=True)

if __name__=="__main__":main()
