# SPDX-License-Identifier: AGPL-3.0-or-later
"""Connecteur Linux / KVM par SSH (type `ssh_linux`) : inventaire d'un hôte Linux et, si libvirt est présent, de ses
VM KVM, réseaux et pools de stockage — commandes de lecture fixées par le code, libvirt ouvert en lecture seule
(`virsh -r`, socket libvirt-sock-ro).

Commandes (documentation : iproute2 `ip -json`, `bridge -json` ; lldpd `lldpctl -f json0` ; libvirt `virsh` —
détail et sources : docs/etude/plateformes-inventaire.md et docs/etude/reseau-snmp-lldp.md) :
- `hostname`, `/etc/os-release`, `/sys/class/dmi/id/{sys_vendor,product_name,product_serial,product_uuid}`
  (product_serial et product_uuid ne sont lisibles que par root : absents sinon, sans erreur), nombre de
  processeurs et mémoire ;
- `ip -j link show`, `ip -j addr show` : cartes physiques (link_type ether sans linkinfo), ponts (info_kind
  bridge → commutateur virtuel), agrégats (bond), sous-interfaces VLAN (vlan, info_data.id) ; `master` = pont ou
  agrégat de rattachement ;
- `lldpctl -f json0` (si lldpd tourne et que le compte est dans le groupe _lldpd) : voisin LLDP de chaque carte ;
- `virsh -r sysinfo` (si virsh est là) : XML SMBIOS lu par le démon libvirt (root), donc numéro de série et UUID de
  l'hôte sans root — <sysinfo type='smbios'><system><entry name='manufacturer|product|serial|uuid'> ; pris quand
  /sys/class/dmi/id ne les donne pas (valeurs de remplissage « Not Specified », « To Be Filled By O.E.M. »… ignorées) ;
- `virsh -r list --all --uuid` puis `virsh -r dumpxml <uuid>` et `virsh -r domstate <uuid>` (boucle dans la
  commande, UUID venus de virsh, jamais d'un texte de kompendo) ; `virsh -r net-list --all --name` +
  `net-dumpxml` ; `virsh -r pool-list --all --name` + `pool-dumpxml`.
Compte : utilisateur sans privilège ; libvirt en lecture seule ne demande aucun groupe (socket libvirt-sock-ro en
0777 par défaut) ; pour LLDP, membre du groupe _lldpd.
Secret : {utilisateur, mot_de_passe} ou {utilisateur, cle_privee[, phrase]}."""
from __future__ import annotations

import json
import re

from .. import ssh
from ._commun import erreur
from ._xml import analyser_xml
from . import Connecteur, ErreurConnecteur, Objet, Releve, enregistrer, normaliser_mac

T = "ssh_linux"
SEP = "#kompendo-suivant"
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
VIRSH = "virsh -r -c qemu:///system"
CMD = {
    "nom": "hostname -f 2>/dev/null || hostname",
    "os": "cat /etc/os-release",
    "dmi": "for f in sys_vendor product_name product_serial product_uuid; do printf '%s=' \"$f\"; "
           "cat /sys/class/dmi/id/$f 2>/dev/null || echo; done",
    "cpu": "nproc; grep -m1 MemTotal /proc/meminfo",
    "liens": "ip -j -d link show",
    "adresses": "ip -j addr show",
    "lldp": "lldpctl -f json0 2>/dev/null",
    "virsh": "command -v virsh >/dev/null 2>&1 && echo oui || echo non",
    "sysinfo": f"{VIRSH} sysinfo",
    "domaines": f"for u in $({VIRSH} list --all --uuid); do echo '{SEP}'; echo \"#etat $({VIRSH} domstate \"$u\")\"; "
                f"{VIRSH} dumpxml \"$u\"; done",
    "reseaux": f"for n in $({VIRSH} net-list --all --name); do echo '{SEP}'; {VIRSH} net-dumpxml \"$n\"; done",
    "pools": f"for p in $({VIRSH} pool-list --all --name); do echo '{SEP}'; {VIRSH} pool-dumpxml \"$p\"; done",
}
MAX_VM = 5000
_REMPLISSAGE = {"", "not specified", "not applicable", "to be filled by o.e.m.", "default string", "none", "0",
                "system serial number", "system product name", "system manufacturer", "unknown",
                "03000200-0400-0500-0006-000700080009", "00000000-0000-0000-0000-000000000000"}


def os_release(t: str) -> dict:
    d = {}
    for ligne in t.splitlines():
        k, _, v = ligne.partition("=")
        if k in ("PRETTY_NAME", "ID", "VERSION_ID"):
            d[k] = v.strip().strip('"')[:120]
    return d


