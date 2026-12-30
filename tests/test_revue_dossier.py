# SPDX-License-Identifier: AGPL-3.0-or-later
"""Non-régression des constats de la revue de sécurité 0.0.1 (docs/securite/0.0.1.md), angle application / API, sur
le dossier d'exploitation (modèles, dossiers, versions, rendus Word / PDF). TestClient seulement, aucun réseau. Les
preuves de l'angle attaquant sont dans tests/test_attaque_dossier.py."""
import hashlib
import io
import json
import zlib

import pytest
from fastapi.testclient import TestClient

from test_dossier import _dossier, _modele_id, client, parc  # noqa: F401


def _jeton(c, role):
    appli = c.main.socle.appli
    avant, appli.reauth_passerelle = appli.reauth_passerelle, True     # jeton créé par la passerelle
    r = c.post("/api/v1/access/tokens", json={"name": role, "role": role, "days": 1})
    appli.reauth_passerelle = avant
    assert r.status_code == 200, r.text
    return TestClient(c.main.app, headers={"Authorization": f"Bearer {r.json()['valeur']}",
                                           "X-Requested-With": "kompendo"})


def _doc_pdf(titre: str, sous_titre: str = "") -> dict:
    blocs = [{"t": "para", "texte": "x"}]
    if sous_titre:
        blocs.insert(0, {"t": "sous_titre", "texte": sous_titre})
    return {"format": "kompendo-dossier", "langue": "fr", "meta": {"horodatage": 0, "numero": 1, "date": "01/01/2026"},
            "garde": {"titre": "T"}, "options": {}, "chapitres": [{"titre": titre, "blocs": blocs}]}


# ------------------------------------------------------------------ KP-APP-01 : balisage reportlab dans le sommaire PDF
@pytest.mark.parametrize("champ", ["titre", "sous_titre"])
@pytest.mark.parametrize("piege", ['<img src="/etc/hostname" width="10" height="10"/> & <b>',   # fichier local lu
                                   '<a href="https://evil.example/x">clic</a>'])              # lien injecté
def test_app01_sommaire_pdf_echappe(champ, piege):
    from app.dossier import rendu_pdf
    doc = _doc_pdf(piege) if champ == "titre" else _doc_pdf("Chapitre", piege)
    pdf = rendu_pdf.rendre(doc)                        # avant correction : UnidentifiedImageError / lien /URI
    assert pdf.startswith(b"%PDF") and b"/URI" not in pdf and b"/Subtype /Image" not in pdf


# ------------------------------------------------------------------ KP-APP-02 : cache des fichiers et identifiants réutilisés
def test_app02_cache_pas_servi_a_un_autre_dossier(parc):
    a = _dossier(parc, nom="Dossier A")
    assert parc.post(f"/api/v1/documents/{a['id']}/generate").status_code == 200
    fa = parc.get(f"/api/v1/documents/{a['id']}/versions/1/file?format=docx")
    assert fa.status_code == 200
    assert parc.delete(f"/api/v1/documents/{a['id']}").status_code == 200
    b = _dossier(parc, nom="Dossier B", langue="en")      # même identifiant de dossier et de version (rowid repris)
    assert parc.post(f"/api/v1/documents/{b['id']}/generate").status_code == 200
    fb = parc.get(f"/api/v1/documents/{b['id']}/versions/1/file?format=docx")
    assert fb.status_code == 200
    assert hashlib.sha256(fb.content).hexdigest() != hashlib.sha256(fa.content).hexdigest()
    assert fb.headers["X-Kompendo-Sha256"] == hashlib.sha256(fb.content).hexdigest()
    attendu = parc.main.dossiers.fichier(b["id"], 1, "docx")[0]
    parc.main.dossiers._cache.clear()
    assert parc.main.dossiers.fichier(b["id"], 1, "docx")[0] == attendu == fb.content


