# SPDX-License-Identifier: AGPL-3.0-or-later
"""Interface web (backend/app/static) : textes en français et en anglais, aucun texte en dur, aucune clé d'erreur
des moteurs sans traduction, familles de libellés complètes, fichiers référencés par index.html présents, CSP stricte
(aucun script ni style en ligne, aucun gestionnaire on*=, aucune injection HTML de données ni du SVG des schémas),
en-tête SPDX, thème clair et sombre, aucune mention d'un produit dont l'interface se serait inspirée (les noms de
produits n'apparaissent que comme plateformes inventoriées), aucune adresse ni nom d'un réseau réel."""
import json
import re
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
STATIC = RACINE / "backend" / "app" / "static"
BACK = RACINE / "backend" / "app"
VENDOR = BACK / "_vendor" / "ksocle" / "web"
APP = (STATIC / "app.js").read_text(encoding="utf-8")
MODELE = (BACK / "dossier" / "modele.py").read_text(encoding="utf-8")
PLANIF = (BACK / "dossier" / "planification.py").read_text(encoding="utf-8")
LIT = r"'((?:[^'\\\n]|\\.)*)'"


def _node(code: str) -> str:
    return subprocess.run(["node", "-e", code], check=True, capture_output=True, text=True, timeout=30).stdout


@pytest.fixture(scope="module")
def dico():
    """Dictionnaires I18N après chargement de i18n.js (kompendo), socle/i18n.js et immuable.js, comme le navigateur."""
    fichiers = [STATIC / "i18n.js", VENDOR / "socle" / "i18n.js"]
    code = ("global.document={documentElement:{lang:'fr',dataset:{appli:'kompendo'}},addEventListener(){},"
            "querySelector(){return null}};global.window=global;global.localStorage={getItem(){return null},"
            "setItem(){}};const fs=require('fs');"
            + "const imm=fs.readFileSync(" + json.dumps(str(VENDOR / "appliance" / "immuable.js")) + ",'utf8');"
            + "eval([" + ",".join(f"fs.readFileSync({json.dumps(str(f))},'utf8')" for f in fichiers) + "].join('\\n')"
            + "+'\\n'+imm.slice(0, imm.indexOf('const IMMUABLE'))"
            + "+';process.stdout.write(JSON.stringify(I18N));');")
    try:
        return json.loads(_node(code))
    except FileNotFoundError:
        pytest.skip("node absent")


def test_cles_fr_en_identiques(dico):
    fr, en = set(dico["fr"]), set(dico["en"])
    assert not fr - en, f"sans anglais : {sorted(fr - en)[:20]}"
    assert not en - fr, f"sans français : {sorted(en - fr)[:20]}"
    vides = [k for l in ("fr", "en") for k, v in dico[l].items() if not str(v).strip()]
    assert not vides, vides


def test_cles_utilisees_definies(dico):
    """Chaque t('clé') / tn('clé', …) littéral de app.js, noyau.js et immuable.js, et chaque data-i18n de index.html,
    existe dans les deux langues."""
    manquantes, vues = set(), 0
    for f in ("app.js", "noyau.js", "immuable.js"):
        src = (VENDOR / "appliance" / f if f == "immuable.js" else STATIC / f).read_text(encoding="utf-8")
        for m in re.findall(r"(?<![\w.$])tn?\(\s*" + LIT, src):
            if "${" in m or m.endswith((".", "_")):     # préfixe d'une famille lue par construction
                continue
            vues += 1
            for l in ("fr", "en"):
                if m not in dico[l] and not (m + ".1" in dico[l] and m + ".n" in dico[l]):
                    manquantes.add((f, l, m))
        for a, b in re.findall(r"(?<![\w.$])tn?\([^()'\"`]*\?\s*" + LIT + r"\s*:\s*" + LIT, src):
            for m in (a, b):
                for l in ("fr", "en"):
                    if m not in dico[l]:
                        manquantes.add((f, l, m))
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    cles_html = set(re.findall(r'data-i18n="([^"]+)"', html))
    for attr in re.findall(r'data-i18n-attr="([^"]+)"', html):
        cles_html |= {p.split(":")[1] for p in attr.split()}
    for m in cles_html:
        for l in ("fr", "en"):
            if m not in dico[l]:
                manquantes.add(("index.html", l, m))
    assert vues > 400, f"extraction des clés cassée ({vues} vues)"
    assert not manquantes, sorted(manquantes)[:30]


