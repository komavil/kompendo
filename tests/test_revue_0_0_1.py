# SPDX-License-Identifier: AGPL-3.0-or-later
"""Non-régression des constats de la revue de sécurité 0.0.1 (docs/securite/0.0.1.md), angle application / API :
TestClient, adresses de documentation et 127.0.0.1 seulement. Les preuves de l'angle attaquant sont dans
tests/test_attaque_0_0_1.py."""
import json
import socket

import pytest
from fastapi.testclient import TestClient

# mêmes fixtures que tests/test_api.py (données dans tmp_path, clé de passerelle de test = administrateur)
from test_api import E, H, client, parc  # noqa: F401

VC = {"nom": "vc", "type": "vsphere", "plateforme": "vmware", "hote": "192.0.2.10", "empreinte": E,
      "identifiants": {"utilisateur": "lecteur", "mot_de_passe": "mdp-de-l-equipement-a"}}


def _secret(client, cid):
    m = client.main
    r = m.base.un("SELECT secret FROM cibles WHERE id=?", (cid,))
    return m.coffre.dechiffrer(r["secret"], f"cibles:secret:{cid}") if r["secret"] else None


def _jeton(client, role):
    appli = client.main.socle.appli
    avant, appli.reauth_passerelle = appli.reauth_passerelle, True     # jeton créé par la passerelle
    r = client.post("/api/v1/access/tokens", json={"name": role, "role": role, "days": 1})
    appli.reauth_passerelle = avant
    assert r.status_code == 200, r.text
    return TestClient(client.main.app, headers={"Authorization": f"Bearer {r.json()['valeur']}",
                                                "X-Requested-With": "kompendo"})


# ------------------------------------------------------------------ KL-APP-01 : identifiants gardés sur un autre hôte
@pytest.mark.parametrize("mauvais", [{"mot_de_passe": "x" * 2000}, {"cle_privee": "pas une clé"}, "texte"])
def test_app01_cible_repointee_identifiants_refuses(client, mauvais):
    cid = client.post("/api/v1/targets", json=VC).json()["id"]
    r = client.put(f"/api/v1/targets/{cid}", json={"hote": "198.51.100.66", "empreinte": "cd" * 32,
                                                   "identifiants": mauvais})
    assert r.status_code == 400
    c = client.get(f"/api/v1/targets/{cid}").json()
    assert (c["hote"], c["empreinte"]) == ("192.0.2.10", E)           # rien d'écrit
    assert _secret(client, cid)["mot_de_passe"] == "mdp-de-l-equipement-a"
    # même requête sans identifiants : la cible change d'équipement, les identifiants de l'ancien sont effacés
    r = client.put(f"/api/v1/targets/{cid}", json={"hote": "198.51.100.66", "empreinte": "cd" * 32})
    assert r.status_code == 200 and r.json()["identifiants"] is False and _secret(client, cid) is None


def test_app01_creation_refusee_sans_cible_orpheline(client):
    r = client.post("/api/v1/targets", json=VC | {"identifiants": {"mot_de_passe": "x" * 2000}})
    assert r.status_code == 400
    assert client.get("/api/v1/targets").json() == []


