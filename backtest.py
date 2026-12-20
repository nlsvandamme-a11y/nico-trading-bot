"""Diagnostic historique, indépendant du portefeuille de simulation opérationnel.

Par défaut: technique + momentum uniquement (70/30, pas les fondamentaux).
Mode complet: fournir des notes fondamentales/consensus archivées *à leur date
de disponibilité*. Aucune donnée actuelle ne remplace un historique manquant.
"""
import argparse
from contextlib import contextmanager
from datetime import date, timedelta
import json
import math
from pathlib import Path
import numpy as np
import pandas as pd
import config, indicators, scoring, portfolio as pf, weekend_run as wr, data, universe as membership

REFERENCE = {"S&P 500": config.BENCHMARK_US, "Nasdaq-100": config.BENCHMARK_NDX, "CAC 40": config.BENCHMARK_CAC}
FX = "EURUSD=X"

class DataError(ValueError):
    pass

def normalize(frame, name):
    """OHLCV journalier, index date locale. Refuse les doublons et valeurs invalides."""
    if frame is None or frame.empty:
        raise DataError(f"Historique indisponible : {name}")
    cols = ["Open", "High", "Low", "Close", "Volume"]
    if not set(cols) <= set(frame.columns):
        raise DataError(f"Colonnes OHLCV incomplètes : {name}")
    f = frame.copy()
    f.index = pd.DatetimeIndex(f.index).tz_localize(None).normalize()
    f = f.sort_index()
    if f.index.has_duplicates:
        raise DataError(f"Séances en double : {name}")
    prices = f[["Open","High","Low","Close"]].apply(pd.to_numeric,errors="coerce")
    if not np.isfinite(prices).all().all() or (prices <= 0).any().any():
        raise DataError(f"Cours invalides : {name}")
    # Rejeter les bougies incohérentes, plutôt que d'inventer une correction.
    if ((prices.Low > prices[["Open","Close"]].min(axis=1)*(1+1e-8)) |
        (prices.High < prices[["Open","Close"]].max(axis=1)*(1-1e-8))).any():
        raise DataError(f"Bougie incohérente : {name}")
    f[["Open","High","Low","Close"]]=prices
    f["Volume"]=pd.to_numeric(f.Volume,errors="coerce")
    if (f.Volume < 0).any() or not np.isfinite(f.Volume).all():
        raise DataError(f"Volumes invalides : {name}")
    return f

def normalize_fx(frame):
    """Le change est un fixing de référence uniquement.
    Aucune utilisation de l'ouverture, du haut, du bas ni du volume FX."""
    if frame is None or frame.empty or "Close" not in frame:
        raise DataError("Fixings EUR/USD absents")
    f=frame[["Close"]].copy()
    f.index=pd.DatetimeIndex(f.index).tz_localize(None).normalize()
    f=f.sort_index()
    f["Close"]=pd.to_numeric(f["Close"],errors="coerce")
    if f.index.has_duplicates or not np.isfinite(f.Close).all() or (f.Close<=0).any():
        raise DataError("Fixings EUR/USD invalides")
    return f

def currency(ticker):
    return "EUR" if wr.market(ticker)=="eu" or ticker=="^FCHI" else "USD"

def fx_at(hist,ticker,when):
    if currency(ticker)=="EUR": return 1.0
    f=hist[FX].loc[:pd.Timestamp(when)]
    if f.empty or (when-f.index[-1].date()).days>4:
        return None
    price=float(f.Close.iloc[-1])
    return 1/price if math.isfinite(price) and price>0 else None

def required_assets(universe):
    return sorted(set(universe) | {wr.benchmark_ticker(t) for t in universe} | set(REFERENCE.values()) | {FX})

def read_csvs(folder, tickers):
    out={}
    for t in tickers:
        path=folder/(t+".csv")
        if not path.exists(): raise DataError(f"Fichier absent : {path.name}")
        frame=pd.read_csv(path,parse_dates=["Date"]).set_index("Date")
        out[t]=normalize_fx(frame) if t==FX else normalize(frame,t)
    return out

