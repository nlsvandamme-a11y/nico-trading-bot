import json, tempfile, unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
import pandas as pd
import free_feed as f, private_world as p, world_paper as w

DAY=date(2027,1,1)
NOW=datetime(2027,1,2,8,tzinfo=timezone.utc)
PASSWORD='TestOnly-NotARealPassword-12345'

def row(d,price=10):return {'date':str(d),'open':price,'high':price*1.1,'low':price*.9,'close':price,'volume':100}

class FeedTests(unittest.TestCase):
    def test_parse_rejects_bad_prices_and_duplicate(self):
        self.assertIsNone(f.parse_rows([row(DAY),row(DAY)]))
        x=row(DAY);x['high']=1
        self.assertIsNone(f.parse_rows([x]))
        self.assertIsNone(f.parse_rows([row(DAY,-1)]))
    def test_adjusted_ohlc_consistent(self):
        x={**row(DAY),'adjusted_close':5}
        h=f.parse_rows([x],adjust=True)
        self.assertEqual(h.Close.iloc[0],5);self.assertEqual(h.Open.iloc[0],5)
        self.assertAlmostEqual(h.High.iloc[0],5.5)
    def test_extend_only_with_consistent_overlap(self):
        old=f.parse_rows([row(DAY-timedelta(days=i)) for i in range(10)])
        new=f.parse_rows([row(DAY-timedelta(days=i),5) for i in range(7)])
        h=f.combine(old,new);self.assertEqual(len(h),10);self.assertTrue((h.Close==5).all())
    def test_eod_cap_and_failed_calls_count(self):
        box={};feed=f.FreeFeed(box,'td-test','eod-test',NOW,fetch=lambda *a:[])
        for _ in range(20):self.assertIsNone(feed.eod('DCAM.PA',DAY))
        with self.assertRaises(f.FeedError):feed.eod('DCAM.PA',DAY)
        self.assertEqual(box['quota']['2027-01-02']['eod'],20)
    def test_twelve_batch_mapping_quotas_no_currency_confusion(self):
        def fetch(url,params):
            symbols=params['symbol'].split(',');self.assertLessEqual(len(symbols),7)
            if len(symbols)==1:s=symbols[0];return {'meta':{'symbol':s,'currency':'EUR' if s=='INVALID' else 'USD'},'values':[row(DAY)]}
            return {s:{'meta':{'symbol':s,'currency':'EUR' if s=='INVALID' else 'USD'},'values':[row(DAY)]} for s in symbols}
        delays=[];feed=f.FreeFeed({},'td-test','eod-test',NOW,fetch=fetch,sleep=delays.append)
        r=feed.td(['BRK-B','AAPL','INVALID','C','D','E','F','G'],DAY,DAY)
        self.assertIn('BRK-B',r);self.assertNotIn('INVALID',r);self.assertEqual(len(r),7)
        self.assertEqual(feed.ledger['td'],8);self.assertEqual(len(delays),1)
    def test_seed_does_not_refresh_already_cached_symbol(self):
        box={'europe':{'DCAM.PA':[row(DAY)]}}
        calls=[]
        def fetch(url,params):calls.append(url);return [row(DAY)]
        feed=f.FreeFeed(box,'td-test','eod-test',NOW,fetch=fetch)
        self.assertEqual(feed.stage(['DCAM.PA','AI.PA'],DAY,seed=True),1)
        self.assertEqual(len(calls),1);self.assertIn('AI.PA',box['europe'])
    def test_symbol_mapping(self):
        self.assertEqual(f.eod_symbol('^FCHI'),'FCHI.INDX');self.assertTrue(f.europe('MT.AS'));self.assertFalse(f.europe('AAPL'))
    def test_no_lookahead_and_no_missing_price_fallback(self):
        feed=f.FreeFeed({},'td-test','eod-test',NOW,fetch=lambda *a:[row(DAY-timedelta(days=1))])
        self.assertIsNone(feed.session('DCAM.PA',DAY,False,DAY))

