# SPDX-License-Identifier: AGPL-3.0-or-later
"""Connecteur ssh_switch contre un serveur SSH local jetable (paramiko, 127.0.0.1, sorties inventées : tests/
sorties_switch.py) : Cisco IOS (show version / interfaces status / lldp et cdp neighbors detail / mac address-table /
vlan brief) et Dell OS10 (show version / system / interface status / lldp neighbors detail / mac address-table) —
ports, mode accès / trunk et VLAN, voisins LLDP / CDP rattachés au bon port, MAC vues ; commandes `show` fixées
seulement ; famille détectée ou imposée ; clé d'hôte non approuvée et identifiants refusés ; commande refusée ;
sorties hostiles."""
import json

import pytest
from app.connecteurs import ErreurConnecteur, verifier_releve
from app.connecteurs.ssh_switch import COMMANDES, SSHSwitch, etat_ios, plage_vlans
from outils_ssh import ServeurSSH
from sorties_switch import (IOS_CDP, IOS_ETAT, IOS_LLDP, IOS_MAC, IOS_VERSION, IOS_VLAN, OS10_ETAT, OS10_LLDP,
                            OS10_MAC, OS10_SYSTEME, OS10_VERSION)

SECRET = {"utilisateur": "audit", "mot_de_passe": "secret-de-test"}
IOS = {"show version": IOS_VERSION, "show interfaces status": IOS_ETAT, "show lldp neighbors detail": IOS_LLDP,
       "show cdp neighbors detail": IOS_CDP, "show mac address-table": IOS_MAC, "show vlan brief": IOS_VLAN}
OS10 = {"show version": OS10_VERSION, "show system": OS10_SYSTEME, "show interface status": OS10_ETAT,
        "show lldp neighbors detail": OS10_LLDP, "show mac address-table": OS10_MAC}


def _table(sorties, **changes):
    t = {k: (0, v, "") for k, v in sorties.items()}
    t.update(changes)
    return t


def _objets(r):
    return {(o.type, o.ref): o for o in r.objets}


def _liens(r):
    return {(li.source, li.type, li.dest): li.attributs for li in r.liens}


def test_cisco_ios():
    with ServeurSSH(_table(IOS)) as srv:
        r = SSHSwitch(srv.cible(), SECRET).collecter()
        assert srv.recues == ["show version", "show interfaces status", "show lldp neighbors detail",
                              "show cdp neighbors detail", "show mac address-table", "show vlan brief"]
    r = verifier_releve(r)
    o = _objets(r)
    sw = o[("switch", "switch")]
    assert sw.nom == "sw-acces-01" and sw.attributs["famille"] == "cisco_ios"
    assert sw.attributs["modele"] == "WS-C2960X-24TS-L" and sw.attributs["serie"] == "FOC0000X0AA"
    assert sw.attributs["logiciel"].startswith("Cisco IOS Software, C2960X Software") and "15.2(7)E4" in \
        sw.attributs["logiciel"]
    g1 = o[("port_switch", "port:gi1/0/1")]
    assert g1.nom == "Gi1/0/1" and g1.attributs["description"] == "kvm-a eno1"
    assert g1.attributs["mode"] == "acces" and g1.attributs["vlan_natif"] == 10
    assert g1.mesures["etat_lien"] == "connected" and g1.mesures["vitesse"] == "a-1000"   # alignée à droite
    assert g1.mesures["macs_vues"] == ["02:00:00:00:04:00", "02:00:00:0b:00:01"] and g1.mesures["nb_macs"] == 2
    assert g1.attributs["voisins"] == [{"protocole": "lldp", "chassis": "0200.000b.0001", "port": "eno1",
                                        "port_desc": "eno1", "systeme": "kvm-a.exemple.test"}]
    assert o[("port_switch", "port:gi1/0/2")].mesures["macs_vues"] == []         # entrée STATIC ignorée
    assert o[("port_switch", "port:gi1/0/3")].attributs["mode"] == "trunk"
    assert o[("port_switch", "port:gi1/0/3")].mesures["vitesse"] == "1000"
    assert o[("port_switch", "port:gi1/0/3")].attributs["voisins"][0]["systeme"] == "esx-a.exemple.test"
    te = o[("port_switch", "port:te1/0/1")]
    assert te.mesures["vitesse"] == "10G"
    assert sorted(v["protocole"] for v in te.attributs["voisins"]) == ["cdp", "lldp"]   # même port, deux noms
    cdp = next(v for v in te.attributs["voisins"] if v["protocole"] == "cdp")
    assert cdp == {"protocole": "cdp", "chassis": None, "systeme": "sw-coeur.exemple.test",
                   "port": "TenGigabitEthernet1/0/48", "port_desc": None, "plateforme": "cisco WS-C3850-24T",
                   "adresse": "192.0.2.2"}
    assert o[("port_switch", "port:po1")].mesures["macs_vues"] == []             # agrégat : MAC non rattachées
    assert {ref for t, ref in o if t == "vlan"} == {"vlan:1", "vlan:10", "vlan:20", "vlan:1002", "vlan:1003"}
    assert o[("vlan", "vlan:10")].attributs == {"vlan_id": 10, "nom_vlan": "serveurs"}
    li = _liens(r)
    assert li[(("port_switch", "port:gi1/0/1"), "interface_de", ("switch", "switch"))] == {}
    assert li[(("port_switch", "port:gi1/0/1"), "vlan", ("vlan", "vlan:10"))] == {"mode": "non_etiquete"}
    assert li[(("port_switch", "port:gi1/0/2"), "vlan", ("vlan", "vlan:1"))] == {"mode": "non_etiquete"}
    assert li[(("vlan", "vlan:20"), "membre_de", ("switch", "switch"))] == {}
    assert not any(k[0] == ("port_switch", "port:gi1/0/3") and k[1] == "vlan" for k in li)
    assert len([x for x in r.objets if x.type == "port_switch"]) == 7
    assert r.avertissements == []
    assert SECRET["mot_de_passe"] not in json.dumps([(x.attributs, x.mesures) for x in r.objets])