# ------------------------------------------------------------------ KP-APP-03 : opérateur et effacement de l'historique
def test_app03_operateur_ne_reduit_pas_la_conservation(parc):
    d = _dossier(parc, conservation=10)
    for _ in range(3):
        assert parc.post(f"/api/v1/documents/{d['id']}/generate?force=1").status_code == 200
    op = _jeton(parc, "operator")
    r = op.put(f"/api/v1/documents/{d['id']}", json={"conservation": 1})
    assert r.status_code == 403, r.text
    assert len(parc.get(f"/api/v1/documents/{d['id']}/versions").json()) == 3      # rien d'effacé
    assert op.put(f"/api/v1/documents/{d['id']}", json={"conservation": 20}).status_code == 200   # augmenter : permis
    assert op.put(f"/api/v1/documents/{d['id']}", json={"conservation": 3}).status_code == 200    # sans effacement
    assert op.put(f"/api/v1/documents/{d['id']}", json={"nom": "Renommé"}).status_code == 200
    assert parc.put(f"/api/v1/documents/{d['id']}", json={"conservation": 1}).status_code == 200   # admin
    assert len(parc.get(f"/api/v1/documents/{d['id']}/versions").json()) == 1


# ------------------------------------------------------------------ KP-APP-04 : différence des textes en temps linéaire
def test_app04_difference_des_textes_bornee_en_temps():
    import time

    from app.dossier import difference as D

    def doc(lignes):
        return {"format": "kompendo-dossier", "meta": {}, "garde": {}, "chapitres": [
            {"id": "a", "titre": "a", "blocs": [{"t": "liste", "elements": lignes}]}]}
    t = time.monotonic()
    # avant correction (difflib.ndiff) : 400 lignes proches = 36 s ; 10 000 = des heures
    r = D.comparer(doc(["ab" * 5 + str(i) for i in range(10000)]), doc(["ba" * 5 + str(i) for i in range(10000)]))
    r2 = D.comparer(doc(["x"] * 10000), doc(["x", "y"] * 5000))
    assert time.monotonic() - t < 5
    assert len(r["chapitres"][0]["textes"]["retire"]) == D.MAX_ELEMENTS
    assert r2["chapitres"][0]["textes"] == {"retire": ["- x"] * 5000, "ajoute": ["- y"] * 5000}
    assert D._diff_lignes(["a", "b", "c", "a"], ["a", "c", "d"]) == (["b", "a"], ["d"])


# ------------------------------------------------------------------ KP-SYS-02 / KP-SYS-06 : schéma PNG borné (pour SYS)
def test_sys02_sys06_schema_png_borne():
    from PIL import Image

    from app.dossier import figures
    png = figures.png({"l": 20000, "h": 40000, "prims": [["texte", 10, 10, "x" * 100000, "t", "start", "400"]]})
    im = Image.open(io.BytesIO(png))
    assert im.width * im.height <= figures.MAX_PIXELS            # avant : échelle plancher 0,5 → 200 Mpx
    assert figures._court("x" * 100000) == "x" * (figures.MAX_TEXTE - 1) + "…"
    d = figures.dessin({"l": 100, "h": 100, "prims": [["texte", 1, 1, "y" * 5000, "t", "start", "400"]]}, 500, 500)
    assert len(d.contents[0].contents[1].contents[0].text) == figures.MAX_TEXTE


# ------------------------------------------------------------------ KP-SYS-05 : aucune URL ouverte par reportlab
def test_sys05_reportlab_sans_url():
    from reportlab import rl_config

    from app.dossier import rendu_pdf
    rendu_pdf.rendre(_doc_pdf("T"))
    assert rl_config.trustedSchemes == ["data"] and rl_config.trustedHosts == ["aucun.invalid"]


