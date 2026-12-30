# SPDX-License-Identifier: AGPL-3.0-or-later
"""Connecteur ssh_linux contre un serveur SSH local jetable (paramiko, 127.0.0.1, sorties inventées) : hôte KVM
(cartes, agrégat, pont, sous-interface VLAN, voisin LLDP par `lldpctl -f json0`, numéro de série et UUID par
`virsh -r sysinfo` quand /sys/class/dmi/id est réservé à root), VM libvirt (`dumpxml` en lecture seule), réseaux et
pools ; même analyse pour l'import du script collecteurs/linux-kvm.sh ; commandes fixées et en lecture seule ; clé
d'hôte non approuvée et identifiants refusés ; hôte sans virsh ni lldpd ; sorties hostiles.

Formes (docs/etude/reseau-snmp-lldp.md § 6.1, docs/etude/plateformes-inventaire.md § 4) : `ip -j -d link` (linkinfo
info_kind / info_slave_kind / info_data.id, master), `ip -j addr` (addr_info), json0 de lldpd (listes partout),
`dumpxml` d'un domaine actif (la source d'une carte « network » porte aussi le pont créé par libvirt)."""
import json

import pytest
from app.connecteurs import ErreurConnecteur, verifier_releve
from app.connecteurs.ssh_linux import CMD, SEP, SSHLinux, sysinfo_smbios, voisins_lldpctl
from outils_ssh import ServeurSSH

SECRET = {"utilisateur": "audit", "mot_de_passe": "secret-de-test"}

LIENS = [
    {"ifindex": 1, "ifname": "lo", "flags": ["LOOPBACK", "UP"], "link_type": "loopback",
     "address": "00:00:00:00:00:00"},
    {"ifindex": 2, "ifname": "eno1", "flags": ["BROADCAST", "SLAVE", "UP"], "mtu": 1500, "master": "bond0",
     "operstate": "UP", "link_type": "ether", "address": "02:00:00:0b:00:01",
     "linkinfo": {"info_slave_kind": "bond",
                  "info_slave_data": {"state": "ACTIVE", "perm_hwaddr": "02:00:00:0b:00:01"}}},
    {"ifindex": 3, "ifname": "eno2", "flags": ["BROADCAST", "SLAVE", "UP"], "master": "bond0", "operstate": "UP",
     "link_type": "ether", "address": "02:00:00:0b:00:01",
     "linkinfo": {"info_slave_kind": "bond", "info_slave_data": {"perm_hwaddr": "02:00:00:0b:00:02"}}},
    {"ifindex": 4, "ifname": "bond0", "flags": ["MASTER", "UP"], "master": "br0", "operstate": "UP",
     "link_type": "ether", "address": "02:00:00:0b:00:01", "linkinfo": {"info_kind": "bond",
                                                                         "info_data": {"mode": "802.3ad"}}},
    {"ifindex": 5, "ifname": "br0", "flags": ["UP"], "operstate": "UP", "link_type": "ether",
     "address": "02:00:00:0b:00:01", "linkinfo": {"info_kind": "bridge", "info_data": {"stp_state": 0}}},
    {"ifindex": 6, "ifname": "bond0.20", "flags": ["UP"], "link": "bond0", "operstate": "UP", "link_type": "ether",
     "address": "02:00:00:0b:00:01", "linkinfo": {"info_kind": "vlan", "info_data": {"protocol": "802.1Q", "id": 20}}},
    {"ifindex": 7, "ifname": "virbr0", "flags": ["UP"], "operstate": "DOWN", "link_type": "ether",
     "address": "02:00:00:0b:01:00", "linkinfo": {"info_kind": "bridge"}},
    {"ifindex": 8, "ifname": "vnet0", "master": "br0", "operstate": "UNKNOWN", "link_type": "ether",
     "address": "fe:00:00:00:04:00", "linkinfo": {"info_kind": "tun", "info_slave_kind": "bridge"}},
    {"ifindex": 9, "ifname": "wg0", "link_type": "none", "linkinfo": {"info_kind": "wireguard"}},
]
ADRESSES = [
    {"ifindex": 1, "ifname": "lo", "addr_info": [{"family": "inet", "local": "127.0.0.1", "prefixlen": 8,
                                                  "scope": "host"}]},
    {"ifindex": 5, "ifname": "br0", "addr_info": [
        {"family": "inet", "local": "192.0.2.81", "prefixlen": 24, "scope": "global", "label": "br0"},
        {"family": "inet6", "local": "2001:db8::81", "prefixlen": 64, "scope": "global"}]},
    {"ifindex": 6, "ifname": "bond0.20", "addr_info": [{"family": "inet", "local": "198.51.100.81", "prefixlen": 24,
                                                        "scope": "global"}]},
]
LLDP = {"lldp": [{"interface": [
    {"name": "eno1", "via": "LLDP", "rid": "1", "age": "0 day, 01:00:00",
     "chassis": [{"id": [{"type": "mac", "value": "02:00:00:00:00:cc"}], "name": [{"value": "sw-c"}],
                  "descr": [{"value": "Système exemple"}], "mgmt-ip": [{"value": "192.0.2.4"}]}],
     "port": [{"id": [{"type": "ifname", "value": "Gi1/0/7"}], "descr": [{"value": "kvm-a eno1"}],
               "ttl": [{"value": "120"}]}]},
    {"name": "eno2", "via": "LLDP", "rid": "1",
     "chassis": [{"id": [{"type": "mac", "value": "02:00:00:00:00:cc"}], "name": [{"value": "sw-c"}]}],
     "port": [{"id": [{"type": "ifname", "value": "Gi1/0/8"}]}]}]}]}