def test_dell_os10():
    with ServeurSSH(_table(OS10)) as srv:
        r = SSHSwitch(srv.cible(nom="sw-tor-b"), SECRET).collecter()
        assert srv.recues == ["show version", "show system", "show interface status", "show lldp neighbors detail",
                              "show mac address-table"]
    r = verifier_releve(r)
    o = _objets(r)
    sw = o[("switch", "switch")]
    assert sw.nom == "sw-tor-b" and sw.attributs["famille"] == "dell_os10"
    assert sw.attributs["modele"] == "S5248F-ON" and sw.attributs["logiciel"] == "10.5.6.2"
    assert sw.attributs["serie"] == "TAGOS10"
    p1 = o[("port_switch", "port:eth1/1/1")]
    assert p1.nom == "Eth1/1/1" and p1.attributs["mode"] == "acces" and p1.attributs["vlan_natif"] == 10
    assert p1.attributs["description"] == "kvm-a eno2" and p1.mesures["vitesse"] == "25G"
    assert p1.attributs["voisins"] == [{"protocole": "lldp", "chassis": "02:00:00:0b:00:01", "port": "eno2",
                                        "port_desc": "eno2", "systeme": "kvm-a.exemple.test"}]
    assert p1.mesures["macs_vues"] == ["02:00:00:0b:00:01"]                      # « ethernet1/1/1 » = « Eth 1/1/1 »
    p2 = o[("port_switch", "port:eth1/1/2")]
    assert p2.attributs["mode"] == "trunk" and p2.attributs["vlans_etiquetes"] == [20, 30, 31, 32]  # Mode T
    assert p2.attributs["vlan_natif"] == 1
    assert p2.attributs["voisins"][0]["port_desc"] == "port 1 on dvSwitch dvs-a (Etherswitch)"
    assert o[("port_switch", "port:eth1/1/3")].mesures["macs_vues"] == []        # adresse statique ignorée
    assert o[("port_switch", "port:eth1/1/49:1")].attributs["vlans_etiquetes"] == [10, 20]
    assert len([x for x in r.objets if x.type == "port_switch"]) == 4             # port-channel non créé
    assert r.avertissements == []


def test_famille_imposee_ou_inconnue():
    with ServeurSSH(_table(OS10, **{"show version": (0, "Système maison 1.0\n", "")})) as srv:
        with pytest.raises(ErreurConnecteur) as e:
            SSHSwitch(srv.cible(), SECRET).collecter()
        assert e.value.cle == "connecteur.ssh_switch.famille" and srv.recues == ["show version"]
        r = SSHSwitch(srv.cible(options={"famille": "dell_os10"}), SECRET).collecter()
        assert len([x for x in r.objets if x.type == "port_switch"]) == 4
        srv.recues.clear()
        for mauvais in ("cisco_ios; reload", "junos", "configure terminal"):
            with pytest.raises(ErreurConnecteur) as e:
                SSHSwitch(srv.cible(options={"famille": mauvais}), SECRET).collecter()
            assert e.value.cle == "connecteur.ssh_switch.famille"
        assert srv.recues == ["show version"] * 3                                 # rien d'autre n'est lancé


