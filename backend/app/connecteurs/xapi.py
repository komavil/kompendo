# SPDX-License-Identifier: AGPL-3.0-or-later
"""Connecteur XCP-ng / XenServer (type `xapi`, XenAPI en JSON-RPC) : inventaire d'un pool en lecture seule (messages
`get_all_records` seulement, plus l'ouverture et la fermeture de session).

Copie figée : appel JSON-RPC, traduction des erreurs, ouverture / fermeture de session et lecture viennent du
connecteur XenAPI de konfora (commit ac90145, même auteur, même licence) ; les actions de correction n'ont pas été
reprises. Le métier est propre à kompendo.

Sources consultées le 2026-12-28 : protocole https://github.com/xapi-project/xen-api/blob/master/doc/content/xen-api/
wire-protocol.md (JSON-RPC 2.0 sur /jsonrpc) ; classes https://xapi-project.github.io/xen-api/classes/ — pool (name_label,
master), host (uuid, name_label, hostname, address, PIFs, software_version, bios_strings, cpu_info, memory_total
via host_metrics), VM (uuid, name_label, is_a_template, is_control_domain, is_a_snapshot, power_state, resident_on,
VIFs, VBDs, VCPUs_max, memory_static_max, guest_metrics), VIF (MAC, network, device), network (name_label, bridge,
PIFs), PIF (device, MAC, VLAN, host, network, IP, management, physical), SR (name_label, type, physical_size,
physical_utilisation, shared, PBDs), PBD (host, SR), VBD (VDI, type), VDI (SR, virtual_size), VM_guest_metrics
(networks). Détail : docs/etude/plateformes-inventaire.md.
Droits minimaux : rôle RBAC read-only. Connexion à un membre du pool : HOST_IS_SLAVE → viser le maître.
Secret : {utilisateur, mot_de_passe}.
Un enregistrement dont un champ n'a pas le type du schéma (liste à la place d'une référence…) fait refuser la collecte
(`reponse_invalide`), jamais une exception brute."""
from __future__ import annotations

import contextlib
import itertools
import re

from . import Connecteur, Objet, Releve, enregistrer, normaliser_mac
from ._commun import Session, erreur, nettoyer

T = "xapi"
_REF = re.compile(r"^OpaqueRef:[A-Za-z0-9\-]{1,64}$")
CLASSES = ("pool", "host", "host_metrics", "VM", "VIF", "network", "PIF", "SR", "PBD", "VBD", "VDI", "VM_guest_metrics")
MAX_PAR_CLASSE = 50_000


class ErreurXapi(Exception):
    def __init__(self, code: str, params: list):
        super().__init__(code)
        self.code, self.params = code, params




