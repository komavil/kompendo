# SPDX-License-Identifier: AGPL-3.0-or-later
"""Données de démonstration de kompendo : un petit parc entièrement inventé (noms génériques, adresses des plages
réservées à la documentation RFC 5737 / RFC 3849, adresses MAC « administrées localement » 02:…), envoyé par l'API
comme des fichiers de collecte importés. Sert aux tests, aux captures de la documentation et à l'essai de
l'interface — jamais une donnée réelle.

    python tools/demo/demo.py http://127.0.0.1:8104 <clé de passerelle>      # parc puis une 2e collecte modifiée

Le script crée aussi le dossier d'exploitation « Exploitation — Exemple SA » (organisation inventée) et en génère
une version après chaque collecte : deux versions et leurs différences.

Parc : 2 switchs (cœur + accès) reliés entre eux, cluster vSphere de 3 hôtes, 2 nœuds Proxmox, 1 hôte Hyper-V,
1 hôte KVM, 3 serveurs vus par leur BMC (même matériel que les hôtes vSphere), 1 baie de stockage."""
from __future__ import annotations

import sys

VLANS = {10: "administration", 20: "production", 30: "stockage", 40: "sauvegarde", 99: "invites"}


def mac(*octets: int) -> str:
    return ":".join(f"{x:02x}" for x in (0x02, 0x4b, *octets))


def fichier(plateforme: str, objets: list, liens: list) -> dict:
    return {"format": "kompendo-collecte", "version": 1, "plateforme": plateforme, "collecteur": "demo",
            "version_collecteur": "0.0.1", "date": "2026-12-28T09:00:00Z", "objets": objets, "liens": liens}


def o(type_, ref, nom, attributs=None, mesures=None) -> dict:
    return {"type": type_, "ref": ref, "nom": nom, "attributs": attributs or {}, "mesures": mesures or {}}


def li(st, sr, type_, dt, dr, **a) -> dict:
    return {"source": [st, sr], "type": type_, "dest": [dt, dr], "attributs": a}


def hotes_vsphere(etape: int) -> list[tuple[str, int, str]]:
    """(nom, port du switch de cœur, numéro de série)."""
    return [("esx-01", 1, "SRV0A1"), ("esx-02", 2, "SRV0A2"), ("esx-03", 3, "SRV0A3")]


