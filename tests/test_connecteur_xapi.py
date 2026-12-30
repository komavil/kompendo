# SPDX-License-Identifier: AGPL-3.0-or-later
"""Connecteur XenAPI (XCP-ng) contre un faux serveur JSON-RPC 2.0 local (127.0.0.1, données inventées) : inventaire
d'un pool de deux hôtes (PIF physiques et VLAN, réseaux, SR locaux et partagés, VM avec VIF, VBD / VDI et adresses
des outils invités), filtrage des modèles, instantanés et domaines de contrôle, lecture seule (get_all_records
seulement), refus (empreinte, identifiants, membre non maître, session invalide, réponses malformées).

Formes (docs/etude/plateformes-inventaire.md § 3) : `<classe>.get_all_records(session)` → {ref: enregistrement} ;
erreurs JSON-RPC {"error": {"message": CODE, "data": [paramètres]}} ; PIF.VLAN = -1 sans VLAN ; références vides
« OpaqueRef:NULL » ; VM.get_all_records rend aussi modèles, instantanés et dom0 ; cpu_info est une table de textes."""
import json

import pytest
from app.connecteurs import ErreurConnecteur, charger, verifier_releve
from outils import ServeurTLS, feuille
from outils_connecteurs import cible, cible_autre_empreinte, corps_json, toutes_les_entetes

SECRET = {"utilisateur": "lecteur", "mot_de_passe": "mdp-xapi-de-test"}
SESSION = "OpaqueRef:11111111-2222-4333-8444-555555555555"
NUL = "OpaqueRef:NULL"


def ref(n: str) -> str:
    return f"OpaqueRef:{n}"


