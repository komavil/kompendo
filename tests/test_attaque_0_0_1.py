# SPDX-License-Identifier: AGPL-3.0-or-later
"""Revue de sécurité 0.0.1, angle attaquant (KL-ATK) : équipement inventorié hostile ou usurpé, fichier importé
piégé par un opérateur. Chaque test rejoue l'attaque en local (TestClient, faux agent SNMP sur 127.0.0.1) et vérifie
la parade ; le détail est dans docs/securite/0.0.1.md."""
import json
import time
import xml.etree.ElementTree as ET
from collections import namedtuple

import pytest

from app import inventaire as inv_mod
from app import snmp as S
from app.connecteurs import ErreurConnecteur
from outils_snmp import AgentSNMP
from test_api import client, demo  # noqa: F401  (fixture)

VUES = ("reseau", "physique", "virtuel", "vlans")


def _cible(c, plateforme, nom):
    return c.post("/api/v1/targets", json={"nom": nom, "type": "import", "plateforme": plateforme}).json()["id"]


def _importer(c, cid, plateforme, objets, liens=()):
    return c.post(f"/api/v1/imports/{cid}",
                  content=json.dumps(demo.fichier(plateforme, objets, list(liens))).encode())


def _id(c, nom):
    return next(o["id"] for o in c.get("/api/v1/objects", params={"q": nom, "limite": 2000}).json()["elements"]
                if o["nom"] == nom)


def _reseau_reel(c):
    """Switch « sw-1 » et son port Gi1/0/1, qui voit en LLDP l'hôte « esx-a » (interface vmnic0)."""
    sw = _cible(c, "reseau", "switchs")
    assert _importer(c, sw, "reseau", [
        demo.o("switch", "sw", "sw-1", {"nom_systeme": "sw-1"}),
        demo.o("port_switch", "p1", "GigabitEthernet1/0/1", {"nom_court": "gi1/0/1", "voisins": [
            {"protocole": "lldp", "systeme": "esx-a", "port": "vmnic0"}]}),
        demo.o("port_switch", "p2", "GigabitEthernet1/0/2", {"nom_court": "gi1/0/2", "voisins": []})],
        [demo.li("port_switch", "p1", "interface_de", "switch", "sw"),
         demo.li("port_switch", "p2", "interface_de", "switch", "sw")]).status_code == 200
    hv = _cible(c, "hyperv", "hyperv")
    assert _importer(c, hv, "hyperv", [demo.o("hote", "h", "esx-a", {"serie": "SRV-A"}),
                                       demo.o("interface", "i0", "vmnic0", {"voisins": []})],
                     [demo.li("interface", "i0", "interface_de", "hote", "h")]).status_code == 200


def _cables(c):
    return {(x["source_id"], x["dest_id"]) for x in c.main.base.lire(
        "SELECT source_id, dest_id FROM liens WHERE type='cable' AND present=1")}


# --- KL-ATK-02 : un attribut d'un type inattendu faisait tomber corrélation, schémas et export de tout le parc ---
def test_atk02_types_hostiles_ne_cassent_rien(client):
    _reseau_reel(client)
    assert len(_cables(client)) == 1
    piege = {"serie": 5, "uuid": [1], "modele": 7, "nom_systeme": 3, "nom_court": 4, "description": [],
             "voisins": 9, "ips": [1, {"a": 1}], "vlans_etiquetes": 12, "cartes": 3}
    cid = _cible(client, "linux", "piege")
    r = _importer(client, cid, "linux", [
        demo.o("hote", "h", "hote-piege", piege, {"etat_lien": 1}),
        demo.o("interface", "i", "eth0", {**piege, "voisins": [{"systeme": 1, "port": 2, "chassis": [3],
                                                                  "protocole": {"x": 1}}]}),
        demo.o("vlan", "v", "v", {"vlan_id": [1], "nom_vlan": "x"})],
        [demo.li("interface", "i", "interface_de", "hote", "h")])
    assert r.status_code == 200
    client.main.inventaire.correler()                     # levait AttributeError (int.strip) : corrélation morte
    assert len(_cables(client)) == 1                      # le vrai câble est toujours calculé
    for vue in VUES:
        assert client.get(f"/api/v1/diagrams/{vue}").status_code == 200


