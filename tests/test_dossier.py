# SPDX-License-Identifier: AGPL-3.0-or-later
"""Dossier d'exploitation : modèle (validation, bornes, variables), contenu tiré du parc de démonstration, rendu
Word et PDF (fichiers valides, déterministes, schémas compris, échappement), versions (nouvelle seulement si le
contenu change, mesures ignorées, conservation), différences, planification, import d'un export kartovia, API et
rôles."""
import datetime as dt
import io
import json
import sys
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "demo"))
import demo  # noqa: E402

H = {"X-Kompendo-Cle": "cle-de-test-passerelle", "X-Requested-With": "kompendo"}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("KOMPENDO_DONNEES", str(tmp_path / "donnees"))
    monkeypatch.setenv("KOMPENDO_CLE_PASSERELLE", "cle-de-test-passerelle")
    monkeypatch.setenv("KOMPENDO_DEPOT_MAJ", "")
    import importlib

    from app import main
    importlib.reload(main)
    with TestClient(main.app, headers=H) as c:
        c.main = main
        yield c


@pytest.fixture()
def parc(client):
    client.ids = demo.remplir(client, etapes=1)
    return client


def _modele_id(c) -> int:
    return c.get("/api/v1/templates").json()[0]["id"]


def _dossier(c, **k) -> dict:
    r = c.post("/api/v1/documents", json={"nom": "DTSI essai", "modele_id": _modele_id(c)} | k)
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------------------------------------- modèle
def test_modele_defaut_valide_et_bornes():
    from app.dossier import modele as M
    m = M.defaut()
    assert M.valider(m) == m
    assert {c["type"] for c in m["chapitres"]} >= {"hotes", "vm", "stockage", "cablage", "schema", "texte"}
    for mauvais, motif in [
        ({**m, "nom": ""}, "nom"),
        ({**m, "inconnu": 1}, "clé inconnue"),
        ({**m, "chapitres": []}, "chapitres"),
        ({**m, "chapitres": [{"id": "a", "type": "bidon"}]}, "inconnu"),
        ({**m, "chapitres": [{"id": "a", "type": "texte"}, {"id": "a", "type": "texte"}]}, "double"),
        ({**m, "chapitres": [{"id": "A B", "type": "texte"}]}, "identifiant"),
        ({**m, "chapitres": [{"id": "a", "type": "hotes", "colonnes": ["nom", "mdp"]}]}, "colonnes"),
        ({**m, "chapitres": [{"id": "a", "type": "schema", "vue": "voisinage"}]}, "vue"),
        ({**m, "chapitres": [{"id": "a", "type": "texte", "texte": "x" * 20001}]}, "20000"),
        ({**m, "chapitres": [{"id": "a", "type": "texte", "texte": "a\x00b"}]}, "contrôle"),
        ({**m, "chapitres": [{"id": "a", "type": "changements", "jours": 0}]}, "jours"),
        ({**m, "chapitres": [{"id": "a", "type": "texte", "titre": {"de": "x"}}]}, "fr"),
        ({**m, "chapitres": [{"id": str(i), "type": "texte"} for i in range(81)]}, "80"),
    ]:
        with pytest.raises(ValueError, match=motif):
            M.valider(mauvais)


def test_variables_remplacees_jamais_evaluees():
    from app.dossier import contenu as C
    v = {"organisation": "ACME", "nb_vm": 3}
    assert C.remplacer("{{ organisation }} : {{nb_vm}} VM", v) == "ACME : 3 VM"
    assert C.remplacer("{{__class__}} {{nb_vm.real}} {organisation}", v) == "{{__class__}} {{nb_vm.real}} {organisation}"
    b = C.blocs_texte("Intro\nsuite\n\n## Titre\n- un\n- deux\nfin")
    assert [x["t"] for x in b] == ["para", "sous_titre", "liste", "para"]
    assert b[0]["texte"] == "Intro suite" and b[2]["elements"] == ["un", "deux"]