def download_history(universe,start,end,allow_partial=False,fetch=None):
    """Diagnostic exploratoire : rejet strict des séries incohérentes.
    Option partielle explicitement demandée : retirer les titres invalides,
    rapporter toute exclusion ; jamais remplir des cours défectueux.
    """
    if fetch is None:
        # Requête par lots plutôt que plusieurs centaines d'appels successifs.
        raw=data.fetch_histories(required_assets(universe),start=(start-timedelta(days=550)).isoformat(),
                                 end=(end+timedelta(days=1)).isoformat())
        fetch=raw.get
    history={};rejected={}
    for t in required_assets(universe):
        try:
            raw=fetch(t)
            frame=normalize_fx(raw) if t==FX else normalize(raw,t)
            if frame.index[0].date()>start-timedelta(days=370) or frame.index[-1].date()<end-timedelta(days=5):
                raise DataError("Couverture historique insuffisante")
            history[t]=frame
        except Exception as exc:
            rejected[t]=str(exc) if isinstance(exc,DataError) else type(exc).__name__
            if not allow_partial:raise DataError(f"Téléchargement incomplet pour {t}: {rejected[t]}") from exc
    selected=[t for t in universe if t in history and wr.benchmark_ticker(t) in history]
    excluded={t:rejected.get(t,"Indice de référence indisponible") for t in universe if t not in selected}
    missing_refs=(set(REFERENCE.values())|{FX})-history.keys()
    if missing_refs:raise DataError("Benchmark/change indispensable manquant : "+str({t:rejected.get(t,"absent") for t in sorted(missing_refs)}))
    if allow_partial and (len(selected)<math.ceil(.7*len(universe)) or {wr.market(t) for t in selected}!={wr.market(t) for t in universe}):
        raise DataError("Couverture insuffisante pour un diagnostic partiel : "+str(excluded))
    if allow_partial and len(universe)>100:
        members=membership.members()
        for idx in membership.INDEXES:
            requested={t for t in universe if idx in members.get(t,{}).get("indices",[]) and t not in config.ETF_TICKERS}
            if requested and len(requested&set(selected))<math.ceil(.7*len(requested)):
                raise DataError("Couverture historique insuffisante pour "+idx)
    return history,selected,excluded

def load_archives(path):
    if path is None: return None
    rows=json.loads(path.read_text())
    out={}
    for r in rows:
        try:
            t=r["ticker"]
            observed=date.fromisoformat(r["available_date"])
            fund,cons=r["fundamental"],r["consensus"]
            if not all(scoring.valid(x) and 0<=x<=100 for x in (fund,cons)) or not r["source"].strip():
                raise ValueError()
        except (KeyError,ValueError,TypeError,AttributeError) as exc:
            raise DataError("Archive invalide : date réelle de disponibilité, source et notes 0–100 requises.") from exc
        out.setdefault(t,[]).append((observed,float(fund),float(cons)))
    for t,values in out.items():
        values.sort()
        if len({r[0] for r in values})!=len(values):raise DataError(f"Archives en double : {t}")
    return out

def archived_at(archives,t,cutoff):
    """Seules les notes réellement disponibles au vendredi, 30 jours maximum."""
    if archives is None: return None,None
    rows=[r for r in archives.get(t,[]) if 0<=(cutoff-r[0]).days<=30]
    return (rows[-1][1],rows[-1][2]) if rows else (None,None)

def rank_at(hist,universe,cutoff,archives,prepared=None,base_lengths=(20,),research_pullback=False):
    """Aucun accès aux bougies après cutoff dans le calcul des décisions."""
    feature={}
    rows=[]
    for t in set(universe)|{wr.benchmark_ticker(t) for t in universe}:
        if prepared is not None or research_pullback:
            series=prepared[t] if prepared is not None else indicators.prepare_weekly(hist[t],cutoff)
            feature[t]=indicators.prepared_at(series,cutoff,base_lengths,research_pullback)
        else:
            feature[t]=indicators.technical_features(hist[t],cutoff,base_lengths)
    rates={c:fx_at(hist,t,cutoff) for c,t in {"EUR":"^FCHI","USD":"SPY"}.items()}
    for t in universe:
        f=feature[t]
        if f is None: continue
        rate=rates[currency(t)]
        if rate is None: continue
        b=feature[wr.benchmark_ticker(t)]
        tech=scoring.technical_score(f)
        if research_pullback and f.get("research_pullback"):
            # Pondération du scénario de reprise : 40 tendance, 20 RSI,
            # 15 amélioration MACD, 15 reconquête MM20, 10 volume.
            # Cette note ne remplace jamais le score opérationnel.
            tech=max(tech,90+10*(f["volume_ratio"]>=1.2))
        mom=scoring.momentum_score(f,b)
        etf=t in config.ETF_TICKERS
        fund,cons=archived_at(archives,t,cutoff)
        if archives is None or etf:
            score=scoring.global_score(tech,None,None,mom,etf=True)
        else:
            score=scoring.global_score(tech,fund,cons,mom)
        rows.append({"ticker":t,"f":{**f,"price_eur":f["price"]*rate,"atr_eur":f["atr"]*rate},
                     "score":score,"fx":rate,"regime":wr.market_regime(b),"trend_ok":bool(scoring.trend_ok(f) or (research_pullback and f.get("research_pullback")))})
    return sorted(rows,key=lambda r:(-(r["score"] if r["score"] is not None else -1),r["ticker"]))

