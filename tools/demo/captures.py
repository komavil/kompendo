# SPDX-License-Identifier: AGPL-3.0-or-later
"""Captures d'écran de l'interface sur l'instance de démonstration (données d'exemple seulement).

  1. serveur local, sur 127.0.0.1 seulement, avec une clé de passerelle :
       KOMPENDO_DONNEES=<dossier jetable> KOMPENDO_CLE_PASSERELLE=<clé> KOMPENDO_DEPOT_MAJ= \
         .venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 18110
  2. .venv/bin/python tools/demo/demo.py http://127.0.0.1:18110 <clé>        (parc inventé)
  3. .venv/bin/python tools/demo/captures.py http://127.0.0.1:18110 <clé> [dossier-copie]

Le navigateur envoie l'en-tête de passerelle X-Kompendo-Cle : la session est ouverte sans écran de connexion.
Quatre variantes (fr/en × clair/sombre), 1440 × 900 : tableau de bord, dossiers d'exploitation (liste, création,
versions, aperçu du document, différences entre deux versions, réglages), modèles (liste, éditeur des chapitres,
page de garde et options, ajout d'un chapitre, import), inventaire, fiche d'un objet (attributs,
voisins LLDP d'une interface, liens, historique, voisinage), recherche, schémas (réseau, physique, virtuel, VLAN), changements (différences
dépliées), collectes, détail d'une collecte, câblage (découverts, déclarés, déclaration d'un câble), cibles, ajout de
cible (types, adresse et options SNMP), import d'un fichier, export, réglages, Ports, À propos ; puis tableau de
bord, dossiers, aperçu, différences, éditeur de modèle, inventaire et schéma réseau à 1024 px. Chaque page est aussi contrôlée : aucune erreur JavaScript, aucun
défilement horizontal de la page. Images : docs/captures/<écran>-<fr|en>-<clair|sombre>.png, à relire à l'œil avant
publication. Navigateur : Chromium de Playwright (PLAYWRIGHT_CHROMIUM=<chemin> pour un navigateur déjà installé).
"""
import os
import shutil
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

RACINE = Path(__file__).resolve().parents[2]
URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:18110"
CLE = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("KOMPENDO_CLE_PASSERELLE", "")
COPIE = Path(sys.argv[3]) if len(sys.argv) > 3 else None
OUT = RACINE / "docs" / "captures"
VARIANTES = [("fr", "clair"), ("fr", "sombre"), ("en", "clair"), ("en", "sombre")]
DEFAUTS = []
IMAGE_PRETE = ("() => [...document.querySelectorAll('.sch-img')].some(i => i.offsetParent && i.complete && "
               "i.naturalWidth > 0)")


def prendre(page, nom, lang, theme, attente=600):
    page.wait_for_timeout(attente)
    largeur = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    if largeur > 0:
        DEFAUTS.append(f"{nom}-{lang}-{theme} : défilement horizontal de {largeur} px")
    if not nom.endswith("-1024"):
        tbl = page.evaluate("[...document.querySelectorAll('.page .tbl-wrap')].filter(w => w.offsetParent && "
                            "!w.closest('.tbl-imbrique') && w.scrollWidth > w.clientWidth + 1).length")
        if tbl:
            DEFAUTS.append(f"{nom}-{lang}-{theme} : {tbl} tableau(x) plus large(s) que la page à 1440 px")
    page.screenshot(path=str(OUT / f"{nom}-{lang}-{theme}.png"))


def ouvrir(page, ancre, attendre=".page h1"):
    page.goto(URL + "/#/" + ancre)
    page.wait_for_selector(attendre)


def api(page, chemin):
    return page.evaluate("async (c) => fetch(c, { credentials: 'same-origin', headers: { 'X-Requested-With': "
                         "'kompendo' } }).then(x => x.json())", chemin)


def ids(page):
    """Un hôte (fiche), un objet modifié (différences), une collecte réussie et une cible SNMP de la démo."""
    hote = api(page, "/api/v1/objects?type=hote&tri=nom&limite=5")["elements"][0]["id"]
    modif = api(page, "/api/v1/changes?nature=modification&limite=1")["elements"]
    col = next(c for c in api(page, "/api/v1/collections?limite=50") if c["etat"] == "ok" and c["totaux"].get("modifications"))
    return hote, (modif[0]["objet_id"] if modif else hote), col["id"]