@enregistrer
class XenAPI(Connecteur):
    type = T
    libelle = "XCP-ng / XenServer (XenAPI)"
    plateformes = ("xcpng",)
    port_defaut = 443
    transport = "tls"

    # --- JSON-RPC (copie konfora) ------------------------------------------------------------------------------
    # --- JSON-RPC ---------------------------------------------------------------------------------------------
    def _appel(self, s: Session, methode: str, *params):
        r = s.requete("POST", "/jsonrpc", json={"jsonrpc": "2.0", "method": methode, "params": list(params),
                                                "id": next(self._ids)})
        if r.code in (401, 403):
            raise erreur(T, "auth_refusee", f"{methode} : accès refusé (code HTTP {r.code})")
        if r.code != 200:
            raise erreur(T, "reponse_invalide", f"{methode} : code HTTP {r.code}")
        j = r.json(methode)
        if not isinstance(j, dict):
            raise erreur(T, "reponse_invalide", f"{methode} : objet JSON-RPC attendu")
        e = j.get("error")
        if e is not None:
            if isinstance(e, dict) and isinstance(e.get("message"), str):
                code, data = e["message"], e.get("data")
            elif isinstance(e, list) and e and isinstance(e[0], str):          # JSON-RPC 1.0
                code, data = e[0], e[1:]
            else:
                raise erreur(T, "reponse_invalide", f"{methode} : erreur JSON-RPC illisible")
            data = [x for x in data if isinstance(x, str)][:10] if isinstance(data, list) else []
            raise ErreurXapi(code[:100], data)
        if "result" not in j:
            raise erreur(T, "reponse_invalide", f"{methode} : résultat absent")
        return j["result"]

    @staticmethod
    def _traduire(e: ErreurXapi, s: Session, quoi: str):
        code = nettoyer(e.code)
        if code == "SESSION_AUTHENTICATION_FAILED":
            return erreur(T, "auth_refusee", "XenAPI a refusé les identifiants")
        if code == "HOST_IS_SLAVE":
            maitre = nettoyer(e.params[0], s.secrets)[:255] if e.params else "?"
            return erreur(T, "hote_esclave", f"cet hôte n'est pas le maître du pool : viser le maître ({maitre})")
        if code in ("RBAC_PERMISSION_DENIED", "PERMISSION_DENIED"):
            return erreur(T, "auth_refusee", f"{quoi} : droits insuffisants (rôle RBAC)")
        return None

    def _ouvrir(self) -> Session:
        u, p = self.secret.get("utilisateur"), self.secret.get("mot_de_passe")
        if not u or not p:
            raise erreur(T, "auth_refusee", "identifiants XenAPI manquants (utilisateur et mot de passe)")
        self._ids = itertools.count(1)
        s = Session(self, secrets=(u, p))
        s.ref = None
        try:
            try:
                ref = self._appel(s, "session.login_with_password", u, p, "1.0", "kompendo")
            except ErreurXapi as e:
                raise self._traduire(e, s, "connexion") or erreur(
                    T, "auth_refusee", f"connexion refusée ({nettoyer(e.code)})") from None
            if not isinstance(ref, str) or not _REF.match(ref):
                raise erreur(T, "reponse_invalide", "connexion : référence de session invalide")
            s.ref = ref
            s.secrets = (u, p, ref)
        except Exception:
            s.fermer()
            raise
        return s

    def _fermer(self, s: Session) -> None:
        try:
            # fermeture best-effort : le service TLS peut redémarrer après une action
            with contextlib.suppress(Exception):
                if s.ref:
                    self._appel(s, "session.logout", s.ref)
        finally:
            s.fermer()

    def _lire(self, s: Session, methode: str, *params):
        try:
            return self._appel(s, methode, s.ref, *params)
        except ErreurXapi as e:
            raise self._traduire(e, s, methode) or erreur(
                T, "reponse_invalide", f"{methode} : erreur XenAPI {nettoyer(e.code)}") from None

    def _lire_facultatif(self, s: Session, methode: str, *params):
        """Message absent de cette version (MESSAGE_METHOD_UNKNOWN…) ou refusé → None (fait inconnu)."""
        try:
            return self._appel(s, methode, s.ref, *params)
        except ErreurXapi as e:
            if e.code == "SESSION_INVALID":
                raise erreur(T, "auth_refusee", f"{methode} : session refusée") from None
            return None


    # --- inventaire ------------------------------------------------------------------------------------------
    def collecter(self) -> Releve:
        rel = Releve()
        s = self._ouvrir()
        try:
            recs = {}
            for c in CLASSES:
                v = self._lire_facultatif(s, f"{c}.get_all_records") if c in ("host_metrics", "VM_guest_metrics") \
                    else self._lire(s, f"{c}.get_all_records")
                if v is not None and not isinstance(v, dict):
                    raise erreur(T, "reponse_invalide", f"{c}.get_all_records : objet attendu")
                v = {k: x for k, x in (v or {}).items() if isinstance(k, str) and _REF.match(k) and isinstance(x, dict)}
                if len(v) > MAX_PAR_CLASSE:
                    raise erreur(T, "reponse_invalide", f"{c} : plus de {MAX_PAR_CLASSE} objets")
                recs[c] = v
        finally:
            self._fermer(s)
        try:
            return inventaire_xapi(recs, rel)
        except (TypeError, AttributeError):         # champ de type inattendu (liste à la place d'une référence…)
            raise erreur(T, "reponse_invalide", "enregistrements XenAPI de forme inattendue") from None


def _t(v, n=200):
    return nettoyer(v)[:n] or None if isinstance(v, str) else None


def _i(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, str) and v.strip().lstrip("-").isdigit():
        return int(v)
    return None