# ---------------------------------------------------------------------------------------------- contenu
def test_contenu_du_parc_et_empreinte_stable(parc):
    from app.dossier import contenu as C, modele as M
    m = parc.main
    d1 = C.construire(m.base, M.defaut(), "fr", None, {"maintenant": 1_800_000_000})
    d2 = C.construire(m.base, M.defaut(), "fr", None, {"maintenant": 1_800_086_400})   # le lendemain
    assert C.empreinte(d1) == C.empreinte(d2)              # la date ne compte pas
    ch = {c["id"]: c for c in d1["chapitres"]}
    lignes = {k: [b for b in c["blocs"] if b["t"] == "tableau"] for k, c in ch.items()}
    noms_hotes = {x["cellules"][0] for x in lignes["hotes"][0]["lignes"]}
    assert {"esx-01", "esx-02", "esx-03", "pve-01", "hv-01", "kvm-01"} <= noms_hotes
    assert len(lignes["cablage"][0]["lignes"]) >= 3
    assert any(b["t"] == "figure" and b["prims"] for b in ch["schema-virtuel"]["blocs"])
    assert ch["changements"]["volatil"] and ch["annexe"]["volatil"]
    # {{date}} et {{version}} restent pour le rendu : le texte « Objet du document » ne change pas d'un jour à l'autre
    assert "{{date}}" in json.dumps(ch["objet"]["blocs"])
    en = C.construire(m.base, M.defaut(), "en", None)
    assert en["chapitres"][2]["titre"] == "Infrastructure summary"


def test_perimetre_et_filtre_de_plateforme(parc):
    from app.dossier import contenu as C, modele as M
    m = parc.main
    mo = M.defaut()
    mo["chapitres"] = [{"id": "h", "type": "hotes", "colonnes": ["nom", "plateforme"]},
                       {"id": "v", "type": "vm", "plateformes": ["proxmox"]}]
    d = C.construire(m.base, mo, "fr", [parc.ids["cluster-prod"]])
    noms = [x["cellules"][0] for x in d["chapitres"][0]["blocs"][0]["lignes"]]
    assert noms == ["esx-01", "esx-02", "esx-03"]
    assert d["chapitres"][0]["blocs"][0]["colonnes"][1]["titre"] == "Plateforme"
    assert d["chapitres"][1]["blocs"][0]["lignes"] == []         # pas de VM Proxmox dans ce périmètre


def test_colonnes_mesure_hors_empreinte(parc):
    from app.dossier import contenu as C, modele as M
    m = parc.main
    d = C.construire(m.base, M.defaut(), "fr", None)
    e = C.empreinte(d)
    ch = next(c for c in d["chapitres"] if c["id"] == "vm")
    t = ch["blocs"][0]
    i = [c["cle"] for c in t["colonnes"]].index("etat")
    t["lignes"][0]["cellules"][i] = "éteinte"
    assert C.empreinte(d) == e
    j = [c["cle"] for c in t["colonnes"]].index("vcpu")
    t["lignes"][0]["cellules"][j] = "64"
    assert C.empreinte(d) != e


# ---------------------------------------------------------------------------------------------- rendu
def _doc(parc, lg="fr"):
    from app.dossier import contenu as C, modele as M
    d = C.construire(parc.main.base, M.defaut(), lg, None, {"dossier": "Essai", "kompendo": "0.0.1",
                                                           "maintenant": 1_800_000_000})
    d["meta"] |= {"numero": 3, "empreinte": C.empreinte(d)}
    return d


def test_rendu_word_valide_deterministe_et_complet(parc):
    from docx import Document
    from app.dossier import rendu_docx
    d = _doc(parc)
    a = rendu_docx.rendre(d)
    assert a == rendu_docx.rendre(d)                       # même version = même fichier
    z = zipfile.ZipFile(io.BytesIO(a))
    assert z.testzip() is None and "word/document.xml" in z.namelist()
    assert sum(1 for n in z.namelist() if n.startswith("word/media/") and n.endswith(".png")) == 4   # 4 schémas
    assert all(i.date_time == (2027, 1, 15, 8, 0, 0) for i in z.infolist())
    w = Document(io.BytesIO(a))
    textes = "\n".join(p.text for p in w.paragraphs)
    assert "1. Objet du document" in textes and "{{date}}" not in textes and "15/01/2027" in textes
    assert w.core_properties.revision == 3 and w.core_properties.title == "Dossier d'exploitation"
    cellules = {c.text for t in w.tables for r in t.rows for c in r.cells}
    assert {"esx-01", "cluster-prod", "ethernet1/1/1"} <= cellules
    xml = z.read("word/document.xml").decode()
    assert 'w:instr="TOC' in xml and "w:tblHeader" in xml
    assert b"w:updateFields" in z.read("word/settings.xml")


def test_rendu_pdf_valide_deterministe(parc):
    from app.dossier import rendu_pdf
    d = _doc(parc, "en")
    a = rendu_pdf.rendre(d)
    assert a.startswith(b"%PDF-") and a.rstrip().endswith(b"%%EOF")
    assert a == rendu_pdf.rendre(d)
    assert b"/Outlines" in a                               # signets des chapitres