def dossiers(page, lang, theme, suffixe=""):
    """Dossier de la démo (2 versions) et son modèle."""
    n = lambda x: x + suffixe
    d = api(page, "/api/v1/documents")[0]
    did, mid = d["id"], d["modele_id"]
    ouvrir(page, "documents", ".tbl-dossiers")
    prendre(page, n("dossiers"), lang, theme)
    ouvrir(page, f"document?id={did}&onglet=apercu", ".doc")
    page.wait_for_selector(".doc .fig-svg")
    prendre(page, n("dossier-apercu"), lang, theme, 700)
    ouvrir(page, f"document?id={did}&onglet=differences", ".dif")
    prendre(page, n("dossier-differences"), lang, theme)
    ouvrir(page, f"template?id={mid}", ".mod-liste")
    prendre(page, n("modele-editeur"), lang, theme)
    if suffixe:
        return
    ouvrir(page, "documents", ".tbl-dossiers")
    page.locator(".ph-actions .btn-primary").click()
    page.wait_for_selector(".dlg-corps .radio-carte")
    page.locator(".dlg-corps .radio-carte").nth(1).click()
    prendre(page, "dossier-nouveau", lang, theme, 400)
    page.keyboard.press("Escape")
    ouvrir(page, f"document?id={did}", ".tbl-versions")
    prendre(page, "dossier-versions", lang, theme)
    ouvrir(page, f"document?id={did}&onglet=apercu", ".doc")
    page.wait_for_selector(".doc .fig-svg")
    page.locator(".doc-ch-titre").nth(3).scroll_into_view_if_needed()
    prendre(page, "dossier-apercu-schema", lang, theme, 500)
    ouvrir(page, f"document?id={did}&onglet=reglages", "#dos-p-reglages form")
    prendre(page, "dossier-reglages", lang, theme)
    ouvrir(page, "templates", ".tbl-modeles")
    prendre(page, "modeles", lang, theme)
    page.locator(".ph-actions .btn-ghost", has=page.locator("use[href='#i-upload']")).click()
    page.wait_for_selector(".input-fichier")
    prendre(page, "modele-import", lang, theme, 400)
    page.keyboard.press("Escape")
    ouvrir(page, f"template?id={mid}", ".mod-liste")
    page.locator(".mod-ch-btn").nth(6).click()
    prendre(page, "modele-chapitre-tableau", lang, theme)
    page.locator(".btn-ajout-ch").click()
    page.wait_for_selector(".svc-ch")
    prendre(page, "modele-ajout-chapitre", lang, theme, 400)
    page.keyboard.press("Escape")
    ouvrir(page, f"template?id={mid}&onglet=garde", ".grille-garde")
    prendre(page, "modele-garde", lang, theme)


def parcours(page, lang, theme, suffixe=""):
    n = lambda x: x + suffixe
    hote, modif, col = ids(page)
    ouvrir(page, "", ".kpi-db")
    prendre(page, n("tableau-de-bord"), lang, theme, 900)
    dossiers(page, lang, theme, suffixe)
    ouvrir(page, "objects", ".tbl-objets")
    prendre(page, n("inventaire"), lang, theme)
    ouvrir(page, "diagrams", ".sch-zone")
    page.wait_for_function(IMAGE_PRETE)
    prendre(page, n("schema-reseau"), lang, theme, 700)
    if suffixe:
        return
    ouvrir(page, f"object?id={hote}", ".champs-attr")
    prendre(page, "objet", lang, theme)
    port = next((o["id"] for o in api(page, "/api/v1/objects?type=interface&limite=200")["elements"]
                 if o["attributs"].get("voisins")), hote)
    ouvrir(page, f"object?id={port}", ".champs-attr")
    prendre(page, "objet-interface", lang, theme)
    ouvrir(page, f"object?id={hote}&onglet=liens", ".tbl-liens")
    prendre(page, "objet-liens", lang, theme)
    ouvrir(page, f"object?id={modif}&onglet=historique", ".tbl-chg")
    b = page.locator(".btn-deplier")
    if b.count():
        b.first.click()
    prendre(page, "objet-historique", lang, theme)
    ouvrir(page, f"object?id={hote}&onglet=voisinage", ".sch-zone")
    page.wait_for_function(IMAGE_PRETE)
    prendre(page, "objet-voisinage", lang, theme, 700)
    ouvrir(page, "search?q=02:4b:21", ".tbl-recherche")
    prendre(page, "recherche", lang, theme)
    for vue in ("physique", "virtuel", "vlans"):
        ouvrir(page, f"diagrams?vue={vue}", ".sch-zone")
        page.wait_for_function(IMAGE_PRETE)
        prendre(page, f"schema-{vue}", lang, theme, 700)
    ouvrir(page, "changes?periode=tout", ".tbl-chg")
    for i in range(min(2, page.locator(".btn-deplier").count())):
        page.locator(".btn-deplier").nth(i).click()
    prendre(page, "changements", lang, theme)
    ouvrir(page, "collections", ".tbl-collectes")
    prendre(page, "collectes", lang, theme)
    ouvrir(page, f"collection?id={col}", ".kpi-collecte")
    prendre(page, "collecte", lang, theme)
    ouvrir(page, "cables", ".k-onglets")
    prendre(page, "cablage", lang, theme)
    ouvrir(page, "cables?onglet=declares", ".k-onglets")
    prendre(page, "cablage-declares", lang, theme)
    page.locator(".ph-actions .btn-primary").click()
    page.wait_for_selector(".choix-port")
    page.locator(".choix-port input").first.fill("ethernet1/1/1")
    page.wait_for_selector(".lp-opt")
    page.locator(".lp-opt").first.click()
    page.locator(".choix-port").nth(1).locator("input").fill("vmnic")
    page.locator(".choix-port").nth(1).locator(".lp-opt").first.wait_for()
    prendre(page, "cable-declaration", lang, theme, 400)
    page.keyboard.press("Escape")
    ouvrir(page, "targets", ".tbl-cibles")
    prendre(page, "cibles", lang, theme)
    page.locator(".ph-actions .btn-primary").click()
    page.wait_for_selector(".svc")
    prendre(page, "cible-ajout-type", lang, theme, 400)
    page.locator(".svc", has=page.locator("text=SNMP")).first.click()
    page.wait_for_selector(".assistant input.mono")
    page.fill(".assistant input.mono", "sw-acces-02.example.org")
    prendre(page, "cible-ajout-adresse", lang, theme, 400)
    page.keyboard.press("Escape")
    ouvrir(page, "targets", ".tbl-cibles")
    imp = page.locator(".tbl-cibles button", has=page.locator("use[href='#i-upload']"))
    if imp.count():
        imp.first.click()
        page.wait_for_selector(".etapes-import")
        prendre(page, "cible-import", lang, theme, 400)
        page.keyboard.press("Escape")
    ouvrir(page, "export", ".radios")
    prendre(page, "export", lang, theme)
    ouvrir(page, "settings", ".grille-reglages")
    prendre(page, "reglages", lang, theme)
    ouvrir(page, "ports", ".ports-vue svg")
    prendre(page, "ports", lang, theme, 1000)
    ouvrir(page, "about", ".apropos")
    prendre(page, "a-propos", lang, theme, 800)