# ------------------------------------------------------------------ KP-SYS-03 : rendus lourds bornés
def test_sys03_rendus_bornes(parc, monkeypatch):
    from app.dossier import service
    d = _dossier(parc)
    assert parc.post(f"/api/v1/documents/{d['id']}/generate").status_code == 200
    ds = parc.main.dossiers
    monkeypatch.setattr(service, "ATTENTE_RENDU", 0.05)
    lecteur = _jeton(parc, "reader")
    for _ in range(service.RENDUS_SIMULTANES):
        assert ds._rendus.acquire(timeout=1)                     # places prises par des rendus en cours
    try:
        for url in (f"/api/v1/documents/{d['id']}/versions/1/file?format=pdf", f"/api/v1/documents/{d['id']}/preview",
                    f"/api/v1/documents/{d['id']}/diff?a=1&b=1",
                    f"/api/v1/documents/{d['id']}/diff/file?a=1&b=1&format=docx"):
            r = lecteur.get(url)
            assert r.status_code == 503 and r.json()["key"] == "dossier.occupe", url
        r = parc.post(f"/api/v1/documents/{d['id']}/generate?force=1")
        assert r.status_code == 503
        # tâche de fond : occupé = repris au tour suivant, aucune erreur ni échéance avancée
        parc.main.base.ecrire("UPDATE dossiers SET derniere_verification=0")
        assert ds.tour() == 0
        assert parc.get(f"/api/v1/documents/{d['id']}").json()["erreur"] is None
    finally:
        for _ in range(service.RENDUS_SIMULTANES):
            ds._rendus.release()
    assert lecteur.get(f"/api/v1/documents/{d['id']}/versions/1/file?format=pdf").status_code == 200


# ------------------------------------------------------------------ KP-SYS-04 : réserve de place sur le disque de données
def test_sys04_reserve_disque(parc):
    d = _dossier(parc)
    parc.main.dossiers.reserve = 1 << 62                          # disque « plein »
    try:
        r = parc.post(f"/api/v1/documents/{d['id']}/generate")
        assert r.status_code == 507 and r.json()["key"] == "dossier.place"
        assert parc.get(f"/api/v1/documents/{d['id']}/versions").json() == []
    finally:
        parc.main.dossiers.reserve = 1 << 30
    assert parc.post(f"/api/v1/documents/{d['id']}/generate").status_code == 200


# ------------------------------------------------------------------ KP-APP-05 : erreurs et cas limites de l'API
def test_app05_erreurs_et_cas_limites(parc):
    d = _dossier(parc)
    ds = parc.main.dossiers
    n = len(ds._verrous)
    for i in (987654, 987655):
        assert parc.post(f"/api/v1/documents/{i}/generate").status_code == 404
    assert len(ds._verrous) == n                                  # aucun verrou créé pour un identifiant inconnu
    r = parc.get(f"/api/v1/documents/{d['id']}/versions/99", headers={"Accept-Language": "en"})
    assert r.status_code == 404 and "introuvable introuvable" not in r.text
    r = parc.get("/api/v1/templates/999", headers={"Accept-Language": "fr"})
    assert r.status_code == 404 and r.json()["detail"] == "Modèle introuvable"
    r = parc.get(f"/api/v1/documents/{d['id']}/versions/99", headers={"Accept-Language": "en"})
    assert r.json()["detail"] == "Version not found"
    assert parc.get(f"/api/v1/documents/{d['id']}/versions/1/file?format=exe").status_code == 400
    assert parc.get(f"/api/v1/documents/{d['id']}/versions/{2**70}").status_code in (400, 422)
    # dossier supprimé pendant la génération : 404, pas d'erreur 500 ni de version orpheline
    vrai = ds.construire

    def construire_puis_supprimer(did, quand=None):
        doc = vrai(did, quand)
        parc.main.base.ecrire("DELETE FROM dossiers WHERE id=?", (did,))
        return doc
    ds.construire = construire_puis_supprimer
    try:
        assert parc.post(f"/api/v1/documents/{d['id']}/generate").status_code == 404
    finally:
        ds.construire = vrai
    assert parc.main.base.un("SELECT count(*) AS n FROM versions")["n"] == 0


