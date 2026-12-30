# SPDX-License-Identifier: AGPL-3.0-or-later
"""Connecteur switch par SSH (type `ssh_switch`) : Cisco IOS / IOS-XE et Dell SmartFabric OS10, commandes `show` en
lecture seule fixées par le code (jamais de mode configuration, jamais de texte reçu réutilisé dans une commande).

Commandes et formes de sortie (documentation des éditeurs, détail et exemples : docs/etude/reseau-snmp-lldp.md) :
- Cisco IOS : `show version` (« <nom> uptime is », « Model Number », « System Serial Number » ou « Processor board
  ID »), `show interfaces status` (colonnes Port, Name, Status, Vlan, Duplex, Speed, Type), `show lldp neighbors
  detail` (Local Intf, Chassis id, Port id, Port Description, System Name), `show cdp neighbors detail` (Device ID,
  Interface / Port ID (outgoing port), Platform, IP address), `show mac address-table` (Vlan, Mac Address, Type,
  Ports), `show vlan brief` ;
- Dell OS10 : `show version` (OS Version, System Type), `show system` (Service Tag), `show interface status`
  (Port, Description, Status, Speed, Duplex, Mode, Vlan, Tagged-Vlans), `show lldp neighbors detail` (Local Port ID,
  Remote Chassis ID, Remote Port ID, Remote Port Description, Remote System Name), `show mac address-table`
  (VlanId, Mac Address, Type, Interface).
Ports : MAX_PORTS au plus, ceux créés d'après LLDP / CDP / table MAC compris. Un port OS10 en Mode T est un trunk
(sa colonne Vlan donne le VLAN natif).
Famille détectée par `show version` (option `famille` = cisco_ios | dell_os10 pour l'imposer).
Analyse tolérante : une commande refusée (droits, syntaxe absente du modèle) laisse ses attributs inconnus et ajoute
un avertissement ; les ports restent ceux de la commande d'état des interfaces.
Secret : {utilisateur, mot_de_passe} ou {utilisateur, cle_privee[, phrase]} ; compte en lecture seule (privilège 1 /
rôle netoperator)."""
from __future__ import annotations

import re

from .. import ssh
from ..inventaire import port_canonique
from . import Connecteur, ErreurConnecteur, Objet, Releve, enregistrer, normaliser_mac

T = "ssh_switch"
COMMANDES = {
    "cisco_ios": {"version": "show version", "etat": "show interfaces status", "lldp": "show lldp neighbors detail",
                  "cdp": "show cdp neighbors detail", "mac": "show mac address-table", "vlan": "show vlan brief"},
    "dell_os10": {"version": "show version", "systeme": "show system", "etat": "show interface status",
                  "lldp": "show lldp neighbors detail", "mac": "show mac address-table"},
}
MAX_PORTS = 2000


def famille(version: str) -> str | None:
    v = version.lower()
    if "os10" in v or "smartfabric" in v or "dell emc networking" in v:
        return "dell_os10"
    if "cisco ios" in v or "ios-xe" in v or "ios xe" in v or "cisco internetwork operating system" in v:
        return "cisco_ios"
    return None


def _champ(texte: str, *etiquettes: str) -> str | None:
    for e in etiquettes:
        m = re.search(rf"^[ \t]*{re.escape(e)}[ \t]*[:=](.*)$", texte, re.M | re.I)
        if m and m.group(1).strip():
            return m.group(1).strip()[:200]
    return None


# ------------------------------------------------------------------------------------------------ Cisco IOS
def version_ios(t: str) -> dict:
    m = re.search(r"^(\S+) uptime is", t, re.M)
    return {"nom_systeme": m.group(1)[:120] if m else None,
            "modele": _champ(t, "Model Number", "Model number"),
            "serie": _champ(t, "System Serial Number", "System serial number") or
            (re.search(r"Processor board ID (\S+)", t).group(1) if re.search(r"Processor board ID (\S+)", t) else None),
            "logiciel": (re.search(r"(Cisco IOS[^\n,]*,[^\n]*Version [^\s,]+)", t).group(1)[:200]
                         if re.search(r"(Cisco IOS[^\n,]*,[^\n]*Version [^\s,]+)", t) else None)}


