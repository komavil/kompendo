# SPDX-License-Identifier: AGPL-3.0-or-later
"""Connecteur SNMP (type `snmp`) : inventaire d'un switch (ou de tout équipement réseau) par ses MIB standard, en
lecture seule (GetRequest / GetBulkRequest seulement, voir app/snmp.py) — ports, état et vitesse, VLAN (natif,
étiquetés, non étiquetés), voisins LLDP et CDP, table des adresses MAC apprises.

MIB lues (OID relevés dans les RFC et la MIB IEEE ; vérification détaillée : docs/etude/reseau-snmp-lldp.md) :
- SNMPv2-MIB (RFC 3418) : sysDescr 1.3.6.1.2.1.1.1.0, sysObjectID .2.0, sysName .5.0, sysLocation .6.0 ;
- IF-MIB (RFC 2863) : ifTable 1.3.6.1.2.1.2.2.1 (ifDescr .2, ifType .3, ifPhysAddress .6, ifAdminStatus .7,
  ifOperStatus .8) et ifXTable 1.3.6.1.2.1.31.1.1.1 (ifName .1, ifHighSpeed .15, ifAlias .18) ;
- BRIDGE-MIB (RFC 4188) : dot1dBasePortIfIndex 1.3.6.1.2.1.17.1.4.1.2, dot1dTpFdbPort 1.3.6.1.2.1.17.4.3.1.2 /
  dot1dTpFdbStatus .3 (index = adresse MAC) ;
- Q-BRIDGE-MIB (RFC 4363) : dot1qTpFdbPort 1.3.6.1.2.1.17.7.1.2.2.1.2 / dot1qTpFdbStatus .3 (index = fdbId +
  MAC), dot1qVlanStaticName 1.3.6.1.2.1.17.7.1.4.3.1.1, dot1qVlanStaticEgressPorts .2, dot1qVlanStaticUntaggedPorts
  .4 (PortList : bit de poids fort du 1er octet = port de pont 1), dot1qPvid 1.3.6.1.2.1.17.7.1.4.5.1.1 ;
- LLDP-MIB (IEEE 802.1AB-2005, racine 1.0.8802.1.1.2) : lldpLocChassisIdSubtype 1.0.8802.1.1.2.1.3.1.0,
  lldpLocChassisId .1.3.2.0, lldpLocPortId 1.0.8802.1.1.2.1.3.7.1.3, lldpLocPortDesc .1.3.7.1.4 (index
  lldpLocPortNum), lldpRemTable 1.0.8802.1.1.2.1.4.1.1 (index lldpRemTimeMark, lldpRemLocalPortNum, lldpRemIndex ;
  colonnes ChassisIdSubtype .4, ChassisId .5, PortIdSubtype .6, PortId .7, PortDesc .8, SysName .9, SysDesc .10) ;
- CISCO-CDP-MIB : cdpCacheTable 1.3.6.1.4.1.9.9.23.1.2.1.1 (index cdpCacheIfIndex, cdpCacheDeviceIndex ;
  cdpCacheAddress .4, cdpCacheDeviceId .6, cdpCacheDevicePort .7, cdpCachePlatform .8).

Correspondance lldpLocPortNum → port : voir `_port_local` (dot1dBasePort d'abord, comme l'impose IEEE 802.1AB à un
pont, puis ifIndex ; le nom ou la MAC publiés dans lldpLocPortTable tranchent).
Switchs Cisco qui n'exposent la table MAC que par VLAN (communauté « communauté@vlan ») : non pris en charge en
v0.0.1 (table MAC vide, signalé en avertissement).

Options de cible : snmp_version (« 3 » par défaut, ou « 2c »), v2c_accepte, md5_accepte.
Secret : v3 {utilisateur, auth_protocole, auth_mdp, priv_protocole, priv_mdp} ; v2c {communaute}."""
from __future__ import annotations


from .. import snmp
from ..inventaire import port_canonique
from . import Connecteur, ErreurConnecteur, Objet, Releve, enregistrer, normaliser_mac