def enregistrements() -> dict:
    return {
        "pool": {ref("pool-1"): {"uuid": "0c000000-0000-4000-8000-000000000001", "name_label": "pool-a",
                                 "master": ref("h1")}},
        "host": {
            ref("h1"): {"uuid": "0b000000-0000-4000-8000-0000000000a1", "name_label": "xcp-a", "hostname": "xcp-a",
                        "address": "192.0.2.31", "enabled": True, "PIFs": [ref("pif-a0"), ref("pif-a1")],
                        "software_version": {"product_brand": "XCP-ng", "product_version": "8.3.0", "xapi": "24.19"},
                        "bios_strings": {"system-manufacturer": "Fabricant Exemple",
                                         "system-product-name": "Serveur Z", "system-serial-number": "SN-XCP-A"},
                        "cpu_info": {"cpu_count": "16", "socket_count": "2", "modelname": "Processeur exemple"},
                        "metrics": ref("hm1")},
            ref("h2"): {"uuid": "0b000000-0000-4000-8000-0000000000a2", "name_label": "xcp-b", "hostname": "xcp-b",
                        "address": "192.0.2.32", "enabled": False, "metrics": NUL, "bios_strings": {},
                        "cpu_info": {"cpu_count": "8"}},
        },
        "host_metrics": {ref("hm1"): {"memory_total": 68719476736, "memory_free": 1, "live": True}},
        "network": {
            ref("n0"): {"uuid": "0e000000-0000-4000-8000-000000000000", "name_label": "Réseau eth0",
                        "bridge": "xenbr0", "PIFs": [ref("pif-a0"), ref("pif-b0")]},
            ref("n1"): {"uuid": "0e000000-0000-4000-8000-000000000001", "name_label": "Réseau eth1",
                        "bridge": "xenbr1"},
            ref("n20"): {"uuid": "0e000000-0000-4000-8000-000000000020", "name_label": "vlan20", "bridge": "xapi1"},
            ref("ni"): {"uuid": "0e000000-0000-4000-8000-0000000000ff",
                        "name_label": "Host internal management network", "bridge": "xenapi", "PIFs": []},
        },
        "PIF": {
            ref("pif-a0"): {"uuid": "0f000000-0000-4000-8000-0000000000a0", "device": "eth0",
                            "MAC": "02:00:00:1a:00:01", "VLAN": -1, "host": ref("h1"), "network": ref("n0"),
                            "IP": "192.0.2.31",
                            "physical": True, "management": True, "currently_attached": True},
            ref("pif-a1"): {"uuid": "0f000000-0000-4000-8000-0000000000a1", "device": "eth1",
                            "MAC": "02:00:00:1A:00:02", "VLAN": -1, "host": ref("h1"), "network": ref("n1"),
                            "IP": "", "physical": True,
                            "management": False, "currently_attached": True},
            ref("pif-a20"): {"uuid": "0f000000-0000-4000-8000-0000000000b0", "device": "eth1",
                             "MAC": "02:00:00:1a:00:02", "VLAN": 20, "host": ref("h1"), "network": ref("n20"),
                             "IP": "", "physical": False, "management": False, "currently_attached": True},
            ref("pif-b0"): {"uuid": "0f000000-0000-4000-8000-0000000000c0", "device": "eth0",
                            "MAC": "02:00:00:1b:00:01", "VLAN": -1, "host": ref("h2"), "network": ref("n0"),
                            "IP": "192.0.2.32",
                            "physical": True, "management": True, "currently_attached": False},
        },
        "SR": {
            ref("sr1"): {"uuid": "05000000-0000-4000-8000-000000000001", "name_label": "Local storage", "type": "lvm",
                         "shared": False, "physical_size": 500000000000, "physical_utilisation": 100000000000},
            ref("sr2"): {"uuid": "05000000-0000-4000-8000-000000000002", "name_label": "nfs-partage", "type": "nfs",
                         "shared": True, "physical_size": 2000000000000, "physical_utilisation": 500000000000},
        },
        "PBD": {ref("pbd1"): {"host": ref("h1"), "SR": ref("sr1"), "currently_attached": True,
                              "device_config": {"device": "/dev/sdb"}},
                ref("pbd2"): {"host": ref("h1"), "SR": ref("sr2"), "currently_attached": True,
                              "device_config": {"server": "192.0.2.40", "serverpath": "/export/xcp"}},
                ref("pbd3"): {"host": ref("h2"), "SR": ref("sr2"), "currently_attached": True}},
        "VM": {
            ref("vm1"): {"uuid": "07000000-0000-4000-8000-000000000001", "name_label": "app-x", "is_a_template": False,
                         "is_a_snapshot": False, "is_control_domain": False, "power_state": "Running",
                         "resident_on": ref("h1"), "VIFs": [ref("vif1"), ref("vif2")], "VBDs": [ref("vbd1"),
                                                                                                 ref("vbd-cd")],
                         "VCPUs_max": 2, "memory_static_max": 4294967296, "guest_metrics": ref("gm1")},
            ref("vm2"): {"uuid": "07000000-0000-4000-8000-000000000002", "name_label": "base-y", "is_a_template": False,
                         "is_a_snapshot": False, "is_control_domain": False, "power_state": "Halted",
                         "resident_on": NUL, "VIFs": [], "VBDs": [ref("vbd2")], "VCPUs_max": 1,
                         "memory_static_max": 1073741824, "guest_metrics": NUL},
            ref("tmpl"): {"uuid": "07000000-0000-4000-8000-0000000000f1", "name_label": "Debian Trixie 13",
                          "is_a_template": True, "is_a_snapshot": False, "is_control_domain": False},
            ref("snap"): {"uuid": "07000000-0000-4000-8000-0000000000f2", "name_label": "app-x avant mise à jour",
                          "is_a_template": False, "is_a_snapshot": True, "is_control_domain": False},
            ref("dom0"): {"uuid": "07000000-0000-4000-8000-0000000000f3", "name_label": "Control domain on host: xcp-a",
                          "is_a_template": False, "is_a_snapshot": False, "is_control_domain": True,
                          "resident_on": ref("h1")},
        },
        "VIF": {ref("vif1"): {"MAC": "02:00:00:00:03:00", "network": ref("n20"), "device": "0", "VM": ref("vm1")},
                ref("vif2"): {"MAC": "02:00:00:00:03:01", "network": ref("n0"), "device": "1", "VM": ref("vm1")}},
        "VBD": {ref("vbd1"): {"VM": ref("vm1"), "VDI": ref("vdi1"), "userdevice": "0", "type": "Disk"},
                ref("vbd-cd"): {"VM": ref("vm1"), "VDI": NUL, "userdevice": "3", "type": "CD"},
                ref("vbd2"): {"VM": ref("vm2"), "VDI": ref("vdi2"), "userdevice": "0", "type": "Disk"}},
        "VDI": {ref("vdi1"): {"SR": ref("sr2"), "virtual_size": 21474836480, "name_label": "app-x disque 0"},
                ref("vdi2"): {"SR": ref("sr1"), "virtual_size": 10737418240, "name_label": "base-y disque 0"}},
        "VM_guest_metrics": {ref("gm1"): {"networks": {"0/ip": "192.0.2.70", "0/ipv4/0": "192.0.2.70",
                                                       "0/ipv6/0": "2001:db8::70"}, "os_version": {"name": "Debian"}}},
    }