def test_commandes_show_seulement():
    for fam in COMMANDES.values():
        for c in fam.values():
            assert c.startswith("show ") and not any(x in c for x in (";", "|", "\n", "conf", "write", "copy"))


def test_cle_hote_non_approuvee_rien_envoye():
    with ServeurSSH(_table(IOS)) as srv:
        autre = ServeurSSH({})
        autre.sock.close()
        with pytest.raises(ErreurConnecteur) as e:
            SSHSwitch(srv.cible(cle_hote=autre.empreinte()), SECRET).collecter()
        assert e.value.cle == "connecteur.ssh.cle_hote_differente"
        assert srv.auths == [] and srv.recues == []


def test_identifiants_refuses():
    with ServeurSSH(_table(IOS)) as srv:
        with pytest.raises(ErreurConnecteur) as e:
            SSHSwitch(srv.cible(), {"utilisateur": "audit", "mot_de_passe": "mauvais"}).collecter()
        assert e.value.cle == "connecteur.ssh.auth_refusee" and "mauvais" not in e.value.detail
        assert srv.recues == []


def test_commandes_refusees():
    refus = "                   ^\n% Invalid input detected at '^' marker.\n\n"
    t = _table(IOS, **{"show cdp neighbors detail": (0, refus, ""), "show lldp neighbors detail": (0, "% LLDP is not "
                                                                                                    "enabled\n", ""),
                       "show vlan brief": (1, "", "")})
    with ServeurSSH(t) as srv:
        r = verifier_releve(SSHSwitch(srv.cible(), SECRET).collecter())
    assert len(r.avertissements) == 2                                             # cdp refusée, vlan en erreur
    assert all(x.attributs["voisins"] == [] for x in r.objets if x.type == "port_switch")   # pas de LLDP
    assert not any(x.type == "vlan" for x in r.objets)
    with ServeurSSH(_table(IOS, **{"show version": (0, refus, "")})) as srv:
        with pytest.raises(ErreurConnecteur) as e:
            SSHSwitch(srv.cible(), SECRET).collecter()
        assert e.value.cle == "connecteur.ssh_switch.commande" and srv.recues == ["show version"]


def test_sorties_hostiles():
    enorme = "Local Intf: Gi1/0/1\nSystem Name: " + "S" * 100_000 + "\n"
    beaucoup = _ios_ports(2500)
    t = _table(IOS, **{"show lldp neighbors detail": (0, enorme, ""), "show interfaces status": (0, beaucoup, ""),
                       "show mac address-table": (0, "  10    zzzz.0000.0400    DYNAMIC     Gi1/0/1\n"
                                                     "  99999 0200.0000.0400    DYNAMIC     Gi1/0/1\n", "")})
    with ServeurSSH(t) as srv:
        r = verifier_releve(SSHSwitch(srv.cible(), SECRET).collecter())
    o = _objets(r)
    assert len([x for x in r.objets if x.type == "port_switch"]) == 2000          # MAX_PORTS
    assert len(o[("port_switch", "port:gi1/0/1")].attributs["voisins"][0]["systeme"]) <= 200
    assert all(x.mesures["macs_vues"] == [] for x in r.objets if x.type == "port_switch")


def _ios_ports(n):
    from sorties_switch import _ios_etat
    return _ios_etat([(f"Gi{1 + i // 48}/0/{1 + i % 48}", "", "notconnect", "1", "auto", "auto", "10/100/1000BaseTX")
                      for i in range(n)])


def test_analyseurs():
    assert plage_vlans("10,20-22 4090-5000") == [10, 20, 21, 22, 4090, 4091, 4092, 4093, 4094]
    assert plage_vlans("-") == [] and plage_vlans("") == []
    p = etat_ios(IOS_ETAT)
    assert [(x["nom"], x["vlan"], x["vitesse"], x["type"]) for x in p][:3] == [
        ("Gi1/0/1", "10", "a-1000", "10/100/1000BaseTX"), ("Gi1/0/2", "1", "auto", "10/100/1000BaseTX"),
        ("Gi1/0/3", "trunk", "1000", "10/100/1000BaseTX")]
    assert p[5]["type"] == "Not Present" and p[6]["type"] is None
