"""Parcours mobile de l'application sur données 100 % synthétiques."""
import functools
import http.server
import json
import threading
import shutil
from pathlib import Path
from playwright.sync_api import sync_playwright
import run, macro
from test_macro import DAY, fixture

ROOT=Path(__file__).resolve().parent
def main():
    run.weekly(True)
    report=json.loads((ROOT/"site/data/latest_demo.json").read_text())
    row=next(r for r in report["ranking"] if r["ticker"]=="GOOGL")
    order={"side":"BUY","ticker":"GOOGL","qty":5,"why":"ORDRE DE TEST SYNTHÉTIQUE",
           "reference_price":row["price"],"stop":row["price"]*.95,"risk_distance":row["price"]*.05}
    target={"target_local":row["analysis"]["price_local"]*1.3,"upside":.3,"method":"résistance fictive"}
    row["analysis"]["target"]=target
    order.update(target_local=target["target_local"],target_upside=.3,target_method=target["method"])
    report["decisions"]=[order];report["orders"]=[order]
    report["macro"]=macro.context(DAY,fixture)
    report["entry_limit"]=1
    handler=functools.partial(http.server.SimpleHTTPRequestHandler,directory=str(ROOT/"site"))
    server=http.server.ThreadingHTTPServer(("127.0.0.1",0),handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True,args=["--no-sandbox"],**({"executable_path":shutil.which("chromium")} if shutil.which("chromium") else {"channel":"chrome"}))
            page=browser.new_page(viewport={"width":390,"height":844},color_scheme="dark",
                                  is_mobile=True,has_touch=True,device_scale_factor=1,service_workers="block")
            errors=[]
            page.on("pageerror",lambda e: errors.append(str(e)))
            page.route("**/data/latest_demo.json",lambda route:route.fulfill(json=report))
            base=f"http://127.0.0.1:{server.server_port}/?demo=1"
            page.goto(base)
            page.get_by_text("Pourquoi les titres sont-ils écartés ?").click()
            assert page.get_by_text("Indice défavorable ou indisponible",exact=False).is_visible()
            assert page.get_by_text("Préfiltre validé",exact=False).is_visible()
            page.get_by_text("Voir les indicateurs macroéconomiques").click()
            assert page.get_by_text("USA · Inflation IPC",exact=False).is_visible()
            assert page.locator(".macro-indicator").count()==8
            page.get_by_role("button",name="Ouvrir la fiche Alphabet",exact=False).click()
            page.get_by_role("heading",name="Alphabet Inc.",exact=False).wait_for()
            assert page.get_by_text("ISIN · US02079K3059").is_visible()
            assert page.locator("svg.detail-chart").is_visible()
            assert page.locator(".reason").count()==9
            # Une ligne SVG horizontale a un rectangle géométrique de hauteur zéro :
            # Playwright is_visible() peut donc être faux même si le trait est peint.
            line=page.locator("svg .target-line")
            assert line.count()==1
            assert line.evaluate("(el) => el.getTotalLength() > 0 && getComputedStyle(el).stroke !== 'none' && Number(el.getAttribute('y1')) > 0 && Number(el.getAttribute('y1')) < 210")
            assert not page.evaluate("document.documentElement.scrollWidth>innerWidth")
            page.screenshot(path="mobile_demo.png",full_page=True)
            page.get_by_role("button",name="Retour",exact=False).click()
            page.get_by_role("heading",name="Ordres de lundi").wait_for()
            page.get_by_role("tab",name="Titres").click()
            page.get_by_role("combobox",name="Indice").select_option("Nasdaq-100")
            page.get_by_role("searchbox",name="Rechercher un titre").fill("GOOGL")
            page.get_by_role("button",name="Ouvrir la fiche Alphabet",exact=False).click()
            page.get_by_role("heading",name="Alphabet Inc.",exact=False).wait_for()
            page.get_by_role("tab",name="Règles").click()
            page.get_by_role("heading",name="Règles d’analyse appliquées").wait_for()
            assert not page.evaluate("document.documentElement.scrollWidth>innerWidth")
            page.goto(base+"#titre/GOOGL")
            page.get_by_role("heading",name="Alphabet Inc.",exact=False).wait_for()
            assert not errors,errors
            browser.close()
            print("Parcours mobile OK : ordre, fiche ISIN, graphique, critères, sources macro, règles et lien direct.")
    finally:
        server.shutdown()

if __name__=="__main__":main()