def test_rendu_echappe_les_textes_hostiles(parc):
    """Un nom d'objet venu d'un équipement ne peut pas injecter de balise reportlab ni casser le XML de Word."""
    from docx import Document
    from app.dossier import rendu_docx, rendu_pdf
    d = _doc(parc)
    hostile = '<a href="file:///etc/passwd">x</a> <img src="/etc/shadow"/> & \x01\x0b'
    d["chapitres"][0]["blocs"].append({"t": "para", "texte": hostile})
    d["chapitres"][2]["blocs"][0]["lignes"][0]["cellules"][0] = hostile
    p = rendu_pdf.rendre(d)
    assert b"/URI" not in p and b"/Subtype /Image" not in p      # ni lien ni image injectés (schémas vectoriels)
    w = Document(io.BytesIO(rendu_docx.rendre(d)))
    assert any('<a href="file:///etc/passwd">' in x.text for x in w.paragraphs)


def test_figures_png_et_vectoriel():
    from app.dossier import figures
    fig = {"l": 300, "h": 120, "prims": [["rect", 10, 10, 100, 40, "n k-hote", 4],
                                         ["texte", 20, 35, "hôte — é", "t", "start", "600"],
                                         ["ligne", 110, 30, 250, 90, "l-mac"], ["bidon"], ["rect", "x"]]}
    p = figures.png(fig)
    assert p.startswith(b"\x89PNG")
    from PIL import Image
    assert Image.open(io.BytesIO(p)).size == (600, 240)
    dr = figures.dessin(fig, 150, 1000)
    assert round(dr.width) == 150 and round(dr.height) == 60          # réduit à la largeur, jamais agrandi
    assert figures.dessin(fig, 2000, 2000).width == 300


# ---------------------------------------------------------------------------------------------- versions, API
def test_versions_seulement_si_changement(parc):
    d = _dossier(parc)
    r = parc.post(f"/api/v1/documents/{d['id']}/generate").json()
    assert r["cree"] and r["version"]["numero"] == 1
    r = parc.post(f"/api/v1/documents/{d['id']}/generate").json()
    assert not r["cree"] and r["version"]["numero"] == 1          # rien n'a changé
    assert parc.post(f"/api/v1/documents/{d['id']}/generate?force=1").json()["version"]["numero"] == 2
    # 2e collecte du parc de démonstration : VM ajoutée, supprimée, agrandie, déplacée
    for nom, _p, f in demo.CIBLES:
        parc.post(f"/api/v1/imports/{parc.ids[nom]}", content=json.dumps(f(2)).encode(),
                  headers={"Content-Type": "application/json"}).raise_for_status()
    r = parc.post(f"/api/v1/documents/{d['id']}/generate").json()
    assert r["cree"] and r["version"]["numero"] == 3
    res = r["version"]["resume"]
    assert res["la"] + res["lr"] + res["lm"] > 0
    v = parc.get(f"/api/v1/documents/{d['id']}/versions").json()
    assert [x["numero"] for x in v] == [3, 2, 1] and all("contenu" not in x for x in v)
    diff = parc.get(f"/api/v1/documents/{d['id']}/diff", params={"a": 1, "b": 3}).json()
    assert not diff["identique"] and any(c["id"] == "vm" for c in diff["chapitres"])
    vm = next(c for c in diff["chapitres"] if c["id"] == "vm")["tableaux"][0]
    assert vm["n_ajouts"] >= 1 and vm["n_retraits"] >= 1 and vm["n_modifs"] >= 1
    assert parc.get(f"/api/v1/documents/{d['id']}/diff", params={"a": 1, "b": 2}).json()["identique"]
    for fmt, debut in (("docx", b"PK"), ("pdf", b"%PDF")):
        f = parc.get(f"/api/v1/documents/{d['id']}/versions/3/file", params={"format": fmt})
        assert f.status_code == 200 and f.content.startswith(debut)
        assert 'filename="DTSI-essai-v3.' in f.headers["content-disposition"]
        assert f.headers["x-kompendo-sha256"] == parc.get(f"/api/v1/documents/{d['id']}/versions/3/file",
                                                           params={"format": fmt}).headers["x-kompendo-sha256"]
        g = parc.get(f"/api/v1/documents/{d['id']}/diff/file", params={"a": 1, "b": 3, "format": fmt})
        assert g.status_code == 200 and g.content.startswith(debut)
    assert parc.get(f"/api/v1/documents/{d['id']}/versions/3/file", params={"format": "exe"}).status_code == 400
    assert parc.get(f"/api/v1/documents/{d['id']}/versions/99").status_code == 404