class FauxXapi:
    def __init__(self):
        self.recs = enregistrements()
        self.appels: list[str] = []
        self.refus: dict[str, list] = {}
        self.brut: dict[str, object] = {}

    def route(self, r):
        d = corps_json(r)
        m, p = d["method"], d["params"]
        self.appels.append(m)
        if m in self.brut:
            return 200, self.brut[m]
        if m in self.refus:
            return 200, {"jsonrpc": "2.0", "id": d["id"], "error": {"code": 1, "message": self.refus[m][0],
                                                                    "data": self.refus[m][1:]}}
        if m == "session.login_with_password":
            if p[:2] != [SECRET["utilisateur"], SECRET["mot_de_passe"]]:
                return 200, {"jsonrpc": "2.0", "id": d["id"], "error": {
                    "code": 1, "message": "SESSION_AUTHENTICATION_FAILED",
                    "data": [p[0], "Authentication failure"]}}
            return 200, {"jsonrpc": "2.0", "id": d["id"], "result": SESSION}
        if p[:1] != [SESSION]:
            return 200, {"jsonrpc": "2.0", "id": d["id"], "error": {"code": 1, "message": "SESSION_INVALID",
                                                                    "data": [str(p[:1])]}}
        if m == "session.logout":
            return 200, {"jsonrpc": "2.0", "id": d["id"], "result": ""}
        classe, _, op = m.partition(".")
        if op != "get_all_records" or classe not in self.recs:
            return 200, {"jsonrpc": "2.0", "id": d["id"], "error": {"code": 1, "message": "MESSAGE_METHOD_UNKNOWN",
                                                                    "data": [m]}}
        return 200, {"jsonrpc": "2.0", "id": d["id"], "result": self.recs[classe]}


@pytest.fixture
def cert():
    return feuille("xcp-a.exemple.test")


def _collecter(cert, faux, secret=SECRET):
    c, k = cert
    with ServeurTLS([c], k, {("POST", "/jsonrpc"): faux.route}) as srv:
        r = charger()["xapi"](cible(srv, c), secret).collecter()
    return r, srv


def _objets(r):
    return {(o.type, o.ref): o for o in r.objets}


