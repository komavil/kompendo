# SPDX-License-Identifier: AGPL-3.0-or-later
"""API de bout en bout (TestClient) avec le parc de démonstration (tools/demo/demo.py, fichiers importés) : accès,
cibles et identité exigée (TLS, SSH, SNMPv3), identifiants jamais renvoyés et effacés quand l'identité change,
import, objets, recherche (nom, IP, MAC dans toutes les écritures, opérateurs FTS neutralisés), changements, câbles
déclarés et rôles, schémas SVG (lisibilité, thème, échappement), export CSV sans formule, réglages bornés,
scripts de collecte, sauvegarde (.kbak) décrite."""
import csv
import io
import json
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "demo"))
import demo  # noqa: E402

H = {"X-Kompendo-Cle": "cle-de-test-passerelle", "X-Requested-With": "kompendo"}
E = "ab" * 32


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("KOMPENDO_DONNEES", str(tmp_path / "donnees"))
    monkeypatch.setenv("KOMPENDO_CLE_PASSERELLE", "cle-de-test-passerelle")
    monkeypatch.setenv("KOMPENDO_DEPOT_MAJ", "")      # aucun appel GitHub pendant les tests
    import importlib

    from app import main
    importlib.reload(main)
    with TestClient(main.app, headers=H) as c:
        c.main = main
        yield c


@pytest.fixture()
def parc(client):
    client.ids = demo.remplir(client)
    return client


def test_acces(client):
    assert client.get("/api/v1/health").json() == {"ok": True, "version": client.main.VERSION, "appli": "kompendo"}
    nu = TestClient(client.main.app)
    assert nu.get("/api/v1/objects").status_code == 401
    assert nu.get("/api/v1/diagrams/reseau").status_code == 401
    assert client.post("/api/v1/targets", json={}, headers={"X-Requested-With": ""}).status_code == 403


def test_identite_exigee_et_identifiants(client):
    base = {"nom": "vc", "type": "vsphere", "plateforme": "vmware", "hote": "192.0.2.10"}
    r = client.post("/api/v1/targets", json=base)
    assert r.status_code == 400 and r.json()["key"] == "kl.identite_requise"
    c = client.post("/api/v1/targets", json=base | {"empreinte": E, "identifiants": {"utilisateur": "lecteur",
                                                                                     "mot_de_passe": "Mdp-42-x"}})
    assert c.status_code == 200, c.text
    c = c.json()
    assert c["identifiants"] is True and "secret" not in c and "Mdp-42-x" not in json.dumps(client.get(
        "/api/v1/targets").json())
    assert client.put(f"/api/v1/targets/{c['id']}", json={"hote": "192.0.2.11"}).status_code == 400
    r = client.put(f"/api/v1/targets/{c['id']}", json={"hote": "192.0.2.11", "empreinte": "cd" * 32}).json()
    assert r["identifiants"] is False                                        # effacés : nouvel équipement
    assert client.put(f"/api/v1/targets/{c['id']}", json={"type": "proxmox"}).status_code == 400


def test_identite_ssh_et_snmp(client):
    r = client.post("/api/v1/targets", json={"nom": "kvm", "type": "ssh_linux", "plateforme": "kvm",
                                             "hote": "kvm-01.exemple.test"})
    assert r.json()["key"] == "kl.identite_requise"
    r = client.post("/api/v1/targets", json={"nom": "kvm", "type": "ssh_linux", "plateforme": "kvm",
                                             "hote": "kvm-01.exemple.test",
                                             "cle_hote": "SHA256:" + "A" * 43})
    assert r.status_code == 200, r.text
    snmp = {"nom": "sw", "type": "snmp", "plateforme": "reseau", "hote": "192.0.2.2"}
    assert client.post("/api/v1/targets", json=snmp).json()["key"] == "kl.identite_requise"
    r = client.post("/api/v1/targets", json=snmp | {"moteur_snmp": "80:00:1F:88:80:AA:BB:CC:DD"})
    assert r.status_code == 200 and r.json()["moteur_snmp"] == "80001f8880aabbccdd"
    r = client.post("/api/v1/targets", json=snmp | {"nom": "sw2", "options": {"snmp_version": "2c"}})
    assert r.status_code == 200 and r.json()["moteur_snmp"] is None         # v2c : pas d'identité vérifiable
    assert client.post("/api/v1/targets", json=snmp | {"nom": "sw3", "options": {"snmp_version": "1"}}) \
        .status_code == 400
    assert client.post("/api/v1/targets", json=snmp | {"nom": "x", "hote": "a..b"}).status_code == 400
    assert client.post("/api/v1/targets", json=snmp | {"nom": "y", "type": "inconnu"}).status_code == 400
    assert client.post("/api/v1/targets", json=snmp | {"nom": "z", "plateforme": "vmware"}).status_code == 400