def switchs(etape: int) -> dict:
    objets, liens = [], []
    for sw, nports, modele, ip in (("sw-coeur-01", 24, "Switch 25G 24 ports", "192.0.2.2"),
                                   ("sw-acces-01", 16, "Switch 1G 16 ports", "192.0.2.3")):
        objets.append(o("switch", sw, sw, {"nom_systeme": sw, "modele": modele, "chassis": mac(0x10, 0, 0, 1 if
                                                                                             "coeur" in sw else 2),
                                           "adresse": ip, "lieu": "Salle A — baie 2"}))
        for vid, nom in VLANS.items():
            objets.append(o("vlan", f"{sw}/vlan:{vid}", f"VLAN {vid} — {nom}", {"vlan_id": vid, "nom_vlan": nom}))
            liens.append(li("vlan", f"{sw}/vlan:{vid}", "membre_de", "switch", sw))
        for p in range(1, nports + 1):
            n = f"ethernet1/1/{p}"
            a = {"nom_court": f"eth1/1/{p}", "type": "ethernet", "vitesse_mbps": 25000 if "coeur" in sw else 1000,
                 "voisins": [], "vlan_natif": 10, "vlans_etiquetes": [], "vlans_non_etiquetes": [10]}
            m = {"etat_lien": "bas", "macs_vues": []}
            if "coeur" in sw and p <= 3:                                  # hôtes vSphere : trunk
                a |= {"vlans_etiquetes": [20, 30, 40], "alias": f"esx-0{p} vmnic0"}
                m["etat_lien"] = "haut"
            elif "coeur" in sw and p in (5, 6):                           # nœuds Proxmox
                a |= {"vlans_etiquetes": [20, 30], "alias": f"pve-0{p - 4}"}
                m["etat_lien"] = "haut"
            elif "coeur" in sw and p == 8:                                # baie
                a |= {"vlan_natif": 30, "vlans_non_etiquetes": [30], "alias": "baie-01 ctrl A"}
                m["etat_lien"] = "haut"
                a["voisins"] = [{"protocole": "lldp", "systeme": "baie-01", "chassis": mac(0x30, 0, 0, 1),
                                 "port": "ctrl-a-eth0", "port_desc": None}]
            elif "coeur" in sw and p == 24:                               # lien montant vers l'accès
                a |= {"vlans_etiquetes": list(VLANS), "alias": "vers sw-acces-01"}
                m["etat_lien"] = "haut"
                m["macs_vues"] = [mac(0x50, 0, 0, i) for i in range(1, 9)]
                a["voisins"] = [{"protocole": "lldp", "systeme": "sw-acces-01", "chassis": mac(0x10, 0, 0, 2),
                                 "port": "ethernet1/1/16", "port_desc": None}]
            elif "acces" in sw and p == 16:
                a |= {"vlans_etiquetes": list(VLANS), "alias": "vers sw-coeur-01"}
                m["etat_lien"] = "haut"
                a["voisins"] = [{"protocole": "lldp", "systeme": "sw-coeur-01", "chassis": mac(0x10, 0, 0, 1),
                                 "port": "ethernet1/1/24", "port_desc": None}]
            elif "acces" in sw and p == 1:                                # Hyper-V : MAC vue, pas de LLDP
                a |= {"vlan_natif": 20, "vlans_non_etiquetes": [20]}
                m |= {"etat_lien": "haut", "macs_vues": [mac(0x40, 0, 0, 1)]}
            elif "acces" in sw and p == 2:                                # KVM
                a |= {"vlan_natif": 20, "vlans_non_etiquetes": [20]}
                m |= {"etat_lien": "haut", "macs_vues": [mac(0x41, 0, 0, 1)]}
            elif "acces" in sw and 3 <= p <= 5:                           # BMC des serveurs
                a |= {"vlan_natif": 10, "vlans_non_etiquetes": [10]}
                m |= {"etat_lien": "haut", "macs_vues": [mac(0x60, 0, 0, p - 2)]}
            if etape == 2 and "acces" in sw and p == 6:                   # nouveau port branché
                m["etat_lien"] = "haut"
            objets.append(o("port_switch", f"{sw}/{n}", n, a, m))
            liens.append(li("port_switch", f"{sw}/{n}", "interface_de", "switch", sw))
    return fichier("reseau", objets, liens)


