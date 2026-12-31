"""Orchestration privée de la simulation (aucun courtier, aucune cotation claire sur Pages)."""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
import argparse, base64, json, os, copy, sys
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes
import world_paper as w, free_feed as f, data, run, indicators

ITERATIONS=600_000
STATE=Path('world_private.enc.json')
PUBLIC=Path('site/data/world_private.json')
PILOT_START=date(2026,12,28)
PILOT_END=date(2027,1,3)
OFFICIAL_START=date(2027,1,4)
START_NOT_BEFORE=date(2027,1,1)

def b64(b):return base64.b64encode(b).decode('ascii')
def unb(s):return base64.b64decode(s,validate=True)
def key(password,salt):
    if len(password)<24:raise ValueError('Mot de passe privé de 24 caractères aléatoires minimum')
    return PBKDF2HMAC(algorithm=hashes.SHA256(),length=32,salt=salt,iterations=ITERATIONS).derive(password.encode('utf-8'))
def seal(value,password,purpose):
    salt=os.urandom(16);nonce=os.urandom(12)
    plain=json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf-8')
    enc=AESGCM(key(password,salt)).encrypt(nonce,plain,purpose.encode('ascii'))
    return {'version':'nico-private-v1','kdf':'PBKDF2-SHA256','iterations':ITERATIONS,'salt':b64(salt),'nonce':b64(nonce),'ciphertext':b64(enc)}
def unseal(obj,password,purpose):
    if obj.get('version')!='nico-private-v1' or obj.get('iterations')!=ITERATIONS or obj.get('kdf')!='PBKDF2-SHA256':raise ValueError('Format privé non reconnu')
    return json.loads(AESGCM(key(password,unb(obj['salt']))).decrypt(unb(obj['nonce']),unb(obj['ciphertext']),purpose.encode('ascii')))
def make_box():return {'paper':w.new_state(),'pilot':w.new_state(),'quota':{},'europe':{},'validated':False,'status':'En attente de diagnostic des sources'}
def read_box(password,path=STATE):
    if path.exists():return unseal(json.loads(path.read_text()),password,'nico-state-v1')
    return make_box()
def save_box(box,password,state_path=STATE,public_path=PUBLIC,on=None):
    # Ni les prix, ni les positions, ni les résultats, ni les quotas ne sont publics en clair.
    on=on or datetime.now(timezone.utc).date()
    pilot=box.setdefault('pilot',w.new_state())
    pilot_phase=on<OFFICIAL_START
    report={**w.report(pilot if pilot_phase else box['paper']),'feed_status':box['status'],'feed_validated':box['validated'],'feed_source':'Twelve Data Basic / EODHD Free','history_note':'Historique EODHD limité à un an et enrichi progressivement. Twelve Data ajusté des splits ; dividendes non réinvestis pour les actions US. Résultats non directement comparables au backtest.'}
    report.update(phase='pilot' if pilot_phase else 'official',
                  pilot_start=str(PILOT_START),pilot_end=str(PILOT_END),
                  official_start=str(OFFICIAL_START),
                  official_plan_ready=bool(box['paper']['plan']),
                  pilot_archive={'as_of':w.report(pilot)['as_of'],'sessions':len(pilot['processed']),
                                 'equity':w.value(pilot),'perf':w.report(pilot)['perf']})
    a=seal(box,password,'nico-state-v1');b=seal(report,password,'nico-report-v1')
    w.save_json(state_path,a);w.save_json(public_path,b)

def diagnose(feed,box,today):
    cutoff=today-timedelta(days=1)
    # DCAM et CAC, benchmark américain et change. Diagnostic léger, sans ordre.
    syms=['DCAM.PA',w.config.BENCHMARK_CAC]
    feed.stage(syms,cutoff,max_calls=2)
    us=feed.td(['SPY','QQQ'],cutoff-timedelta(days=365*2),cutoff)
    ok=all(f.fresh(feed.eu_hist(t),t,cutoff) for t in syms) and all(f.fresh(us.get(t),t,cutoff) for t in ('SPY','QQQ')) and feed.fx_rate('USD',cutoff) is not None
    box['validated']=bool(ok)
    box['status']='Diagnostic des quatre références et du change réussi' if ok else 'Diagnostic incomplet : aucune activation de la simulation'
    return ok

def daily_cutoff(now):
    """Dernier jour ouvré pouvant être traité après 22 h UTC, même si le cron est retardé."""
    day=now.date() if now.hour>=22 else now.date()-timedelta(days=1)
    while day.weekday()>4:day-=timedelta(days=1)
    return day