def test_collecte_pool(cert):
    faux = FauxXapi()
    r, srv = _collecter(cert, faux)
    r = verifier_releve(r)
    o = _objets(r)
    cl = o[("cluster", "0c000000-0000-4000-8000-000000000001")]
    assert cl.nom == "pool-a" and cl.attributs["maitre"] == "xcp-a"
    a = o[("hote", "0b000000-0000-4000-8000-0000000000a1")]
    assert a.attributs["serie"] == "SN-XCP-A" and a.attributs["fabricant"] == "Fabricant Exemple"
    assert a.attributs["systeme"] == "XCP-ng 8.3.0" and a.attributs["coeurs"] == 16
    assert a.attributs["memoire_mio"] == 65536 and a.attributs["adresse_gestion"] == "192.0.2.31"
    assert a.attributs["macs"] == ["02:00:00:1a:00:01", "02:00:00:1a:00:02"]       # PIF physiques seulement
    b = o[("hote", "0b000000-0000-4000-8000-0000000000a2")]
    assert b.attributs["memoire_mio"] is None and b.attributs["serie"] is None and b.mesures == {"actif": False}

    eth0 = o[("interface", "0f000000-0000-4000-8000-0000000000a0")]
    assert eth0.attributs["type"] == "physique" and eth0.attributs["vlan_id"] is None   # VLAN -1 = sans VLAN
    assert eth0.attributs["ips"] == ["192.0.2.31"] and eth0.attributs["gestion"] is True
    v20 = o[("interface", "0f000000-0000-4000-8000-0000000000b0")]
    assert v20.attributs["type"] == "vlan" and v20.attributs["vlan_id"] == 20 and v20.attributs["ips"] == []
    assert o[("reseau", "0e000000-0000-4000-8000-000000000020")].attributs == {"type": "réseau XenAPI",
                                                                               "pont": "xapi1", "vlan": 20}
    assert o[("datastore", "05000000-0000-4000-8000-000000000002")].attributs == {"type": "nfs", "partage": True}
    assert "192.0.2.40" not in json.dumps([x.attributs for x in r.objets])       # device_config jamais recopié

    vms = {x.nom for x in r.objets if x.type == "vm"}
    assert vms == {"app-x", "base-y"}                                             # ni modèle, ni instantané, ni dom0
    vm = o[("vm", "07000000-0000-4000-8000-000000000001")]
    assert vm.attributs["macs"] == ["02:00:00:00:03:00", "02:00:00:00:03:01"]
    assert vm.attributs["cartes"][0] == {"periph": "0", "mac": "02:00:00:00:03:00", "reseau": "vlan20"}
    assert vm.attributs["ips"] == ["192.0.2.70", "2001:db8::70"]
    assert vm.attributs["disques"] == [{"periph": "0", "taille_octets": 21474836480, "nom": "app-x disque 0"}]
    assert vm.attributs["vcpu"] == 2 and vm.attributs["memoire_mio"] == 4096 and vm.mesures == {"etat": "Running"}
    y = o[("vm", "07000000-0000-4000-8000-000000000002")]
    assert y.attributs["ips"] == [] and y.mesures == {"etat": "Halted"}

    h1, h2 = ("hote", "0b000000-0000-4000-8000-0000000000a1"), ("hote", "0b000000-0000-4000-8000-0000000000a2")
    s1 = ("datastore", "05000000-0000-4000-8000-000000000001")
    s2 = ("datastore", "05000000-0000-4000-8000-000000000002")
    vm1, vm2 = ("vm", "07000000-0000-4000-8000-000000000001"), ("vm", "07000000-0000-4000-8000-000000000002")
    n20, n0 = ("reseau", "0e000000-0000-4000-8000-000000000020"), ("reseau", "0e000000-0000-4000-8000-000000000000")
    liens = {(li.source, li.type, li.dest): li.attributs for li in r.liens}
    attendus = {
        (h1, "membre_de", ("cluster", "0c000000-0000-4000-8000-000000000001")): {},
        (h1, "monte", s1): {}, (h1, "monte", s2): {}, (h2, "monte", s2): {},
        (("interface", "0f000000-0000-4000-8000-0000000000a0"), "interface_de", h1): {},
        (n20, "remonte_par", ("interface", "0f000000-0000-4000-8000-0000000000b0")): {"vlan": 20},
        (n0, "remonte_par", ("interface", "0f000000-0000-4000-8000-0000000000c0")): {"vlan": None},
        (vm1, "heberge_par", h1): {}, (vm1, "connecte_a", n20): {}, (vm1, "connecte_a", n0): {},
        (vm1, "stocke_sur", s2): {}, (vm2, "stocke_sur", s1): {},
    }
    for k, v in attendus.items():
        assert liens.get(k) == v, k
    assert not any(li.source == vm2 and li.type == "heberge_par" for li in r.liens)   # arrêtée : OpaqueRef:NULL

    # lecture seule : ouverture / fermeture de session et get_all_records, rien d'autre
    assert faux.appels[0] == "session.login_with_password" and faux.appels[-1] == "session.logout"
    assert all(m.endswith(".get_all_records") for m in faux.appels[1:-1])
    assert all(q["methode"] == "POST" and q["chemin"] == "/jsonrpc" for q in srv.recues)
    assert SECRET["mot_de_passe"] not in "".join(q["corps"].decode() for q in srv.recues[1:])
    assert SESSION not in json.dumps([(x.attributs, x.mesures) for x in r.objets])


def test_identifiants_refuses(cert):
    faux = FauxXapi()
    with pytest.raises(ErreurConnecteur) as e:
        _collecter(cert, faux, {"utilisateur": "lecteur", "mot_de_passe": "mauvais"})
    assert e.value.cle == "connecteur.xapi.auth_refusee" and "mauvais" not in e.value.detail
    assert faux.appels == ["session.login_with_password"]
    with pytest.raises(ErreurConnecteur) as e:
        charger()["xapi"]({"hote": "127.0.0.1"}, {"utilisateur": "lecteur"}).collecter()
    assert e.value.cle == "connecteur.xapi.auth_refusee"


def test_membre_non_maitre(cert):
    faux = FauxXapi()
    faux.refus["session.login_with_password"] = ["HOST_IS_SLAVE", "192.0.2.31"]
    with pytest.raises(ErreurConnecteur) as e:
        _collecter(cert, faux)
    assert e.value.cle == "connecteur.xapi.hote_esclave" and "192.0.2.31" in e.value.detail