SYSINFO = """<sysinfo type='smbios'>
  <bios>
    <entry name='vendor'>Fabricant Exemple</entry>
    <entry name='version'>1.2.3</entry>
  </bios>
  <system>
    <entry name='manufacturer'>Fabricant Exemple</entry>
    <entry name='product'>Serveur K</entry>
    <entry name='version'>Not Specified</entry>
    <entry name='serial'>SN-KVM-A</entry>
    <entry name='uuid'>4C4C4544-0000-1000-8000-0000000000EE</entry>
    <entry name='sku'>SKU=0000</entry>
    <entry name='family'>Not Specified</entry>
  </system>
</sysinfo>
"""
DOM_WEB = """<domain type='kvm' id='3'>
  <name>web-k</name>
  <uuid>8e1c0000-0000-4000-8000-000000000001</uuid>
  <memory unit='KiB'>4194304</memory>
  <currentMemory unit='KiB'>4194304</currentMemory>
  <vcpu placement='static'>2</vcpu>
  <os><type arch='x86_64' machine='pc-q35-9.2'>hvm</type></os>
  <devices>
    <emulator>/usr/bin/qemu-system-x86_64</emulator>
    <disk type='file' device='disk'>
      <driver name='qemu' type='qcow2'/>
      <source file='/var/lib/libvirt/images/web-k.qcow2' index='2'/>
      <target dev='vda' bus='virtio'/>
    </disk>
    <disk type='file' device='cdrom'>
      <target dev='sda' bus='sata'/>
      <readonly/>
    </disk>
    <interface type='bridge'>
      <mac address='02:00:00:00:04:00'/>
      <source bridge='br0'/>
      <vlan><tag id='30'/></vlan>
      <target dev='vnet0'/>
      <model type='virtio'/>
    </interface>
    <interface type='network'>
      <mac address='02:00:00:00:04:01'/>
      <source network='default' portid='0f0f0f0f-0000-4000-8000-000000000001' bridge='virbr0'/>
      <target dev='vnet1'/>
      <model type='e1000e'/>
    </interface>
  </devices>
</domain>"""
DOM_BASE = """<domain type='kvm'>
  <name>base-k</name>
  <uuid>8E1C0000-0000-4000-8000-000000000002</uuid>
  <memory unit='GiB'>2</memory>
  <vcpu>1</vcpu>
  <devices>
    <disk type='volume' device='disk'>
      <source pool='default' volume='base-k.qcow2'/>
      <target dev='vda' bus='virtio'/>
    </disk>
    <interface type='network'>
      <mac address='02:00:00:00:04:10'/>
      <source network='isole-k'/>
      <model type='virtio'/>
    </interface>
  </devices>
</domain>"""
RESEAUX = """<network connections='1'>
  <name>default</name>
  <uuid>0d0d0d0d-0000-4000-8000-000000000001</uuid>
  <forward mode='nat'><nat><port start='1024' end='65535'/></nat></forward>
  <bridge name='virbr0' stp='on' delay='0'/>
  <mac address='02:00:00:0b:01:00'/>
  <ip address='198.51.100.1' netmask='255.255.255.0'>
    <dhcp><range start='198.51.100.2' end='198.51.100.254'/></dhcp>
  </ip>
</network>
""" + SEP + """
<network>
  <name>isole-k</name>
  <uuid>0d0d0d0d-0000-4000-8000-000000000002</uuid>
  <bridge name='virbr1' stp='on' delay='0'/>
</network>"""
POOLS = """<pool type='dir'>
  <name>default</name>
  <uuid>0a0a0a0a-0000-4000-8000-000000000001</uuid>
  <capacity unit='bytes'>500000000000</capacity>
  <allocation unit='bytes'>100000000000</allocation>
  <available unit='bytes'>400000000000</available>
  <source></source>
  <target><path>/var/lib/libvirt/images</path><permissions><mode>0711</mode></permissions></target>
</pool>"""


