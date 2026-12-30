# SPDX-License-Identifier: AGPL-3.0-or-later
"""Inventaire (app/inventaire.py) : rangement d'un relevé, différences attribut par attribut, historique (première
collecte, ajout, modification, disparition, réapparition, liens), mesures jamais historisées, index de recherche,
corrélation (câble LLDP / CDP, adresse MAC vue sur un port d'accès, même matériel BMC ↔ hôte), câbles déclarés,
purge. Base SQLite jetable, aucun équipement."""
import pytest
from app.coffre import Coffre
from app.connecteurs import ErreurConnecteur, Objet, Releve
from app.db import Base, dj, maintenant
from app.inventaire import Inventaire, difference, nom_court, port_canonique, sceau


@pytest.fixture()
def inv(tmp_path):
    b = Base(tmp_path / "k.sqlite")
    t = maintenant()
    for nom, typ, plat in (("vc", "vsphere", "vmware"), ("sw", "snmp", "reseau"), ("bmc", "redfish", "bmc")):
        b.ecrire("INSERT INTO cibles (nom, type, plateforme, hote, cree, modifie) VALUES (?, ?, ?, '192.0.2.1', ?, ?)",
                 (nom, typ, plat, t, t))
    reglages = {"macs_max_port": 3}
    i = Inventaire(b, Coffre(b"\x01" * 32), {}, lambda: reglages)
    i.reglages_dict = reglages
    return i


def _hotes(vm_cpu=4, avec_vm2=True, mesure=10):
    r = Releve()
    h = r.ajouter(Objet("hote", "host-1", "esx-01", {"serie": "SRV001", "macs": ["02:4b:00:00:00:01"]}))
    n = r.ajouter(Objet("interface", "host-1/vmnic0", "vmnic0", {
        "macs": ["02:4b:00:00:00:01"],
        "voisins": [{"protocole": "lldp", "systeme": "sw-01.exemple.test", "chassis": "02:4b:10:00:00:01",
                     "port": "GigabitEthernet1/0/1", "port_desc": None}]}))
    r.lier(n, "interface_de", h)
    v = r.ajouter(Objet("vm", "vm-1", "web-01", {"vcpu": vm_cpu, "macs": ["02:4b:21:00:00:01"],
                                                 "ips": ["198.51.100.10"]}, {"cpu_pct": mesure}))
    r.lier(v, "heberge_par", h)
    if avec_vm2:
        v2 = r.ajouter(Objet("vm", "vm-2", "base-01", {"vcpu": 8}))
        r.lier(v2, "heberge_par", h)
    return r


def _switch(macs_port2=("02:4b:21:00:00:01",)):
    r = Releve()
    sw = r.ajouter(Objet("switch", "switch", "sw-01", {"chassis": "02:4b:10:00:00:01"}))
    for i, nom in ((1, "Gi1/0/1"), (2, "Gi1/0/2"), (3, "Gi1/0/3")):
        p = r.ajouter(Objet("port_switch", f"if:{i}", nom, {"nom_court": port_canonique(nom), "voisins": []},
                            {"macs_vues": list(macs_port2) if i == 2 else (
                                [f"02:4b:99:00:00:{k:02x}" for k in range(5)] if i == 3 else [])}))
        r.lier(p, "interface_de", sw)
    return r


def _changements(inv, **f):
    sql, p = "SELECT * FROM changements WHERE 1=1", []
    for k, v in f.items():
        sql += f" AND {k}=?"
        p.append(v)
    return [x | {"diff": dj(x["diff"], {})} for x in inv.base.lire(sql + " ORDER BY id", p)]


def test_aides():
    assert difference({"a": 1, "b": [1]}, {"a": 2, "c": 3}) == {"a": [1, 2], "b": [[1], None], "c": [None, 3]}
    assert sceau({"a": 1, "b": 2}) == sceau({"b": 2, "a": 1})
    assert port_canonique("GigabitEthernet1/0/1") == port_canonique("Gi1/0/1") == port_canonique("gi 1/0/1")
    assert port_canonique("TenGigabitEthernet1/1") == "te1/1"
    assert port_canonique("ethernet1/1/3") == port_canonique("Eth1/1/3")
    assert port_canonique("Port-channel10") == "po10"
    assert nom_court("SW-01.exemple.test") == "sw-01" and nom_court("192.0.2.1") == "192.0.2.1"