def test_conservation_et_tour_au_changement(parc):
    m = parc.main
    d = _dossier(parc, conservation=2)
    assert m.dossiers.tour() == 1                                 # collectes déjà faites : 1re version
    assert m.dossiers.tour() == 0                                 # rien de nouveau
    for _ in range(3):
        parc.post(f"/api/v1/documents/{d['id']}/generate?force=1")
    assert [x["numero"] for x in parc.get(f"/api/v1/documents/{d['id']}/versions").json()] == [4, 3]
    # une collecte réussie après la dernière vérification : reconstruit (sans nouvelle version : même contenu)
    avant = parc.get(f"/api/v1/documents/{d['id']}").json()["derniere_verification"]
    m.base.ecrire("UPDATE collectes SET fin=? WHERE id=(SELECT max(id) FROM collectes)", (avant + 0.5,))
    import time
    time.sleep(0.6)
    assert m.dossiers.tour() == 0
    assert parc.get(f"/api/v1/documents/{d['id']}").json()["derniere_verification"] > avant


def test_planification():
    from app.dossier import planification as P
    t = dt.datetime(2026, 12, 28, 10, 30).timestamp()                     # lundi
    f = lambda p: dt.datetime.fromtimestamp(P.prochaine(p, t))  # noqa: E731
    assert f({"mode": "quotidien", "heure": 6}) == dt.datetime(2026, 12, 29, 6)
    assert f({"mode": "quotidien", "heure": 11}) == dt.datetime(2026, 12, 28, 11)
    assert f({"mode": "hebdomadaire", "jour": 1, "heure": 6}) == dt.datetime(2027, 1, 4, 6)
    assert f({"mode": "hebdomadaire", "jour": 5, "heure": 6}) == dt.datetime(2027, 1, 1, 6)
    assert f({"mode": "mensuel", "jour": 1, "heure": 6}) == dt.datetime(2027, 1, 1, 6)
    assert f({"mode": "mensuel", "jour": 28, "heure": 23}) == dt.datetime(2026, 12, 28, 23)
    assert P.prochaine({"mode": "changement"}, t) is None and P.prochaine({"mode": "manuel"}, t) is None
    for p in ({"mode": "x"}, {"heure": 24}, {"mode": "hebdomadaire", "jour": 8}, {"jour": 29}, {"toujours": 1},
              {"autre": 1}):
        with pytest.raises(ValueError):
            P.valider(p)


def test_tour_planifie_toujours(parc):
    m = parc.main
    d = _dossier(parc, planification={"mode": "quotidien", "heure": 6, "toujours": True})
    m.base.ecrire("UPDATE dossiers SET prochaine=? WHERE id=?", (m.maintenant() - 1, d["id"]))
    assert m.dossiers.tour() == 1
    m.base.ecrire("UPDATE dossiers SET prochaine=? WHERE id=?", (m.maintenant() - 1, d["id"]))
    assert m.dossiers.tour() == 1                              # toujours : nouvelle version même sans changement
    v = parc.get(f"/api/v1/documents/{d['id']}/versions").json()
    assert [x["declencheur"] for x in v] == ["planifie", "planifie"]
    assert parc.get(f"/api/v1/documents/{d['id']}").json()["prochaine"] > m.maintenant()


def test_validation_des_dossiers_et_modeles(parc):
    mid = _modele_id(parc)
    for x in ({"nom": "", "modele_id": mid}, {"nom": "a", "modele_id": 999}, {"nom": "a", "modele_id": mid,
                                                                             "langue": "de"},
              {"nom": "a", "modele_id": mid, "perimetre": [9999]}, {"nom": "a", "modele_id": mid, "conservation": 0},
              {"nom": "a", "modele_id": mid, "planification": {"mode": "x"}}, {"nom": "a", "modele_id": mid, "z": 1},
              {"nom": "a", "modele_id": True}):
        assert parc.post("/api/v1/documents", json=x).status_code == 400, x
    d = _dossier(parc)
    assert parc.post("/api/v1/documents", json={"nom": "DTSI essai", "modele_id": mid}).status_code == 409
    m = parc.get(f"/api/v1/templates/{mid}").json()["contenu"]
    m2 = parc.post("/api/v1/templates", json=m | {"nom": "Copie"}).json()
    assert parc.post("/api/v1/templates", json=m | {"nom": "Copie"}).status_code == 409
    assert parc.post("/api/v1/templates", json=m | {"chapitres": [{"id": "x", "type": "bidon"}]}).status_code == 400
    assert parc.delete(f"/api/v1/templates/{mid}").status_code == 409            # utilisé par le dossier
    exp = parc.get(f"/api/v1/templates/{m2['id']}/export")
    assert exp.status_code == 200 and json.loads(exp.content)["format"] == "kompendo-modele"
    assert parc.post("/api/v1/templates/import", content=exp.content.replace(b'"Copie"', b'"Importe"'),
                     headers={"Content-Type": "application/json"}).status_code == 200
    assert parc.put(f"/api/v1/documents/{d['id']}", json={"modele_id": m2["id"]}).status_code == 200
    assert parc.delete(f"/api/v1/templates/{mid}").status_code == 200
    cat = parc.get("/api/v1/templates/catalog").json()
    assert "hotes" in cat["chapitres"] and "organisation" in cat["variables"]