def vsphere(etape: int) -> dict:
    objets = [o("cluster", "domain-c8", "cluster-prod", {"plateforme": "vmware", "ha": True, "drs": True})]
    liens = []
    for k, (h, port, serie) in enumerate(hotes_vsphere(etape), 1):
        objets.append(o("hote", f"host-{k}", h, {
            "plateforme": "vmware", "nom_systeme": f"{h}.exemple.test", "fabricant": "Constructeur A",
            "modele": "Serveur 2U", "serie": serie, "version": "8.0.3", "coeurs": 64, "memoire_mio": 524288,
            "macs": [mac(0x20, 0, k, 0), mac(0x20, 0, k, 1)], "ips": [f"192.0.2.{10 + k}/24"]},
            {"etat": "connecte", "cpu_pct": 22 + 7 * k}))
        liens.append(li("hote", f"host-{k}", "membre_de", "cluster", "domain-c8"))
        for n in (0, 1):
            nic = f"host-{k}/vmnic{n}"
            voisins = [{"protocole": "lldp", "systeme": "sw-coeur-01", "chassis": mac(0x10, 0, 0, 1),
                        "port": f"ethernet1/1/{port}", "port_desc": None}] if n == 0 else []
            objets.append(o("interface", nic, f"vmnic{n}", {"type": "physique", "macs": [mac(0x20, 0, k, n)],
                                                           "vitesse_mbps": 25000, "voisins": voisins},
                            {"etat_lien": "haut" if n == 0 else "bas"}))
            liens.append(li("interface", nic, "interface_de", "hote", f"host-{k}"))
        objets.append(o("commutateur_virtuel", f"host-{k}/vSwitch0", f"vSwitch0 ({h})", {"type": "vSwitch standard"}))
        liens.append(li("commutateur_virtuel", f"host-{k}/vSwitch0", "porte", "hote", f"host-{k}"))
        liens.append(li("commutateur_virtuel", f"host-{k}/vSwitch0", "remonte_par", "interface", f"host-{k}/vmnic0"))
    for ds, cap, util in (("ds-prod-01", 8 * 2**40, 5.1 * 2**40), ("ds-prod-02", 8 * 2**40, 7.4 * 2**40),
                          ("ds-iso", 2 * 2**40, 0.4 * 2**40)):
        objets.append(o("datastore", f"ds/{ds}", ds, {"type": "VMFS" if "prod" in ds else "NFS", "partage": True},
                        {"capacite_octets": cap, "utilise_octets": int(util)}))
        for k in (1, 2, 3):
            liens.append(li("hote", f"host-{k}", "monte", "datastore", f"ds/{ds}"))
    for pg, vid in (("pg-production", 20), ("pg-stockage", 30), ("pg-sauvegarde", 40)):
        objets.append(o("reseau", f"net/{pg}", pg, {"type": "groupe de ports", "vlan": vid}))
    vms = [("app-web-01", 1, 4, 8192), ("app-web-02", 2, 4, 8192), ("base-01", 3, 8, 65536), ("base-02", 1, 8, 65536),
           ("annuaire-01", 2, 2, 8192), ("supervision-01", 3, 4, 16384), ("fichiers-01", 1, 4, 16384),
           ("messagerie-01", 2, 8, 32768), ("rebond-01", 3, 2, 4096)]
    if etape == 2:
        vms.append(("app-web-03", 3, 4, 8192))                               # VM ajoutée
        vms = [v for v in vms if v[0] != "rebond-01"]                        # VM supprimée
    for i, (vm, h, cpu, mem) in enumerate(vms, 1):
        if etape == 2 and vm == "base-01":
            cpu, mem = 16, 131072                                           # VM agrandie
        if etape == 2 and vm == "app-web-01":
            h = 2                                                           # VM déplacée
        objets.append(o("vm", f"vm-{100 + i}" if vm != "app-web-03" else "vm-200", vm, {
            "plateforme": "vmware", "vcpu": cpu, "memoire_mio": mem, "systeme": "Linux 64 bits" if "annuaire" not in vm
            else "Windows Server 64 bits", "macs": [mac(0x21, 0, 0, i)], "ips": [f"198.51.100.{20 + i}"],
            "cartes": [{"mac": mac(0x21, 0, 0, i), "reseau": "pg-production", "vlan": 20}]},
            {"etat": "allumee"}))
        ref = f"vm-{100 + i}" if vm != "app-web-03" else "vm-200"
        liens.append(li("vm", ref, "heberge_par", "hote", f"host-{h}"))
        liens.append(li("vm", ref, "stocke_sur", "datastore", "ds/ds-prod-01" if i % 2 else "ds/ds-prod-02"))
        liens.append(li("vm", ref, "connecte_a", "reseau", "net/pg-production"))
    return fichier("vmware", objets, liens)