def sorties(**changes) -> dict[str, tuple]:
    """{commande exacte de CMD: (code, stdout, stderr)} d'un hôte Debian 13 KVM inventé, compte sans root."""
    s = {
        "nom": (0, "kvm-a.exemple.test\n", ""),
        "os": (0, 'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nNAME="Debian GNU/Linux"\nVERSION_ID="13"\nID=debian\n',
               ""),
        "dmi": (0, "sys_vendor=Fabricant Exemple\nproduct_name=Serveur K\nproduct_serial=\nproduct_uuid=\n", ""),
        "cpu": (0, "16\nMemTotal:       65843216 kB\n", ""),
        "liens": (0, json.dumps(LIENS), ""),
        "adresses": (0, json.dumps(ADRESSES), ""),
        "lldp": (0, json.dumps(LLDP), ""),
        "virsh": (0, "oui\n", ""),
        "sysinfo": (0, SYSINFO, ""),
        "domaines": (0, f"{SEP}\n#etat running\n{DOM_WEB}\n{SEP}\n#etat shut off\n{DOM_BASE}\n", ""),
        "reseaux": (0, f"{SEP}\n{RESEAUX}\n", ""),
        "pools": (0, f"{SEP}\n{POOLS}\n", ""),
    }
    s.update(changes)
    return {CMD[k]: v for k, v in s.items()}


def _objets(r):
    return {(o.type, o.ref): o for o in r.objets}


def _liens(r):
    return {(li.source, li.type, li.dest): li.attributs for li in r.liens}


