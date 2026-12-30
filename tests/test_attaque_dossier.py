# SPDX-License-Identifier: AGPL-3.0-or-later
"""Preuves de la revue de sécurité 0.0.1, angle attaquant (constats KP-ATK-*), sur le dossier d'exploitation :
contenu tiré de l'inventaire, modèles, rendus Word / PDF, versions, import d'un export kartovia. TestClient et
données synthétiques seulement, aucun réseau.

Chaque test est d'abord écrit en échec (constat ouvert), puis passe une fois la correction faite. Les tests marqués
« non-régression » passent déjà : ils figent une défense vérifiée par l'attaquant (balisage reportlab, bombe zlib)."""
import io
import json
import zlib

import pytest

from test_dossier import _modele_id, client, parc  # noqa: F401


def _import(c, exp: dict, nom: str = "kartovia"):
    k = c.post("/api/v1/targets", json={"nom": nom, "type": "import", "plateforme": "autre"}).json()
    r = c.post(f"/api/v1/imports/{k['id']}", content=json.dumps(exp).encode(),
               headers={"Content-Type": "application/json"})
    return k, r


def _vm(i: int, **k) -> dict:
    return {"id": i, "cible": "vc", "type": "vm", "ref": f"vm-{i}", "nom": f"vm-{i:04d}", "attributs": {"vcpu": 2},
            "mesures": {}} | k


# ------------------------------------------------------------------ KP-ATK-01 : taille du dossier sans borne globale
def test_atk01_budget_de_lignes_pour_tout_le_dossier(client, monkeypatch):
    """Un tableau est borné (MAX_LIGNES = 20 000) mais pas le dossier : un modèle de 80 chapitres « vm » sur un parc
    de 20 000 VM (un export kartovia de 10 Mio suffit) fait construire 1,6 M lignes en mémoire avant le refus à
    64 Mio ; GET /preview (simple lecteur) les renvoie. Mesuré : 8 chapitres x 20 000 VM = 148 Mo de réponse,
    780 Mo de RSS, 20 s ; rendu PDF ≈ 4 à 20 ms par ligne (2 000 lignes de cellules longues = 40 s).
    Attendu : budget global de lignes (contenu.MAX_LIGNES_DOSSIER), tableaux suivants coupés avec la note."""
    from app.dossier import contenu as C
    monkeypatch.setattr(C, "MAX_LIGNES_DOSSIER", 500, raising=True)        # avant correction : AttributeError
    _k, r = _import(client, {"kartovia": "0.0.1", "objets": [_vm(i) for i in range(60)], "liens": []})
    assert r.status_code == 200, r.text
    m = client.post("/api/v1/templates", json={"nom": "gros", "chapitres": [{"id": f"c{i}", "type": "vm"}
                                                                            for i in range(80)]}).json()
    d = client.post("/api/v1/documents", json={"nom": "gros", "modele_id": m["id"]}).json()
    doc = client.get(f"/api/v1/documents/{d['id']}/preview").json()
    tabs = [b for ch in doc["chapitres"] for b in ch["blocs"] if b.get("t") == "tableau"]
    assert sum(len(t["lignes"]) for t in tabs) <= 500
    assert any(t.get("note") for t in tabs)                               # coupure signalée dans le dossier


def test_atk05_budget_de_caracteres_pour_tout_le_dossier(client, monkeypatch):
    from app.dossier import contenu as C
    monkeypatch.setattr(C, "MAX_CARACTERES_DOSSIER", 3000)
    _k, r = _import(client, {"kartovia": "0.0.1", "objets": [_vm(i) for i in range(60)], "liens": []})
    assert r.status_code == 200, r.text
    m = client.post("/api/v1/templates", json={"nom": "long", "chapitres": [{"id": f"c{i}", "type": "vm"}
                                                                            for i in range(5)]}).json()
    d = client.post("/api/v1/documents", json={"nom": "long", "modele_id": m["id"]}).json()
    doc = client.get(f"/api/v1/documents/{d['id']}/preview").json()
    tabs = [b for ch in doc["chapitres"] for b in ch["blocs"] if b.get("t") == "tableau"]
    assert 0 < sum(len(str(c)) for t in tabs for li in t["lignes"] for c in li["cellules"]) <= 3000
    assert tabs[0]["lignes"] and tabs[-1].get("note") and tabs[-1]["vide"] == tabs[-1]["note"]