def quote_at(hist,t,session):
    f=hist[t]
    stamp=pd.Timestamp(session)
    if stamp not in f.index: return None
    op_fx=fx_at(hist,t,session-timedelta(days=1))
    cl_fx=fx_at(hist,t,session)
    if op_fx is None or cl_fx is None: return None
    row=f.loc[stamp]
    return {"open":float(row.Open)*op_fx,"low":float(row.Low)*op_fx,"high":float(row.High)*op_fx,"close":float(row.Close)*cl_fx,"fx":op_fx}

def verified_period(hist,universe,start,end):
    # Ne pas publier des statistiques sur les cours d'une fraction cachée de l'univers.
    for t in required_assets(universe):
        if t not in hist: raise DataError(f"Données absentes : {t}")
        f=hist[t]
        if f.index[0].date()>start-timedelta(days=370):
            raise DataError(f"Historique d'échauffement insuffisant : {t}")
        if f.index[-1].date()<end-timedelta(days=5):
            raise DataError(f"Historique de fin insuffisant : {t}")

def benchmark_return(hist,t,dates):
    items=[(d,q) for d in dates if (q:=quote_at(hist,t,d)) is not None]
    if not items: raise DataError(f"Benchmark indisponible : {t}")
    first, last = items[0][1]["open"],items[-1][1]["close"]
    return last/first-1

