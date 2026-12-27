"""Contrôle mobile du tableau World sans données de marché ni réseau externe."""
import contextlib
import functools
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from pathlib import Path
import os, threading
from playwright.sync_api import sync_playwright

def main():
    handler=functools.partial(SimpleHTTPRequestHandler,directory=str(Path("site").resolve()))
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
            browser.close()
    finally:srv.shutdown()
if __name__=="__main__":main()