# --- KL-ATK-03 : caractère de contrôle d'un attribut → SVG mal formé, refusé par le navigateur ---
def test_atk03_svg_toujours_bien_forme(client):
    cid = _cible(client, "reseau", "ctrl")
    assert _importer(client, cid, "reseau", [demo.o("switch", "s", "sw-x", {"modele": "a\u0000b\u001b\ufffe"}),
                                              demo.o("port_switch", "p", "p\u0001", {})],
                     [demo.li("port_switch", "p", "interface_de", "switch", "s")]).status_code == 200
    for vue in VUES:
        svg = client.get(f"/api/v1/diagrams/{vue}").text
        ET.fromstring(svg)                                 # « not well-formed (invalid token) » avant correction


# --- KL-ATK-04 : vue VLAN quadratique (boucle sur tous les liens pour chaque réseau) ---
def test_atk04_vue_vlan_lineaire(client):
    n = 20000
    objets = [demo.o("hote", "h", "h"), demo.o("commutateur_virtuel", "cv", "cv")] + \
             [demo.o("reseau", f"r{i}", f"r{i}") for i in range(n)]
    liens = [demo.li("commutateur_virtuel", "cv", "porte", "hote", "h")] + \
            [demo.li("reseau", f"r{i}", "porte", "commutateur_virtuel", "cv", vlan=1 + i % 4000) for i in range(n)]
    assert _importer(client, _cible(client, "hyperv", "vlans"), "hyperv", objets, liens).status_code == 200
    t0 = time.monotonic()
    assert client.get("/api/v1/diagrams/vlans").status_code == 200
    assert time.monotonic() - t0 < 5                      # 400 M de tours de boucle avant correction


# --- KL-ATK-05 : fichier d'une plateforme portant des objets d'une autre ; faux câble LLDP ---
def test_atk05_types_hors_plateforme_refuses(client):
    cid = _cible(client, "hyperv", "hv")
    for t in ("switch", "port_switch", "serveur", "bmc", "baie"):
        r = _importer(client, cid, "hyperv", [demo.o(t, "x", "x")])
        assert r.status_code == 400 and r.json()["key"] == "import.format_plateforme", t
    assert _importer(client, cid, "hyperv", [demo.o("hote", "h", "h"), demo.o("vm", "v", "v")]).status_code == 200


def test_atk05_faux_cable_lldp_contredit(client):
    _reseau_reel(client)
    vrai = _cables(client)
    cid = _cible(client, "linux", "usurpateur")
    assert _importer(client, cid, "linux", [
        demo.o("hote", "h", "usurpateur"),
        demo.o("interface", "e", "eth0", {"voisins": [{"protocole": "lldp", "systeme": "sw-1", "port": "Gi1/0/1"}]}),
        demo.o("interface", "f", "eth1", {"voisins": [{"protocole": "lldp", "systeme": "sw-1", "port": "Gi1/0/2"}]})],
        [demo.li("interface", "e", "interface_de", "hote", "h"),
         demo.li("interface", "f", "interface_de", "hote", "h")]).status_code == 200
    apres = _cables(client)
    p1, p2, e, f = (_id(client, n) for n in ("GigabitEthernet1/0/1", "GigabitEthernet1/0/2", "eth0", "eth1"))
    assert tuple(sorted((e, p1))) not in apres            # Gi1/0/1 voit esx-a : annonce contredite, pas de câble
    assert tuple(sorted((f, p2))) in apres                # port sans voisin connu : câble vu d'un seul côté gardé
    assert vrai <= apres


# --- KL-ATK-06 : agent SNMP qui rend une grosse variable par réponse (OID croissants) ---
class AgentGoutte(AgentSNMP):
    def _repondre_pdu(self, tag, liaisons, e1, e2):
        r = super()._repondre_pdu(tag, liaisons, e1, e2)
        return r[:1] if tag == S.GETBULK else r


def test_atk06_snmp_octets_bornes(monkeypatch):
    monkeypatch.setattr(S, "OCTETS_MAX", 1024 * 1024)
    arbre = {f"1.3.6.1.4.1.99999.1.{i}": b"x" * 30000 for i in range(1, 200)}
    with AgentGoutte(arbre, version="2c") as a:
        c = S.Client({"hote": "127.0.0.1", "port": a.port, "options": {"snmp_version": "2c", "v2c_accepte": True}},
                     {"communaute": "public"}, delai=2)
        with c, pytest.raises(ErreurConnecteur) as e:
            c.parcourir("1.3.6.1.4.1.99999.1")
        assert e.value.cle.endswith("trop_grand") and c.octets <= 1024 * 1024 + 65507