def replay(hist,universe,start,end,archives=None,synthetic=False,weekly_cache=None,after_partial_only=False,optimistic_cadence=False,base_lengths=(20,),research_pullback=False):
    if start>=end: raise ValueError("Période invalide.")
    hist={t:normalize_fx(f) if t==FX else normalize(f,t) for t,f in hist.items()}
    verified_period(hist,universe,start,end)
    prepared=({t:indicators.prepare_weekly(hist[t],end) for t in set(universe)|{wr.benchmark_ticker(t) for t in universe}}
              if not weekly_cache else None)
    dates=[d.date() for d in pd.bdate_range(start,end)]
    st=pf.new_state();pending=[];planned_week=None
    skips=0; marks=0; exposure=[]; candidate_weeks=0; position_counts=[]
    analyzed=0;missing_full_scores=0
    filter_totals=dict.fromkeys(wr.FILTER_REASONS,0)
    planned_buys=0;weeks_with_buy_plan=0;weeks_with_unplanned_candidates=0
    for d in dates:
        cutoff=indicators.last_closed_friday(d)
        # Chaque vendredi est exclu des signaux exécutés pendant sa séance.
        if cutoff!=planned_week:
            if weekly_cache is not None and cutoff in weekly_cache:
                ranked=weekly_cache[cutoff]
            else:
                ranked=rank_at(hist,universe,cutoff,archives,prepared,base_lengths,research_pullback)
                if weekly_cache is not None:weekly_cache[cutoff]=ranked
            # Une ligne de l'univers manquante est signalée, jamais remplie.
            analyzed+=1
            if len(ranked)!=len(universe): skips+=1
            missing_full_scores+=sum(r["score"] is None for r in ranked)
            for reason,count in wr.filter_audit(ranked).items():filter_totals[reason]+=count
            prices={r["ticker"]:r["f"]["price_eur"] for r in ranked}
            # Sensibilité de cadence uniquement : ce scénario n'a pas d'archive macro.
            eligible,cap=wr.entry_policy(ranked,{"status":"favorable" if optimistic_cadence else "non renseigné"})
            picks=wr.build_portfolio(eligible)
            candidate_weeks+=int(bool(picks))
            pending=pf.plan_orders(st,picks,prices,ranked,entry_limit=cap,day=cutoff)
            nbuys=sum(o["side"]=="BUY" for o in pending)
            planned_buys+=nbuys
            weeks_with_buy_plan+=int(nbuys>0)
            weeks_with_unplanned_candidates+=int(bool(picks) and not nbuys)
            pf.trail_stops(st,{r["ticker"]:r["f"]["atr_eur"] for r in ranked},prices,after_partial_only=after_partial_only)
            planned_week=cutoff
        quotes={t:q for t in set(st["positions"])|{o["ticker"] for o in pending}
                if (q:=quote_at(hist,t,d)) is not None}
        pf.session_openings(st,pending,quotes,d.isoformat())
        # Traitement journalier identique au moteur virtuel, sans financer
        # rétroactivement les achats de l'ouverture par une vente de séance.
        pending=[]
        pf.session_exits(st,quotes,d.isoformat())
        closes={t:q["close"] for t,q in quotes.items()}
        for t,p in st["positions"].items():
            if t in closes:p["last_price"]=closes[t]
        # Jour de fermeture: dernier cours connu. La fréquence de marques
        # partielles est fournie pour que les statistiques restent auditables.
        marks+=int(any(t not in closes for t in st["positions"]))
        val=pf.mark(st,closes,d.isoformat())
        exposure.append(1-st["cash"]/val if val>0 else 0)
        position_counts.append(len(st["positions"]))
    # Valorisation finale, sans liquidation théorique ni frais de sortie inventés.
    end_value=st["equity"][-1]["value"]
    stats=pf.stats(st);years=(end-start).days/365.25
    bench={k:benchmark_return(hist,t,dates) for k,t in REFERENCE.items()}
    returns={}
    for year in sorted({d.year for d in dates}):
        rows=[e for e in st["equity"] if e["date"].startswith(str(year))]
        preceding=[e for e in st["equity"] if e["date"]<rows[0]["date"]]
        base=preceding[-1]["value"] if preceding else config.CAPITAL
        returns[str(year)]=rows[-1]["value"]/base-1
    fees=sum(t["fee"] for t in st["trades"])
    entries={};holding_days=[];entry_amounts=[]
    for trade in st["trades"]:
        t=trade["ticker"];day=date.fromisoformat(trade["date"])
        if trade["side"]=="BUY":
            entries[t]=day
            entry_amounts.append(trade["qty"]*trade["price"]+trade["fee"])
        elif not trade.get("partial") and t in entries:
            holding_days.append((day-entries.pop(t)).days)
    # Les positions ouvertes ne sont pas assimilées à des allers-retours clôturés.
    open_days=[(end-d).days for d in entries.values()]
    complete_years=[year for year in returns if date(int(year),1,1)>=start and date(int(year),12,31)<=end]
    return {"data":"SYNTHETIQUE — aucune performance réelle" if synthetic else "Historique quotidien fourni",
            "model":"ARCHIVES_FONDAMENTAUX_CONSENSUS" if archives is not None else "TECHNIQUE_MOMENTUM_SEULEMENT",
            "start":start.isoformat(),"end":end.isoformat(),"universe_size":len(universe),
            "initial_eur":config.CAPITAL,"final_eur":end_value,"net_return":stats["perf"],
            "annualized_return":(end_value/config.CAPITAL)**(1/years)-1,
            "max_drawdown":stats["max_drawdown"],"closed_trades":stats["trades_clos"],"partial_exits":stats["partial_exits"],"realized_profit":stats["realized_profit"],
            "win_rate":stats["taux_reussite"],"fees_eur":round(fees,2),
            "avg_exposure":float(np.mean(exposure)),
            "peak_exposure":float(max(exposure,default=0)),
            "days_exposure_above_50_pct":float(np.mean(np.asarray(exposure)>=.5)),
            "mean_positions":float(np.mean(position_counts)),
            "annual_returns":returns,
            "calendar_target":config.TARGET_ANNUAL,
            "full_calendar_years":len(complete_years),
            "calendar_years_target_met":sum(returns[y]>=config.TARGET_ANNUAL for y in complete_years),
            "avg_entry_eur":float(np.mean(entry_amounts)) if entry_amounts else None,
            "median_holding_days_closed":float(np.median(holding_days)) if holding_days else None,
            "max_holding_days_closed":max(holding_days,default=None),
            "max_holding_days_open":max(open_days,default=None),
            "line_budget_eur":config.MAX_LINE_EUR,
            "position_cap":config.MAX_POSITIONS,
            "risk_per_line_eur":config.MAX_RISK_EUR,
            "risk_total_eur":config.MAX_TOTAL_RISK_EUR,
            "trailing_after_partial_only":after_partial_only,
            "hypothetical_two_entry_cadence":optimistic_cadence,
            "chart_base_weeks":list(base_lengths),
            "research_pullback_setup":research_pullback,
            "benchmarks_total_return_eur":bench,"end_cash_eur":round(st["cash"],2),
            "open_positions":len(st["positions"]),"weeks_analyzed":analyzed,
            "weeks_with_candidates":candidate_weeks,"weeks_incomplete_price_coverage":skips,
            "filter_audit_title_weeks":filter_totals,
            "weeks_with_buy_plan":weeks_with_buy_plan,
            "weeks_candidates_but_no_buy_plan":weeks_with_unplanned_candidates,
            "planned_buys":planned_buys,
            "executed_buys":sum(t["side"]=="BUY" for t in st["trades"]),
            "scores_missing":missing_full_scores,"partial_valuation_days":marks,
            "limitations":["Univers actuel: biais de survivance et de sélection.",
                "Cours ajustés: unités historiques synthétiques, frais 0,1%, pas de spread ni fiscalité.",
                "Change: taux précédent pour exécution, taux journalier de clôture pour valorisation.",
                "Stops simulés au plus bas journalier; risque réel différent.",
                "Benchmark buy-and-hold 100% investi sans frais; comparer exposition et drawdown.",
                "Jours fériés/cours absents: pas de report des ordres du lundi.",
                "Objectif graphique non garanti ; sortie partielle feux stop/objectif ambigus traités stop d’abord.",
                "Aucune optimisation de paramètres. Pas de preuve de rendement futur."]}