T = "snmp"
SYS = {"descr": "1.3.6.1.2.1.1.1.0", "objet": "1.3.6.1.2.1.1.2.0", "nom": "1.3.6.1.2.1.1.5.0",
       "lieu": "1.3.6.1.2.1.1.6.0"}
LLDP_LOC = {"chassis_type": "1.0.8802.1.1.2.1.3.1.0", "chassis": "1.0.8802.1.1.2.1.3.2.0"}
IF = (1, 3, 6, 1, 2, 1, 2, 2, 1)
IFX = (1, 3, 6, 1, 2, 1, 31, 1, 1, 1)
BASE_IFINDEX = (1, 3, 6, 1, 2, 1, 17, 1, 4, 1, 2)
FDB1_PORT, FDB1_ETAT = (1, 3, 6, 1, 2, 1, 17, 4, 3, 1, 2), (1, 3, 6, 1, 2, 1, 17, 4, 3, 1, 3)
FDBQ_PORT, FDBQ_ETAT = (1, 3, 6, 1, 2, 1, 17, 7, 1, 2, 2, 1, 2), (1, 3, 6, 1, 2, 1, 17, 7, 1, 2, 2, 1, 3)
VLAN_NOM, VLAN_SORTIE, VLAN_NON_ETIQ = ((1, 3, 6, 1, 2, 1, 17, 7, 1, 4, 3, 1, 1), (1, 3, 6, 1, 2, 1, 17, 7, 1, 4, 3, 1, 2),
                                        (1, 3, 6, 1, 2, 1, 17, 7, 1, 4, 3, 1, 4))
PVID = (1, 3, 6, 1, 2, 1, 17, 7, 1, 4, 5, 1, 1)
LLDP_LOC_PORT = (1, 0, 8802, 1, 1, 2, 1, 3, 7, 1)
LLDP_REM = (1, 0, 8802, 1, 1, 2, 1, 4, 1, 1)
CDP = (1, 3, 6, 1, 4, 1, 9, 9, 23, 1, 2, 1, 1)
TYPES_PORT = {6: "ethernet", 62: "ethernet", 69: "ethernet", 117: "ethernet", 161: "agregat"}
ETAT = {1: "up", 2: "down", 3: "test", 5: "dormant", 6: "absent", 7: "down"}
APPRIS = 3                     # dot1dTpFdbStatus / dot1qTpFdbStatus : learned(3)
MAX_PORTS = 2000


def _texte(v, maxi: int = 300) -> str:
    if isinstance(v, bytes):
        try:
            s = v.decode("utf-8")
        except UnicodeDecodeError:
            return v.hex(":")[:maxi]
        if s and all(c.isprintable() or c in "\r\n\t" for c in s):
            return " ".join(s.split())[:maxi]
        return v.hex(":")[:maxi]
    return "" if v is None else str(v)[:maxi]


def identifiant_lldp(sous_type, v) -> str:
    """Identifiant de châssis ou de port LLDP lisible : adresse MAC normalisée (sous-type macAddress : 4 pour le
    châssis, 3 pour le port), adresse réseau décodée (premier octet = famille IANA), sinon texte ou hexadécimal."""
    if isinstance(v, bytes) and len(v) == 6 and sous_type in ("mac",):
        return normaliser_mac(v) or v.hex(":")
    if isinstance(v, bytes) and sous_type == "reseau" and len(v) in (5, 17):
        import ipaddress
        try:
            return str(ipaddress.ip_address(v[1:]))
        except ValueError:
            pass
    return _texte(v, 200)


def ports_de_liste(v) -> set[int]:
    """PortList (RFC 4363) : octet i, bit de poids fort = port de pont i*8+1."""
    if not isinstance(v, bytes):
        return set()
    return {i * 8 + b + 1 for i, octet in enumerate(v[:512]) for b in range(8) if octet & (0x80 >> b)}


def _table(lignes, racine: tuple) -> dict[int, dict[tuple, object]]:
    """Parcours d'une table → {colonne: {index: valeur}}."""
    t: dict[int, dict[tuple, object]] = {}
    n = len(racine)
    for o, v in lignes:
        if len(o) > n:
            t.setdefault(o[n], {})[o[n + 1:]] = v
    return t