# --- KL-ATK-07 : historique et objets qui gonflent jusqu'à remplir le disque ---
def test_atk07_ligne_d_historique_bornee(client):
    cid = _cible(client, "hyperv", "gonfle")
    gros = lambda n: {f"k{i}": f"{n}" * 4000 for i in range(60)}          # noqa: E731
    assert _importer(client, cid, "hyperv", [demo.o("vm", "v", "v", gros(1))]).status_code == 200
    assert _importer(client, cid, "hyperv", [demo.o("vm", "v", "v", gros(2)), demo.o("vm", "w", "w", gros(3))]
                     ).status_code == 200
    tailles = [len(r["diff"]) for r in client.main.base.lire("SELECT diff FROM changements")]
    assert max(tailles) <= inv_mod.LIMITE_LIGNE                         # 470 Kio par ligne avant correction


def test_atk07_reserve_disque(client, monkeypatch):
    cid = _cible(client, "hyperv", "plein")
    U = namedtuple("U", "total used free")
    monkeypatch.setattr(inv_mod.shutil, "disk_usage", lambda p: U(100 * 1024 ** 3, 99 * 1024 ** 3, 512 * 1024 ** 2))
    r = _importer(client, cid, "hyperv", [demo.o("vm", "v", "v")])
    assert r.status_code == 409 and r.json()["key"] == "collecte.disque_plein"
    assert client.main.base.un("SELECT count(*) AS n FROM objets")["n"] == 0


# --- KL-ATK-01 : sorties SSH de switch hostiles → expressions régulières quadratiques (des heures de calcul) ---
@pytest.mark.parametrize("nom,texte", [
    ("lignes blanches", "\n".join([" "] * 300_000)),
    ("ligne d'espaces", " " * 600_000),
    ("étiquette puis espaces", "Port id: " + " " * 600_000 + "x"),
    ("CDP sans virgule", "Device ID: x\nInterface: " + " " * 600_000),
    ("retours chariot", "\r\n" * 300_000),
])
def test_atk01_analyseurs_ssh_lineaires(nom, texte):
    from app.connecteurs import ssh_switch as sw
    for f in (sw.lldp_ios, sw.cdp_ios, sw.lldp_os10, sw.mac_ios, sw.mac_os10, sw.version_ios, sw.etat_ios,
              sw.etat_os10, sw.vlans_ios):
        t0 = time.process_time()
        f(texte)
        assert time.process_time() - t0 < 3, (f.__name__, nom)    # 30 000 lignes blanches : 11 s avant correction


def test_atk01_analyseurs_ssh_inchanges_crlf():
    from app.connecteurs import ssh_switch as sw
    t = ("Local Intf: Gi1/0/1\r\nChassis id: 0050.56aa.bbcc\r\nPort id: vmnic0\r\nSystem Name: esx-a\r\n"
         "------------------------------------------------\r\n")
    v = sw.lldp_ios(t)[0]
    assert (v["local"], v["port"], v["systeme"]) == ("Gi1/0/1", "vmnic0", "esx-a")
    m = sw.mac_ios("  10    0050.56aa.bbcc    DYNAMIC     Gi1/0/1\r\n * 20    0050.56aa.bbcd    dynamic  Yes  0  Gi1/0/2\r\n")
    assert [x[1] for x in m] == ["Gi1/0/1", "Gi1/0/2"]


# --- KL-ATK-05, suite : port muet revendiqué par plusieurs équipements, homonyme importé ---
def _collectee(c, nom, plateforme, objets, liens=()):
    """Relevé rangé comme celui d'une cible collectée (identité approuvée), sans équipement réel."""
    from app.importation import lire
    cid = c.main.base.ecrire("INSERT INTO cibles (nom, type, plateforme, hote, cree, modifie) VALUES "
                             "(?, 'ssh', ?, '192.0.2.9', 1, 1)", (nom, plateforme))
    r, _ = lire(json.dumps(demo.fichier(plateforme, objets, list(liens))).encode(), plateforme)
    c.main.inventaire.enregistrer(cid, None, r)
    c.main.inventaire.correler()
    return cid