def proxmox(etape: int) -> dict:
    objets = [o("cluster", "cluster", "pve-labo", {"plateforme": "proxmox", "noeuds": 2})]
    liens = []
    for k in (1, 2):
        n = f"pve-0{k}"
        objets.append(o("hote", f"node/{n}", n, {"plateforme": "proxmox", "nom_systeme": n, "coeurs": 32,
                                                  "memoire_mio": 262144, "systeme": "pve-manager/9.1",
                                                  "macs": [mac(0x22, 0, k, 0)]}, {"etat": "online"}))
        liens.append(li("hote", f"node/{n}", "membre_de", "cluster", "cluster"))
        objets.append(o("interface", f"{n}/eno1", "eno1", {
            "type": "physique", "macs": [mac(0x22, 0, k, 0)],
            "voisins": [{"protocole": "lldp", "systeme": "sw-coeur-01", "chassis": mac(0x10, 0, 0, 1),
                         "port": f"ethernet1/1/{4 + k}", "port_desc": None}]}, {"actif": True}))
        liens.append(li("interface", f"{n}/eno1", "interface_de", "hote", f"node/{n}"))
        objets.append(o("commutateur_virtuel", f"{n}/vmbr0", f"vmbr0 ({n})", {"type": "pont Linux",
                                                                              "vlan_aware": True}))
        liens.append(li("commutateur_virtuel", f"{n}/vmbr0", "porte", "hote", f"node/{n}"))
        liens.append(li("commutateur_virtuel", f"{n}/vmbr0", "remonte_par", "interface", f"{n}/eno1"))
    objets.append(o("datastore", "storage/ceph-vm", "ceph-vm", {"type": "rbd", "partage": True},
                    {"capacite_octets": 12 * 2**40, "utilise_octets": int(3.2 * 2**40)}))
    for k, (vm, typ) in enumerate((("ci-runner-01", "qemu"), ("depots-01", "qemu"), ("proxy-01", "lxc"),
                                   ("dns-01", "lxc")), 1):
        t = "vm" if typ == "qemu" else "conteneur"
        objets.append(o(t, f"{typ}/{100 + k}", vm, {"plateforme": "proxmox", "vmid": 100 + k, "vcpu": 2,
                                                   "memoire_mio": 4096, "macs": [mac(0x23, 0, 0, k)]},
                        {"etat": "running"}))
        liens.append(li(t, f"{typ}/{100 + k}", "heberge_par", "hote", f"node/pve-0{1 + k % 2}"))
        liens.append(li(t, f"{typ}/{100 + k}", "stocke_sur", "datastore", "storage/ceph-vm"))
        liens.append(li(t, f"{typ}/{100 + k}", "connecte_a", "commutateur_virtuel", f"pve-0{1 + k % 2}/vmbr0",
                        vlan=20))
    for k in (1, 2):
        liens.append(li("hote", f"node/pve-0{k}", "monte", "datastore", "storage/ceph-vm"))
    return fichier("proxmox", objets, liens)


def hyperv(etape: int) -> dict:
    h = "hv-01.exemple.test"
    objets = [o("hote", h, "hv-01", {"plateforme": "hyperv", "nom_systeme": h, "fabricant": "Constructeur B",
                                     "modele": "Serveur 1U", "serie": "SRV0B1", "coeurs": 24, "memoire_mio": 196608,
                                     "macs": [mac(0x40, 0, 0, 1)]}),
              o("interface", f"{h}/Ethernet", "Ethernet", {"type": "physique", "macs": [mac(0x40, 0, 0, 1)],
                                                           "voisins": []}, {"etat_lien": "Up"}),
              o("commutateur_virtuel", f"{h}/switch/externe", "Externe (hv-01)", {"type": "vSwitch Hyper-V External"})]
    liens = [li("interface", f"{h}/Ethernet", "interface_de", "hote", h),
             li("commutateur_virtuel", f"{h}/switch/externe", "porte", "hote", h),
             li("commutateur_virtuel", f"{h}/switch/externe", "remonte_par", "interface", f"{h}/Ethernet")]
    for k, vm in enumerate(("rds-01", "impression-01", "compta-01"), 1):
        ref = f"5a1f0000-0000-4000-8000-00000000000{k}"
        objets.append(o("vm", ref, vm, {"plateforme": "hyperv", "generation": 2, "vcpu": 4, "memoire_mio": 8192,
                                        "macs": [mac(0x42, 0, 0, k)]}, {"etat": "Running"}))
        liens.append(li("vm", ref, "heberge_par", "hote", h))
        liens.append(li("vm", ref, "connecte_a", "commutateur_virtuel", f"{h}/switch/externe", vlan=20))
    return fichier("hyperv", objets, liens)