def cle_valeur(t: str) -> dict:
    return {k.strip(): v.strip()[:200] for k, _, v in (ligne.partition("=") for ligne in t.splitlines()) if k.strip()}


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _premier(v):
    return v[0] if isinstance(v, list) and v else (v if isinstance(v, dict) else {})


def _valeur_json0(v):
    x = _premier(v)
    return str(x.get("value"))[:200] if isinstance(x, dict) and x.get("value") not in (None, "") else None


def voisins_lldpctl(t: str) -> dict[str, dict]:
    """Sortie de `lldpctl -f json0` → {interface locale: voisin}. Le format json0 met toujours des listes (forme
    stable quel que soit le nombre de voisins, au contraire de `-f json`) : {"lldp": [{"interface": [{"name": "eth0",
    "chassis": [{"id": [{"type", "value"}], "name": [{"value"}]}], "port": [{"id": [...], "descr": [...]}]}]}]}."""
    try:
        d = json.loads(t or "{}")
    except (ValueError, RecursionError):
        return {}
    lldp = _premier(d.get("lldp")) if isinstance(d, dict) else {}
    ifs = lldp.get("interface") if isinstance(lldp, dict) else None
    sortie = {}
    for bloc in ifs if isinstance(ifs, list) else []:
        if not isinstance(bloc, dict) or not isinstance(bloc.get("name"), str):
            continue
        ch, port = _premier(bloc.get("chassis")), _premier(bloc.get("port"))
        sortie[bloc["name"][:64]] = {
            "protocole": "lldp", "systeme": _valeur_json0(ch.get("name")), "chassis": _valeur_json0(ch.get("id")),
            "port": _valeur_json0(port.get("id")), "port_desc": _valeur_json0(port.get("descr"))}
    return sortie


def _ips(adresses: list, nom: str) -> list[str]:
    for a in adresses:
        if isinstance(a, dict) and a.get("ifname") == nom:
            info = a.get("addr_info")
            return [f"{x.get('local')}/{x.get('prefixlen')}" for x in (info if isinstance(info, list) else [])
                    if isinstance(x, dict) and x.get("local") and x.get("scope") != "host"][:64]
    return []


def _utile(v):
    v = (v or "").strip()[:200]
    return v if v.lower() not in _REMPLISSAGE else None


def sysinfo_smbios(t: str) -> dict:
    """XML de `virsh sysinfo` → {sys_vendor, product_name, product_serial, product_uuid} (clés de /sys/class/dmi/id)."""
    try:
        r = analyser_xml(T, (t or "").strip().encode())
    except ErreurConnecteur:
        return {}
    if r.tag != "sysinfo" or r.get("type") != "smbios":
        return {}
    noms = {"manufacturer": "sys_vendor", "product": "product_name", "serial": "product_serial",
            "uuid": "product_uuid"}
    return {noms[e.get("name")]: e.text or "" for e in r.findall("system/entry") if e.get("name") in noms}


def morceaux(t: str) -> list[str]:
    return [m.strip() for m in t.split(SEP) if m.strip()]