def test_collecte_d_une_cible_import_refusee(parc):
    cid = parc.ids["hv-01"]
    assert parc.post(f"/api/v1/run/{cid}").status_code == 400


def test_import_et_tableau_de_bord(parc):
    d = parc.get("/api/v1/dashboard").json()
    assert d["totaux"]["cibles"] == len(demo.CIBLES)
    assert d["totaux"]["par_type"]["vm"] == 16 and d["totaux"]["par_type"]["switch"] == 2
    assert d["cables"] == {"deduit": 7}
    assert d["changements_7j"]["premiere_collecte"] == len(demo.CIBLES)
    assert d["changements_7j"]["ajout"] == 1 and d["changements_7j"]["disparition"] == 1
    cols = parc.get("/api/v1/collections").json()
    assert len(cols) == 2 * len(demo.CIBLES) and all(c["etat"] == "ok" for c in cols)
    c = parc.get(f"/api/v1/collections/{cols[0]['id']}").json()
    assert c["changements"] is not None
    # import refusé : mauvaise plateforme, cible non « import »
    r = parc.post(f"/api/v1/imports/{parc.ids['hv-01']}", content=json.dumps(demo.vsphere(1)).encode())
    assert r.status_code == 400 and r.json()["key"] == "import.format_plateforme"


def test_objets_et_historique(parc):
    r = parc.get("/api/v1/objects", params={"type": "vm", "q": "base-01"}).json()
    assert r["total"] == 1
    o = parc.get(f"/api/v1/objects/{r['elements'][0]['id']}").json()
    assert o["attributs"]["vcpu"] == 16 and "sceau" not in o
    mod = [c for c in o["changements"] if c["nature"] == "modification"]
    assert mod[0]["diff"] == {"memoire_mio": [65536, 131072], "vcpu": [8, 16]}
    assert any(x["type"] == "heberge_par" and x["autre_nom"] == "esx-03" for x in o["sortants"])
    dis = parc.get("/api/v1/objects", params={"present": 0}).json()
    assert [x["nom"] for x in dis["elements"]] == ["rebond-01"]
    assert parc.get("/api/v1/objects", params={"type": "inconnu"}).status_code == 400
    assert parc.get("/api/v1/objects/999999").status_code == 404
    # filtre nom : % et _ pris à la lettre
    assert parc.get("/api/v1/objects", params={"q": "%"}).json()["total"] == 0


@pytest.mark.parametrize("q, attendu", [
    ("esx-02", "esx-02"), ("198.51.100.23", "base-01"), ("02:4b:40:00:00:01", "hv-01"),
    ("024b.4000.0001", "hv-01"), ("02-4B-40-00-00-01", "hv-01"), ("SRV0A2", "SRV0A2"), ("messag", "messagerie-01"),
])
def test_recherche(parc, q, attendu):
    r = parc.get("/api/v1/search", params={"q": q}).json()
    assert attendu in [x["nom"] for x in r["elements"]], r


@pytest.mark.parametrize("q", ['"', "NEAR(a b)", "a OR", "*", "nom:x", "-", "AND AND", "x" * 5000, ")("])
def test_recherche_hostile(parc, q):
    r = parc.get("/api/v1/search", params={"q": q})
    assert r.status_code == 200 and isinstance(r.json()["elements"], list)


def test_changements(parc):
    r = parc.get("/api/v1/changes", params={"nature": "ajout,disparition"}).json()
    assert sorted(x["objet_nom"] for x in r["elements"]) == ["app-web-03", "rebond-01"]
    assert parc.get("/api/v1/changes", params={"nature": "bidon"}).status_code == 400
    lien = parc.get("/api/v1/changes", params={"nature": "lien_ajout", "limite": 500}).json()["elements"]
    assert any(x["diff"]["lien"] == "cable" and x["diff"]["origine"] == "deduit" for x in lien)


def _port(c, nom, equipement=None):
    for o in c.get("/api/v1/objects", params={"q": nom, "limite": 50}).json()["elements"]:
        if o["nom"] == nom and o["type"] in ("interface", "port_switch") and (
                equipement is None or equipement in o["ref"]):
            return o["id"]
    raise AssertionError(nom)