# Comparaison causale de tailles, fixée avant d'observer les résultats V6.
# Ces paramètres temporaires concernent exclusivement le backtest séparé.
@contextmanager
def size_parameters(line,cap,risk_per_line=100,risk_total=400):
    values={"MAX_LINE_EUR":line,"MAX_POSITIONS":cap,"MAX_WEIGHT":line/config.CAPITAL,
            "MAX_RISK_EUR":risk_per_line,"MAX_TOTAL_RISK_EUR":risk_total}
    original={key:getattr(config,key) for key in values}
    try:
        for key,value in values.items():setattr(config,key,value)
        yield
    finally:
        for key,value in original.items():setattr(config,key,value)

def compare_sizes(hist,universe,start,end,archives=None,synthetic=False,research=False):
    specs=[("Référence 1 000 €",1000,20,False,100,400,False),
           ("Taille 2 000 €",2000,10,False,100,400,False),
           ("Taille 2 500 €",2500,8,False,100,400,False),
           ("Taille 4 000 €",4000,5,False,100,400,False),
           ("Taille 2 000 €, stop suiveur après objectif",2000,10,True,100,400,False)]
    if research:
        specs += [
            ("Risque fictif 150/800, 2 000 €",2000,10,False,150,800,False),
            ("Risque fictif 200/1 000, 2 500 €",2500,8,False,200,1000,False),
            ("Cadence hypothétique 2/semaine et risque 150/800",2000,10,False,150,800,True),
            ("Cadence 2/semaine, stop après objectif et risque 150/800",2000,10,True,150,800,True),
        ]
    specs=[(*spec,(20,),False) for spec in specs]
    if research:
        specs.append(("Bases 13/20/26, cadence hypothétique, risque 150/800",2000,10,False,150,800,True,(13,20,26),False))
        specs.append(("Reprise après repli + bases 13/20/26, risque 150/800",2000,10,False,150,800,True,(13,20,26),True))
    comparisons=[];caches={}
    for label,line,cap,after_partial,per_line,total,cadence,bases,pullback in specs:
        cache=caches.setdefault((bases,pullback),{})
        with size_parameters(line,cap,per_line,total):
            result=replay(hist,universe,start,end,archives,synthetic,cache,after_partial,cadence,bases,pullback)
        if research:result["scenario"]=label
        comparisons.append(result)
    return comparisons