def _liste_python(nom: str, src: str) -> list[str]:
    m = re.search(nom + r"\s*=\s*[\(\[{]([^\)\]}]*)[\)\]}]", src)
    assert m, nom
    return re.findall(r'"([a-z_0-9]+)"', m[1])


def test_familles_par_construction(dico):
    """Les familles lues par construction (t('plat.' + x)…) ont toutes les valeurs connues du serveur."""
    main = (BACK / "main.py").read_text(encoding="utf-8")
    inv = (BACK / "inventaire.py").read_text(encoding="utf-8")
    surv = (BACK / "surveillance.py").read_text(encoding="utf-8")
    attendues = {
        "plat.": _liste_python("PLATEFORMES", main),
        "nat.": _liste_python("NATURES", main + inv),
        "orig.": ["collecte", "deduit", "manuel"],
        "decl.": ["auto", "manuel", "import"],
        "pb.": re.findall(r'^\s+"([a-z_]+)": \("', surv.split("TITRES = {")[1].split("\n}\n")[0], re.M),
        "sch.v_": ["reseau", "physique", "virtuel", "vlans", "voisinage"],
        "sch.alt_": ["reseau", "physique", "virtuel", "vlans", "voisinage"],
        "sch.d_": ["reseau", "physique", "virtuel", "vlans"],
        "chg.p_": ["1", "7", "30", "90", "tout"],
        "cible.par_": ["tls", "ssh", "snmp", "fichier"],
        "cible.empreinte_": ["tls", "ssh", "snmp"],
        "cible.approuver_": ["tls", "ssh", "snmp"],
        "cible.approuver_avert_": ["tls", "ssh", "snmp"],
        "cible.identite_lead_": ["tls", "ssh", "snmp"],
        "reg.c_": ["collecte", "correlation", "conservation", "alertes"],
        "jour.": [str(i) for i in range(1, 8)],
        "pl.m_": _liste_python("MODES", PLANIF),
        "pl.d_": _liste_python("MODES", PLANIF),
        "dver.": ["changement", "planifie", "manuel"],
        "mod.g_": ["titre", "sous_titre", "organisation", "auteur", "classification", "mention"],
        "mod.ty_": [k + "_d" for k in re.findall(r'^    "([a-z_]+)": \{"titre"', MODELE.split("CHAPITRES: dict[str, dict] = {")[1].split("\n}\n")[0], re.M)],
        "var.": _liste_python("VARIABLES", MODELE),
    }
    assert len(attendues["mod.ty_"]) >= 17 and len(attendues["var."]) >= 12 and len(attendues["pl.m_"]) == 5, attendues
    assert len(attendues["pb."]) == 4 and len(attendues["nat."]) == 7 and len(attendues["plat."]) >= 9, attendues
    for prefixe, valeurs in attendues.items():
        for v in valeurs:
            for l in ("fr", "en"):
                assert prefixe + v in dico[l], (l, prefixe + v)
    # chaque réglage du serveur a son libellé et son aide, et figure dans l'écran des réglages
    reglages = re.findall(r'^\s+"([a-z_]+)": \(\d+, \d+, \d+\)', surv, re.M) or \
        re.findall(r'"([a-z_]+_(?:h|s|port|jours|disparitions))"', surv)
    assert len(set(reglages)) >= 7, reglages
    for k in set(reglages):
        assert f"['{k}'," in APP, k
        for l in ("fr", "en"):
            assert "reg." + k in dico[l] and "reg." + k + "_aide" in dico[l], (l, k)