def test_collecte_hote_kvm():
    with ServeurSSH(sorties()) as srv:
        r = SSHLinux(srv.cible(), SECRET).collecter()
        assert srv.recues == list(CMD.values())                                   # commandes fixées, dans l'ordre
    r = verifier_releve(r)
    o = _objets(r)
    h = o[("hote", "hote")]
    assert h.nom == "kvm-a.exemple.test" and h.attributs["plateforme"] == "kvm"
    assert h.attributs["systeme"] == "Debian GNU/Linux 13 (trixie)"
    assert h.attributs["serie"] == "SN-KVM-A"                                     # virsh sysinfo, sans root
    assert h.attributs["uuid"] == "4c4c4544-0000-1000-8000-0000000000ee"
    assert h.attributs["fabricant"] == "Fabricant Exemple" and h.attributs["modele"] == "Serveur K"
    assert h.attributs["processeurs"] == 16 and h.attributs["memoire_mio"] == 64300
    assert h.attributs["macs"] == ["02:00:00:0b:00:01"]                          # cartes physiques
    e1 = o[("interface", "if:eno1")]
    assert e1.attributs["type"] == "physique" and e1.attributs["maitre"] == "bond0"
    assert e1.attributs["voisins"] == [{"protocole": "lldp", "systeme": "sw-c", "chassis": "02:00:00:00:00:cc",
                                        "port": "Gi1/0/7", "port_desc": "kvm-a eno1"}]
    assert o[("interface", "if:eno2")].attributs["voisins"][0]["port_desc"] is None
    assert o[("interface", "if:bond0")].attributs["type"] == "agregat"
    v = o[("interface", "if:bond0.20")]
    assert v.attributs["vlan_id"] == 20 and v.attributs["ips"] == ["198.51.100.81/24"]
    br = o[("commutateur_virtuel", "pont:br0")]
    assert br.attributs["ips"] == ["192.0.2.81/24", "2001:db8::81/64"]
    assert ("commutateur_virtuel", "pont:virbr0") in o
    assert not any(ref in ("if:lo", "if:vnet0", "if:wg0") for _, ref in o)       # boucle, tap, non ethernet

    web = o[("vm", "8e1c0000-0000-4000-8000-000000000001")]
    assert web.nom == "web-k" and web.mesures == {"etat": "running"}
    assert web.attributs["macs"] == ["02:00:00:00:04:00", "02:00:00:00:04:01"]
    assert web.attributs["vcpu"] == 2 and web.attributs["memoire_mio"] == 4096
    assert web.attributs["cartes"][0] == {"type": "bridge", "mac": "02:00:00:00:04:00", "source": "br0",
                                          "modele": "virtio", "vlan": 30}
    assert web.attributs["cartes"][1]["source"] == "default"                      # réseau libvirt, pas son pont
    assert web.attributs["disques"] == [{"periph": "disk", "source": "/var/lib/libvirt/images/web-k.qcow2",
                                         "pool": None, "cible": "vda"}]
    base = o[("vm", "8e1c0000-0000-4000-8000-000000000002")]
    assert base.mesures == {"etat": "shut off"} and base.attributs["memoire_mio"] == 2048
    assert o[("reseau", "net:default")].attributs == {"type": "réseau libvirt", "mode": "nat", "pont": "virbr0"}
    assert o[("reseau", "net:isole-k")].attributs["mode"] == "isole"
    ds = o[("datastore", "pool:default")]
    assert ds.attributs["chemin"] == "/var/lib/libvirt/images" and ds.mesures == {"capacite_octets": 500000000000,
                                                                                  "libre_octets": 400000000000}

    w, b = ("vm", "8e1c0000-0000-4000-8000-000000000001"), ("vm", "8e1c0000-0000-4000-8000-000000000002")
    li = _liens(r)
    attendus = {
        (("interface", "if:eno1"), "interface_de", ("hote", "hote")): {},
        (("interface", "if:bond0"), "remonte_par", ("interface", "if:eno1")): {},
        (("commutateur_virtuel", "pont:br0"), "remonte_par", ("interface", "if:bond0")): {},
        (("commutateur_virtuel", "pont:br0"), "porte", ("hote", "hote")): {},
        (("reseau", "net:default"), "porte", ("commutateur_virtuel", "pont:virbr0")): {},
        (("reseau", "net:isole-k"), "porte", ("hote", "hote")): {},                # pont non vu par ip : l'hôte
        (("hote", "hote"), "monte", ("datastore", "pool:default")): {},
        (w, "heberge_par", ("hote", "hote")): {},
        (w, "connecte_a", ("commutateur_virtuel", "pont:br0")): {"vlan": 30},
        (w, "connecte_a", ("reseau", "net:default")): {"vlan": None},
        (w, "stocke_sur", ("datastore", "pool:default")): {},
        (b, "connecte_a", ("reseau", "net:isole-k")): {"vlan": None},
        (b, "stocke_sur", ("datastore", "pool:default")): {},
    }
    for k, v in attendus.items():
        assert li.get(k) == v, k
    assert r.avertissements == []
    assert SECRET["mot_de_passe"] not in json.dumps([(x.attributs, x.mesures) for x in r.objets])