def kvm(etape: int) -> dict:
    objets = [o("hote", "hote", "kvm-01", {"plateforme": "kvm", "nom_systeme": "kvm-01", "systeme": "Debian 13",
                                           "macs": [mac(0x41, 0, 0, 1)]}),
              o("interface", "if:enp1s0", "enp1s0", {"type": "physique", "macs": [mac(0x41, 0, 0, 1)],
                                                    "voisins": []}, {"etat_lien": "UP"}),
              o("commutateur_virtuel", "pont:br0", "br0", {"type": "pont Linux"}),
              o("datastore", "pool:default", "default", {"type": "dir"},
                {"capacite_octets": 900 * 2**30, "utilise_octets": 410 * 2**30})]
    liens = [li("interface", "if:enp1s0", "interface_de", "hote", "hote"),
             li("commutateur_virtuel", "pont:br0", "porte", "hote", "hote"),
             li("commutateur_virtuel", "pont:br0", "remonte_par", "interface", "if:enp1s0"),
             li("hote", "hote", "monte", "datastore", "pool:default")]
    for k, vm in enumerate(("test-01", "test-02"), 1):
        ref = f"7c2e0000-0000-4000-8000-00000000000{k}"
        objets.append(o("vm", ref, vm, {"plateforme": "kvm", "vcpu": 2, "memoire_mio": 2048,
                                        "macs": [mac(0x43, 0, 0, k)]}, {"etat": "en marche"}))
        liens += [li("vm", ref, "heberge_par", "hote", "hote"), li("vm", ref, "connecte_a", "commutateur_virtuel",
                                                                    "pont:br0"),
                  li("vm", ref, "stocke_sur", "datastore", "pool:default")]
    return fichier("kvm", objets, liens)


def bmc(etape: int) -> dict:
    objets, liens = [], []
    for k, (h, _port, serie) in enumerate(hotes_vsphere(etape), 1):
        s = f"/redfish/v1/Systems/{k}"
        objets.append(o("serveur", s, serie, {"fabricant": "Constructeur A", "modele": "Serveur 2U", "serie": serie,
                                              "processeurs": 2, "memoire_gio": 512,
                                              "emplacement": {"rangee": "A", "baie": "A2", "u": 10 + 2 * k}},
                        {"alimentation": "On", "sante": "OK"}))
        b = f"/redfish/v1/Managers/{k}"
        objets.append(o("bmc", b, f"bmc-{h}", {"modele": "Contrôleur de gestion", "micrologiciel": "7.10",
                                               "macs": [mac(0x60, 0, 0, k)], "ips": [f"192.0.2.{50 + k}"]}))
        liens.append(li("bmc", b, "gere", "serveur", s))
        for n in (0, 1):
            p = f"{s}/ports/{n}"
            objets.append(o("interface", p, f"Carte 25G port {n + 1}", {"type": "physique",
                                                                          "macs": [mac(0x20, 0, k, n)],
                                                                          "voisins": []}))
            liens.append(li("interface", p, "interface_de", "serveur", s))
    return fichier("bmc", objets, liens)


def baie(etape: int) -> dict:
    objets = [o("baie", "/redfish/v1/Storage/1", "baie-01", {"fabricant": "Constructeur C", "modele": "Baie 24 SSD",
                                                             "serie": "BAIE0C1", "chassis": mac(0x30, 0, 0, 1)},
                {"sante": "OK"}),
              o("interface", "/redfish/v1/Storage/1/ports/a", "ctrl-a-eth0", {"type": "physique",
                                                                              "macs": [mac(0x30, 0, 0, 2)],
                                                                              "voisins": []})]
    liens = [li("interface", "/redfish/v1/Storage/1/ports/a", "interface_de", "baie", "/redfish/v1/Storage/1")]
    for k, (v, cap) in enumerate((("vol-vmfs-01", 8), ("vol-vmfs-02", 8), ("vol-sauvegarde", 20)), 1):
        objets.append(o("volume", f"/redfish/v1/Storage/1/Volumes/{k}", v, {"capacite_octets": cap * 2**40,
                                                                             "raid": "RAID6"}))
        liens.append(li("baie", "/redfish/v1/Storage/1", "contient", "volume", f"/redfish/v1/Storage/1/Volumes/{k}"))
    return fichier("stockage", objets, liens)