def test_valeurs_ecrites_par_les_connecteurs(dico):
    """Type, mode et état écrits en français par un connecteur : libellé dans les deux langues ; accent = français certain."""
    ecrites = set()
    for p in (BACK / "connecteurs").glob("*.py"):
        s = p.read_text(encoding="utf-8")
        ecrites |= set(re.findall(r'"(?:type|mode|etat|etat_lien|alimentation)": "([^"{}]+)"', s))
    francais = {v for v in ecrites if re.search(r"[éèêàçù]|\bde\b|commutateur|pont |acces|isole|inconnu|allumee|eteinte|agregat|physique|virtuelle", v)}
    assert francais, ecrites
    assert not {v for v in francais for l in ("fr", "en") if "ev." + v not in dico[l]}, francais
    assert "texteValeur(valeurConnecteur(k, v))" in APP


def test_types_de_cible_traduits(dico):
    """Chaque type de cible (connecteur enregistré ou import) a son libellé et sa description."""
    types = {"import"}
    for p in (BACK / "connecteurs").glob("*.py"):
        s = p.read_text(encoding="utf-8")
        t = re.search(r'^T = "([a-z_]+)"', s, re.M)
        if t and "@enregistrer" in s:
            types.add(t[1])
    assert len(types) >= 7, types
    for l in ("fr", "en"):
        for ty in types:
            assert "type." + ty in dico[l] and "type." + ty + "_d" in dico[l], (l, ty)


def test_cles_erreur_traduites(dico):
    """Chaque clé d'erreur des moteurs, enregistrée avec une cible ou une collecte (erreur_cle), a son texte :
    err.<clé>, sinon (connecteurs, dont le type figure dans la clé) err.connecteur.<cas>, sinon la famille."""
    src = "".join(p.read_text(encoding="utf-8") for p in BACK.rglob("*.py") if "_vendor" not in p.parts)
    cles = {f"{a}.{b}" for a, b in re.findall(r"[\"'](kl|collecte|import|connecteur|reglages|coffre)\."
                                              r"([a-z_0-9.]+)[\"']", src)}
    cas = set(re.findall(r"\berreur\((?:T|type_|self\.T|self\.type), \"([a-z_]+)\"", src))
    cas |= set(re.findall(r"\b_?err(?:eur)?\(\"([a-z_]+)\"", src))
    cas |= set(re.findall(r"connecteur\.\{[A-Za-z_.]+\}\.([a-z_]+)", src))
    cas |= set(re.findall(r"connecteur\.[a-z_]+\.([a-z_]+)", src))
    manquantes = []
    for cle in sorted(cles):
        if cle.endswith((".", "_")):
            continue
        repli = "err.connecteur." + cle.split(".")[-1] if cle.startswith("connecteur.") and cle.count(".") >= 2 else None
        for l in ("fr", "en"):
            if "err." + cle not in dico[l] and (repli is None or repli not in dico[l]):
                manquantes.append((l, cle))
    for c in sorted(cas):
        for l in ("fr", "en"):
            if "err.connecteur." + c not in dico[l]:
                manquantes.append((l, "connecteur.*." + c))
    assert len(cas) >= 15, f"extraction des cas des connecteurs cassée : {sorted(cas)}"
    assert not manquantes, manquantes
    for l in ("fr", "en"):
        for k in ("err.inconnue", "err.connecteur", "err.collecte", "err.import", "err.kl"):
            assert k in dico[l], (l, k)


def test_anglais_sans_francais(dico):
    """Aucune traduction anglaise ne garde des mots français évidents."""
    mots = re.compile(r"\b(le|la|les|des|une|avec|pour|sans|est|sont|aucun|cible|objet|câble|schéma|collecte)\b", re.I)
    fautifs = [(k, v) for k, v in dico["en"].items() if mots.search(str(v)) and not k.startswith(("lang.", "langue."))]
    assert not fautifs, fautifs[:15]


def test_aucun_texte_en_dur_dans_app_js():
    """Les textes visibles passent par t() : aucun littéral de phrase en paramètre de h(), textContent, title,
    aria-label, alt, toast() ou confirmer()."""
    fautes = []
    for n, ligne in enumerate(APP.splitlines(), 1):
        code = ligne.split("//")[0]
        for m in re.finditer(r"(?:textContent\s*=|title:|alt:|'aria-label':|toast\(|confirmer\()\s*" + LIT, code):
            if re.search(r"[A-Za-zÀ-ÿ]{3,}\s+[A-Za-zÀ-ÿ]{2,}", m[1]):
                fautes.append((n, m[1]))
        for m in re.finditer(r"\bh\('[a-z0-9]+',\s*(?:null|\{[^{}]*\}),\s*" + LIT, code):
            if re.search(r"[a-zà-ÿ]{3,}", m[1]) and not re.fullmatch(r"[\w.:/#-]+", m[1]):
                fautes.append((n, m[1]))
    assert not fautes, fautes[:20]