def colonnes(t: str, noms: tuple[str, ...]) -> list[dict]:
    """Tableau à colonnes fixes : la ligne d'en-tête qui contient `noms` dans l'ordre donne la position de chaque
    colonne ; chaque ligne suivante est découpée à ces positions (clés = noms en minuscules)."""
    lignes = t.splitlines()
    for i, ligne in enumerate(lignes):
        pos, debut = [], 0
        for n in noms:
            m = re.compile(rf"(?:^|\s){re.escape(n)}(?=\s|$)").search(ligne, debut)
            if not m:
                break
            p = m.start() + (1 if ligne[m.start()].isspace() else 0)
            pos.append(p)
            debut = p + len(n)
        if len(pos) != len(noms):
            continue
        sortie = []
        for corps in lignes[i + 1:]:
            if not corps.strip() or set(corps.strip()) <= {"-", " "}:
                continue
            d = {}
            for k, n in enumerate(noms):
                a = pos[k] if k else 0
                b = pos[k + 1] if k + 1 < len(pos) else None
                d[n.lower()] = (corps[a:b] if b else corps[a:]).strip()
            sortie.append(d)
        return sortie
    return []


def etat_ios(t: str) -> list[dict]:
    """Port et Name aux positions de l'en-tête ; le reste (Status, Vlan, Duplex, Speed, Type) découpé par blancs :
    Duplex et Speed sont alignés à droite sous leur en-tête (« a-full a-1000 » déborde à gauche de « Speed »), Type
    peut contenir des espaces (« Not Present »)."""
    ports = []
    for d in colonnes(t, ("Port", "Name", "Status")):
        p = d.get("port", "").split()[0] if d.get("port") else ""
        if not p:
            continue
        etat, vlan, _duplex, vitesse, type_ = (d.get("status", "").split(None, 4) + [""] * 5)[:5]
        ports.append({"nom": p, "description": d.get("name") or None, "etat": etat or None,
                      "vlan": vlan, "vitesse": vitesse or None, "type": type_ or None})
    return ports


def lldp_ios(t: str) -> list[dict]:
    sortie = []
    for bloc in re.split(r"^-{10,}[ \t\r]*$", t, flags=re.M):
        local = _champ(bloc, "Local Intf")
        if not local:
            continue
        sortie.append({"local": local, "protocole": "lldp", "chassis": _champ(bloc, "Chassis id"),
                       "port": _champ(bloc, "Port id"), "port_desc": _champ(bloc, "Port Description"),
                       "systeme": _champ(bloc, "System Name")})
    return sortie


def cdp_ios(t: str) -> list[dict]:
    sortie = []
    for bloc in re.split(r"^-{10,}[ \t\r]*$", t, flags=re.M):
        dev = _champ(bloc, "Device ID")
        m = re.search(r"Interface:([^,\n]+),[ \t]*Port ID \(outgoing port\):(.+)", bloc)
        if not dev or not m:
            continue
        ip = re.search(r"IP(?:v4)? [Aa]ddress:[ \t]*(\S+)", bloc)
        pf = re.search(r"Platform:([^,\n]+)", bloc)
        sortie.append({"local": m.group(1).strip(), "protocole": "cdp", "chassis": None, "systeme": dev[:200],
                       "port": m.group(2).strip()[:200], "port_desc": None,
                       "plateforme": pf.group(1).strip()[:200] if pf else None, "adresse": ip.group(1) if ip else None})
    return sortie


def mac_ios(t: str) -> list[tuple[str, str, int | None]]:
    """[(mac, port, vlan)] des adresses dynamiques (les entrées STATIC « CPU » sont ignorées)."""
    sortie = []
    for m in re.finditer(r"^[ \t]*(?:\*[ \t]*)?(\d{1,4}|All)[ \t]+([0-9a-fA-F]{4}\.[0-9a-fA-F]{4}\.[0-9a-fA-F]{4})[ \t]+"
                         r"(\S+)[ \t]+(?:\S+[ \t]+){0,2}?(\S+)[ \t\r]*$", t, re.M):
        vlan, mac, typ, port = m.groups()
        if "dynamic" not in typ.lower() or port.upper() == "CPU":
            continue
        n = normaliser_mac(mac)
        if n:
            sortie.append((n, port, int(vlan) if vlan.isdigit() else None))
    return sortie