@enregistrer
class SNMPSwitch(Connecteur):
    type = T
    libelle = "Switch ou équipement réseau (SNMP v3 / v2c)"
    plateformes = ("reseau",)
    port_defaut = 161
    transport = "snmp"

    def _parcourir(self, c: snmp.Client, racine, rel: Releve, quoi: str, facultatif: bool = True):
        try:
            return c.parcourir(racine, 100_000)
        except ErreurConnecteur as e:
            if not facultatif or e.cle.endswith(("auth_refusee", "moteur_different", "injoignable", "delai")):
                raise
            rel.avertissements.append(f"{quoi} : non lu ({e.detail[:120]})")
            return []

    def collecter(self) -> Releve:
        rel = Releve()
        with snmp.Client(self.cible, self.secret) as c:
            sys_ = c.get(list(SYS.values()))
            sysv = {k: sys_.get(snmp.parse_oid(o)) for k, o in SYS.items()}
            nom = _texte(sysv["nom"], 200) or self.cible.get("hote", "switch")
            loc = c.get(list(LLDP_LOC.values()))
            ch_type = loc.get(snmp.parse_oid(LLDP_LOC["chassis_type"]))
            chassis = identifiant_lldp("mac" if ch_type == 4 else "", loc.get(snmp.parse_oid(LLDP_LOC["chassis"])))
            objet_sys = sysv["objet"]
            sw = rel.ajouter(Objet("switch", "switch", nom, {
                "nom_systeme": nom, "description": _texte(sysv["descr"], 500), "lieu": _texte(sysv["lieu"], 200),
                "objet_snmp": snmp.oid_texte(objet_sys) if isinstance(objet_sys, tuple) else None,
                "chassis": chassis or None, "adresse": self.cible.get("hote")}))
            # interfaces
            tif = _table(self._parcourir(c, IF, rel, "ifTable", facultatif=False), IF)
            tifx = _table(self._parcourir(c, IFX, rel, "ifXTable"), IFX)
            ports: dict[int, Objet] = {}
            noms_vus: set[str] = set()
            for idx, typ in sorted(tif.get(3, {}).items()):
                if len(idx) != 1 or typ not in TYPES_PORT or len(ports) >= MAX_PORTS:
                    continue
                i = idx[0]
                nom_if = _texte(tifx.get(1, {}).get(idx), 120) or _texte(tif.get(2, {}).get(idx), 120) or f"if{i}"
                mac = normaliser_mac(tif.get(6, {}).get(idx))
                vit = tifx.get(15, {}).get(idx)
                # référence stable = nom du port (l'ifIndex peut changer au redémarrage, RFC 2863 §3.1.5) ;
                # ifIndex seulement si deux ports portent le même nom
                ref = f"port:{nom_if}" if nom_if not in noms_vus else f"if:{i}"
                noms_vus.add(nom_if)
                o = Objet("port_switch", ref, nom_if, {
                    "nom_court": port_canonique(nom_if), "description": _texte(tif.get(2, {}).get(idx), 200),
                    "alias": _texte(tifx.get(18, {}).get(idx), 200) or None, "type": TYPES_PORT[typ],
                    "ifindex": i, "macs": [mac] if mac else [],
                    "vitesse_mbps": vit if isinstance(vit, int) and vit > 0 else None,
                    "admin": ETAT.get(tif.get(7, {}).get(idx), "inconnu"), "voisins": []},
                    {"etat_lien": ETAT.get(tif.get(8, {}).get(idx), "inconnu"), "macs_vues": []})
                ports[i] = rel.ajouter(o)
                rel.lier(o, "interface_de", sw)
            if not ports:
                rel.avertissements.append("aucun port Ethernet dans ifTable")
            # ports de pont → ifIndex
            pont = {k[0]: v for k, v in _table(self._parcourir(c, BASE_IFINDEX, rel, "dot1dBasePortIfIndex"),
                                               BASE_IFINDEX[:-1]).get(2, {}).items() if len(k) == 1}
            self._vlans(c, rel, ports, pont, sw)
            self._fdb(c, rel, ports, pont)
            self._lldp(c, rel, ports, pont)
            self._cdp(c, rel, ports)
        return rel

    def _vlans(self, c, rel, ports, pont, sw):
        noms = self._parcourir(c, VLAN_NOM, rel, "dot1qVlanStaticName")
        sortie = {o[-1]: v for o, v in self._parcourir(c, VLAN_SORTIE, rel, "dot1qVlanStaticEgressPorts")}
        non_etiq = {o[-1]: v for o, v in self._parcourir(c, VLAN_NON_ETIQ, rel, "dot1qVlanStaticUntaggedPorts")}
        pvid = {o[-1]: v for o, v in self._parcourir(c, PVID, rel, "dot1qPvid")}
        vlans = {}
        for o, v in noms:
            vid = o[-1]
            if 1 <= vid <= 4094:
                vlans[vid] = rel.ajouter(Objet("vlan", f"vlan:{vid}", f"VLAN {vid}" + (f" — {_texte(v, 80)}" if
                                                                                         _texte(v, 80) else ""),
                                               {"vlan_id": vid, "nom_vlan": _texte(v, 80) or None}))
                rel.lier(vlans[vid], "membre_de", sw)
        par_port: dict[int, dict] = {}
        for vid in vlans:
            tous, ne = ports_de_liste(sortie.get(vid)), ports_de_liste(non_etiq.get(vid))
            for bp in tous:
                i = pont.get(bp)
                if i in ports:
                    mode = "non_etiquete" if bp in ne else "etiquete"
                    par_port.setdefault(i, {"etiquetes": [], "non_etiquetes": []})[
                        "non_etiquetes" if mode == "non_etiquete" else "etiquetes"].append(vid)
                    rel.lier(ports[i], "vlan", vlans[vid], mode=mode)
        for bp, v in pvid.items():
            i = pont.get(bp)
            if i in ports and isinstance(v, int):
                ports[i].attributs["vlan_natif"] = v
        for i, d in par_port.items():
            ports[i].attributs["vlans_etiquetes"] = sorted(d["etiquetes"])
            ports[i].attributs["vlans_non_etiquetes"] = sorted(d["non_etiquetes"])

    def _fdb(self, c, rel, ports, pont):
        lignes = self._parcourir(c, FDBQ_PORT, rel, "dot1qTpFdbPort")
        etats = {o[len(FDBQ_ETAT):]: v for o, v in self._parcourir(c, FDBQ_ETAT, rel, "dot1qTpFdbStatus")} \
            if lignes else {}
        n = len(FDBQ_PORT)
        if not lignes:
            lignes = self._parcourir(c, FDB1_PORT, rel, "dot1dTpFdbPort")
            etats = {o[len(FDB1_ETAT):]: v for o, v in self._parcourir(c, FDB1_ETAT, rel, "dot1dTpFdbStatus")}
            n = len(FDB1_PORT)
        if not lignes:
            rel.avertissements.append("table des adresses MAC vide ou non exposée (BRIDGE-MIB / Q-BRIDGE-MIB)")
        for o, bp in lignes:
            idx = o[n:]
            if len(idx) < 6 or not isinstance(bp, int):
                continue
            if idx in etats and etats[idx] != APPRIS:
                continue
            mac = normaliser_mac(bytes(x & 0xFF for x in idx[-6:]))
            i = pont.get(bp)
            if mac and i in ports:
                vues = ports[i].mesures["macs_vues"]
                if mac not in vues and len(vues) < 4096:
                    vues.append(mac)
        for p in ports.values():
            p.mesures["macs_vues"].sort()
            p.mesures["nb_macs"] = len(p.mesures["macs_vues"])

    @staticmethod
    def _port_local(num: int, loc: tuple, ports: dict, pont: dict) -> Objet | None:
        """lldpLocPortNum / lldpRemLocalPortNum → port de l'IF-MIB. IEEE 802.1AB-2005 (LLDP-MIB, LldpPortNumber) :
        sur un pont 802.1D / 802.1Q, le numéro est le dot1dBasePort (→ ifIndex par dot1dBasePortIfIndex), sinon
        l'ifIndex ; « aucune relation obligatoire » avec l'ifIndex, et des agents prennent l'ifIndex même sur un pont
        (lldpd : agent.c). Candidats dans cet ordre : ifIndex du port de pont `num`, puis ifIndex `num` ; le premier
        dont le nom (ifName, ifDescr, ifAlias) ou l'adresse MAC correspond à lldpLocPortId (selon son sous-type :
        interfaceAlias(1), macAddress(3), interfaceName(5), local(7)) ou à lldpLocPortDesc (= ifDescr) l'emporte ;
        sinon le seul port dont le nom correspond ; sans aucun nom publié, le port de pont s'il existe, sinon
        l'ifIndex. Ambigu : aucun port (pas de câble inventé)."""
        sous_type, ident, desc = loc
        mac = normaliser_mac(ident) if sous_type == 3 else None
        noms = {port_canonique(_texte(ident, 200)) if sous_type in (None, 1, 5, 7) and not mac else "",
                port_canonique(_texte(desc, 200))} - {""}

        def correspond(p: Objet) -> bool:
            a = p.attributs
            if mac and mac in (a.get("macs") or []):
                return True
            return bool(noms & ({a.get("nom_court") or "", port_canonique(a.get("description")),
                                 port_canonique(a.get("alias"))} - {""}))
        candidats = [i for i in dict.fromkeys((pont.get(num), num)) if i in ports]
        for i in candidats:
            if correspond(ports[i]):
                return ports[i]
        if noms or mac:
            trouves = [p for p in ports.values() if correspond(p)]
            return trouves[0] if len(trouves) == 1 else None
        return ports[candidats[0]] if candidats else None

    def _lldp(self, c, rel, ports, pont):
        loc = _table(self._parcourir(c, LLDP_LOC_PORT, rel, "lldpLocPortTable"), LLDP_LOC_PORT)
        locaux = {k[0]: (loc.get(2, {}).get(k), loc.get(3, {}).get(k), loc.get(4, {}).get(k))
                  for k in set(loc.get(3, {})) | set(loc.get(4, {})) if len(k) == 1}
        rem = _table(self._parcourir(c, LLDP_REM, rel, "lldpRemTable"), LLDP_REM)
        for idx, chassis in rem.get(5, {}).items():
            if len(idx) != 3:
                continue
            num = idx[1]
            p = self._port_local(num, locaux.get(num, (None, None, None)), ports, pont)
            if p is None:
                continue
            ct, pt = rem.get(4, {}).get(idx), rem.get(6, {}).get(idx)
            v = {"protocole": "lldp",
                 "chassis": identifiant_lldp("mac" if ct == 4 else "reseau" if ct == 5 else "", chassis),
                 "port": identifiant_lldp("mac" if pt == 3 else "reseau" if pt == 4 else "", rem.get(7, {}).get(idx)),
                 "port_desc": _texte(rem.get(8, {}).get(idx), 200) or None,
                 "systeme": _texte(rem.get(9, {}).get(idx), 200) or None,
                 "description": _texte(rem.get(10, {}).get(idx), 300) or None}
            if len(p.attributs["voisins"]) < 16:
                p.attributs["voisins"].append(v)

    def _cdp(self, c, rel, ports):
        t = _table(self._parcourir(c, CDP, rel, "cdpCacheTable"), CDP)
        for idx, dev in t.get(6, {}).items():
            if len(idx) != 2 or idx[0] not in ports:
                continue
            p = ports[idx[0]]
            adr = t.get(4, {}).get(idx)
            v = {"protocole": "cdp", "chassis": None, "systeme": _texte(dev, 200) or None,
                 "port": _texte(t.get(7, {}).get(idx), 200) or None, "port_desc": None,
                 "plateforme": _texte(t.get(8, {}).get(idx), 200) or None,
                 "adresse": ".".join(str(b) for b in adr) if isinstance(adr, bytes) and len(adr) == 4 else None}
            if len(p.attributs["voisins"]) < 16:
                p.attributs["voisins"].append(v)