class _Refs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs, self.scripts_ligne, self.styles, self.on = [], 0, 0, []
        self._script = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script":
            if a.get("src"):
                self.refs.append(a["src"])
            elif a.get("type") != "application/json":
                self._script = True
        if tag == "link" and a.get("href"):
            self.refs.append(a["href"])
        if tag == "img" and a.get("src"):
            self.refs.append(a["src"])
        if tag == "style":
            self.styles += 1
        if "style" in a:
            self.styles += 1
        self.on += [k for k in a if k.startswith("on")]

    def handle_data(self, data):
        if self._script and data.strip():
            self.scripts_ligne += 1

    def handle_endtag(self, tag):
        if tag == "script":
            self._script = False


def _index():
    p = _Refs()
    p.feed((STATIC / "index.html").read_text(encoding="utf-8"))
    return p


def test_index_fichiers_presents():
    manquants = []
    for ref in _index().refs:
        if ref.startswith(("http:", "https:", "data:")):
            manquants.append(("externe", ref))
            continue
        chemin = ref.split("?")[0].lstrip("/")
        if chemin.startswith("ksocle/"):
            cible = VENDOR / chemin.removeprefix("ksocle/")
        elif chemin.startswith(("socle/", "charte/")) or chemin == "ports-view.js":
            cible = VENDOR / chemin
        else:
            cible = STATIC / chemin
        if not cible.is_file():
            manquants.append(("absent", ref))
    assert not manquants, manquants
    for f in ("logo-sombre.svg", "logo-clair.svg", "favicon.svg", "ports-data.js"):
        assert (STATIC / f).is_file(), f


def test_csp_rien_en_ligne():
    p = _index()
    assert p.scripts_ligne == 0, "script en ligne dans index.html"
    assert p.styles == 0, "style en ligne dans index.html"
    assert not p.on, f"gestionnaires en ligne : {p.on}"
    for f in ("app.js", "noyau.js"):      # immuable.js : fichier commun des appliances, gabarits échappés par esc()
        src = (STATIC / f).read_text(encoding="utf-8")
        # innerHTML seulement pour le HTML produit par le socle (libellés échappés par esc())
        propre = re.sub(r"\.innerHTML = (htmlTuileSauvegarde|socleNavAdmin)\(\)", "", src).replace("innerHTML = ''", "")
        assert not re.search(r"\beval\(|new Function\(|\.innerHTML\s*=|insertAdjacentHTML|outerHTML\s*=|"
                             r"document\.write|DOMParser", propre), f
        assert not re.search(r"setAttribute\('on|\.style\.cssText|setAttribute\('style'", src), f
        # aucune affectation directe de style : seulement des propriétés personnalisées (--w, --tx…)
        assert not re.search(r"\.style\.(?!setProperty\('--)[a-zA-Z]+\s*=", src), f


def test_schemas_par_img_jamais_injectes():
    """Le SVG des schémas (autonome, produit par le serveur) est affiché par <img src> de même origine : jamais lu
    comme texte pour être injecté dans la page, jamais par blob: (refusé par la CSP img-src 'self' data:)."""
    assert "h('img', { class: 'sch-img'" in APP and "img.src = urlSchema(" in APP
    assert "/api/v1/diagrams/" in APP
    assert not re.search(r"diagrams[^\n]*\.text\(\)", APP)
    assert "createObjectURL" in APP.split("function telechargerBlob")[1].split("function nomFichier")[0]
    assert APP.count("createObjectURL") == 1, "blob: seulement pour les téléchargements"


def test_donnees_en_noeuds_texte():
    """Les extraits de recherche (correspondances entre [ ]) sont découpés en nœuds texte et <mark>."""
    bloc = APP.split("function extraitSurligne")[1].split("\n}\n")[0]
    assert "createTextNode" in bloc and "h('mark'" in bloc and "innerHTML" not in bloc


