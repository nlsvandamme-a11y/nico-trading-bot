"""Test A/B isolé du filtre mensuel, sans écriture du portefeuille ni des cours.
Les deux variantes reprennent RSI>60, stop initial min(2 ATR, 10%), objectif
chartiste >20%, demi-sortie et stop suiveur après la demi-sortie.
"""
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from unittest.mock import patch
import argparse, json
import pandas as pd
import backtest as bt
import config, weekend_run as wr
import rsi60_research as rsi

WINDOWS=((date(2021,1,1),date(2025,12,31)),(date(2026,1,1),date(2026,11,30)))


def monthly_signals(frame):
    """Clôtures ajustées, mois calendaires consécutifs ; aucun remplissage."""
    close=frame.Close.copy()
    close.index=pd.DatetimeIndex(close.index).tz_localize(None).to_period('M')
    m=close.sort_index().groupby(level=0).last()
    if m.empty:return pd.Series(dtype=bool)
    m=m.reindex(pd.period_range(m.index.min(),m.index.max(),freq='M'))
    d=m.diff().gt(0)
    return ((d & d.shift(1,fill_value=False) & d.shift(2,fill_value=False))
            & (m>m.rolling(5).mean()) & (m.rolling(5).mean()>m.rolling(10).mean())
            & (m>m.shift(1).rolling(6).max()) & m.rolling(10).count().eq(10))


def latest_complete_month(cutoff):
    stamp=pd.Timestamp(cutoff); month=stamp.to_period('M')
    return month if stamp.date()==month.end_time.date() else month-1


def add_monthly_flag(rows,tables,cutoff):
    month=latest_complete_month(cutoff)
    return [{**row,'monthly_ok':bool(tables[row['ticker']].get(month,False))} for row in rows]


@contextmanager
def annotate(tables):
    original=bt.rank_at
    def rank(hist,universe,cutoff,*args,**kwargs):
        return add_monthly_flag(original(hist,universe,cutoff,*args,**kwargs),tables,cutoff)
    with patch.object(bt,'rank_at',rank):yield


@contextmanager
def restrict_entries():
    original=wr.build_portfolio
    # Un filtre d'entrée seulement : mêmes rangs, mêmes sorties et même revalorisation.
    with patch.object(wr,'build_portfolio',lambda rows:original([r for r in rows if r.get('monthly_ok') is True])):yield


def self_test():
    dates=pd.date_range('2023-01-31',periods=12,freq='ME')
    rise=pd.DataFrame({'Close':range(100,112)},index=dates)
    signals=monthly_signals(rise)
    assert signals.iloc[-1] and not signals.iloc[8]
    with_gap=rise.drop(index=dates[5]);assert not monthly_signals(with_gap).iloc[-1]
    with_dip=rise.copy();with_dip.iloc[-1,0]=90;assert not monthly_signals(with_dip).iloc[-1]
    with_equal=rise.copy();with_equal.iloc[-1,0]=110;assert not monthly_signals(with_equal).iloc[-1]
    assert str(latest_complete_month(date(2023,12,22)))=='2023-11'
    assert str(latest_complete_month(date(2023,11,30)))=='2023-11'
    rows=[{'ticker':'X','score':99}]
    assert add_monthly_flag(rows,{'X':monthly_signals(with_dip)},date(2023,12,22))[0]['monthly_ok']
    assert 'monthly_ok' not in rows[0]
    with patch.object(wr,'build_portfolio',lambda x:x):
        with restrict_entries():assert wr.build_portfolio([{'monthly_ok':True},{'monthly_ok':False},{}])==[{'monthly_ok':True}]
    rsi.self_test()
    print('Assertions mensuelles, causalité, filtre entrée seul, RSI et stop : OK',flush=True)


def run(hist,selected,windows,archives=None,synthetic=False):
    tables={t:monthly_signals(hist[t]) for t in selected}
    result=[]
    keys=('final_eur','net_return','annualized_return','max_drawdown','executed_buys','closed_trades',
          'win_rate','partial_exits','avg_exposure','annual_returns','weeks_with_candidates',
          'fees_eur','benchmarks_total_return_eur','calendar_years_target_met','full_calendar_years')
    with rsi.variant(archives),annotate(tables):
        for start,end in windows:
            cache={}
            # Une même liste de rangs, aucune autre différence entre A et B.
            a=bt.replay(hist,selected,start,end,archives,synthetic=synthetic,weekly_cache=cache,after_partial_only=True)
            with restrict_entries():
                b=bt.replay(hist,selected,start,end,archives,synthetic=synthetic,weekly_cache=cache,after_partial_only=True)
            result.append({'start':str(start),'end':str(end),'A_sans_filtre':{k:a[k] for k in keys},'B_avec_filtre':{k:b[k] for k in keys}})
            print('Fenêtre terminée:',str(start),str(end),json.dumps(result[-1],ensure_ascii=False),flush=True)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--yahoo',action='store_true');mode.add_argument('--demo',action='store_true');mode.add_argument('--self-test',action='store_true')
    p.add_argument('--output',type=Path,default=Path('monthly_filter_result.json'))
    p.add_argument('--scores',type=Path)
    args=p.parse_args();self_test()
    if args.self_test:return
    requested=[t for t in config.WATCHLIST if t not in config.ETF_TICKERS]
    windows=WINDOWS
    if args.demo:
        requested=[t for t in config.DEMO_WATCHLIST if t in requested]
        windows=((date(2025,1,1),date(2025,12,31)),)
        hist=bt.synthetic_data(requested,windows[0][0],windows[-1][1]);selected=requested;excluded={}
    else:
        hist,selected,excluded=bt.download_history(requested,windows[0][0],windows[-1][1],allow_partial=True)
    print(f'Couverture : {len(selected)}/{len(requested)}',flush=True)
    archives=bt.load_archives(args.scores)
    result={'data':'FICTIF' if args.demo else 'Yahoo Finance OHLCV journalier ajuste',
            'model':'ARCHIVES_POINT_IN_TIME' if archives is not None else 'PROXY_TECHNIQUE_MOMENTUM_SANS_FONDAMENTAUX',
            'coverage':{'requested':len(requested),'included':len(selected),'excluded':excluded},
            'capital_eur':config.CAPITAL,'line_eur':config.MAX_LINE_EUR,'positions_max':config.MAX_POSITIONS,
            'results':run(hist,selected,windows,archives,args.demo),
            'limitations':['Univers actuel, biais de survivance et exclusions historiques. Actions uniquement, Nasdaq-100. 2026 incomplet et déjà consulté pour découvrir le filtre.',
                           'Pas de fondamentaux ni consensus historiques sans archives. Les notes techniques/momentum sont un proxy, pas un score 80/20 complet.',
                           'Pas de macro historique : cadence prudente identique. Frais 0,1% par ordre ; spread et fiscalité absents. Stop non garanti en cas de gap.',
                           'Capital réinitialisé à chaque fenêtre. Aucune optimisation des critères après résultat. Aucun ordre réel.']}
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),flush=True)

if __name__=='__main__':main()