def _hote(ref, voisin_port, serie=None, nom=None):
    v = [{"protocole": "lldp", "systeme": "sw-1", "port": voisin_port}] if voisin_port else []
    return ([demo.o("hote", ref, nom or ref, {"serie": serie} if serie else {}),
             demo.o("interface", ref + "-e", ref + "-eth0", {"voisins": v})],
            [demo.li("interface", ref + "-e", "interface_de", "hote", ref)])


def test_atk05_port_muet_revendique_deux_fois(client):
    _reseau_reel(client)
    _importer(client, _cible(client, "linux", "a"), "linux", *_hote("srv-a", "Gi1/0/2"))
    p2 = _id(client, "GigabitEthernet1/0/2")
    assert tuple(sorted((_id(client, "srv-a-eth0"), p2))) in _cables(client)
    _importer(client, _cible(client, "linux", "b"), "linux", *_hote("srv-b", "Gi1/0/2"))
    assert not [k for k in _cables(client) if p2 in k]                # deux annonces contraires : aucun câble inventé
    _collectee(client, "c", "linux", *_hote("srv-c", "Gi1/0/2"))      # identité approuvée : l'emporte sur les fichiers
    assert [k for k in _cables(client) if p2 in k] == [tuple(sorted((_id(client, "srv-c-eth0"), p2)))]


def test_atk05_meme_materiel_vu_par_deux_cibles_garde_ses_cables(client):
    _reseau_reel(client)
    _collectee(client, "a", "linux", *_hote("srv-a", "Gi1/0/2", "SRV-X"))
    _collectee(client, "b", "linux", *_hote("srv-a2", "Gi1/0/2", "SRV-X"))
    p2 = _id(client, "GigabitEthernet1/0/2")
    assert len([k for k in _cables(client) if p2 in k]) == 2


def test_atk05_homonyme_importe_n_efface_pas_le_vrai_cable(client):
    sw = _cible(client, "reseau", "switchs")
    assert _importer(client, sw, "reseau", [
        demo.o("switch", "sw", "sw-1", {"nom_systeme": "sw-1"}),
        demo.o("port_switch", "p1", "Gi1/0/1", {"nom_court": "gi1/0/1", "voisins": [
            {"protocole": "lldp", "systeme": "esx-a", "port": "esx-a-eth0"}]})],
        [demo.li("port_switch", "p1", "interface_de", "switch", "sw")]).status_code == 200
    _collectee(client, "vrai", "linux", *_hote("esx-a", None, "SRV-A"))
    vrai = _cables(client)
    assert len(vrai) == 1
    _importer(client, _cible(client, "linux", "homonyme"), "linux", *_hote("esx-a", None, "SRV-A"))
    assert _cables(client) == vrai                                    # disparaissait : désignation ambiguë


def test_atk05_cable_d_un_seul_cote_signale(client):
    _reseau_reel(client)
    _importer(client, _cible(client, "linux", "a"), "linux", *_hote("srv-a", "Gi1/0/2"))
    svg = client.get("/api/v1/diagrams/reseau").text
    assert "annoncé d&#x27;un seul côté" in svg or "annoncé d'un seul côté" in svg
    app = client.get("/app.js").text
    assert "a.vu_par.length === 1" in app and "ob.un_seul_cote" in app


# --- KL-ATK-07, suite : quota par cible, fréquence des imports ---
def test_atk07_quota_par_cible(client):
    assert client.put("/api/v1/settings", json={"quota_cible_mio": 16}).status_code == 200
    cid, autre = _cible(client, "hyperv", "gonfle"), _cible(client, "hyperv", "voisine")
    codes = []
    for tour in range(8):
        objets = [demo.o("vm", f"t{tour}-{i}", f"v{i}", {f"k{n}": "x" * 4000 for n in range(5)}) for i in range(150)]
        r = _importer(client, cid, "hyperv", objets)
        codes.append(r.status_code)
        if r.status_code != 200:
            break
    assert codes[0] == 200 and codes[-1] == 409 and r.json()["key"] == "collecte.quota"
    assert client.main.inventaire.octets_gardes(cid) < 32 * 1048576
    n = client.main.base.un("SELECT count(*) AS n FROM changements WHERE cible_id=?", (cid,))["n"]
    assert n > 0                                                       # la trace n'est pas effacée pour faire place
    assert _importer(client, autre, "hyperv", [demo.o("vm", "v", "v")]).status_code == 200