# ------------------------------------------------------------------ KP-APP-06 : source supprimée du périmètre
def test_app06_source_supprimee_du_perimetre(parc):
    cibles = parc.get("/api/v1/targets").json()
    d = _dossier(parc, perimetre=[cibles[0]["id"], cibles[1]["id"]])
    assert parc.delete(f"/api/v1/targets/{cibles[0]['id']}").status_code == 200
    r = parc.put(f"/api/v1/documents/{d['id']}", json={"nom": "Renommé"})     # avant : 400 « source inconnue »
    assert r.status_code == 200 and r.json()["perimetre"] == [cibles[1]["id"]]
    assert parc.put(f"/api/v1/documents/{d['id']}", json={"perimetre": [cibles[0]["id"]]}).status_code == 400


# ------------------------------------------------------------------ rôles réels des nouvelles routes (jetons d'API)
def test_roles_reels_des_routes_du_dossier(parc):
    d = _dossier(parc)
    mid = _modele_id(parc)
    assert parc.post(f"/api/v1/documents/{d['id']}/generate").status_code == 200
    lecteur, op = _jeton(parc, "reader"), _jeton(parc, "operator")
    for meth, url in (("POST", f"/api/v1/documents/{d['id']}/generate"), ("PUT", f"/api/v1/documents/{d['id']}"),
                      ("POST", "/api/v1/documents"), ("POST", "/api/v1/templates"),
                      ("POST", "/api/v1/templates/import"), ("PUT", f"/api/v1/templates/{mid}")):
        assert lecteur.request(meth, url, json={}).status_code == 403, url
    for url in (f"/api/v1/documents/{d['id']}", f"/api/v1/templates/{mid}"):
        assert op.delete(url).status_code == 403, url
    for url in (f"/api/v1/documents/{d['id']}/versions/1/file?format=pdf", f"/api/v1/documents/{d['id']}/versions",
                f"/api/v1/templates/{mid}/export", f"/api/v1/documents/{d['id']}/diff?a=1&b=1"):
        assert lecteur.get(url).status_code == 200, url
    # CSRF : écriture par cookie sans X-Requested-With refusée (socle)
    sans = TestClient(parc.main.app, headers={"X-Kompendo-Cle": "cle-de-test-passerelle"})
    assert sans.post(f"/api/v1/documents/{d['id']}/generate").status_code == 403
    r = lecteur.get(f"/api/v1/documents/{d['id']}/versions/1/file?format=pdf")
    assert r.headers["Content-Disposition"] == 'attachment; filename="DTSI-essai-v1.pdf"'
    assert r.headers["Cache-Control"] == "no-store"


def test_kp_atk_04_schemas_bornes(parc, monkeypatch):
    """KP-ATK-04 : 8 schémas au plus par modèle ; une vue dessinée une seule fois par dossier et une seule image
    Word par figure identique ; schéma au-delà de MAX_PRIMITIVES remplacé par une note."""
    from app.dossier import contenu as C, modele as M, rendu_docx, figures
    m = M.defaut()
    with pytest.raises(ValueError, match="8 schémas"):
        M.valider(m | {"chapitres": [{"id": f"s{i}", "type": "schema", "vue": "virtuel"} for i in range(9)]})
    mo = m | {"chapitres": [{"id": f"s{i}", "type": "schema", "vue": "virtuel"} for i in range(8)]}
    M.valider(mo)
    appels = []
    vrai = C.schemas.dessiner
    monkeypatch.setattr(C.schemas, "dessiner", lambda *a, **k: appels.append(a[1]) or vrai(*a, **k))
    d = C.construire(parc.main.base, mo, "fr", None)
    assert appels == ["virtuel"]
    pngs = []
    vrai_png = figures.png
    monkeypatch.setattr(figures, "png", lambda b, *a: pngs.append(1) or vrai_png(b, *a))
    # contenu relu depuis la base (JSON) : figures égales mais objets distincts
    rendu_docx.rendre(json.loads(json.dumps(d)))
    assert len(pngs) == 1
    monkeypatch.setattr(C, "MAX_PRIMITIVES", 5)
    d = C.construire(parc.main.base, mo, "en", None)
    b = d["chapitres"][0]["blocs"][0]
    assert b["t"] == "note" and "too large" in b["texte"]