@enregistrer
class SSHLinux(Connecteur):
    type = T
    libelle = "Linux / KVM (libvirt) par SSH"
    plateformes = ("kvm", "linux")
    port_defaut = 22
    transport = "ssh"

    def _cmd(self, cx, cle: str, rel: Releve | None = None) -> str:
        code, out, _err = cx.executer(CMD[cle], limite=16 * 1024 * 1024, duree=120)
        if code != 0 and rel is not None and cle not in ("lldp",):
            rel.avertissements.append(f"commande « {cle} » : code {code}")
        return out if code == 0 else ""

    def collecter(self) -> Releve:
        rel = Releve()
        with ssh.Connexion(self.cible, self.secret) as cx:
            sorties = {"nom": self._cmd(cx, "nom", rel), "os": self._cmd(cx, "os", rel),
                       "dmi": self._cmd(cx, "dmi", rel), "cpu": self._cmd(cx, "cpu", rel),
                       "liens": self._cmd(cx, "liens", rel), "adresses": self._cmd(cx, "adresses", rel),
                       "lldp": self._cmd(cx, "lldp"), "virsh": self._cmd(cx, "virsh", rel)}
            if sorties["virsh"].strip() == "oui":
                for k in ("sysinfo", "domaines", "reseaux", "pools"):
                    sorties[k] = self._cmd(cx, k, rel)
        return self.inventaire(sorties, rel)

    def inventaire(self, sorties: dict[str, str], rel: Releve | None = None) -> Releve:
        """Relevé tiré des sorties des commandes de CMD (par SSH, ou envoyées par le script collecteurs/linux-kvm.sh
        qui lance les mêmes commandes sur l'hôte) : une seule analyse pour les deux chemins."""
        rel = rel if rel is not None else Releve()
        s = {k: (v if isinstance(v, str) else "") for k, v in sorties.items() if k in CMD}
        nom = (s.get("nom", "").strip().splitlines() or [self.cible.get("hote") or "hote"])[0][:200]
        osr = os_release(s.get("os", ""))
        dmi = cle_valeur(s.get("dmi", ""))
        smb = sysinfo_smbios(s.get("sysinfo", "")) if s.get("virsh", "").strip() == "oui" else {}
        dmi = {k: _utile(dmi.get(k)) or _utile(smb.get(k)) for k in ("sys_vendor", "product_name", "product_serial",
                                                                    "product_uuid")}
        cpu = s.get("cpu", "").split()
        try:
            liens = json.loads(s.get("liens") or "[]")
            adresses = json.loads(s.get("adresses") or "[]")
        except (ValueError, RecursionError):
            raise erreur(T, "reponse_invalide", "sortie de « ip -j » illisible") from None
        if not isinstance(liens, list) or not isinstance(adresses, list):
            raise erreur(T, "reponse_invalide", "sortie de « ip -j » : liste attendue")
        lldp = voisins_lldpctl(s.get("lldp", ""))
        virsh = s.get("virsh", "").strip() == "oui"
        doms = morceaux(s.get("domaines", "")) if virsh else []
        nets = morceaux(s.get("reseaux", "")) if virsh else []
        pools = morceaux(s.get("pools", "")) if virsh else []
        plat = "kvm" if virsh else "linux"
        hote = rel.ajouter(Objet("hote", "hote", nom, {
            "nom_systeme": nom, "plateforme": plat, "systeme": osr.get("PRETTY_NAME"),
            "fabricant": dmi.get("sys_vendor") or None, "modele": dmi.get("product_name") or None,
            "serie": dmi.get("product_serial") or None, "uuid": (dmi.get("product_uuid") or "").lower() or None,
            "processeurs": int(cpu[0]) if cpu and cpu[0].isdigit() else None,
            "memoire_mio": int(cpu[2]) // 1024 if len(cpu) > 2 and cpu[2].isdigit() else None,
            "adresse": self.cible.get("hote")}))
        ponts: dict[str, Objet] = {}
        cartes: dict[str, Objet] = {}
        macs_hote = set()
        for li in liens:
            if not isinstance(li, dict) or not isinstance(li.get("ifname"), str):
                continue
            n = li["ifname"][:64]
            kind = _dict(li.get("linkinfo")).get("info_kind") or ""
            kind = kind if isinstance(kind, str) else ""
            if li.get("link_type") != "ether" or n.startswith(("vnet", "tap", "veth", "virbr", "docker", "fwbr",
                                                               "fwpr", "fwln")) and kind != "bridge":
                continue
            mac = normaliser_mac(li.get("address"))
            if kind == "bridge":
                ponts[n] = rel.ajouter(Objet("commutateur_virtuel", f"pont:{n}", n, {
                    "type": "pont Linux", "macs": [mac] if mac else [], "ips": _ips(adresses, n)}))
                rel.lier(ponts[n], "porte", hote)
            elif kind in ("", "bond", "vlan"):
                attrs = {"type": {"": "physique", "bond": "agregat", "vlan": "vlan"}[kind],
                         "macs": [mac] if mac else [], "ips": _ips(adresses, n),
                         "maitre": li.get("master") if isinstance(li.get("master"), str) else None,
                         "voisins": [lldp[n]] if n in lldp else []}
                if kind == "vlan":
                    vid = _dict(_dict(li.get("linkinfo")).get("info_data")).get("id")
                    attrs["vlan_id"] = vid if isinstance(vid, int) and not isinstance(vid, bool) else None
                cartes[n] = rel.ajouter(Objet("interface", f"if:{n}", n, attrs, {"etat_lien": li.get("operstate")}))
                rel.lier(cartes[n], "interface_de", hote)
                if mac and kind == "":
                    macs_hote.add(mac)
        hote.attributs["macs"] = sorted(macs_hote)
        for c in cartes.values():
            m = c.attributs.get("maitre")
            if m in ponts:
                rel.lier(ponts[m], "remonte_par", c)
            elif m in cartes:
                rel.lier(cartes[m], "remonte_par", c)
        self._pools(rel, pools, hote)
        self._reseaux(rel, nets, ponts, hote)
        self._domaines(rel, doms, hote, ponts)
        return rel

    def _xml(self, x: str):
        try:
            return analyser_xml(T, x.encode())
        except ErreurConnecteur:
            return None

    def _pools(self, rel, pools, hote):
        self._chemins_pools = {}
        for x in pools[:500]:
            r = self._xml(x)
            if r is None or r.tag != "pool":
                continue
            nom = (r.findtext("name") or "").strip()[:120]
            if not nom:
                continue
            cap = r.find("capacity")
            libre = r.find("available")
            chemin = (r.findtext("target/path") or "").strip()[:300]
            o = rel.ajouter(Objet("datastore", f"pool:{nom}", nom, {
                "type": r.get("type"), "chemin": chemin or None, "uuid_pool": r.findtext("uuid")},
                {"capacite_octets": _octets(cap), "libre_octets": _octets(libre)}))
            rel.lier(hote, "monte", o)
            if chemin:
                self._chemins_pools[chemin.rstrip("/") + "/"] = o

    def _reseaux(self, rel, nets, ponts, hote):
        for x in nets[:500]:
            r = self._xml(x)
            if r is None or r.tag != "network":
                continue
            nom = (r.findtext("name") or "").strip()[:120]
            if not nom:
                continue
            pont = (r.find("bridge").get("name") if r.find("bridge") is not None else None)
            fw = r.find("forward")
            o = rel.ajouter(Objet("reseau", f"net:{nom}", nom, {
                "type": "réseau libvirt", "mode": fw.get("mode") if fw is not None else "isole", "pont": pont}))
            rel.lier(o, "porte", ponts[pont] if pont in ponts else hote)

    def _domaines(self, rel, doms, hote, ponts):
        reseaux = {o.ref[4:]: o for o in rel.objets if o.type == "reseau"}
        for bloc in doms[:MAX_VM]:
            etat = None
            if bloc.startswith("#etat"):
                premiere, _, bloc = bloc.partition("\n")
                etat = premiere[5:].strip()[:40]
            r = self._xml(bloc)
            if r is None or r.tag != "domain":
                continue
            uuid = (r.findtext("uuid") or "").strip().lower()
            if not UUID_RE.match(uuid):
                continue
            nom = (r.findtext("name") or uuid).strip()[:200]
            cartes, macs = [], []
            for i in r.findall("devices/interface")[:64]:
                mac = normaliser_mac(i.find("mac").get("address") if i.find("mac") is not None else None)
                src = i.find("source")
                tag = i.find("vlan/tag")
                c = {"type": i.get("type"), "mac": mac,
                     # domaine actif : <source network='default' bridge='virbr0'/> → le réseau libvirt d'abord
                     "source": (src.get("network") or src.get("bridge") or src.get("dev")) if src is not None else None,
                     "modele": i.find("model").get("type") if i.find("model") is not None else None,
                     "vlan": int(tag.get("id")) if tag is not None and (tag.get("id") or "").isdigit() else None}
                cartes.append(c)
                if mac:
                    macs.append(mac)
            disques = []
            for d in r.findall("devices/disk")[:64]:
                s = d.find("source")
                if s is None:
                    continue
                disques.append({"periph": d.get("device"), "source": (s.get("file") or s.get("dev") or
                                                                     f"{s.get('pool')}/{s.get('volume')}")[:300],
                                "pool": s.get("pool"), "cible": d.find("target").get("dev")
                                if d.find("target") is not None else None})
            mem = r.find("memory")
            vm = rel.ajouter(Objet("vm", uuid, nom, {
                "uuid": uuid, "plateforme": "kvm", "vcpu": _int(r.findtext("vcpu")),
                "memoire_mio": (_octets(mem, "kib") or 0) // 1048576 or None, "macs": macs, "cartes": cartes,
                "disques": disques}, {"etat": etat}))
            rel.lier(vm, "heberge_par", hote)
            for c in cartes:
                if c["type"] == "network" and c["source"] in reseaux:
                    rel.lier(vm, "connecte_a", reseaux[c["source"]], vlan=c["vlan"])
                elif c["type"] == "bridge" and c["source"] in ponts:
                    rel.lier(vm, "connecte_a", ponts[c["source"]], vlan=c["vlan"])
            for d in disques:
                pool = next((o for o in rel.objets if o.type == "datastore" and o.nom == d.get("pool")), None)
                if pool is None:
                    pool = next((o for ch, o in getattr(self, "_chemins_pools", {}).items()
                                 if d["source"].startswith(ch)), None)
                if pool is not None:
                    rel.lier(vm, "stocke_sur", pool)


def _int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def _octets(el, defaut: str = "b") -> int | None:
    if el is None:
        return None
    n = _int(el.text)
    if n is None:
        return None
    mult = {"b": 1, "bytes": 1, "kib": 1024, "k": 1024, "mib": 1024**2, "m": 1024**2, "gib": 1024**3, "g": 1024**3,
            "tib": 1024**4, "kb": 1000, "mb": 1000**2, "gb": 1000**3}.get((el.get("unit") or defaut).lower(), 1)
    return n * mult