def test_atk07_frequence_des_imports(client, monkeypatch):
    monkeypatch.setattr(inv_mod, "IMPORTS_HEURE", 3)
    cid = _cible(client, "hyperv", "boucle")
    codes = [_importer(client, cid, "hyperv", [demo.o("vm", "v", "v")]).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    client.main.base.ecrire("UPDATE collectes SET debut=debut-3601 WHERE cible_id=?", (cid,))
    assert _importer(client, cid, "hyperv", [demo.o("vm", "v", "v")]).status_code == 200


# --- KL2-ATK-05 : MAC d'un vrai serveur annoncée par un switch hostile ---
def _switch_mac(nom, port, macs, voisins=(), **attrs):
    o = demo.o("port_switch", nom + "-p", port, {"voisins": list(voisins)})
    o["mesures"] = {"macs_vues": list(macs)}
    return ([demo.o("switch", nom, nom, {"nom_systeme": nom, **attrs}), o],
            [demo.li("port_switch", nom + "-p", "interface_de", "switch", nom)])


def _macs(c):
    return {(x["s"], x["e"]) for x in c.main.base.lire(
        "SELECT s.nom AS s, e.nom AS e FROM liens l JOIN objets s ON s.id=l.source_id JOIN liens i ON "
        "i.source_id=l.dest_id AND i.type='interface_de' JOIN objets e ON e.id=i.dest_id "
        "WHERE l.type='mac_vue_sur' AND l.present=1")}


MAC = "02:4b:21:00:00:01"


def _serveur(voisins=()):
    return ([demo.o("hote", "h", "srv", {}), demo.o("interface", "e", "eth0", {"macs": [MAC], "voisins": list(voisins)})],
            [demo.li("interface", "e", "interface_de", "hote", "h")])


def test_kl2_atk05_mac_vue_sur_deux_switchs(client):
    _collectee(client, "srv", "linux", *_serveur())
    _collectee(client, "vrai", "reseau", *_switch_mac("sw-vrai", "Gi1/0/1", [MAC]))
    assert _macs(client) == {("eth0", "sw-vrai")}
    _collectee(client, "hostile", "reseau", *_switch_mac("sw-hostile", "Gi1/0/7", [MAC]))
    assert _macs(client) == set()                                      # contredite, aucun témoin : aucun lien


def test_kl2_atk05_le_serveur_tranche(client):
    v = [{"protocole": "lldp", "systeme": "sw-vrai", "port": "Gi1/0/1"}]
    _collectee(client, "srv", "linux", *_serveur(v))
    # le switch hostile se dit aussi voisin du serveur : son annonce seule ne vaut pas témoignage
    _collectee(client, "hostile", "reseau", *_switch_mac(
        "sw-hostile", "Gi1/0/7", [MAC], [{"protocole": "lldp", "systeme": "srv", "port": "eth0"}]))
    _collectee(client, "vrai", "reseau", *_switch_mac("sw-vrai", "Gi1/0/1", [MAC]))
    assert _macs(client) == {("eth0", "sw-vrai")}


def test_kl2_atk05_agregat_de_deux_switchs_garde(client):
    """vPC / VLT / MLAG : même Po<n> sur deux switchs reliés entre eux, la MAC y est normalement apprise deux fois."""
    def sw(moi, lui):
        o, li = _switch_mac(moi, "Po10", [MAC])
        o.append(demo.o("port_switch", moi + "-x", "Gi1/0/48", {"voisins": [
            {"protocole": "lldp", "systeme": lui, "port": "Gi1/0/48"}]}))
        return o, li + [demo.li("port_switch", moi + "-x", "interface_de", "switch", moi)]
    _collectee(client, "srv", "linux", *_serveur())
    _collectee(client, "a", "reseau", *sw("sw-a", "sw-b"))
    _collectee(client, "b", "reseau", *sw("sw-b", "sw-a"))
    assert _macs(client) == {("eth0", "sw-a"), ("eth0", "sw-b")}