def test_droits_insuffisants_et_classes_facultatives(cert):
    faux = FauxXapi()
    faux.refus["host_metrics.get_all_records"] = ["RBAC_PERMISSION_DENIED", "host_metrics.get_all_records"]
    faux.refus["VM_guest_metrics.get_all_records"] = ["MESSAGE_METHOD_UNKNOWN", "VM_guest_metrics.get_all_records"]
    r, _ = _collecter(cert, faux)
    r = verifier_releve(r)
    o = _objets(r)
    assert o[("hote", "0b000000-0000-4000-8000-0000000000a1")].attributs["memoire_mio"] is None
    assert o[("vm", "07000000-0000-4000-8000-000000000001")].attributs["ips"] == []
    faux = FauxXapi()
    faux.refus["VM.get_all_records"] = ["RBAC_PERMISSION_DENIED", "VM.get_all_records"]
    with pytest.raises(ErreurConnecteur) as e:
        _collecter(cert, faux)
    assert e.value.cle == "connecteur.xapi.auth_refusee"
    assert faux.appels[-1] == "session.logout"                                    # session fermée malgré l'erreur


def test_empreinte_non_approuvee_rien_envoye(cert):
    c, k = cert
    faux = FauxXapi()
    with ServeurTLS([c], k, {("POST", "/jsonrpc"): faux.route}) as srv:
        with pytest.raises(ErreurConnecteur) as e:
            charger()["xapi"](cible_autre_empreinte(srv), SECRET).collecter()
        assert srv.recues == [] and SECRET["mot_de_passe"] not in toutes_les_entetes(srv)
    assert e.value.cle == "connecteur.xapi.empreinte_differente"


@pytest.mark.parametrize("brut", [
    b"pas du json", {"jsonrpc": "2.0", "id": 1}, {"jsonrpc": "2.0", "id": 1, "error": 42}, [1, 2, 3],
    {"jsonrpc": "2.0", "id": 1, "result": "pas une table"},
])
def test_reponses_malformees_refusees(cert, brut):
    faux = FauxXapi()
    faux.brut["host.get_all_records"] = brut
    with pytest.raises(ErreurConnecteur) as e:
        _collecter(cert, faux)
    assert e.value.cle == "connecteur.xapi.reponse_invalide"


def test_reference_de_session_invalide(cert):
    faux = FauxXapi()
    faux.brut["session.login_with_password"] = {"jsonrpc": "2.0", "id": 1, "result": "OpaqueRef:x\r\nX: y"}
    with pytest.raises(ErreurConnecteur) as e:
        _collecter(cert, faux)
    assert e.value.cle == "connecteur.xapi.reponse_invalide" and len(faux.appels) == 1


def test_valeurs_hostiles(cert):
    """Champs de type inattendu (listes à la place de références, textes énormes, clés non OpaqueRef) : ignorés ou
    refus propre, jamais une exception brute."""
    faux = FauxXapi()
    recs = faux.recs
    recs["VM"][ref("vm1")]["name_label"] = "N" * 100_000
    recs["VM"]["pas-une-ref"] = {"uuid": "x", "name_label": "intrus"}
    recs["VM"][ref("vm3")] = "pas un enregistrement"
    recs["PIF"][ref("pif-a1")]["VLAN"] = "beaucoup"
    r, _ = _collecter(cert, faux)
    r = verifier_releve(r)
    o = _objets(r)
    assert len(o[("vm", "07000000-0000-4000-8000-000000000001")].nom) <= 300
    assert "intrus" not in {x.nom for x in r.objets}
    assert o[("interface", "0f000000-0000-4000-8000-0000000000a1")].attributs["vlan_id"] is None
    for champ, classe, cle, valeur in (("VIFs", "VM", "vm1", [["liste"]]), ("metrics", "host", "h1", ["x"]),
                                       ("host", "PIF", "pif-a0", {"a": 1}), ("SR", "PBD", "pbd1", ["x"]),
                                       ("guest_metrics", "VM", "vm1", {"x": 1}), ("resident_on", "VM", "vm1", [1])):
        faux = FauxXapi()
        faux.recs[classe][ref(cle)][champ] = valeur
        try:
            r, _ = _collecter(cert, faux)
            verifier_releve(r)
        except ErreurConnecteur as e:
            assert e.cle == "connecteur.xapi.reponse_invalide", champ