def clavier(page):
    """Onglets de la fiche au clavier (flèche droite = onglet suivant), chapitre déplacé par Alt+Bas, schéma au clavier
    (+ = zoom)."""
    hote = ids(page)[0]
    ouvrir(page, f"object?id={hote}", ".k-onglets")
    page.focus("#ob-t-attributs")
    page.keyboard.press("ArrowRight")
    actif = page.evaluate("document.activeElement.id")
    visible = page.evaluate("!document.getElementById('ob-p-liens').hidden")
    if actif != "ob-t-liens" or not visible:
        DEFAUTS.append(f"clavier : onglets ({actif}, panneau visible {visible})")
    mid = api(page, "/api/v1/documents")[0]["modele_id"]
    ouvrir(page, f"template?id={mid}", ".mod-liste")
    premier = page.locator(".mod-ch-titre").nth(0).inner_text()
    page.focus(".mod-ch-btn[data-i='0']")
    page.keyboard.press("Alt+ArrowDown")
    if page.locator(".mod-ch-titre").nth(1).inner_text() != premier:
        DEFAUTS.append("clavier : Alt+Bas ne déplace pas le chapitre")
    ouvrir(page, "diagrams", ".sch-zone")
    page.wait_for_function(IMAGE_PRETE)
    avant = page.locator(".sch-niveau").inner_text()
    page.focus(".sch-zone")
    page.keyboard.press("+")
    if page.locator(".sch-niveau").inner_text() == avant:
        DEFAUTS.append("clavier : + ne zoome pas le schéma")


def main():
    if not CLE:
        sys.exit("clé de passerelle manquante (2e argument ou KOMPENDO_CLE_PASSERELLE)")
    OUT.mkdir(parents=True, exist_ok=True)
    opts = {"executable_path": os.environ["PLAYWRIGHT_CHROMIUM"]} if os.environ.get("PLAYWRIGHT_CHROMIUM") else {}
    with sync_playwright() as p:
        nav = p.chromium.launch(**opts)
        for lang, theme in VARIANTES:
            for largeur, suffixe in ((1440, ""), (1024, "-1024")):
                ctx = nav.new_context(viewport={"width": largeur, "height": 900}, device_scale_factor=1,
                                      color_scheme="light" if theme == "clair" else "dark",
                                      locale="fr-FR" if lang == "fr" else "en-GB",
                                      extra_http_headers={"X-Kompendo-Cle": CLE})
                ctx.add_init_script(f"localStorage.setItem('kompendo.lang', '{lang}');"
                                    f"localStorage.setItem('kompendo.theme', '{theme}');")
                page = ctx.new_page()
                page.on("pageerror", lambda e, l=lang, t=theme: DEFAUTS.append(f"{l}-{t} : erreur JS {e}"))
                page.goto(URL + "/")
                page.wait_for_selector(".page h1")
                parcours(page, lang, theme, suffixe)
                if not suffixe and (lang, theme) == VARIANTES[0]:
                    clavier(page)
                ctx.close()
        nav.close()
    if COPIE:
        COPIE.mkdir(parents=True, exist_ok=True)
        for f in sorted(OUT.glob("*.png")):
            shutil.copy2(f, COPIE / f.name)
    print(f"{len(list(OUT.glob('*.png')))} captures dans {OUT}")
    print("\n".join(DEFAUTS) or "aucun défaut détecté")
    return 1 if DEFAUTS else 0


if __name__ == "__main__":
    sys.exit(main())