def test_meme_analyse_par_ssh_et_par_import():
    with ServeurSSH(sorties()) as srv:
        par_ssh = verifier_releve(SSHLinux(srv.cible(), SECRET).collecter())
    brut = {k: sorties()[CMD[k]][1] for k in CMD}
    par_import = verifier_releve(SSHLinux({"hote": ""}, {}).inventaire(brut))
    def sans_adresse(r):                       # seule différence : l'adresse de la cible SSH
        return [(o.type, o.ref, {k: v for k, v in o.attributs.items() if k != "adresse"}, o.mesures)
                for o in r.objets]
    assert sans_adresse(par_ssh) == sans_adresse(par_import)
    assert {(li.source, li.type, li.dest) for li in par_ssh.liens} == \
        {(li.source, li.type, li.dest) for li in par_import.liens}


def test_commandes_fixees_en_lecture_seule():
    for c in CMD.values():
        assert "virsh" not in c.replace("command -v virsh", "") or "virsh -r -c qemu:///system" in c
        for interdit in (" start", " destroy", " define", " undefine", "edit", " rm ", ">", "sudo", "tee ",
                         "net-start", "pool-build", "ip link set", "ip addr add"):
            assert interdit not in c.replace("2>/dev/null", "").replace(">/dev/null 2>&1", ""), (c, interdit)


def test_hote_sans_virsh_ni_lldpd_et_compte_root():
    s = sorties(virsh=(0, "non\n", ""), lldp=(127, "", "lldpctl: not found\n"),
                dmi=(0, "sys_vendor=Fabricant Exemple\nproduct_name=Serveur K\nproduct_serial=SN-DMI-1\n"
                        "product_uuid=4c4c4544-0000-1000-8000-0000000000ff\n", ""))
    with ServeurSSH(s) as srv:
        r = verifier_releve(SSHLinux(srv.cible(), SECRET).collecter())
        assert not any("virsh -r" in c for c in srv.recues)                       # ni sysinfo ni domaines
    o = _objets(r)
    h = o[("hote", "hote")]
    assert h.attributs["plateforme"] == "linux" and h.attributs["serie"] == "SN-DMI-1"
    assert all(x.attributs.get("voisins", []) == [] for x in r.objets if x.type == "interface")
    assert not any(x.type in ("vm", "reseau", "datastore") for x in r.objets)
    assert r.avertissements == []                                                 # lldpd absent : pas une erreur


def test_sysinfo_valeurs_de_remplissage_ignorees():
    remplissage = SYSINFO.replace("SN-KVM-A", "To Be Filled By O.E.M.").replace(
        "4C4C4544-0000-1000-8000-0000000000EE", "03000200-0400-0500-0006-000700080009")
    brut = {k: sorties(sysinfo=(0, remplissage, ""))[CMD[k]][1] for k in CMD}
    h = _objets(SSHLinux({"hote": ""}, {}).inventaire(brut))[("hote", "hote")]
    assert h.attributs["serie"] is None and h.attributs["uuid"] is None
    assert sysinfo_smbios("<!DOCTYPE x [<!ENTITY a 'b'>]><sysinfo type='smbios'/>") == {}
    assert sysinfo_smbios("<sysinfo type='fwcfg'><entry name='serial'>x</entry></sysinfo>") == {}
    assert sysinfo_smbios("pas du xml") == {}


def test_cle_hote_non_approuvee_rien_envoye():
    with ServeurSSH(sorties()) as srv:
        autre = ServeurSSH({})
        autre.sock.close()
        with pytest.raises(ErreurConnecteur) as e:
            SSHLinux(srv.cible(cle_hote=autre.empreinte()), SECRET).collecter()
        assert e.value.cle == "connecteur.ssh.cle_hote_differente"
        assert srv.auths == [] and srv.recues == []
        with pytest.raises(ErreurConnecteur) as e:
            SSHLinux(srv.cible(cle_hote=None), SECRET).collecter()
        assert e.value.cle == "connecteur.ssh.cle_hote_requise" and srv.auths == []