def vlans_ios(t: str) -> list[tuple[int, str]]:
    return [(int(m.group(1)), m.group(2)) for m in re.finditer(r"^(\d{1,4})\s+(\S+)\s+(?:active|act/\S+|suspended)",
                                                               t, re.M) if 1 <= int(m.group(1)) <= 4094]


# ------------------------------------------------------------------------------------------------ Dell OS10
def version_os10(t: str, systeme: str = "") -> dict:
    return {"nom_systeme": None, "modele": _champ(t, "System Type"), "logiciel": _champ(t, "OS Version"),
            "serie": _champ(systeme, "Service Tag")}


def etat_os10(t: str) -> list[dict]:
    ports = []
    for d in colonnes(t, ("Port", "Description", "Status", "Speed", "Duplex", "Mode", "Vlan", "Tagged-Vlans")):
        p = (d.get("port") or "").replace(" ", "")
        if not p or not re.match(r"^[A-Za-z]", p):
            continue
        ports.append({"nom": p, "description": d.get("description") or None, "etat": d.get("status") or None,
                      "vlan": d.get("vlan", ""), "vitesse": d.get("speed") or None, "mode": d.get("mode") or None,
                      "etiquetes": d.get("tagged-vlans") or ""})
    return ports


def lldp_os10(t: str) -> list[dict]:
    sortie = []
    for bloc in re.split(r"^-{10,}[ \t\r]*$", t, flags=re.M):
        local = _champ(bloc, "Local Port ID")
        if not local:
            continue
        sortie.append({"local": local, "protocole": "lldp", "chassis": _champ(bloc, "Remote Chassis ID"),
                       "port": _champ(bloc, "Remote Port ID"), "port_desc": _champ(bloc, "Remote Port Description"),
                       "systeme": _champ(bloc, "Remote System Name")})
    return sortie


def mac_os10(t: str) -> list[tuple[str, str, int | None]]:
    sortie = []
    for m in re.finditer(r"^[ \t]*(\d{1,4})[ \t]+((?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2})[ \t]+(\S+)[ \t]+(\S+)[ \t\r]*$", t, re.M):
        vlan, mac, typ, port = m.groups()
        if typ.lower() != "dynamic":
            continue
        n = normaliser_mac(mac)
        if n:
            sortie.append((n, port, int(vlan)))
    return sortie


def plage_vlans(s: str) -> list[int]:
    """« 10,20-22 » → [10, 20, 21, 22] (4094 au plus)."""
    out = []
    for morceau in re.split(r"[,\s]+", s or ""):
        m = re.match(r"^(\d{1,4})(?:-(\d{1,4}))?$", morceau)
        if m:
            a, b = int(m.group(1)), int(m.group(2) or m.group(1))
            out += [v for v in range(a, min(b, a + 4094) + 1) if 1 <= v <= 4094]
    return sorted(set(out))[:4094]