def test_premiere_collecte_une_seule_ligne_d_historique(inv):
    tot = inv.enregistrer(1, None, _hotes())
    assert tot["objets"] == 4
    ch = _changements(inv)
    assert [c["nature"] for c in ch] == ["premiere_collecte"]
    assert inv.base.un("SELECT count(*) AS n FROM objets WHERE present=1")["n"] == 4
    assert inv.base.un("SELECT count(*) AS n FROM liens WHERE origine='collecte'")["n"] == 3


def test_modification_disparition_reapparition(inv):
    inv.enregistrer(1, None, _hotes())
    inv.enregistrer(1, None, _hotes(vm_cpu=8, avec_vm2=False))
    mod = _changements(inv, nature="modification")
    assert len(mod) == 1 and mod[0]["objet_nom"] == "web-01" and mod[0]["diff"] == {"vcpu": [4, 8]}
    dis = _changements(inv, nature="disparition")
    assert [d["objet_nom"] for d in dis] == ["base-01"]
    assert inv.base.un("SELECT present, disparu_le FROM objets WHERE ref='vm-2'")["present"] == 0
    assert any(c["nature"] == "lien_retrait" for c in _changements(inv))
    inv.enregistrer(1, None, _hotes(vm_cpu=8))
    assert [d["objet_nom"] for d in _changements(inv, nature="reapparition")] == ["base-01"]
    assert inv.base.un("SELECT present FROM objets WHERE ref='vm-2'")["present"] == 1


def test_mesures_jamais_historisees(inv):
    inv.enregistrer(1, None, _hotes(mesure=10))
    inv.enregistrer(1, None, _hotes(mesure=90))
    assert _changements(inv, nature="modification") == []
    assert dj(inv.base.un("SELECT mesures FROM objets WHERE ref='vm-1'")["mesures"])["cpu_pct"] == 90


def test_index_de_recherche(inv):
    inv.enregistrer(1, None, _hotes())
    r = inv.base.lire("SELECT rowid FROM recherche WHERE recherche MATCH ?", ('"198.51.100.10"',))
    oid = inv.base.un("SELECT id FROM objets WHERE ref='vm-1'")["id"]
    assert [x["rowid"] for x in r] == [oid]
    assert inv.base.lire("SELECT rowid FROM recherche WHERE recherche MATCH ?", ('"02:4b:21:00:00:01"',))


def test_correlation_cable_lldp_et_mac_vue(inv):
    inv.enregistrer(1, None, _hotes())
    inv.enregistrer(2, None, _switch())
    inv.correler()
    liens = inv.base.lire("SELECT l.type, s.nom AS s, d.nom AS d, l.attributs FROM liens l JOIN objets s ON "
                          "s.id=l.source_id JOIN objets d ON d.id=l.dest_id WHERE l.origine='deduit' AND l.present=1")
    cables = [x for x in liens if x["type"] == "cable"]
    assert len(cables) == 1 and {cables[0]["s"], cables[0]["d"]} == {"vmnic0", "Gi1/0/1"}
    assert dj(cables[0]["attributs"])["protocoles"] == ["lldp"]
    macs = [x for x in liens if x["type"] == "mac_vue_sur"]
    assert [(x["s"], x["d"]) for x in macs] == [("web-01", "Gi1/0/2")]     # port 3 (5 MAC) = lien montant : ignoré
    assert [c["nature"] for c in _changements(inv) if c["nature"].startswith("lien_ajout")]


def test_correlation_ambigue_ne_cree_rien(inv):
    r = _switch()
    r.objets[0].nom = "sw-01"
    inv.enregistrer(2, None, r)
    r2 = _switch()
    inv.enregistrer(3, None, r2)                        # deuxième « sw-01 » (même nom, même châssis) : ambigu
    inv.enregistrer(1, None, _hotes())
    inv.correler()
    assert inv.base.un("SELECT count(*) AS n FROM liens WHERE type='cable' AND present=1")["n"] == 0


def test_correlation_retiree_quand_le_voisin_disparait(inv):
    inv.enregistrer(1, None, _hotes())
    inv.enregistrer(2, None, _switch())
    inv.correler()
    r = _hotes()
    r.objets[1].attributs["voisins"] = []
    inv.enregistrer(1, None, r)
    inv.correler()
    assert inv.base.un("SELECT count(*) AS n FROM liens WHERE type='cable' AND present=1")["n"] == 0
    assert any(c["nature"] == "lien_retrait" and c["diff"]["origine"] == "deduit" for c in _changements(inv))