def test_cables_declares(parc):
    a = _port(parc, "ethernet1/1/10", "sw-coeur-01")
    b = _port(parc, "vmnic1", "host-1")
    r = parc.post("/api/v1/cables", json={"a_id": a, "b_id": b, "etiquette": "C-001", "note": "baie A2"})
    assert r.status_code == 200, r.text
    k = r.json()
    assert parc.post("/api/v1/cables", json={"a_id": b, "b_id": a}).status_code == 409
    vm = parc.get("/api/v1/objects", params={"type": "vm", "q": "base-01"}).json()["elements"][0]["id"]
    assert parc.post("/api/v1/cables", json={"a_id": a, "b_id": vm}).status_code == 400
    assert parc.post("/api/v1/cables", json={"a_id": a, "b_id": 10**9}).status_code == 404
    assert parc.post("/api/v1/cables", json={"a_id": a, "b_id": b, "etiquette": "x" * 81}).status_code == 400
    lst = parc.get("/api/v1/cables").json()
    assert lst[0]["a_equipement"] in ("sw-coeur-01", "esx-01") and lst[0]["etiquette"] == "C-001"
    svg = parc.get("/api/v1/diagrams/reseau").text
    assert 'class="l-manuel"' in svg
    assert parc.delete(f"/api/v1/cables/{k['id']}").status_code == 200
    assert parc.delete(f"/api/v1/cables/{k['id']}").status_code == 404


def _tailles_police(svg: str) -> list[float]:
    return [float(x) for x in re.findall(r"font-size:\s*([\d.]+)px", svg)]


def _luminance(h: str) -> float:
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
    f = [(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4) for c in (r, g, b)]
    return 0.2126 * f[0] + 0.7152 * f[1] + 0.0722 * f[2]