def test_atk01_budget_de_lignes_du_rapport_de_differences(monkeypatch):
    """Même borne pour le rapport de différences (Word / PDF, non mis en cache, rôle lecture) : 5 000 lignes
    modifiées x 12 colonnes = 60 000 lignes de tableau par chapitre, sans plafond global."""
    from app.dossier import contenu as C, difference as D
    monkeypatch.setattr(C, "MAX_LIGNES_DOSSIER", 500, raising=True)        # avant correction : AttributeError
    cols = [{"cle": f"c{i}", "titre": f"C{i}", "mesure": False} for i in range(4)]

    def doc(v):
        return {"format": C.FORMAT, "meta": {"numero": 1}, "garde": {}, "chapitres": [
            {"id": "vm", "titre": "VM", "blocs": [{"t": "tableau", "colonnes": cols, "lignes": [
                {"cle": f"o{i}", "cellules": [f"vm-{i}", v, v, v]} for i in range(300)]}]}]}
    rap = D.rapport(D.comparer(doc("a"), doc("b")))
    tabs = [b for ch in rap["chapitres"] for b in ch["blocs"] if b.get("t") == "tableau"]
    assert sum(len(t["lignes"]) for t in tabs) <= 500                     # avant correction : 900


# ------------------------------------------------------------------ KP-ATK-02 : demi-codets UTF-16 isolés → 500
@pytest.mark.parametrize("ou", ["modele", "dossier", "import"])
def test_atk02_demi_codet_isole_refuse_proprement(client, ou):
    """JSON « \\ud800 » : json.loads rend un demi-codet isolé, accepté par les validations (seuls ord < 32 refusés),
    puis l'écriture SQLite (UTF-8) lève UnicodeEncodeError → 500 et trace d'exception (modèle, nom de dossier,
    attribut d'un objet importé). Attendu : 400 lisible."""
    if ou == "modele":
        corps = ('{"nom":"m","chapitres":[{"id":"a","type":"texte","titre":"x\\ud800"}]}', "/api/v1/templates")
    elif ou == "dossier":
        corps = ('{"nom":"d\\ud800","modele_id":%d}' % _modele_id(client), "/api/v1/documents")
    else:
        k = client.post("/api/v1/targets", json={"nom": "k", "type": "import", "plateforme": "autre"}).json()
        corps = ('{"kartovia":"0.0.1","objets":[{"id":1,"cible":"vc","type":"vm","ref":"r","nom":"n",'
                 '"attributs":{"systeme":"\\ud800"}}],"liens":[]}', f"/api/v1/imports/{k['id']}")
    r = client.post(corps[1], content=corps[0].encode(), headers={"Content-Type": "application/json"})
    assert r.status_code == 400, r.text                                    # avant correction : UnicodeEncodeError


# ------------------------------------------------------------------ KP-ATK-03 : références kartovia ambiguës
@pytest.mark.parametrize("cas", ["id_double", "barre", "troncature"])
def test_atk03_export_kartovia_references_sans_collision(client, cas):
    """Export kartovia piégé : deux objets distincts fusionnés en silence (le dernier gagne) et liens / câbles
    redirigés vers le mauvais objet.
    - id_double : même « id » pour deux objets → par_id écrasé, les liens du premier vont au second ;
    - barre : (cible « a|b », ref « c ») et (cible « a », ref « b|c ») → même référence « a|b|c » ;
    - troncature : « cible|ref » coupé à 400 caractères → deux refs longues deviennent la même.
    Attendu : fichier refusé (400) ou deux objets distincts."""
    if cas == "id_double":
        objets = [_vm(1), _vm(1, ref="vm-autre", nom="autre")]
    elif cas == "barre":
        objets = [_vm(1, cible="a|b", ref="c", nom="un"), _vm(2, cible="a", ref="b|c", nom="deux")]
    else:
        objets = [_vm(1, ref="x" * 420 + "1", nom="un"), _vm(2, ref="x" * 420 + "2", nom="deux")]
    k, r = _import(client, {"kartovia": "0.0.1", "objets": objets, "liens": []})
    if cas == "id_double":                     # le lien d'un id en double ne peut pas être attribué : refus exigé
        assert r.status_code == 400, r.text
        return
    if r.status_code == 400:
        return
    assert r.status_code == 200, r.text
    o = client.get("/api/v1/objects", params={"cible": k["id"], "limite": 50}).json()["elements"]
    assert len(o) == 2, [x["nom"] for x in o]                             # avant correction : 1 (fusion)


