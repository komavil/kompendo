# SPDX-License-Identifier: AGPL-3.0-or-later
"""Correspondance des ports LLDP / CDP (0.0.2) sur des sorties réelles publiées par Cisco, Dell et le projet lldpd
(tests/sorties_constructeurs.py, sources citées) : noms longs / courts (`port_canonique`, piège Tw ≠ Twe),
analyse des sorties SSH (Cisco IOS / IOS-XE, Dell OS10), voisin lldpd (`lldpctl -f json0`), port d'en face retrouvé
par la corrélation (nom, description ou MAC), et lldpLocPortNum → port en SNMP (dot1dBasePort d'un pont, ifIndex
sinon, IEEE 802.1AB-2005 LLDP-MIB)."""
import json

import pytest
from app.connecteurs import Objet
from app.connecteurs.snmp_switch import SNMPSwitch
from app.connecteurs.ssh_linux import voisins_lldpctl
from app.connecteurs.ssh_switch import cdp_ios, etat_os10, lldp_ios, lldp_os10
from app.inventaire import Inventaire, port_canonique

import sorties_constructeurs as S


@pytest.mark.parametrize("long_,court", S.PAIRES_NOMS)
def test_noms_longs_et_courts_publies(long_, court):
    assert port_canonique(long_) == port_canonique(court) != ""


@pytest.mark.parametrize("a,b", S.PAIRES_DIFFERENTES)
def test_noms_differents_jamais_confondus(a, b):
    assert port_canonique(a) != port_canonique(b)


def test_prefixes_inconnus_gardes_tels_quels():
    assert port_canonique("WGi 0") == "wgi0" and port_canonique("vmnic0") == "vmnic0"
    assert port_canonique("E8EB34D9B8F7:P1") == "e8eb34d9b8f7:p1" and port_canonique(None) == ""


# ------------------------------------------------------------------------------------------- SSH, Cisco
def test_ios_xe_lldp_detail_publie():
    (v,) = lldp_ios(S.IOS_XE_LLDP_DETAIL)
    assert v["local"] == "Gi1/0/1" and v["port"] == "E8EB34D9B8F7:P1" and v["port_desc"] == "SW PORT"
    assert v["systeme"] == "SEPE8EB34D9B8F7" and v["chassis"] == "0.0.0.0"


def test_ios_ancien_sans_local_intf_ignore():
    """IOS 12.2 n'écrit pas « Local Intf » dans `detail` : le port local est inconnu, aucun voisin inventé."""
    assert lldp_ios(S.IOS_LLDP_DETAIL_ANCIEN) == []


def test_ios_cdp_detail_publie():
    (v,) = cdp_ios(S.IOS_CDP_DETAIL)
    assert v["local"] == "Ethernet0/1" and v["port"] == "Ethernet0/1" and v["systeme"] == "device.cisco.com"
    assert v["plateforme"] == "cisco 3640"
    (w,) = cdp_ios("-" * 20 + "\nDevice ID: SEP1\n" + S.IOS_CDP_ISE + "\n")
    assert w["local"] == "GigabitEthernet1/0/1" and w["port"] == "Port 1"


# ------------------------------------------------------------------------------------------- SSH, Dell OS10
def test_os10_lldp_detail_et_etat_publies():
    (v,) = lldp_os10(S.OS10_LLDP_DETAIL)
    assert v == {"local": "ethernet1/1/1", "protocole": "lldp", "chassis": "00:13:21:57:ca:40",
                 "port": "ethernet1/1/10", "port_desc": "Ethernet port 1", "systeme": "LLDP-pkt-gen"}
    ports = etat_os10(S.OS10_ETAT)
    assert [p["nom"] for p in ports] == ["Eth1/1/1", "Eth1/1/2"]
    # le port local LLDP (« ethernet1/1/1 ») et la ligne d'état (« Eth 1/1/1 ») désignent le même port
    assert port_canonique(v["local"]) == port_canonique(ports[0]["nom"])


# ------------------------------------------------------------------------------------------- lldpd
def test_lldpd_voisin_publie():
    v = voisins_lldpctl(json.dumps(S.LLDPD_JSON0))["eth0"]
    assert v["chassis"] == "00:00:00:00:00:02" and v["port"] == "00:00:00:00:00:02" and v["port_desc"] == "eth1"
    assert v["systeme"] == "ns-2.example.com"
    assert "PortID:       mac 00:00:00:00:00:02" in S.LLDPD_TEXTE      # mêmes valeurs que la sortie texte publiée


# ------------------------------------------------------------------------------------------- port d'en face
def _objets(*ports):
    return {i: {"id": i, "nom": nom, "a": a} for i, (nom, a) in enumerate(ports, 1)}


def _lignes_tableau(texte):
    """Lignes de données d'un tableau `show lldp neighbors` (après le trait) → (local, port distant)."""
    corps = texte.split("-" * 20, 1)[1].splitlines()[1:]
    return [(li[:20].split()[0], li.split()[-2]) for li in corps if li.strip()]