def _contraste(a: str, b: str) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@pytest.mark.parametrize("vue", ["reseau", "physique", "virtuel", "vlans"])
@pytest.mark.parametrize("theme", ["clair", "sombre"])
def test_schemas_lisibles(parc, vue, theme):
    r = parc.get(f"/api/v1/diagrams/{vue}", params={"theme": theme, "langue": "en"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml")
    assert "default-src 'none'" in r.headers["content-security-policy"]
    svg = r.text
    assert svg.startswith("<svg") and "<script" not in svg
    assert min(_tailles_police(svg)) >= 12
    p = parc.main.schemas.THEMES[theme]
    for texte in ("text", "text-2"):                                   # contraste AA (4,5:1) sur les deux fonds
        for fond in ("surface", "surface-2"):
            assert _contraste(p[texte], p[fond]) >= 4.5, (theme, texte, fond)
    if vue == "reseau":
        assert "esx-01" in svg and "eth1/1/1" in svg


def test_schema_voisinage_et_inconnu(parc):
    oid = parc.get("/api/v1/objects", params={"type": "hote", "q": "esx-01"}).json()["elements"][0]["id"]
    svg = parc.get("/api/v1/diagrams/voisinage", params={"objet": oid}).text
    assert "esx-01" in svg and "base-02" in svg and "vmnic0" in svg
    assert parc.get("/api/v1/diagrams/inconnu").status_code == 404
    r = parc.get("/api/v1/diagrams/physique.svg", params={"telecharger": 1})
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]


def test_schema_echappe_les_noms_hostiles(client):
    cid = client.post("/api/v1/targets", json={"nom": "f", "type": "import", "plateforme": "reseau"}).json()["id"]
    f = demo.fichier("reseau", [demo.o("switch", "s1", '<script>alert(1)</script>&"', {}),
                                demo.o("port_switch", "p1", "p1", {"voisins": []}),
                                demo.o("switch", "s2", "sw-2", {}), demo.o("port_switch", "p2", "p2", {"voisins": []})],
                     [demo.li("port_switch", "p1", "interface_de", "switch", "s1"),
                      demo.li("port_switch", "p2", "interface_de", "switch", "s2")])
    assert client.post(f"/api/v1/imports/{cid}", content=json.dumps(f).encode()).status_code == 200
    a, b = (_port(client, n) for n in ("p1", "p2"))
    client.post("/api/v1/cables", json={"a_id": a, "b_id": b})
    for vue in ("reseau", "physique"):
        svg = client.get(f"/api/v1/diagrams/{vue}").text
        assert "<script>" not in svg and "&lt;script&gt;" in svg


def test_export_csv_sans_formule(client):
    cid = client.post("/api/v1/targets", json={"nom": "f", "type": "import", "plateforme": "hyperv"}).json()["id"]
    f = demo.fichier("hyperv", [demo.o("hote", "h", "=HYPERLINK(\"x\")", {"serie": "+cmd"}),
                                demo.o("vm", "v", "@SUM(A1)", {"vcpu": 1})], [])
    client.post(f"/api/v1/imports/{cid}", content=json.dumps(f).encode())
    r = client.get("/api/v1/export", params={"format": "csv"})
    lignes = list(csv.reader(io.StringIO(r.text.lstrip("\ufeff")), delimiter=";"))
    assert lignes[0][:3] == ["id", "type", "nom"]
    cellules = [c for ligne in lignes[1:] for c in ligne]
    assert all(not c or c[0] not in "=+-@" for c in cellules)
    j = client.get("/api/v1/export", params={"format": "json"}).json()
    assert {o["nom"] for o in j["objets"]} == {'=HYPERLINK("x")', "@SUM(A1)"}


def test_reglages(client):
    r = client.get("/api/v1/settings").json()
    assert r["macs_max_port"] == 3
    assert client.put("/api/v1/settings", json={"macs_max_port": 5}).json()["macs_max_port"] == 5
    assert client.get("/api/v1/settings").json()["intervalle_collecte_h"] == r["intervalle_collecte_h"]
    for mauvais in ({"macs_max_port": 0}, {"macs_max_port": True}, {"inconnu": 1}, {"conservation_jours": 5}):
        assert client.put("/api/v1/settings", json=mauvais).status_code == 400


def test_collecteurs(client):
    t = client.get("/api/v1/types").json()
    noms = {c["nom"]: c for c in t["collecteurs"]}
    assert set(noms) == {"windows-hyperv.ps1", "linux-kvm.sh"}
    r = client.get("/api/v1/collectors/linux-kvm.sh")
    import hashlib
    assert hashlib.sha256(r.content).hexdigest() == noms["linux-kvm.sh"]["sha256"]
    assert client.get("/api/v1/collectors/..%2Fmain.py").status_code == 404
    assert {"vm", "port_switch"} <= set(t["objets"]) and t["liens"]["cable"]["en"]


def test_suppression_de_cible(parc):
    cid = parc.ids["hv-01"]
    assert parc.delete(f"/api/v1/targets/{cid}").status_code == 200
    assert parc.get("/api/v1/search", params={"q": "rds-01"}).json()["elements"] == []
    assert parc.get("/api/v1/objects", params={"cible": cid}).json()["total"] == 0


def test_sauvegarde_decrite(parc, tmp_path):
    lignes = parc.main._decrire(Path(parc.main.DONNEES))
    assert ("Cibles", "Targets", len(demo.CIBLES)) in lignes


def test_api_inconnue(client):
    r = client.get("/api/v1/nexistepas")
    assert r.status_code == 404 and "key" in r.json() or "detail" in r.json()


def test_liens_et_equipement_des_ports(parc):
    r = parc.get("/api/v1/links").json()
    assert r["total"] == 7 and all(x["origine"] == "deduit" for x in r["elements"])
    assert all(x["a_equipement"] and x["b_equipement"] for x in r["elements"])
    assert parc.get("/api/v1/links", params={"type": "cable", "origine": "manuel"}).json()["total"] == 0
    assert parc.get("/api/v1/links", params={"type": "heberge_par", "limite": 1}).json()["total"] >= 16
    assert parc.get("/api/v1/links", params={"type": "bidon"}).status_code == 400
    assert parc.get("/api/v1/links", params={"origine": "bidon"}).status_code == 400
    s = parc.get("/api/v1/search", params={"q": "vmnic1"}).json()["elements"]
    assert s and all(x["equipement"] for x in s if x["type"] == "interface")


def test_jeton_d_api_refuse_sur_le_systeme_immuable(client, monkeypatch):
    """L'administration du système de l'appliance est réservée à une personne : un jeton d'API, même
    administrateur, est refusé avant tout appel au moteur root."""
    monkeypatch.setattr(client.main.socle.appli, "reauth_passerelle", True)   # jeton créé par la passerelle
    r = client.post("/api/v1/access/tokens", json={"name": "jeton-essai", "role": "admin", "days": 1})
    assert r.status_code == 200, r.text
    r = client.post("/api/v1/immuable/nettoyage", json={}, headers={"Authorization": "Bearer " + r.json()["valeur"],
                                                                 "X-Kompendo-Cle": ""})
    assert r.status_code == 403, r.text


def test_collecte_coupee_par_un_arret(client):
    """Une collecte restée « en cours » quand le service s'est arrêté est dite interrompue au démarrage suivant."""
    m = client.main
    cid = m.base.ecrire("INSERT INTO collectes (cible_id, debut, etat, declencheur, auteur) "
                        "VALUES (NULL, 1, 'en_cours', 'planifie', '')")
    with TestClient(m.app, headers=H):
        pass
    x = m.base.un("SELECT * FROM collectes WHERE id=?", (cid,))
    assert x["etat"] == "erreur" and x["erreur_cle"] == "collecte.interrompue" and x["fin"]


def test_suppression_de_cible_garde_l_historique(parc):
    """Comportement figé : supprimer une cible efface ses objets, liens et identifiants, mais garde l'historique des
    changements et des collectes, détaché de la cible (affiché « cible supprimée »), comme l'annonce la confirmation.
    Avant la correction, ON DELETE CASCADE l'effaçait sans le dire."""
    main, cid = parc.main, parc.ids["hv-01"]
    ids_ch = [r["id"] for r in main.base.lire("SELECT id FROM changements WHERE cible_id=?", (cid,))]
    ids_col = [r["id"] for r in main.base.lire("SELECT id FROM collectes WHERE cible_id=?", (cid,))]
    avant_ch, avant_col = len(ids_ch), len(ids_col)
    total_ch = len(parc.get("/api/v1/changes", params={"limite": 1000}).json()["elements"])
    assert avant_ch > 0 and avant_col > 0
    assert parc.delete(f"/api/v1/targets/{cid}").status_code == 200
    assert main.base.un("SELECT count(*) AS n FROM objets WHERE cible_id=?", (cid,))["n"] == 0
    assert main.base.un("SELECT count(*) AS n FROM liens WHERE cible_id=?", (cid,))["n"] == 0
    # historique gardé : même nombre de changements, collectes toujours listées, sans cible ni objet rattachés
    assert len(parc.get("/api/v1/changes", params={"limite": 1000}).json()["elements"]) == total_ch
    gardes = main.base.lire(f"SELECT cible_id, objet_id FROM changements WHERE id IN ({','.join('?' * avant_ch)})",
                            ids_ch)
    assert len(gardes) == avant_ch and all(r["cible_id"] is None and r["objet_id"] is None for r in gardes)
    cols = {x["id"]: x for x in parc.get("/api/v1/collections", params={"limite": 300}).json()}
    assert all(i in cols and cols[i]["cible"] is None for i in ids_col)
    assert parc.get(f"/api/v1/collections/{ids_col[0]}").status_code == 200
    # la durée de conservation s'applique ensuite à cet historique comme au reste (aucune collecte gardée à vie)
    main.base.ecrire("UPDATE changements SET date=date-1000*86400 WHERE cible_id IS NULL")
    main.base.ecrire("UPDATE collectes SET debut=debut-1000*86400, fin=fin-1000*86400 WHERE cible_id IS NULL")
    main.inventaire.purger(400, 90)
    assert main.base.un("SELECT count(*) AS n FROM changements WHERE cible_id IS NULL")["n"] == 0
    assert main.base.un("SELECT count(*) AS n FROM collectes WHERE cible_id IS NULL")["n"] == 0


def test_options_de_securite_typees_et_auditees(client):
    c = {"nom": "sw-opt", "type": "snmp", "plateforme": "reseau", "hote": "192.0.2.9",
         "options": {"snmp_version": "2c", "v2c_accepte": True}}
    for k in ("v2c_accepte", "md5_accepte"):
        for faux in ("false", "0", 1):
            r = client.post("/api/v1/targets", json=c | {"options": {"snmp_version": "2c", k: faux}})
            assert r.status_code == 400 and k in r.text
    cid = client.post("/api/v1/targets", json=c).json()["id"]
    assert client.put(f"/api/v1/targets/{cid}", json={"options": {"snmp_version": "2c", "v2c_accepte": False}}).status_code == 200
    r = client.get("/api/v1/audit").json()
    d = [x["detail"] for x in next(v for v in r.values() if isinstance(v, list)) if x["action"] == "target.update"]
    d = [json.loads(x) if isinstance(x, str) else x for x in d]
    assert d[0]["options_changees"] == {"v2c_accepte": False}