def test_ordre_des_scripts_du_socle():
    """aide.js avant socle.js (menu d'aide), noyau.js avant socle.js, app.js en dernier, prefs.js dans <head>."""
    refs = [r for r in _index().refs if r.endswith(".js")]
    pos = {r: i for i, r in enumerate(refs)}
    assert pos["/socle/aide.js"] < pos["/socle/socle.js"]
    assert pos["/noyau.js"] < pos["/socle/socle.js"]
    assert pos["/i18n.js"] < pos["/socle/i18n.js"]
    assert pos["/ksocle/appliance/immuable.js"] < pos["/app.js"] and pos["/ports-view.js"] < pos["/app.js"]
    assert refs[-1] == "/app.js"
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert html.index("/socle/prefs.js") < html.index("</head>")
    assert 'data-appli="kompendo"' in html


def test_menu_dans_l_ordre():
    """Menu de gauche : sections métier, puis Infrastructure et Administration (socle), À propos en dernier."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    routes = re.findall(r'data-route="([a-z]*)"', html)
    assert routes == ["", "documents", "templates", "objects", "diagrams", "cables", "changes", "export", "targets",
                      "collections"], routes
    assert html.index('id="nav-n-dossiers"') < html.index('id="nav-n-objets"')
    assert html.index('id="nav-n-cibles"') < html.index('id="nav-admin"')
    assert "SOCLE_MENU.push({ route: 'about'" in APP


def test_en_tete_spdx():
    for f in sorted(STATIC.iterdir()):
        if f.suffix not in (".js", ".css", ".html") or f.name == "ports-data.js":   # logos .svg : copies de docs/logo
            continue
        debut = f.read_text(encoding="utf-8")[:300]
        assert "SPDX-License-Identifier: AGPL-3.0-or-later" in debut, f.name
    assert "SPDX-License-Identifier: AGPL-3.0-or-later" in (RACINE / "tools" / "demo" / "demo.py").read_text()[:200]
    assert "SPDX-License-Identifier: AGPL-3.0-or-later" in (RACINE / "tools" / "demo" / "captures.py").read_text()[:200]


def test_theme_clair_et_sombre():
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    assert re.search(r'\[data-theme="?clair"?\]', css), "aucune variante claire dans app.css"
    assert "#6670e6" in css.lower() and "#4c50c8" in css.lower(), "couleurs de kompendo (logo) absentes"
    tailles = [float(x) for x in re.findall(r"font-size:\s*([\d.]+)px", css)]
    assert tailles and min(tailles) >= 12, f"police sous 12 px : {min(tailles)}"
    # le schéma suit le thème de l'interface
    assert "attributeFilter: ['data-theme']" in APP and "theme: themeSchema()" in APP


def test_faire_pas_dire():
    """Aucun texte ni commentaire ne dit que l'interface s'inspire d'un autre produit."""
    motif = re.compile(r"(inspir|façon|à la manière|look|style|charte|comme)[^\n]{0,40}\b(NSX|Clarity|vSphere Client|vCenter)\b"
                       r"|\b(NSX|Clarity|vSphere Client|NetBox|Lansweeper)\b", re.I)
    for f in list(STATIC.glob("*.js")) + list(STATIC.glob("*.css")) + list(STATIC.glob("*.html")) + \
            [RACINE / "docs" / "interface.md", RACINE / "tools" / "demo" / "captures.py"]:
        if f.name == "ports-data.js" or not f.is_file():
            continue
        m = motif.search(f.read_text(encoding="utf-8"))
        assert not m, (f.name, m[0])