@enregistrer
class SSHSwitch(Connecteur):
    type = T
    libelle = "Switch par SSH (Cisco IOS / IOS-XE, Dell OS10)"
    plateformes = ("reseau",)
    port_defaut = 22
    transport = "ssh"

    def _cmd(self, cx, cmd: str, rel: Releve, facultatif=True) -> str:
        code, out, err = cx.executer(cmd, limite=8 * 1024 * 1024, duree=90)
        if code != 0 or re.search(r"^[ \t]*% ?(Invalid|Incomplete|Unknown|Ambiguous)", out, re.M):
            if not facultatif:
                raise ErreurConnecteur(f"connecteur.{T}.commande", f"« {cmd} » refusée par le switch")
            rel.avertissements.append(f"« {cmd} » : refusée ou absente sur ce modèle")
            return ""
        return out

    def collecter(self) -> Releve:
        rel = Releve()
        with ssh.Connexion(self.cible, self.secret) as cx:
            ver = self._cmd(cx, "show version", rel, facultatif=False)
            fam = self.options.get("famille") or famille(ver)
            if fam not in COMMANDES:
                raise ErreurConnecteur(f"connecteur.{T}.famille", "système du switch non reconnu (Cisco IOS ou Dell "
                                                                  "OS10) : option « famille » à préciser")
            cmds = COMMANDES[fam]
            if fam == "cisco_ios":
                info = version_ios(ver)
                ports_bruts = etat_ios(self._cmd(cx, cmds["etat"], rel))
                voisins = lldp_ios(self._cmd(cx, cmds["lldp"], rel)) + cdp_ios(self._cmd(cx, cmds["cdp"], rel))
                macs = mac_ios(self._cmd(cx, cmds["mac"], rel))
                vlans = vlans_ios(self._cmd(cx, cmds["vlan"], rel))
            else:
                info = version_os10(ver, self._cmd(cx, cmds["systeme"], rel))
                ports_bruts = etat_os10(self._cmd(cx, cmds["etat"], rel))
                voisins = lldp_os10(self._cmd(cx, cmds["lldp"], rel))
                macs = mac_os10(self._cmd(cx, cmds["mac"], rel))
                vlans = []
        nom = info.get("nom_systeme") or self.cible.get("nom") or self.cible.get("hote") or "switch"
        sw = rel.ajouter(Objet("switch", "switch", nom, {k: v for k, v in info.items() if v} |
                               {"nom_systeme": nom, "famille": fam, "adresse": self.cible.get("hote")}))
        ports: dict[str, Objet] = {}
        for p in ports_bruts[:MAX_PORTS]:
            attrs = {"nom_court": port_canonique(p["nom"]), "description": p.get("description"), "voisins": []}
            v = p.get("vlan") or ""
            if v.isdigit():
                attrs["vlan_natif"] = int(v)
            if v.lower() == "trunk" or (p.get("mode") or "").upper() == "T":      # OS10 : Mode T, Vlan = natif
                attrs["mode"] = "trunk"
            elif v.isdigit():
                attrs["mode"] = "acces"
            if p.get("etiquetes"):
                attrs["vlans_etiquetes"] = plage_vlans(p["etiquetes"])
            o = rel.ajouter(Objet("port_switch", f"port:{port_canonique(p['nom'])}", p["nom"], attrs,
                                  {"etat_lien": p.get("etat"), "vitesse": p.get("vitesse"), "macs_vues": []}))
            ports[port_canonique(p["nom"])] = o
            rel.lier(o, "interface_de", sw)

        def port(nom_local):
            cn = port_canonique(nom_local)
            if cn not in ports and len(ports) >= MAX_PORTS:
                return None
            if cn not in ports:                      # port vu par LLDP / MAC mais absent de l'état : on le crée
                o = rel.ajouter(Objet("port_switch", f"port:{cn}", nom_local[:120], {"nom_court": cn, "voisins": []},
                                      {"macs_vues": []}))
                rel.lier(o, "interface_de", sw)
                ports[cn] = o
            return ports[cn]
        for v in voisins:
            p = port(v.pop("local"))
            if p is not None and len(p.attributs["voisins"]) < 16:
                p.attributs["voisins"].append({k: x for k, x in v.items()})
        for mac, nom_port, _vlan in macs:
            if re.match(r"^(Po|Port-channel|port-channel|Vl|vlan)", nom_port):
                continue
            p = port(nom_port)
            if p is not None and mac not in p.mesures["macs_vues"] and len(p.mesures["macs_vues"]) < 4096:
                p.mesures["macs_vues"].append(mac)
        for p in ports.values():
            p.mesures["macs_vues"].sort()
            p.mesures["nb_macs"] = len(p.mesures["macs_vues"])
        for vid, nom_v in vlans:
            o = rel.ajouter(Objet("vlan", f"vlan:{vid}", f"VLAN {vid} — {nom_v}"[:120], {"vlan_id": vid,
                                                                                        "nom_vlan": nom_v[:80]}))
            rel.lier(o, "membre_de", sw)
            for p in ports.values():
                if p.attributs.get("vlan_natif") == vid:
                    rel.lier(p, "vlan", o, mode="non_etiquete")
                elif vid in (p.attributs.get("vlans_etiquetes") or []):
                    rel.lier(p, "vlan", o, mode="etiquete")
        return rel