@pytest.mark.parametrize("port_distant,attendu", [
    ("ethernet1/1/10", "Eth1/1/10"),          # OS10 ↔ OS10
    ("Eth1/51", "Ethernet1/51"),               # leaf ACI (NX-OS) vue par OS10
    ("Ethernet1/43", "Eth1/43"),               # NX-OS ↔ NX-OS
    ("Gi1/0/37", "GigabitEthernet1/0/37"),     # IOS-XE vu par NX-OS
    ("fortyGigE 0/56", "Fo0/56"),              # OS9 vu par OS10
    ("24:8a:07:28:07:fa", "nic1"),            # serveur : Port ID = MAC (OS10 ACI)
    ("00:00:00:00:00:02", "eth1"),            # lldpd : Port ID = MAC, PortDescr = nom
])
def test_port_d_en_face_retrouve(port_distant, attendu):
    objets = _objets(("Eth1/1/10", {"nom_court": "eth1/1/10"}), ("Ethernet1/51", {"nom_court": "eth1/51"}),
                     ("Eth1/43", {}), ("GigabitEthernet1/0/37", {"description": "vers coeur"}),
                     ("Fo0/56", {}), ("nic1", {"macs": ["24:8a:07:28:07:fa"]}),
                     ("eth1", {"macs": ["00:00:00:00:00:02"]}))
    p = Inventaire._port_distant({"port": port_distant, "port_desc": None}, list(objets), objets)
    assert p is not None and objets[p]["nom"] == attendu


def test_tableaux_publies_lus_et_resolus():
    """Colonnes « Port ID » des tableaux publiés (OS10 / ACI, NX-OS) : chaque port distant nommé se résout."""
    lignes = _lignes_tableau(S.OS10_ACI_LLDP_TABLEAU)
    assert ("ethernet1/1/55", "Eth1/51") in lignes and ("mgmt1/1/1", "ethernet1/1/5") in lignes
    objets = _objets(("ethernet1/1/53", {}), ("ethernet1/1/54", {}), ("Ethernet1/51", {}), ("ethernet1/1/5", {}))
    for _local, distant in lignes:
        if ":" in distant:
            continue                                        # MAC de serveur : voir test_port_d_en_face_retrouve
        assert Inventaire._port_distant({"port": distant}, list(objets), objets) is not None, distant
    assert port_canonique("Eth1/41") == port_canonique("Ethernet1/41") and "Ethernet1/43" in S.NXOS_LLDP_TABLEAU


def test_port_d_en_face_ambigu_ou_inconnu():
    objets = _objets(("Tw1/0/1", {}), ("Twe1/0/1", {}), ("Gi1/0/1", {"description": "x"}),
                     ("Gi1/0/2", {"description": "Gi1/0/1"}))
    assert objets[Inventaire._port_distant({"port": "TwoGigabitEthernet1/0/1"}, list(objets), objets)]["nom"] \
        == "Tw1/0/1"
    assert Inventaire._port_distant({"port": "Gi1/0/1"}, list(objets), objets) is None     # nom et description
    assert Inventaire._port_distant({"port": "E8EB34D9B8F7:P1"}, list(objets), objets) is None


# ------------------------------------------------------------------------------------------- SNMP lldpLocPortNum
def _ports_snmp(*lignes):
    """ifIndex → port : (ifIndex, ifName, ifDescr, mac)."""
    return {i: Objet("port_switch", f"port:{n}", n, {"nom_court": port_canonique(n), "description": d,
                                                     "alias": None, "macs": [m] if m else []})
            for i, n, d, m in lignes}


CATALYST = _ports_snmp((10101, "Gi1/0/1", "GigabitEthernet1/0/1", None), (10102, "Gi1/0/2", "GigabitEthernet1/0/2",
                                                                         None))
PONT = {1: 10101, 2: 10102}          # dot1dBasePort → ifIndex (dot1dBasePortIfIndex)


def test_snmp_pont_numerote_par_dot1dbaseport():
    """IEEE 802.1AB-2005 : sur un pont, lldpLocPortNum = dot1dBasePort (≠ ifIndex)."""
    p = SNMPSwitch._port_local(2, (5, b"Gi1/0/2", b"GigabitEthernet1/0/2"), CATALYST, PONT)
    assert p.nom == "Gi1/0/2"
    p = SNMPSwitch._port_local(1, (None, None, None), CATALYST, PONT)      # aucun nom publié : le port de pont
    assert p.nom == "Gi1/0/1"


def test_snmp_agent_numerote_par_ifindex():
    """lldpd (agent.c) et des agents de switch indexent par ifIndex même quand dot1dBasePort existe."""
    p = SNMPSwitch._port_local(10102, (5, b"Gi1/0/2", b"GigabitEthernet1/0/2"), CATALYST, PONT)
    assert p.nom == "Gi1/0/2"


def test_snmp_nom_qui_contredit_le_numero():
    """Numéro de pont 1, mais lldpLocPortId = Gi1/0/2 : le nom tranche."""
    p = SNMPSwitch._port_local(1, (5, b"Gi1/0/2", b""), CATALYST, PONT)
    assert p.nom == "Gi1/0/2"


def test_snmp_identifiant_mac_et_local():
    ports = _ports_snmp((3, "eth0", "eth0", "02:4b:00:00:00:03"), (4, "eth1", "eth1", "02:4b:00:00:00:04"))
    assert SNMPSwitch._port_local(9, (3, bytes.fromhex("024b00000004"), b""), ports, {}).nom == "eth1"
    # sous-type local(7) qui ne désigne aucun port, sans description : aucun port (pas de câble inventé)
    assert SNMPSwitch._port_local(9, (7, b"17", b""), ports, {}) is None


def test_snmp_ambigu_aucun_port():
    ports = _ports_snmp((1, "Gi1/0/1", "uplink", None), (2, "Gi1/0/2", "uplink", None))
    assert SNMPSwitch._port_local(7, (1, b"uplink", b""), ports, {}) is None
