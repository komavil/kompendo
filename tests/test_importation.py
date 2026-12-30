# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import des fichiers de collecte (app/importation.py) : format kompendo-collecte (Hyper-V, tout outil tiers) et
kompendo-brut (sorties brutes des commandes de lecture Linux / KVM, analysées par le code du connecteur SSH),
plateforme du fichier = plateforme de la cible, types connus, liens déduits refusés, bornes, JSON hostile ; et
cohérence du script collecteurs/linux-kvm.sh avec les commandes du connecteur ssh_linux."""
import json
import re
from pathlib import Path

import pytest
from app import importation as I
from app.connecteurs.ssh_linux import CMD

RACINE = Path(__file__).resolve().parents[1]


def doc(**k):
    d = {"format": "kompendo-collecte", "version": 1, "plateforme": "hyperv",
         "objets": [{"type": "hote", "ref": "hv", "nom": "hv-01", "attributs": {"macs": ["02-4B-40-00-00-01"]}},
                    {"type": "vm", "ref": "v1", "nom": "vm-01", "attributs": {"vcpu": 2}, "mesures": {"etat": "on"}}],
         "liens": [{"source": ["vm", "v1"], "type": "heberge_par", "dest": ["hote", "hv"]},
                   {"source": ["vm", "v1"], "type": "heberge_par", "dest": ["hote", "absent"]}]}
    d.update(k)
    return json.dumps(d).encode()


def test_nominal():
    r, e = I.lire(doc(collecteur="windows-hyperv", version_collecteur="0.0.1"), "hyperv")
    assert [o.nom for o in r.objets] == ["hv-01", "vm-01"]
    assert r.objets[0].attributs["macs"] == ["02:4b:40:00:00:01"]          # MAC normalisée par verifier_releve
    assert len(r.liens) == 1                                               # lien vers un objet absent : ignoré
    assert e == {"collecteur": "windows-hyperv", "version_collecteur": "0.0.1", "plateforme": "hyperv"}


@pytest.mark.parametrize("contenu, cle", [
    (b"\xff\xfe", "import.invalide"),
    (b"[]", "import.invalide"),
    (json.dumps({"format": "autre", "version": 1}).encode(), "import.invalide"),
    (doc(version=2), "import.invalide"),
    (doc(plateforme="vmware"), "import.format_plateforme"),
    (doc(plateforme="inconnue"), "import.invalide"),
    (doc(objets=[{"type": "inconnu", "ref": "x", "nom": "x"}]), "import.type_inconnu"),
    (doc(objets=[{"type": "vm", "ref": "", "nom": "x"}]), "import.invalide"),
    (doc(liens=[{"source": ["vm", "v1"], "type": "cable", "dest": ["hote", "hv"]}]), "import.invalide"),
    (doc(liens=[{"source": "vm", "type": "heberge_par", "dest": ["hote", "hv"]}]), "import.invalide"),
    (doc(objets=[{"type": "vm", "ref": "x", "nom": "x", "attributs": {"a": "x" * 5000}}]), "import.invalide"),
    (b"[" * 100000, "import.invalide"),
])
def test_refus(contenu, cle):
    with pytest.raises(I.ErreurImport) as e:
        I.lire(contenu, "hyperv")
    assert e.value.cle == cle


def test_trop_gros():
    with pytest.raises(I.ErreurImport) as e:
        I.lire(b" " * (I.LIMITE_FICHIER + 1), "hyperv")
    assert e.value.cle == "import.trop_gros"


LIENS = json.dumps([
    {"ifname": "lo", "link_type": "loopback", "address": "00:00:00:00:00:00"},
    {"ifname": "enp1s0", "link_type": "ether", "address": "02:4b:41:00:00:01", "master": "br0", "operstate": "UP"},
    {"ifname": "br0", "link_type": "ether", "address": "02:4b:41:00:00:01", "linkinfo": {"info_kind": "bridge"},
     "operstate": "UP"},
    {"ifname": "vnet0", "link_type": "ether", "address": "fe:54:00:00:00:01", "master": "br0"}])
ADRESSES = json.dumps([{"ifname": "br0", "addr_info": [{"local": "192.0.2.20", "prefixlen": 24, "scope": "global"}]}])
LLDP = json.dumps({"lldp": [{"interface": [{"name": "enp1s0", "chassis": [{"id": [{"type": "mac",
                                                                                   "value": "02:4b:10:00:00:02"}],
                                                                           "name": [{"value": "sw-acces-01"}]}],
                                            "port": [{"id": [{"type": "ifname", "value": "ethernet1/1/2"}],
                                                      "descr": [{"value": "acces kvm"}]}]}]}]})


def test_brut_linux_par_le_code_du_connecteur():
    d = {"format": "kompendo-brut", "version": 1, "plateforme": "linux", "collecteur": "linux-kvm",
         "sorties": {"nom": "kvm-01\n", "os": 'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nID=debian\n',
                     "dmi": "sys_vendor=Constructeur\nproduct_name=Modele\nproduct_serial=\nproduct_uuid=\n",
                     "cpu": "8\nMemTotal:       16303888 kB\n", "liens": LIENS, "adresses": ADRESSES, "lldp": LLDP,
                     "virsh": "non\n", "inconnue": "ignorée"}}
    r, e = I.lire(json.dumps(d).encode(), "kvm")
    par = {(o.type, o.nom): o for o in r.objets}
    h = par[("hote", "kvm-01")]
    assert h.attributs["systeme"] == "Debian GNU/Linux 13 (trixie)" and h.attributs["memoire_mio"] == 15921
    nic = par[("interface", "enp1s0")]
    assert nic.attributs["voisins"] == [{"protocole": "lldp", "systeme": "sw-acces-01", "chassis": "02:4b:10:00:00:02",
                                         "port": "ethernet1/1/2", "port_desc": "acces kvm"}]
    assert ("commutateur_virtuel", "br0") in par and ("interface", "vnet0") not in par
    assert e["plateforme"] == "linux"
    with pytest.raises(I.ErreurImport) as x:
        I.lire(json.dumps(d).encode(), "hyperv")
    assert x.value.cle == "import.format_plateforme"
    d["sorties"]["liens"] = "pas du json"
    with pytest.raises(I.ErreurImport):
        I.lire(json.dumps(d).encode(), "linux")


def test_script_linux_lance_les_commandes_du_connecteur():
    """collecteurs/linux-kvm.sh doit lancer exactement les commandes de CMD (même analyse côté serveur)."""
    sh = (RACINE / "collecteurs" / "linux-kvm.sh").read_text()
    cles = re.findall(r"printf '(?:,)?\"(\w+)\":'", sh)
    assert sorted(cles) == sorted(CMD)
    for cle in ("nom", "os", "cpu", "liens", "adresses", "lldp"):
        assert CMD[cle] in sh, cle
    assert "lldpctl -f json0" in sh and "virsh -r -c qemu:///system" in sh
    for interdit in ("virsh start", "virsh destroy", " rm ", "curl", "wget", "nc "):
        assert interdit not in sh


def test_script_hyperv_lecture_seule():
    ps = (RACINE / "collecteurs" / "windows-hyperv.ps1").read_text()
    ps = re.sub(r"<#.*?#>", "", ps, flags=re.S)                          # aide (commentaires) exclue
    ps = "\n".join(x for x in ps.splitlines() if not x.lstrip().startswith("#"))
    verbes = set(re.findall(r"\b([A-Z][a-z]+)-(?:VM|Net|Cluster|Cim)\w*", ps))
    assert verbes <= {"Get"}, verbes
    assert "kompendo-collecte" in ps and "Invoke-WebRequest" not in ps
    assert not re.search(r"\b(Set|New|Remove|Start|Stop|Enable|Disable)-(?!StrictMode|Object)", ps)