def test_meme_materiel(inv):
    inv.enregistrer(1, None, _hotes())
    r = Releve()
    r.ajouter(Objet("serveur", "/redfish/v1/Systems/1", "SRV001", {"serie": "SRV001"}))
    r.ajouter(Objet("serveur", "/redfish/v1/Systems/2", "bidon", {"serie": "To Be Filled By O.E.M."}))
    inv.enregistrer(3, None, r)
    inv.correler()
    m = inv.base.lire("SELECT s.nom AS s, d.nom AS d FROM liens l JOIN objets s ON s.id=l.source_id JOIN objets d "
                      "ON d.id=l.dest_id WHERE l.type='meme_materiel'")
    assert m == [{"s": "SRV001", "d": "esx-01"}]


def test_cables_declares(inv):
    inv.enregistrer(1, None, _hotes())
    inv.enregistrer(2, None, _switch(macs_port2=()))
    nic = inv.base.un("SELECT id FROM objets WHERE nom='vmnic0'")["id"]
    p3 = inv.base.un("SELECT id FROM objets WHERE nom='Gi1/0/3'")["id"]
    vm = inv.base.un("SELECT id FROM objets WHERE nom='web-01'")["id"]
    c = inv.cabler(p3, nic, "C-042", "baie 2", "admin")
    assert c["etiquette"] == "C-042" and {c["a_nom"], c["b_nom"]} == {"vmnic0", "Gi1/0/3"}
    assert inv.base.un("SELECT count(*) AS n FROM liens WHERE origine='manuel' AND type='cable'")["n"] == 1
    with pytest.raises(ErreurConnecteur):
        inv.cabler(nic, p3, "", "", "admin")                                 # déjà déclaré (ordre indifférent)
    with pytest.raises(ErreurConnecteur):
        inv.cabler(nic, vm, "", "", "admin")                                 # une VM n'a pas de câble
    with pytest.raises(ErreurConnecteur):
        inv.cabler(nic, nic, "", "", "admin")
    inv.enregistrer(1, None, _hotes())                                      # une collecte ne touche pas au câble
    assert inv.base.un("SELECT count(*) AS n FROM liens WHERE origine='manuel' AND present=1")["n"] == 1
    inv.decabler(c["id"], "admin")
    assert inv.base.un("SELECT count(*) AS n FROM liens WHERE origine='manuel'")["n"] == 0
    natures = [x["nature"] for x in _changements(inv) if x["diff"].get("origine") == "manuel"]
    assert natures == ["lien_ajout", "lien_retrait"]


def test_cable_declare_vers_switch_coupe_la_mac_vue(inv):
    inv.enregistrer(1, None, _hotes())
    r = _switch()
    inv.enregistrer(2, None, r)
    r2 = Releve()
    sw2 = r2.ajouter(Objet("switch", "switch", "sw-02", {}))
    p = r2.ajouter(Objet("port_switch", "if:1", "Gi1/0/48", {"voisins": []}))
    r2.lier(p, "interface_de", sw2)
    inv.enregistrer(3, None, r2)
    inv.correler()
    assert inv.base.un("SELECT count(*) AS n FROM liens WHERE type='mac_vue_sur' AND present=1")["n"] == 1
    a = inv.base.un("SELECT id FROM objets WHERE nom='Gi1/0/2'")["id"]
    b = inv.base.un("SELECT id FROM objets WHERE nom='Gi1/0/48'")["id"]
    inv.cabler(a, b, "", "", "admin")
    inv.correler()
    assert inv.base.un("SELECT count(*) AS n FROM liens WHERE type='mac_vue_sur' AND present=1")["n"] == 0


def test_releve_refuse_les_liens_deduits(inv):
    from app.connecteurs import verifier_releve
    r = _hotes()
    r.lier(("vm", "vm-1"), "cable", ("hote", "host-1"))
    with pytest.raises(ValueError):
        verifier_releve(r)


def test_purge(inv):
    inv.enregistrer(1, None, _hotes())
    inv.enregistrer(1, None, _hotes(avec_vm2=False))
    inv.base.ecrire("UPDATE objets SET disparu_le=? WHERE ref='vm-2'", (maintenant() - 100 * 86400,))
    inv.base.ecrire("UPDATE changements SET date=? WHERE nature='premiere_collecte'", (maintenant() - 500 * 86400,))
    inv.purger(400, 90)
    assert inv.base.un("SELECT count(*) AS n FROM objets WHERE ref='vm-2'")["n"] == 0
    assert inv.base.lire("SELECT rowid FROM recherche WHERE recherche MATCH ?", ('"base"',)) == []
    assert _changements(inv, nature="premiere_collecte") == []
    assert _changements(inv, nature="disparition")                         # historique récent gardé