class PrivacyTests(unittest.TestCase):
    def test_roundtrip_tamper_wrong_password_separation(self):
        value={'price':123.345,'ticker':'PRIVATE'}
        obj=p.seal(value,PASSWORD,'nico-state-v1')
        self.assertNotIn('PRIVATE',json.dumps(obj));self.assertNotEqual(obj,p.seal(value,PASSWORD,'nico-state-v1'))
        self.assertEqual(p.unseal(obj,PASSWORD,'nico-state-v1'),value)
        for password,purpose in ((PASSWORD+'x','nico-state-v1'),(PASSWORD,'nico-report-v1')):
            with self.assertRaises(Exception):p.unseal(obj,password,purpose)
        obj['ciphertext']=obj['ciphertext'][:-4]+'AAAA'
        with self.assertRaises(Exception):p.unseal(obj,PASSWORD,'nico-state-v1')
    def test_save_no_clear_data(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/'state.json';b=Path(d)/'report.json';box=p.make_box()
            box['europe']['private_symbol']=[row(DAY)];p.save_box(box,PASSWORD,a,b)
            self.assertNotIn('private_symbol',a.read_text());self.assertNotIn('equity',b.read_text())
            self.assertEqual(p.read_box(PASSWORD,a)['paper']['cash'],20000.)
            self.assertEqual(p.unseal(json.loads(b.read_text()),PASSWORD,'nico-report-v1')['initial'],20000.)
    def test_pilot_is_independent_and_official_starts_empty(self):
        box=p.make_box();box['validated']=True
        feed=f.FreeFeed(box,'td','eod',NOW,fetch=lambda *a:[])
        plan=lambda state,rows,summary,cutoff: {'cutoff':str(cutoff),'orders':[],'pending':[],
                                                'scan':{'entry_data_ok':False},'candidates':[]}
        quote={'open':10.,'low':9.9,'high':10.2,'close':10.2,'fx':1.}
        with patch.object(f,'fresh',return_value=True),patch.object(feed,'stage'),patch.object(w,'market_scan',return_value=([],{})),patch.object(w,'make_plan',side_effect=plan),patch.object(feed,'session',return_value=quote),patch.object(w,'expected_sessions',return_value={'eu','us'}):
            p.run_mode('weekend',box,feed,date(2026,12,27))
            self.assertEqual(box['pilot']['start'],'2026-12-28')
            self.assertEqual(box['pilot']['end'],'2027-01-03')
            self.assertIsNone(box['paper']['start'])
            p.run_mode('daily',box,feed,date(2026,12,28))
            self.assertGreater(box['pilot']['reserve_qty'],0)
            self.assertEqual(box['paper']['cash'],20000.)
            self.assertEqual(box['paper']['benchmark']['qty'],0)
            p.run_mode('weekend',box,feed,date(2027,1,3))
            self.assertEqual(box['paper']['start'],'2027-01-04')
            self.assertEqual(box['paper']['end'],'2027-04-04')
            self.assertEqual(box['paper']['cash'],20000.)
            self.assertFalse(box['paper']['processed'])
            self.assertEqual(box['paper']['reserve_qty'],0)
            self.assertEqual(box['pilot']['processed'],['2026-12-28'])
            p.run_mode('daily',box,feed,date(2027,1,4),retry=date(2026,12,29))
            self.assertEqual(box['pilot']['processed'],['2026-12-28'])
            self.assertFalse(box['paper']['processed'])
            p.run_mode('daily',box,feed,date(2027,1,4))
            self.assertEqual(box['paper']['processed'],['2027-01-04'])
    def test_late_setup_never_creates_backdated_pilot_orders(self):
        box=p.make_box();box['validated']=True
        feed=f.FreeFeed(box,'td','eod',NOW,fetch=lambda *a:[])
        with patch.object(feed,'stage') as stage,patch.object(w,'daily') as daily,patch.object(w,'weekly') as weekly:
            p.run_mode('daily',box,feed,date(2026,12,28))
            stage.assert_called_once();daily.assert_not_called();weekly.assert_not_called()
        self.assertIsNone(box['pilot']['plan'])
        self.assertIsNone(box['paper']['plan'])
    def test_report_phase_switch_preserves_archive(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/'state.json';b=Path(d)/'report.json';box=p.make_box()
            box['pilot']['cash']=20123.
            p.save_box(box,PASSWORD,a,b,on=date(2027,1,3))
            old=p.unseal(json.loads(b.read_text()),PASSWORD,'nico-report-v1')
            self.assertEqual(old['phase'],'pilot');self.assertEqual(old['equity'],20123.)
            p.save_box(box,PASSWORD,a,b,on=date(2027,1,4))
            new=p.unseal(json.loads(b.read_text()),PASSWORD,'nico-report-v1')
            self.assertEqual(new['phase'],'official');self.assertEqual(new['equity'],20000.)
            self.assertEqual(new['pilot_archive']['equity'],20123.)
    def test_bad_dcam_blocks_plan(self):
        box=p.make_box();box['validated']=True;feed=f.FreeFeed(box,'td','eod',NOW,fetch=lambda *a:[])
        with patch.object(f,'fresh',return_value=False),patch.object(feed,'stage'),patch.object(w,'weekly') as weekly:
            p.run_mode('weekend',box,feed,date(2027,1,3));weekly.assert_not_called()
        self.assertIsNone(box['paper']['start'])
    def test_data_failure_rolls_back_trade_state(self):
        box=p.make_box();box['validated']=True;box['paper']['start']='2027-01-04';box['paper']['end']='2027-04-04';box['paper']['plan']={'cutoff':'2027-01-01'}
        feed=f.FreeFeed(box,'td','eod',NOW,fetch=lambda *a:[])
        def fail(state,today): state['cash']=0;raise ValueError('bad prices')
        with patch.object(w,'daily',side_effect=fail):p.run_mode('daily',box,feed,date(2027,1,4))
        self.assertEqual(box['paper']['cash'],20000.)

if __name__=='__main__':unittest.main()