def inventaire_xapi(recs: dict, rel: Releve) -> Releve:
    pools = list(recs["pool"].items())
    pool_nom = (_t(pools[0][1].get("name_label")) if pools else None) or "pool"
    cl = rel.ajouter(Objet("cluster", pools[0][1].get("uuid", "pool") if pools else "pool", pool_nom,
                           {"plateforme": "xcpng", "maitre": None}))
    hotes = {}
    for ref, h in recs["host"].items():
        sv = h.get("software_version") if isinstance(h.get("software_version"), dict) else {}
        bios = h.get("bios_strings") if isinstance(h.get("bios_strings"), dict) else {}
        cpu = h.get("cpu_info") if isinstance(h.get("cpu_info"), dict) else {}
        hm = recs["host_metrics"].get(h.get("metrics"), {})
        o = rel.ajouter(Objet("hote", h.get("uuid") or ref, _t(h.get("name_label")) or ref, {
            "nom_systeme": _t(h.get("hostname")), "plateforme": "xcpng", "uuid": _t(h.get("uuid")),
            "adresse_gestion": _t(h.get("address")),
            "systeme": " ".join(x for x in (_t(sv.get("product_brand")), _t(sv.get("product_version"))) if x) or None,
            "fabricant": _t(bios.get("system-manufacturer")), "modele": _t(bios.get("system-product-name")),
            "serie": _t(bios.get("system-serial-number")), "processeur": _t(cpu.get("modelname")),
            "coeurs": _i(cpu.get("cpu_count")), "memoire_mio": (_i(hm.get("memory_total")) or 0) // 1048576 or None,
            "macs": []}, {"actif": h.get("enabled")}))
        hotes[ref] = o
        rel.lier(o, "membre_de", cl)
        if pools and pools[0][1].get("master") == ref:
            cl.attributs["maitre"] = o.nom
    reseaux = {}
    for ref, n in recs["network"].items():
        nom = _t(n.get("name_label")) or ref
        reseaux[ref] = rel.ajouter(Objet("reseau", n.get("uuid") or ref, nom, {"type": "réseau XenAPI",
                                                                              "pont": _t(n.get("bridge"))}))
    for ref, p in recs["PIF"].items():
        h = hotes.get(p.get("host"))
        if h is None:
            continue
        mac = normaliser_mac(p.get("MAC"))
        vlan = _i(p.get("VLAN"))
        o = rel.ajouter(Objet("interface", p.get("uuid") or ref, _t(p.get("device")) or ref, {
            "type": "physique" if p.get("physical") else ("vlan" if vlan not in (None, -1) else "virtuelle"),
            "macs": [mac] if mac else [], "vlan_id": vlan if vlan not in (None, -1) else None,
            "ips": [_t(p.get("IP"))] if _t(p.get("IP")) else [], "gestion": bool(p.get("management")),
            "voisins": []}, {"actif": p.get("currently_attached")}))
        rel.lier(o, "interface_de", h)
        if p.get("physical") and mac:
            h.attributs["macs"].append(mac)
        if p.get("network") in reseaux:
            rel.lier(reseaux[p["network"]], "remonte_par", o, vlan=o.attributs["vlan_id"])
            if o.attributs["vlan_id"] is not None:
                reseaux[p["network"]].attributs["vlan"] = o.attributs["vlan_id"]
    for h in hotes.values():
        h.attributs["macs"] = sorted(set(h.attributs["macs"]))
    srs = {}
    for ref, sr in recs["SR"].items():
        srs[ref] = rel.ajouter(Objet("datastore", sr.get("uuid") or ref, _t(sr.get("name_label")) or ref, {
            "type": _t(sr.get("type")), "partage": bool(sr.get("shared"))},
            {"capacite_octets": _i(sr.get("physical_size")), "utilise_octets": _i(sr.get("physical_utilisation"))}))
    for _ref, pbd in recs["PBD"].items():
        if pbd.get("host") in hotes and pbd.get("SR") in srs:
            rel.lier(hotes[pbd["host"]], "monte", srs[pbd["SR"]])
    for ref, vm in recs["VM"].items():
        if vm.get("is_a_template") or vm.get("is_control_domain") or vm.get("is_a_snapshot"):
            continue
        cartes, macs = [], []
        for v in vm.get("VIFs") or []:
            vif = recs["VIF"].get(v)
            if not vif:
                continue
            mac = normaliser_mac(vif.get("MAC"))
            net = reseaux.get(vif.get("network"))
            cartes.append({"periph": _t(vif.get("device")), "mac": mac, "reseau": net.nom if net else None})
            if mac:
                macs.append(mac)
        gm = recs["VM_guest_metrics"].get(vm.get("guest_metrics"), {})
        ips = [x for x in (gm.get("networks") or {}).values() if isinstance(x, str)][:64] \
            if isinstance(gm.get("networks"), dict) else []
        disques, sr_vm = [], set()
        for b in vm.get("VBDs") or []:
            vbd = recs["VBD"].get(b)
            vdi = recs["VDI"].get(vbd.get("VDI")) if vbd else None
            if vdi:
                disques.append({"periph": _t(vbd.get("userdevice")), "taille_octets": _i(vdi.get("virtual_size")),
                                "nom": _t(vdi.get("name_label"))})
                if vdi.get("SR") in srs:
                    sr_vm.add(vdi["SR"])
        o = rel.ajouter(Objet("vm", vm.get("uuid") or ref, _t(vm.get("name_label")) or ref, {
            "plateforme": "xcpng", "uuid": _t(vm.get("uuid")), "vcpu": _i(vm.get("VCPUs_max")),
            "memoire_mio": (_i(vm.get("memory_static_max")) or 0) // 1048576 or None, "macs": macs,
            "cartes": cartes, "disques": disques, "ips": sorted(set(ips))}, {"etat": _t(vm.get("power_state"))}))
        if vm.get("resident_on") in hotes:
            rel.lier(o, "heberge_par", hotes[vm["resident_on"]])
        for v in vm.get("VIFs") or []:
            vif = recs["VIF"].get(v)
            if vif and vif.get("network") in reseaux:
                rel.lier(o, "connecte_a", reseaux[vif["network"]])
        for sr in sr_vm:
            rel.lier(o, "stocke_sur", srs[sr])
    return rel