def test_aucune_donnee_d_un_reseau_reel():
    """Interface, documentation de l'interface et démonstration : adresses des plages de documentation seulement,
    aucun nom d'un réseau réel."""
    fichiers = [STATIC / f for f in ("app.js", "i18n.js", "noyau.js", "index.html", "app.css")]
    fichiers += [RACINE / "docs" / "interface.md", RACINE / "tools" / "demo" / "demo.py",
                 RACINE / "tools" / "demo" / "captures.py"]
    for f in filter(Path.is_file, fichiers):      # docs/interface.md : interne, absent de la copie publique
        src = f.read_text(encoding="utf-8")
        for ip in re.findall(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.])", src):
            assert ip.startswith(("192.0.2.", "198.51.100.", "203.0.113.", "127.0.0.1", "0.0.0.0")), (f.name, ip)
        assert not re.search(r"\bprod[_-][a-z]", src, re.I), f.name
        for nom in re.findall(r"\b[a-z0-9-]+(?:\.[a-z0-9-]+)+\.(?:org|net|com|eu|fr|lab|lan|local|test)\b", src):
            assert nom.endswith((".example.org", ".example.net", ".exemple.test", ".example.test", ".exemple.lan", "vsphere.local")) \
                or nom in ("example.org", "example.net", "www.w3.org"), (f.name, nom)


def test_empreinte_des_scripts_de_collecte(dico):
    """L'empreinte SHA-256 de chaque script de collecte est affichée, sélectionnable, avec la commande de
    comparaison (Get-FileHash / sha256sum) en français et en anglais."""
    assert "s_.sha256" in APP and "sc-sha" in APP and "t('imp.comparer_sha')" in APP
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    assert re.search(r"\.sc-sha \{[^}]*user-select: all", css)
    for l in ("fr", "en"):
        assert "Get-FileHash" in dico[l]["imp.comparer_sha"] and "sha256sum" in dico[l]["imp.comparer_sha"]


def test_identite_approuvee_avant_identifiants():
    """Ajout d'une cible : l'identité (certificat, clé d'hôte, moteur SNMPv3) est relevée sans identifiant et
    approuvée avant l'étape des identifiants ; SNMP v2c exige l'acceptation explicite du risque."""
    assist = APP.split("function assistantCible")[1].split("function dialogueModifierCible")[0]
    assert assist.index("function etape3") < assist.index("function etape4")
    assert "read-identity" in assist and "identifiants" not in assist.split("read-identity")[0].split("function etape3")[1]
    assert "appro.approuvee()" in assist and "t('cible.err_approuver')" in assist
    assert "t('cible.err_v2c')" in APP and "v2c_accepte" in APP


def test_dossiers_et_modeles():
    """Écrans des dossiers et des modèles : routes déclarées, schémas d'une version redessinés en SVG par
    createElementNS (primitives rect / texte / ligne, classes préfixées fg-, jamais de SVG reçu injecté), textes du
    contenu en nœuds texte, suppressions confirmées en nommant l'objet, chapitres réordonnables à la souris et au
    clavier, variables cliquables, export / import du modèle en JSON, génération forcée possible."""
    for route in ("documents:", "document:", "templates:", "template:"):
        assert f"  {route} {{ fn: ecran" in APP, route
    fig = APP.split("function dessinerFigure")[1].split("\n}\n")[0]
    assert "s('svg'" in fig and "s('rect'" in fig and "s('text'" in fig and "s('path'" in fig
    assert "'fg-' + x" in APP.split("function classesFigure")[1].split("\n")[0]
    for f in ("rendreDocument", "rendreBloc", "rendreTableau", "rendreDifferences", "carteChapitreDiff"):
        bloc = APP.split("function " + f)[1].split("\nfunction ")[0]
        assert "innerHTML" not in bloc, f
    assert "t('dos.suppr_titre', { d: d.nom })" in APP and "t('mod.suppr_titre', { m: m.nom })" in APP
    assert "t('mod.retirer_titre', { c: titreCh(c) })" in APP
    assert "dragstart" in APP and "ev.altKey && (ev.key === 'ArrowUp'" in APP
    assert "setRangeText" in APP and "/api/v1/templates/import" in APP and "/export`" in APP
    assert "/generate${force ? '?force=1' : ''}" in APP
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    for cls in (".fig-svg .fg-n", ".fig-svg .fg-l-cable", ".fig-svg .fg-k-hote", ".doc-tbl-wrap", ".mod-grille", ".bi-grille"):
        assert cls in css, cls
    for theme in (":root {", ':root[data-theme="clair"] {'):
        assert "--fg-surface:" in css.split(theme)[1].split("}")[0], theme