def test_identifiants_refuses():
    with ServeurSSH(sorties()) as srv:
        with pytest.raises(ErreurConnecteur) as e:
            SSHLinux(srv.cible(), {"utilisateur": "audit", "mot_de_passe": "mauvais"}).collecter()
        assert e.value.cle == "connecteur.ssh.auth_refusee" and "mauvais" not in e.value.detail
        assert srv.recues == []


def test_commande_refusee_avertissement():
    with ServeurSSH(sorties(pools=(1, "", "error: failed to connect to the hypervisor\n"))) as srv:
        r = verifier_releve(SSHLinux(srv.cible(), SECRET).collecter())
    assert r.avertissements == ["commande « pools » : code 1"]
    assert not any(x.type == "datastore" for x in r.objets) and any(x.type == "vm" for x in r.objets)


def test_lldpctl_json0_formes():
    assert voisins_lldpctl("") == {} and voisins_lldpctl("{pas du json") == {}
    assert voisins_lldpctl("[" * 100000) == {} and voisins_lldpctl('{"lldp": [{}]}') == {}
    assert voisins_lldpctl('{"lldp": [{"interface": [{"name": "eth0"}]}]}') == {
        "eth0": {"protocole": "lldp", "systeme": None, "chassis": None, "port": None, "port_desc": None}}


def _import(**changes):
    brut = {k: sorties()[CMD[k]][1] for k in CMD}
    brut.update(changes)
    return verifier_releve(SSHLinux({"hote": ""}, {}).inventaire(brut))


@pytest.mark.parametrize("cle, valeur", [("liens", "{pas du json"), ("liens", '{"pas": "liste"}'),
                                         ("adresses", "[" * 100000)])
def test_ip_json_illisible_refuse(cle, valeur):
    with pytest.raises(ErreurConnecteur) as e:
        _import(**{cle: valeur})
    assert e.value.cle == "connecteur.ssh_linux.reponse_invalide"


def test_sorties_hostiles_ignorees():
    hostiles = [dict(LIENS[1], ifname="x" * 5000), {"ifname": "e1", "link_type": "ether", "linkinfo": "bond"},
                {"ifname": "e2", "link_type": "ether", "linkinfo": {"info_kind": "vlan", "info_data": ["x"]}},
                {"ifname": "e3", "link_type": "ether", "address": ["02:00:00:00:00:01"]}, "pas un objet", 42]
    adr = ADRESSES + [{"ifname": "e1", "addr_info": 7}, {"ifname": "e3", "addr_info": ["x", {"local": "192.0.2.9"}]}]
    dom_doctype = "<!DOCTYPE d [<!ENTITY x SYSTEM 'file:///etc/shadow'>]><domain><name>&x;</name></domain>"
    dom_uuid = DOM_BASE.replace("8E1C0000-0000-4000-8000-000000000002", "../../etc")
    dom_tag = DOM_WEB.replace("<tag id='30'/>", "<tag id='trente'/>").replace(
        "8e1c0000-0000-4000-8000-000000000001", "8e1c0000-0000-4000-8000-000000000003")
    r = _import(liens=json.dumps(LIENS + hostiles), adresses=json.dumps(adr),
                domaines=f"{SEP}\n{dom_doctype}\n{SEP}\n{dom_uuid}\n{SEP}\n#etat running\n{dom_tag}\n",
                sysinfo="<sysinfo type='smbios'><system><entry name='serial'>" + "S" * 100_000 + "</entry></system>"
                        "</sysinfo>")
    o = _objets(r)
    assert ("vm", "8e1c0000-0000-4000-8000-000000000003") in o and len([x for x in r.objets if x.type == "vm"]) == 1
    assert o[("vm", "8e1c0000-0000-4000-8000-000000000003")].attributs["cartes"][0]["vlan"] is None
    assert len(o[("hote", "hote")].attributs["serie"]) <= 200
    assert all(len(x.ref) <= 400 for x in r.objets)