def synthetic_data(universe,start,end):
    dates=pd.bdate_range(start-timedelta(days=550),end)
    out={}
    for i,t in enumerate(required_assets(universe)):
        rng=np.random.default_rng(42+i)
        # Drift alternant: scénario strictement fictif, non calibré sur les marchés.
        trend=np.where(np.arange(len(dates))%260<150,.001,-.0004)
        prices=100*np.exp(np.cumsum(trend+rng.normal(0,.015,len(dates))))
        if t==FX:prices=1.1*np.exp(np.cumsum(rng.normal(0,.002,len(dates))))
        op=prices*np.exp(rng.normal(0,.003,len(dates)))
        out[t]=pd.DataFrame({"Open":op,"High":np.maximum(op,prices)*1.01,
                    "Low":np.minimum(op,prices)*.99,"Close":prices,
                    "Volume":rng.integers(800000,1800000,len(dates))},index=dates)
    return out

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo",action="store_true")
    source.add_argument("--csv",type=Path)
    source.add_argument("--yahoo",action="store_true",help="Téléchargement pour recherche personnelle; ne publie pas les prix.")
    parser.add_argument("--start",type=date.fromisoformat,default=date(2021,1,1))
    parser.add_argument("--end",type=date.fromisoformat,default=date(2025,12,31))
    parser.add_argument("--allow-partial",action="store_true",help="Diagnostic Yahoo uniquement : exclusions explicites, minimum 70 % et deux régions si demandées.")
    parser.add_argument("--universe",choices=["base","expanded","indices"],default="indices",help="Univers initial, V4, ou trois indices V5 (composition actuelle, biais de survivance).")
    parser.add_argument("--size-comparison",action="store_true",help="Comparer quatre budgets par ligne, puis stop suiveur après prise partielle, sans changer le moteur opérationnel.")
    parser.add_argument("--research-comparison",action="store_true",help="Recherche uniquement : tailles, risque et cadence hypothétique, sans modification de production.")
    parser.add_argument("--scores",type=Path,help="Archives point-in-time fondamentaux/consensus JSON")
    parser.add_argument("--output",type=Path,default=Path("backtest_result.json"))
    args=parser.parse_args()
    universe={"base":config.BASE_WATCHLIST,"expanded":config.LEGACY_WATCHLIST,"indices":config.WATCHLIST}[args.universe]
    requested=list(universe);excluded={}
    if args.allow_partial and not args.yahoo:parser.error("--allow-partial exige --yahoo")
    if args.demo:hist=synthetic_data(universe,args.start,args.end)
    elif args.csv:hist=read_csvs(args.csv,required_assets(universe))
    else:hist,universe,excluded=download_history(universe,args.start,args.end,args.allow_partial)
    archives=load_archives(args.scores)
    if args.size_comparison or args.research_comparison:
        results=compare_sizes(hist,universe,args.start,args.end,archives,args.demo,args.research_comparison)
        result=results[0]
        selected_metrics=("line_budget_eur","position_cap","risk_per_line_eur","risk_total_eur","trailing_after_partial_only",
                          "final_eur","net_return","annualized_return","max_drawdown","closed_trades","partial_exits","win_rate","avg_exposure",
                          "peak_exposure","days_exposure_above_50_pct","mean_positions","hypothetical_two_entry_cadence","chart_base_weeks","research_pullback_setup",
                          "avg_entry_eur","median_holding_days_closed","max_holding_days_closed","max_holding_days_open",
                          "calendar_years_target_met","full_calendar_years","annual_returns","planned_buys","executed_buys")
        result["size_comparison"]=[{**({"scenario":r["scenario"]} if "scenario" in r else {}),**{k:r[k] for k in selected_metrics}} for r in results]
        result["limitations"].append("Comparaison exploratoire des tailles après examen du V5. Cinq premiers scénarios à risque identique ; aucune variante sélectionnée ni validée. Le cinquième scénario n'active le stop suiveur qu'après prise partielle, sans supprimer le stop initial ni les sorties de tendance.")
        if args.research_comparison:
            result["limitations"].append("Scénarios 6 à 11 : budgets de risque plus élevés uniquement fictifs (150/800 ou 200/1000 EUR), et pour les quatre derniers hypothèse de deux entrées en contexte favorable. Le contexte macro historique n'est PAS connu ; la cadence est une sensibilité optimiste, pas une validation. Les deux derniers scénarios testent trois horizons de consolidation et retiennent la projection la plus proche. Le dernier ajoute une reprise confirmée après repli, avec un score technique spécifique. Les pertes peuvent dépasser le budget au gap.")
    else:
        result=replay(hist,universe,args.start,args.end,archives,args.demo)
    result["universe_mode"]=args.universe
    result["requested_universe_size"]=len(requested)
    result["included_tickers"]=universe
    result["excluded_tickers"]=excluded
    if excluded:result["limitations"].append("Diagnostic sur univers incomplet ; exclusions de qualité pouvant introduire un biais supplémentaire. Ne représente pas la stratégie entière.")
    args.output.write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False))
    print(json.dumps({k:v for k,v in result.items() if k!="limitations"},indent=2,ensure_ascii=False,allow_nan=False))

if __name__=="__main__":main()