# ------------------------------------------------------------------ KL-APP-02 : réponses de l'API sans cache
def test_app02_api_no_store_interface_no_cache(parc):
    for u in ("/api/v1/targets", "/api/v1/objects", "/api/v1/export", "/api/v1/export?format=json",
              "/api/v1/search?q=a", "/api/v1/changes", "/api/v1/health", "/api/v1/diagrams/reseau"):
        r = parc.get(u)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store", u
    assert parc.get("/").headers["cache-control"] == "no-cache"
    r = parc.get("/api/v1/objects")
    assert r.headers["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert "script-src 'self'" in r.headers["content-security-policy"]


# ------------------------------------------------------------------ KL-APP-03 : relevé d'identité journalisé
def test_app03_releve_identite_journalise(client):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()                                                       # port fermé : refus immédiat
    r = client.post("/api/v1/targets/read-identity", json={"type": "redfish", "plateforme": "bmc",
                                                           "hote": "127.0.0.1", "port": port})
    assert r.status_code == 502
    lignes = client.main.socle.audit.lister(q="target.read_identity")["entrees"]
    assert lignes and lignes[0]["resultat"] == "echec"
    assert lignes[0]["detail"]["port"] == port and lignes[0]["objet"] == "127.0.0.1"


# ------------------------------------------------------------------ KL-APP-04 : nom de fichier importé au journal
def test_app04_nom_fichier_imprimable(client):
    from starlette.requests import Request
    req = Request({"type": "http", "headers": [(b"x-nom-fichier", "a\tb\x7fc".encode("latin-1") + b"d" * 300)]})
    assert client.main._nom_fichier(req) == "abc" + "d" * 117


# ------------------------------------------------------------------ contrôle d'accès de chaque route (ASVS 4.1 / 4.2)
LECTURE = [("GET", u) for u in ("/api/v1/types", "/api/v1/dashboard", "/api/v1/targets", "/api/v1/objects",
                                "/api/v1/search?q=a", "/api/v1/changes", "/api/v1/collections", "/api/v1/cables",
                                "/api/v1/diagrams/reseau", "/api/v1/export", "/api/v1/settings",
                                "/api/v1/links")]
OPERATEUR = [("POST", "/api/v1/run"), ("POST", "/api/v1/run/999"), ("POST", "/api/v1/imports/999"),
             ("POST", "/api/v1/cables"), ("DELETE", "/api/v1/cables/999")]
ADMIN = [("POST", "/api/v1/targets"), ("PUT", "/api/v1/targets/1"), ("DELETE", "/api/v1/targets/1"),
         ("POST", "/api/v1/targets/read-identity"), ("PUT", "/api/v1/settings"), ("GET", "/api/v1/immuable/config"),
         ("POST", "/api/v1/immuable/maj"), ("GET", "/api/v1/access/tokens"), ("GET", "/api/v1/config/export")]


def test_roles_de_chaque_route(parc):
    nu = TestClient(parc.main.app, headers={"X-Requested-With": "kompendo"})
    lecteur, operateur = _jeton(parc, "reader"), _jeton(parc, "operator")
    for m, u in LECTURE + OPERATEUR + ADMIN:
        assert nu.request(m, u, json={}).status_code == 401, (m, u)
    for m, u in LECTURE:
        assert lecteur.request(m, u).status_code == 200, (m, u)
    for m, u in OPERATEUR + ADMIN:
        assert lecteur.request(m, u, json={}).status_code == 403, (m, u)
    for m, u in OPERATEUR:
        assert operateur.request(m, u, json={}).status_code not in (401, 403), (m, u)
    for m, u in ADMIN:
        assert operateur.request(m, u, json={}).status_code == 403, (m, u)
    # chemins voisins (préfixes) : jamais plus permissifs
    assert lecteur.post("/api/v1/runs", json={}).status_code == 403
    assert operateur.post("/api/v1/targets/read-identity", json={}).status_code == 403


def test_aucun_secret_rendu_a_la_lecture(parc):
    parc.post("/api/v1/targets", json=VC)
    lecteur = _jeton(parc, "reader")
    for u in ("/api/v1/targets", "/api/v1/dashboard", "/api/v1/export?format=json", "/api/v1/collections"):
        assert "mdp-de-l-equipement-a" not in lecteur.get(u).text, u


# ------------------------------------------------------------------ patrons corrigés dans konfora (KF-ATK-03 / 06)
def test_corps_borne_et_json_imbrique(client):
    assert client.post("/api/v1/targets", content=b"{" + b" " * (3 * 1024 * 1024) + b"}",
                       headers={"Content-Type": "application/json"}).status_code == 413
    r = client.post("/api/v1/targets", content=b"[" * 100_000 + b"]" * 100_000,
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 400
    r = client.put("/api/v1/settings", content=json.dumps({"intervalle_collecte_h": True}))
    assert r.status_code == 400


# ------------------------------------------------------------------ KL-APP-05 : entier hors bornes SQLite
def test_app05_entier_hors_bornes(client):
    g = "9" * 20
    c = TestClient(client.main.app, headers=H, raise_server_exceptions=False)
    for m, u in (("GET", f"/api/v1/targets/{g}"), ("GET", f"/api/v1/objects?cible={g}"), ("GET", f"/api/v1/objects/{g}"),
                 ("GET", f"/api/v1/changes?objet={g}"), ("GET", f"/api/v1/collections/{g}"), ("POST", f"/api/v1/run/{g}"),
                 ("PUT", f"/api/v1/targets/{g}"), ("DELETE", f"/api/v1/cables/{g}"), ("POST", f"/api/v1/imports/{g}")):
        r = c.request(m, u, json={} if m != "GET" else None)
        assert r.status_code == 400 and r.json()["key"] == "kl.invalide", (m, u)


# ------------------------------------------------------------------ KL-APP-06 : HSTS en HTTPS
def test_app06_hsts_en_https(client):
    assert "strict-transport-security" not in client.get("/api/v1/health").headers      # http://testserver
    s = TestClient(client.main.app, base_url="https://testserver", headers=H)
    for u in ("/api/v1/health", "/", "/api/v1/targets"):
        assert s.get(u).headers["strict-transport-security"] == "max-age=31536000", u


# ------------------------------------------------------------------ KL-SYS-01 / 02 : scripts de collecte
COLLECTEURS = __import__("pathlib").Path(__file__).resolve().parents[1] / "collecteurs"


def test_sys01_collecteur_linux_path_umask_lien(tmp_path):
    import os
    import stat
    import subprocess
    piege = tmp_path / "piege"
    piege.mkdir()
    temoin = tmp_path / "execute"
    for outil in ("hostname", "uname", "cat", "ip", "lsblk"):
        (piege / outil).write_text(f"#!/bin/sh\ntouch {temoin}\n")
        (piege / outil).chmod(0o755)
    env = {"PATH": f"{piege}:/usr/bin:/bin", "HOME": str(tmp_path), "LANG": "C"}
    tiers = tmp_path / "tiers.txt"
    tiers.write_text("intact")
    os.symlink(tiers, tmp_path / "lien.json")
    r = subprocess.run(["sh", str(COLLECTEURS / "linux-kvm.sh"), str(tmp_path / "lien.json")], env=env,
                       cwd=tmp_path, capture_output=True, timeout=120)
    assert r.returncode != 0 and tiers.read_text() == "intact"
    r = subprocess.run(["sh", str(COLLECTEURS / "linux-kvm.sh"), str(tmp_path / "sortie.json")], env=env,
                       cwd=tmp_path, capture_output=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert not temoin.exists()                                      # aucun outil pris dans le PATH de l'appelant
    assert stat.S_IMODE((tmp_path / "sortie.json").stat().st_mode) == 0o600


def test_sys02_collecteur_windows_creation_exclusive():
    ps = (COLLECTEURS / "windows-hyperv.ps1").read_text(encoding="utf-8-sig")
    assert "CreateNew" in ps and "GetUnresolvedProviderPathFromPSPath" in ps and "Get-FileHash" in ps
    assert "WriteAllText" not in ps and "Out-File" not in ps and "Set-Content" not in ps


# ------------------------------------------------------------------ KL-ATK-02 (volet export, main.py)
def test_atk02_export_csv_types_hostiles(client):
    cid = client.post("/api/v1/targets", json={"nom": "piege", "type": "import", "plateforme": "linux"}).json()["id"]
    f = {"format": "kompendo-collecte", "version": 1, "plateforme": "linux", "objets": [
        {"type": "hote", "ref": "h", "nom": "h", "attributs": {"ips": [1, {"a": 1}, "192.0.2.5"], "macs": ["02:00:00:00:00:01", 7],
                                                               "serie": 5, "modele": ["=x"]}}]}
    r = client.post(f"/api/v1/imports/{cid}", content=json.dumps(f).encode())
    assert r.status_code == 200, r.text
    r = client.get("/api/v1/export")
    assert r.status_code == 200 and ";192.0.2.5;" in r.text