def run_mode(mode,box,feed,today,retry=None,eligible_day=None):
    # Select independent ledgers; no positions, orders, gains or benchmark are carried over.
    day=(retry or eligible_day or today) if mode=='daily' else today
    cutoff=indicators.last_closed_friday(day)
    pilot=box.setdefault('pilot',w.new_state())
    if mode=='daily' and day<OFFICIAL_START<=today:
        box['status']='Rodage clos : aucune modification des résultats archivés';return
    phase='pilot' if (day<OFFICIAL_START if mode=='daily' else cutoff<START_NOT_BEFORE) else 'paper'
    state=box[phase];hold=state['positions']
    # Ne jamais reprendre une simulation préexistante à partir d'une source différente.
    if state['end'] and day>date.fromisoformat(state['end']):
        box['status']='Rodage terminé' if phase=='pilot' else 'Test de 91 jours terminé';return
    if mode=='diagnostic':diagnose(feed,box,today);return
    if not box['validated']:
        if not diagnose(feed,box,today):return
    if mode=='daily':
        session=day
        if state['plan'] and session>=date.fromisoformat(state['start']):
            before=copy.deepcopy(state)
            try:
                with patch.object(run,'get_session',feed.session):
                    # Enchaîner les séances manquantes avec leur plan d'origine; jamais un nouveau plan rétrospectif.
                    for missing in w.missing_sessions(state,session):
                        w.daily(state,date.fromisoformat(missing))
                    w.daily(state,session)
                box['status']='Séance contrôlée · '+str(session)
            except Exception:
                box[phase]=before;box['status']='Séance non traitée : prix incomplets ou plan périmé. Reprise dans l’ordre nécessaire.'
                return
        if retry:return
        # Also seed European histories throughout pilot week, even when no orders were scheduled.
        if day.weekday()!=4 and day>=START_NOT_BEFORE:return
        if day<PILOT_START and day.weekday()!=4:return
        # Vendredi soir : première collecte de la clôture hebdomadaire.
        # En phase préparatoire, amorçage des historiques sans achat.
        seed=day.weekday()!=4
        end=day
        feed.stage(f.eu_symbols(day+timedelta(days=3),hold),end,seed=seed,max_calls=19)
        if not state['plan']:box['status']='Collecte européenne préparatoire (aucun ordre sans plan préalable)'
        return
    if mode not in ('stage','weekend'):raise ValueError('Mode invalide')
    if today.weekday() not in (5,6):raise ValueError('Collecte de week-end uniquement')
    target=f.eu_symbols(cutoff+timedelta(days=3),hold)
    feed.stage(target,cutoff,max_calls=20)
    count=sum(f.fresh(feed.eu_hist(t),t,cutoff) for t in target)
    box['status']=f'Collecte Europe : {count}/{len(target)} historiques récents'
    if mode=='stage':return
    if phase=='pilot' and cutoff+timedelta(days=3)!=PILOT_START:return
    if not f.fresh(feed.eu_hist(w.ETF),w.ETF,cutoff):
        box['status']='ETF DCAM indisponible : démarrage suspendu';return
    if state['plan'] and state['plan']['cutoff']==str(cutoff):return
    before=copy.deepcopy(state)
    try:
        with patch.object(run,'get_session',feed.session):
            for missing in w.missing_sessions(state,today):
                w.daily(state,date.fromisoformat(missing))
        with patch.object(data,'fetch_histories',feed.fetch_histories),patch.object(data,'fx_rate',feed.fx_rate):w.weekly(state,today)
        if phase=='pilot':
            state['end']=str(PILOT_END)
        scan=state['plan']['scan']
        markets=scan.get('market_ready',{})
        if not scan['entry_data_ok']:
            coverage_status='achats actions suspendus (couverture/historique insuffisants)'
        elif markets and not all(markets.values()):
            coverage_status='marchés exploitables : '+', '.join(i for i,ok in markets.items() if ok)
        else:
            coverage_status='couverture suffisante'
        box['status']=('Plan de rodage figé' if phase=='pilot' else 'Plan du test officiel figé')+' · '+coverage_status
    except Exception:
        box[phase]=before;box['status']='Plan non figé : source ou séances antérieures incomplètes'

def main():
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['diagnostic','daily','stage','weekend']);parser.add_argument('--retry-date',type=date.fromisoformat);args=parser.parse_args()
    password=os.environ.get('NICO_PRIVATE_PASSWORD','');td=os.environ.get('TWELVE_DATA_KEY','');eod=os.environ.get('EODHD_KEY','')
    if not(td and eod and len(password)>=24):print('Configuration requise : deux clés API et mot de passe privé aléatoire (24 caractères minimum).');return 2
    now=datetime.now(timezone.utc);today=now.date()
    eligible_day=daily_cutoff(now) if args.mode=='daily' else None
    if args.retry_date and (eligible_day is None or args.retry_date>eligible_day):print('Date de reprise invalide : séance pas encore clôturée ou mode incompatible.');return 2
    # Évite toute réinitialisation d'un état existant si le mot de passe a changé.
    try:box=read_box(password)
    except Exception:print('État chiffré inaccessible. Aucun fichier modifié.');return 2
    feed=f.FreeFeed(box,td,eod,now)
    try:run_mode(args.mode,box,feed,today,args.retry_date,eligible_day=eligible_day)
    except Exception:box['status']='Traitement interrompu en sécurité : source/paramètres indisponibles'
    # Seul le ciphertext est transmis à GitHub. Les messages du fournisseur ne sortent pas.
    save_box(box,password,on=today)
    print('Traitement privé terminé. État chiffré sauvegardé; consulter le tableau de bord privé.')
    return 0
if __name__=='__main__':sys.exit(main())