CIBLES = (("Switchs (fichier)", "reseau", switchs), ("cluster-prod", "vmware", vsphere),
          ("pve-labo", "proxmox", proxmox), ("hv-01", "hyperv", hyperv), ("kvm-01", "kvm", kvm),
          ("BMC salle A", "bmc", bmc), ("baie-01", "stockage", baie))


def dossier_demo(client) -> dict:
    """Modèle « DTSI — Exemple SA » (copie du modèle par défaut, organisation inventée) et dossier d'exploitation
    couvrant toutes les sources ; « sur demande » pendant le chargement (une version par étape, pas une par fichier
    importé), puis « à chaque changement » une fois le parc chargé."""
    defaut = client.get("/api/v1/templates/catalog").json()["defaut"]
    defaut["nom"] = "DTSI — Exemple SA"
    defaut["page_de_garde"]["organisation"] = "Exemple SA"
    defaut["page_de_garde"]["auteur"] = {"fr": "Équipe d'exploitation", "en": "Operations team"}
    r = client.post("/api/v1/templates", json=defaut)
    r.raise_for_status()
    r = client.post("/api/v1/documents", json={"nom": "Exploitation — Exemple SA", "modele_id": r.json()["id"],
                                               "langue": "fr", "perimetre": [],
                                               "planification": {"mode": "manuel", "heure": 6, "jour": 1,
                                                                 "toujours": False},
                                               "conservation": 50, "actif": True})
    r.raise_for_status()
    return r.json()


def remplir(client, etapes: int = 2, dossier: bool = False) -> dict[str, int]:
    """Crée les cibles « import » et envoie les fichiers (`client` : TestClient ou httpx.Client déjà authentifié).
    Étape 2 : seconde collecte avec des changements (VM ajoutée, supprimée, agrandie, déplacée ; port branché).
    `dossier` : crée aussi le dossier d'exploitation de démonstration et en génère une version après chaque étape
    (donc deux versions, avec leurs différences)."""
    ids = {}
    import json
    for nom, plateforme, _f in CIBLES:
        r = client.post("/api/v1/targets", json={"nom": nom, "type": "import", "plateforme": plateforme})
        r.raise_for_status()
        ids[nom] = r.json()["id"]
    d = dossier_demo(client) if dossier else None
    for etape in range(1, etapes + 1):
        for nom, _p, f in CIBLES:
            r = client.post(f"/api/v1/imports/{ids[nom]}", content=json.dumps(f(etape)).encode(),
                            headers={"Content-Type": "application/json", "X-Nom-Fichier": f"demo-{etape}.json"})
            r.raise_for_status()
        if d:
            r = client.post(f"/api/v1/documents/{d['id']}/generate", json={})
            r.raise_for_status()
    if d:
        d["planification"]["mode"] = "changement"
        r = client.put(f"/api/v1/documents/{d['id']}", json={k: d[k] for k in (
            "nom", "modele_id", "langue", "perimetre", "planification", "conservation", "actif")})
        r.raise_for_status()
        ids["dossier"] = d["id"]
    return ids


if __name__ == "__main__":
    import httpx
    url, cle = sys.argv[1], sys.argv[2]
    with httpx.Client(base_url=url, headers={"X-Kompendo-Cle": cle, "X-Requested-With": "kompendo"},
                      verify=False, timeout=60) as c:   # noqa: S501 - serveur local de démonstration (certificat auto-signé)
        print(remplir(c, dossier=True))
