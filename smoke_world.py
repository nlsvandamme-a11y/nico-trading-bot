"""Contrôle mobile du tableau World sans données de marché ni réseau externe."""
import contextlib
import functools
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from pathlib import Path
import os, threading, json, shutil, tempfile
from private_world import seal
from world_paper import report, new_state
from playwright.sync_api import sync_playwright

def main():
    tmp=tempfile.TemporaryDirectory()
    root=Path(tmp.name)/"site";shutil.copytree(Path("site"),root)
    (root/"data/world_private.json").write_text(json.dumps({"version":"not-configured"}))
    handler=functools.partial(SimpleHTTPRequestHandler,directory=str(root.resolve()))
    srv=ThreadingHTTPServer(("127.0.0.1",0),handler)
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            opts={"headless":True}
            if os.environ.get("CHROMIUM_PATH"):opts["executable_path"]=os.environ["CHROMIUM_PATH"]
            browser=pw.chromium.launch(**opts)
            page=browser.new_page(viewport={"width":390,"height":844},device_scale_factor=1,is_mobile=True,has_touch=True)
            errors=[];page.on("pageerror",lambda e: errors.append(str(e)))
            base=f"http://127.0.0.1:{srv.server_port}"
            page.goto(base+"/")
            page.wait_for_url("**/world.html")
            assert page.locator('link[rel="manifest"]').count()==1
            assert page.locator('link[rel="apple-touch-icon"]').count()==1
            page.wait_for_function("document.querySelector('#equity').textContent.includes('20')")
            assert "non démarrée" in page.locator("#status").inner_text()
            assert "Aucune séance" in page.locator("#chartnote").inner_text()
            assert "en attente de la première séance" in page.locator("#valuation-date").inner_text()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.get_by_role("button",name="Actualiser les données").click()
            page.wait_for_function("document.querySelector('#equity').textContent.includes('20')")
            assert not errors,errors
            page.screenshot(path="world_preview.png",full_page=True)
            page.get_by_role("link",name="Ancien robot (V8)").click()
            page.wait_for_url("**/classic.html")
            page.get_by_role("link",name="Retour au nouveau robot World + actions →").click()
            page.wait_for_url("**/world.html")
            page.wait_for_function("document.querySelector('#equity').textContent.includes('20')")
            assert not errors,errors
            # Chiffrement Python → déchiffrement WebCrypto, sans donnée de marché.
            password="TestOnly-NotARealPassword-12345"
            d=report(new_state());d["feed_status"]="Diagnostic de test synthétique";d["equity"]=20123.45;d["phase"]="official";d["pilot_archive"]={"sessions":4,"equity":19900.,"perf":-.005}
            d["start"]="2027-01-04";d["end"]="2027-04-04"
            d["plan"]={"cutoff":"2027-01-01","pending":[],"scan":{"scanned":513,"requested":558,"admissible":0,"entry_data_ok":False,"coverage":{"CAC 40":.5,"S&P 500":.99},"filter_audit":{"mensuel":300,"admissible":1}}}
            (root/"data/world_private.json").write_text(json.dumps(seal(d,password,"nico-report-v1")))
            page.get_by_role("button",name="Actualiser les données").click()
            page.get_by_label("Mot de passe privé NICO").wait_for()
            assert not page.locator("#privatecontent").is_visible()
            assert not page.locator("#mobile-nav").is_visible()
            page.get_by_label("Mot de passe privé NICO").fill(password+"x")
            page.get_by_role("button",name="Déverrouiller").click()
            page.wait_for_function("document.querySelector('#privatemessage').textContent.includes('incorrect')")
            page.get_by_label("Mot de passe privé NICO").fill(password)
            page.get_by_role("button",name="Déverrouiller").click()
            page.wait_for_function("document.querySelector('#privatemessage').textContent.includes('synthétique')")
            assert page.locator("#privatecontent").is_visible()
            nav=page.get_by_role("navigation",name="Navigation du portefeuille")
            assert nav.is_visible()
            for label,target in [("Journal","journal-section"),("Plan","plan-section"),("Positions","positions-section"),("Règles","rules"),("Accueil","overview")]:
                nav.get_by_role("link",name=label,exact=True).click()
                page.wait_for_function("(id)=>location.hash==='#'+id",arg=target)
                page.wait_for_function("(id)=>{const r=document.getElementById(id).getBoundingClientRect();return r.top>=-1 && r.top<innerHeight-65}",arg=target)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert "123,45" in page.locator("#equity").inner_text()
            # Date réelle du dernier rapport, et non date de consultation.
            page.evaluate("render({...current,as_of:'2027-01-04'})")
            assert page.locator("#valuation-date").inner_text()=="Mise à jour : 04/01/2027 · clôture"
            page.evaluate("render({...current,as_of:null})")
            assert "en attente de la première séance" in page.locator("#valuation-date").inner_text()
            assert "Test officiel" in page.locator("#phaseheading").inner_text()
            assert "Rodage archivé : 4" in page.locator("#pilotarchive").inner_text()
            assert "achat fictif prévu" in page.locator("#etfplan").inner_text()
            assert "20" in page.locator("#etfplan").inner_text()
            page.get_by_text("Pourquoi les actions sont écartées ?").click()
            assert "CAC 40 : couverture insuffisante" in page.locator("#scanreason").inner_text()
            assert "Filtre mensuel non validé" in page.locator("#filteraudit").inner_text()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert "Plan déjà figé avec le contrôle global" in page.locator("#coverage").inner_text()
            page.evaluate("""render({...current,plan:{...current.plan,scan:{...current.plan.scan,
              entry_data_ok:true,market_ready:{"CAC 40":false,"S&P 500":true},
              admissible:1,data_blocked_candidates:1}}})""")
            assert "Marchés partiellement disponibles" in page.locator("#plan").inner_text()
            assert "Marchés exploitables : S&P 500" in page.locator("#scanreason").inner_text()
            assert "Entrées suspendues sur CAC 40" in page.locator("#scanreason").inner_text()
            assert "Candidats techniques écartés" in page.locator("#filteraudit").inner_text()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            # Funding and post-execution scenarios use only the already decrypted report.
            page.evaluate("etfPreview({...current,cash:0,etf_qty:100,etf_value:20000},{...current.plan,pending:[{side:'BUY',qty:10,reference_price:100}]})")
            assert "vente fictive envisagée" in page.locator("#etfplan").inner_text()
            page.evaluate("etfPreview({...current,as_of:'2027-01-04'},current.plan)")
            assert "Rééquilibrage automatique" in page.locator("#etfplan").inner_text()
            page.evaluate("etfPreview({...current,start:null},current.plan)")
            assert "sans plan" in page.locator("#etfplan").inner_text()
            # Compatibilité du journal avant et après le prochain rapport.
            page.evaluate("""render({...current,etf_qty:3118,etf_value:20017.56,cash:6.12,
              journal:[{ticker:'DCAM.PA',side:'BUY',qty:3118,price:6.406,fee:19.973908,
              date:'2026-12-28',why:'Investir les liquidités disponibles'}]})""")
            assert "6,4124" in page.locator("#etfbasis").inner_text()
            assert page.locator("#journal .trade-meta > div").count()==6
            assert "993,88" in page.locator("#journal").inner_text()
            assert "heure non enregistrée" in page.locator("#journal").inner_text()
            page.evaluate("""render({...current,etf_pru:6.412406,journal:[
              {...current.journal[0],pru_eur:6.412406,execution_at:'2026-12-28T08:00:00+00:00',execution_kind:'opening'},
              {ticker:'AAPL',side:'SELL',qty:2,price:100,fee:.2,pru_eur:90,execution_kind:'intraday',date:'2026-12-29',why:'stop-loss en séance'}]})""")
            assert "09:00" in page.locator("#journal").inner_text()
            assert "heure exacte non disponible" in page.locator("#journal").inner_text()
            assert page.locator("#journal .trade-meta > div").count()==12
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.get_by_role("button",name="Verrouiller").click()
            page.get_by_label("Mot de passe privé NICO").wait_for()
            assert not page.locator("#privatecontent").is_visible()
            assert not page.locator("#mobile-nav").is_visible()
            assert not errors,errors
            browser.close()
    finally:srv.shutdown();tmp.cleanup()
if __name__=="__main__":main()