# ------------------------------------------------------------------ non-régression : balisage reportlab partout
PIEGES = ['<img src="{png}" width="40" height="40"/>', '<a href="https://evil.example/x">clic</a>',
          '<link href="file:///etc/passwd">l</link>', '<font name="/etc/passwd" color="red">f</font>',
          '<para autoLeading="max"><b>p</b></para>', '&lt;img src="{png}"/&gt; &amp;#60; &#60;img/&#62;',
          '<onDraw name="drawTOCEntryEnd" label="1,0,None"/>', '<span backColor="url(https://evil.example)">s</span>']


def test_atk_nonregression_balisage_reportlab_dans_tous_les_champs(tmp_path):
    """Aucun champ du contenu (garde, titres, « ## », paragraphes, listes, notes, cellules, en-têtes de colonnes,
    pied) ne laisse passer une balise reportlab : pas d'image (fichier PNG local réel), pas de lien, pas d'appel
    nommé ; le texte reste lisible dans le Word."""
    from docx import Document
    from PIL import Image

    from app.dossier import rendu_docx, rendu_pdf
    png = tmp_path / "secret.png"
    Image.new("RGB", (8, 8), "red").save(png)
    for p in PIEGES:
        x = p.format(png=png)
        doc = {"format": "kompendo-dossier", "version": 1, "langue": "fr",
               "meta": {"horodatage": 0, "numero": 1, "date": "01/01/2027"},
               "garde": {k: x for k in ("titre", "sous_titre", "organisation", "auteur", "classification", "mention")},
               "options": {"table_des_matieres": True, "numeroter": True}, "pied": x,
               "chapitres": [{"id": "a", "type": "texte", "titre": x, "volatil": False, "blocs": [
                   {"t": "sous_titre", "texte": x}, {"t": "para", "texte": x}, {"t": "note", "texte": x},
                   {"t": "liste", "elements": [x]},
                   {"t": "tableau", "colonnes": [{"cle": "c", "titre": x, "mesure": False}],
                    "lignes": [{"cle": "l", "cellules": [x]}], "vide": "", "note": x}]}]}
        pdf = rendu_pdf.rendre(doc)
        assert b"/Subtype /Image" not in pdf and b"/URI" not in pdf and b"/Launch" not in pdf, x
        w = Document(io.BytesIO(rendu_docx.rendre(doc)))
        assert any(x in para.text for para in w.paragraphs), x


# ------------------------------------------------------------------ non-régression : bombe zlib dans une version
def test_atk_nonregression_bombe_zlib_bornee():
    from app.dossier import service as S
    bombe = zlib.compress(b" " * (S.MAX_CONTENU + 1024), 9)               # ~65 Kio compressés
    assert len(bombe) < 1_000_000
    with pytest.raises(S.ErreurDossier, match="trop gros"):
        S.decompresser(bombe)
    ok = S.decompresser(zlib.compress(b'{"a":1}') + b"reste")              # données après le flux : ignorées
    assert ok == {"a": 1}


# ------------------------------------------------------------------ non-régression : câbles kartovia hors de la source
def test_atk_nonregression_cables_kartovia_restent_dans_leur_source(client):
    """Un export piégé qui déclare un câble vers un objet absent du fichier, ou vers les ports d'une AUTRE source
    (même ref « cible|ref »), ne câble rien hors de la source importée."""
    ports = [{"id": 1, "cible": "sw", "type": "port_switch", "ref": "p1", "nom": "Gi1", "attributs": {}},
             {"id": 2, "cible": "sw", "type": "port_switch", "ref": "p2", "nom": "Gi2", "attributs": {}}]
    _ka, r = _import(client, {"kartovia": "0.0.1", "objets": ports, "liens": []}, "source-a")
    assert r.status_code == 200, r.text
    cable = {"type": "cable", "origine": "manuel", "attributs": {"etiquette": "PIEGE"}}
    piege = {"kartovia": "0.0.1", "objets": [ports[0]], "liens": [cable | {"source_id": 1, "dest_id": 2},     # 2 absent
                                                                   cable | {"source_id": 1, "dest_id": 999}]}
    _kb, r = _import(client, piege, "source-b")
    assert r.status_code == 200, r.text
    assert not r.json().get("cables_declares")
    assert client.get("/api/v1/cables").json() == []