def test_roles(parc):
    """Lecteur : consulter et télécharger ; opérateur : modèles, dossiers, générer ; suppression : admin."""
    m = parc.main
    for meth, chemin, role in (("POST", "/api/v1/documents/1/generate", "operator"),
                               ("PUT", "/api/v1/templates/1", "operator"),
                               ("DELETE", "/api/v1/documents/1", "admin"), ("DELETE", "/api/v1/templates/1", "admin"),
                               ("GET", "/api/v1/documents/1/versions/1/file", "reader")):
        assert m.socle.role_requis(meth, chemin) == role, chemin


def test_import_export_kartovia(parc):
    """Export JSON de kartovia → source « import » de plateforme « autre » : objets, liens (hors déduits), câbles
    déclarés à la main repris."""
    exp = {"kartovia": "0.0.1", "date": "20261228-1000", "objets": [
        {"id": 1, "cible_id": 1, "cible": "vc", "plateforme": "vmware", "type": "hote", "ref": "host-1", "nom": "esx-k",
         "attributs": {"coeurs": 32}, "mesures": {}, "present": 1},
        {"id": 2, "cible_id": 1, "cible": "vc", "plateforme": "vmware", "type": "vm", "ref": "vm-1", "nom": "vm-k",
         "attributs": {"vcpu": 2}, "mesures": {"etat": "poweredOn"}, "present": 1},
        {"id": 3, "cible_id": 1, "cible": "vc", "plateforme": "vmware", "type": "interface", "ref": "host-1:vmnic0",
         "nom": "vmnic0", "attributs": {}, "mesures": {}, "present": 1},
        {"id": 4, "cible_id": 2, "cible": "sw", "plateforme": "reseau", "type": "port_switch", "ref": "port:Gi1",
         "nom": "Gi1", "attributs": {}, "mesures": {}, "present": 1},
        {"id": 5, "cible_id": 1, "cible": "vc", "plateforme": "vmware", "type": "vm", "ref": "vm-old", "nom": "vieux",
         "attributs": {}, "mesures": {}, "present": 0}],
        "liens": [{"source_id": 2, "type": "heberge_par", "dest_id": 1, "origine": "collecte", "attributs": {}},
                  {"source_id": 3, "type": "interface_de", "dest_id": 1, "origine": "collecte", "attributs": {}},
                  {"source_id": 3, "type": "cable", "dest_id": 4, "origine": "manuel",
                   "attributs": {"etiquette": "C-12"}},
                  {"source_id": 3, "type": "mac_vue_sur", "dest_id": 4, "origine": "deduit", "attributs": {}}]}
    k = parc.post("/api/v1/targets", json={"nom": "kartovia", "type": "import", "plateforme": "autre"}).json()
    r = parc.post(f"/api/v1/imports/{k['id']}", content=json.dumps(exp).encode(),
                  headers={"Content-Type": "application/json"})
    assert r.status_code == 200, r.text
    assert r.json()["cables_declares"] == 1
    o = parc.get("/api/v1/objects", params={"cible": k["id"], "limite": 50}).json()["elements"]
    assert {x["nom"] for x in o} == {"esx-k", "vm-k", "vmnic0", "Gi1"}
    vm = next(x for x in o if x["nom"] == "vm-k")
    assert vm["ref"] == "vc|vm-1" and vm["attributs"]["plateforme"] == "vmware"
    assert parc.get("/api/v1/cables").json()[0]["etiquette"] == "C-12"
    # plateforme de la source exigée, format contrôlé
    autre = parc.post("/api/v1/targets", json={"nom": "k2", "type": "import", "plateforme": "vmware"}).json()
    assert parc.post(f"/api/v1/imports/{autre['id']}", content=json.dumps(exp).encode(),
                     headers={"Content-Type": "application/json"}).status_code == 400
    mauvais = exp | {"objets": [exp["objets"][0] | {"type": "bidon"}]}
    assert parc.post(f"/api/v1/imports/{k['id']}", content=json.dumps(mauvais).encode(),
                     headers={"Content-Type": "application/json"}).status_code == 400
