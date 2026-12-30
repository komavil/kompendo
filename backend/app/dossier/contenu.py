# SPDX-License-Identifier: AGPL-3.0-or-later
"""Contenu structuré d'un dossier, tiré de l'inventaire (base de kompendo) selon un modèle et un périmètre.

    doc = construire(base, modele, langue, perimetre, contexte)

Forme (JSON, gardée telle quelle dans chaque version) :

    {"format": "kompendo-dossier", "version": 1, "langue": "fr",
     "meta": {"dossier", "modele", "organisation", "auteur", "date", "horodatage", "kompendo", "objets"},
     "garde": {"titre", "sous_titre", "organisation", "auteur", "classification", "mention"},
     "options": {"table_des_matieres", "numeroter"}, "pied": "…",
     "chapitres": [{"id", "type", "titre", "volatil", "blocs": [bloc…]}]}

Blocs : {"t": "para", "texte"} · {"t": "sous_titre", "texte"} · {"t": "liste", "elements": […]} ·
{"t": "note", "texte"} · {"t": "tableau", "colonnes": [{"cle", "titre", "mesure"}], "lignes": [{"cle",
"cellules": […]}], "vide"} · {"t": "figure", "titre", "l", "h", "prims": […]} · {"t": "empreinte"} (annexe : le
rendu y écrit l'empreinte et le numéro de la version).

Déterminisme : objets triés par nom puis identifiant, mêmes données = même contenu (hors date) ; l'empreinte
(`empreinte`) ignore la date, les chapitres volatils et les colonnes « mesure ». Tout texte venu d'un équipement
reste du texte : les moteurs de rendu l'échappent (XML de Word, paragraphes de reportlab)."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re

from .. import schemas
from ..connecteurs import TYPES_LIENS, TYPES_OBJETS
from ..db import Base, dj
from ..textes import traduire
from . import modele as M

FORMAT = "kompendo-dossier"
MAX_LIGNES = 20_000              # lignes d'un tableau (au-delà : coupé, avec une note)
# lignes de tableau de tout le dossier : 80 chapitres « vm » × 20 000 VM faisaient 1,6 M lignes en mémoire et des
# heures de rendu PDF ; au-delà, les tableaux suivants sont coupés avec la même note (revue KP-ATK-01)
MAX_LIGNES_DOSSIER = 50_000
# et en caractères : 50 000 lignes de cellules pleines pesaient encore 300 Mo (revue KP-ATK-05)
MAX_CARACTERES_DOSSIER = 20_000_000
MAX_PRIMITIVES = 20_000   # éléments dessinés par schéma du dossier (KP-ATK-04)
MAX_CELLULE = 600
_VAR = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")

T = {
    "aucun": ("Aucun élément relevé dans le périmètre du dossier.", "Nothing found within the document's scope."),
    "tronque": ("Tableau limité à {n} lignes sur {t}.", "Table limited to {n} of {t} rows."),
    "budget": ("Tableau limité à {n} lignes sur {t} : le dossier a atteint {m} lignes de tableau au total.",
               "Table limited to {n} of {t} rows: the document reached {m} table rows in total."),
    "epuise": ("Tableau non rempli : le dossier a atteint sa taille maximale.",
               "Table not filled in: the document reached its maximum size."),
    "budget_car": ("Tableau limité à {n} lignes sur {t} : le dossier a atteint {m} millions de caractères de tableau.",
                   "Table limited to {n} of {t} rows: the document reached {m} million table characters."),
    "oui": ("oui", "yes"), "non": ("non", "no"),
    "hors_cluster": ("hors cluster", "standalone"),
    "deduit": ("déduit (LLDP / CDP)", "discovered (LLDP / CDP)"), "manuel": ("déclaré", "declared"),
    "commutateur": ("commutateur virtuel", "virtual switch"), "reseau": ("réseau", "network"),
    "baie": ("baie", "array"), "volume": ("volume", "volume"), "disque": ("disque", "drive"),
    "total": ("Total", "Total"),
    "annexe_date": ("Dossier établi le {date} par kompendo {v} à partir de {n} objet(s) inventorié(s), relevés "
                    "en lecture seule sur {c} source(s).",
                    "Document produced on {date} by kompendo {v} from {n} inventoried object(s), read (read-only) "
                    "from {c} source(s)."),
    "annexe_methode": ("Méthode : chaque source est interrogée par son API ou en SSH / SNMP avec un compte de "
                       "lecture ; l'identité de l'équipement (certificat, clé d'hôte, moteur SNMPv3) est approuvée "
                       "avant tout envoi d'identifiant. Les liens de câblage sont déduits de LLDP / CDP et des "
                       "tables d'adresses MAC, ou déclarés par l'exploitant.",
                       "Method: each source is queried through its API or over SSH / SNMP with a read-only account; "
                       "the device identity (certificate, host key, SNMPv3 engine) is approved before any credential "
                       "is sent. Cabling links are discovered from LLDP / CDP and MAC address tables, or declared "
                       "by the operations team."),
    "annexe_mesures": ("Les colonnes d'état (alimentation, espace libre, état des liens) sont des relevés du moment : "
                       "elles ne déclenchent pas de nouvelle version du dossier.",
                       "State columns (power, free space, link state) are point-in-time readings: they do not "
                       "trigger a new version of the document."),
    "avertissements": ("Avertissements de la dernière collecte", "Warnings of the last collection"),
    "jamais": ("jamais", "never"),
    "nature": {"ajout": ("ajout", "added"), "modification": ("modification", "modified"),
               "disparition": ("disparition", "removed"), "reapparition": ("réapparition", "reappeared"),
               "lien_ajout": ("lien ajouté", "link added"), "lien_retrait": ("lien retiré", "link removed"),
               "premiere_collecte": ("première collecte", "first collection")},
    "fenetre": ("Changements relevés sur les {j} derniers jours (les plus récents d'abord).",
                "Changes found over the last {j} days (most recent first)."),
}


def _t(cle: str, langue: str, **k) -> str:
    fr, en = T[cle]
    return (en if langue == "en" else fr).format(**k)


def _txt(v) -> str:
    if v is None or isinstance(v, bool):
        return ""
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        return ", ".join(x for x in (_txt(i) for i in v[:40]) if x)
    return ""


def _cell(v) -> str:
    s = "".join(c if c.isprintable() or c == "\n" else " " for c in _txt(v))
    return s if len(s) <= MAX_CELLULE else s[:MAX_CELLULE - 1] + "…"


def _nombre(v, langue: str, dec: int = 1) -> str:
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return ""
    s = f"{v:,.{dec}f}" if dec else f"{v:,.0f}"
    if langue == "fr":
        s = s.replace(",", "\u202f").replace(".", ",")
    return s


def _gio_mio(v, langue):
    return _nombre(v / 1024, langue) if isinstance(v, (int, float)) and not isinstance(v, bool) and v else ""


def _gio_octets(v, langue):
    return _nombre(v / 1073741824, langue) if isinstance(v, (int, float)) and not isinstance(v, bool) and v else ""


def _date(t: float | None, langue: str) -> str:
    if not t:
        return _t("jamais", langue)
    d = dt.datetime.fromtimestamp(t)
    return d.strftime("%d/%m/%Y %H:%M") if langue == "fr" else d.strftime("%Y-%m-%d %H:%M")


def _cle_tri(o: dict):
    return (o["nom"].casefold(), o["id"])


class Vue:
    """Inventaire présent dans le périmètre (cibles) : objets indexés par type, liens dans les deux sens."""

    def __init__(self, base: Base, cibles: set[int] | None):
        self.cibles = {c["id"]: c for c in base.lire(
            "SELECT id, nom, type, plateforme, hote, port, derniere_collecte, etat, erreur FROM cibles ORDER BY nom")
            if cibles is None or c["id"] in cibles}
        self.objets: dict[int, dict] = {}
        for r in base.lire("SELECT id, cible_id, type, ref, nom, attributs, mesures FROM objets WHERE present=1"):
            if r["cible_id"] in self.cibles:
                self.objets[r["id"]] = r | {"a": dj(r["attributs"], {}) or {}, "m": dj(r["mesures"], {}) or {}}
        self.par_type: dict[str, list[dict]] = {}
        for o in sorted(self.objets.values(), key=_cle_tri):
            self.par_type.setdefault(o["type"], []).append(o)
        self.sortants: dict[int, list[tuple[str, int, dict]]] = {}
        self.entrants: dict[int, list[tuple[str, int, dict]]] = {}
        for li in base.lire("SELECT source_id, type, dest_id, origine, attributs FROM liens WHERE present=1 "
                            "ORDER BY id"):
            s, d = li["source_id"], li["dest_id"]
            if s in self.objets and d in self.objets:
                a = dj(li["attributs"], {}) or {}
                a = a | {"_origine": li["origine"]}
                self.sortants.setdefault(s, []).append((li["type"], d, a))
                self.entrants.setdefault(d, []).append((li["type"], s, a))
        self.cables = {(c["a_id"], c["b_id"]): c for c in base.lire("SELECT a_id, b_id, etiquette FROM cables")}

    def plateforme(self, o: dict) -> str:
        p = o["a"].get("plateforme")
        return p if isinstance(p, str) and p else self.cibles[o["cible_id"]]["plateforme"]

    def de(self, t: str, plateformes=None) -> list[dict]:
        return [o for o in self.par_type.get(t, []) if not plateformes or self.plateforme(o) in plateformes]

    def vers(self, oid: int, type_lien: str, type_obj: str | None = None) -> list[dict]:
        return [self.objets[d] for t, d, _ in self.sortants.get(oid, [])
                if t == type_lien and (type_obj is None or self.objets[d]["type"] == type_obj)]

    def depuis(self, oid: int, type_lien: str, type_obj: str | None = None) -> list[dict]:
        return [self.objets[s] for t, s, _ in self.entrants.get(oid, [])
                if t == type_lien and (type_obj is None or self.objets[s]["type"] == type_obj)]

    def equipement(self, oid: int) -> dict:
        p = self.vers(oid, "interface_de")
        return p[0] if p else self.objets[oid]


def _noms(objs) -> str:
    return ", ".join(sorted({o["nom"] for o in objs}, key=str.casefold))


def _materiel(a: dict) -> str:
    return " ".join(x for x in (_txt(a.get("fabricant")), _txt(a.get("modele"))) if x)


# ---------------------------------------------------------------------------------------------- lignes
def _l_synthese(v: Vue, lg, ch):
    par: dict[str, dict] = {}

    def cpt(p, k, n=1):
        par.setdefault(p, {}).setdefault(k, 0)
        par[p][k] += n
    for c in v.cibles.values():
        cpt(c["plateforme"], "cibles")
    for t, k in (("cluster", "clusters"), ("hote", "hotes"), ("vm", "vm"), ("conteneur", "conteneurs"),
                 ("datastore", "stockages"), ("switch", "switchs"), ("serveur", "serveurs")):
        for o in v.de(t):
            cpt(v.plateforme(o), k)
    lignes = []
    tot: dict[str, int] = {}
    for p in sorted(par, key=lambda x: M.PLATEFORMES.index(x) if x in M.PLATEFORMES else 99):
        d = par[p]
        lignes.append({"cle": p, "c": {"plateforme": _plateforme(p, lg), **{k: str(n) for k, n in d.items()}}})
        for k, n in d.items():
            tot[k] = tot.get(k, 0) + n
    if len(lignes) > 1:
        lignes.append({"cle": "_total", "c": {"plateforme": _t("total", lg), **{k: str(n) for k, n in tot.items()}}})
    return lignes


NOMS_PLATEFORMES = {"vmware": "VMware vSphere", "proxmox": "Proxmox VE", "hyperv": "Microsoft Hyper-V",
                    "xcpng": "XCP-ng", "kvm": "KVM / libvirt", "linux": "Linux", "bmc": ("BMC (Redfish)",) * 2,
                    "reseau": ("Réseau", "Network"), "stockage": ("Stockage", "Storage"), "autre": ("Autre", "Other")}


def _plateforme(p: str, lg: str) -> str:
    v = NOMS_PLATEFORMES.get(p, p)
    return v if isinstance(v, str) else v[1 if lg == "en" else 0]


def _l_sources(v: Vue, lg, ch, connecteurs):
    r = []
    for c in v.cibles.values():
        hote = c["hote"] or ""
        if hote and c["port"]:
            hote = f"{hote}:{c['port']}"
        r.append({"cle": f"k{c['id']}", "c": {
            "nom": c["nom"], "type": traduire(connecteurs.get(c["type"], c["type"]), lg), "plateforme": _plateforme(c["plateforme"], lg),
            "hote": hote, "derniere": _date(c["derniere_collecte"], lg), "etat": traduire(c["etat"], lg)}})
    return r


def _l_clusters(v: Vue, lg, ch):
    r = []
    for o in v.de("cluster", ch.get("plateformes")):
        hotes = v.depuis(o["id"], "membre_de", "hote")
        vms = [x for h in hotes for x in v.depuis(h["id"], "heberge_par") if x["type"] == "vm"]
        coeurs = sum(h["a"].get("coeurs") or 0 for h in hotes if isinstance(h["a"].get("coeurs"), int))
        mem = sum(h["a"].get("memoire_mio") or 0 for h in hotes if isinstance(h["a"].get("memoire_mio"), int))
        r.append({"cle": f"o{o['id']}", "c": {
            "nom": o["nom"], "plateforme": _plateforme(v.plateforme(o), lg), "source": v.cibles[o["cible_id"]]["nom"],
            "hotes": str(len(hotes)), "vm": str(len(vms)), "coeurs": str(coeurs or ""),
            "memoire": _gio_mio(mem, lg)}})
    return r


def _l_hotes(v: Vue, lg, ch):
    r = []
    for o in v.de("hote", ch.get("plateformes")):
        a, m = o["a"], o["m"]
        cl = v.vers(o["id"], "membre_de", "cluster")
        etat = " · ".join(x for x in (traduire(_txt(m.get("connexion")) or _txt(m.get("etat")), lg),
                                      "maintenance" if m.get("maintenance") else "") if x)
        r.append({"cle": f"o{o['id']}", "c": {
            "nom": o["nom"], "plateforme": _plateforme(v.plateforme(o), lg),
            "cluster": _noms(cl) or _t("hors_cluster", lg), "materiel": _materiel(a), "serie": _txt(a.get("serie")),
            "processeur": _txt(a.get("processeur")), "coeurs": _txt(a.get("coeurs")),
            "memoire": _gio_mio(a.get("memoire_mio"), lg), "systeme": _txt(a.get("systeme")),
            "ips": _txt(a.get("ips")), "vm": str(len(v.depuis(o["id"], "heberge_par", "vm"))), "etat": etat}})
    return r


def _taille_disques(a: dict) -> float:
    tot = 0
    for d in a.get("disques") or []:
        if isinstance(d, dict):
            x = d.get("taille_octets")
            if isinstance(x, int) and not isinstance(x, bool):
                tot += x
            elif isinstance(d.get("taille"), str):
                tot += _taille_proxmox(d["taille"])
    return tot


def _taille_proxmox(s: str) -> int:
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*([KMGTP]?)\s*$", s or "")
    if not m:
        return 0
    return int(float(m.group(1)) * 1024 ** "BKMGTP".index(m.group(2) or "B"))


def _l_vm(v: Vue, lg, ch, type_obj="vm"):
    r = []
    for o in v.de(type_obj, ch.get("plateformes")):
        a, m = o["a"], o["m"]
        cartes = [c for c in a.get("cartes") or [] if isinstance(c, dict)]
        reseaux = sorted({_txt(c.get("reseau")) for c in cartes if _txt(c.get("reseau"))} |
                         {x["nom"] for x in v.vers(o["id"], "connecte_a")}, key=str.casefold)
        r.append({"cle": f"o{o['id']}", "c": {
            "nom": o["nom"], "plateforme": _plateforme(v.plateforme(o), lg),
            "hote": _noms(v.vers(o["id"], "heberge_par")), "systeme": _txt(a.get("systeme")),
            "vcpu": _txt(a.get("vcpu")), "memoire": _gio_mio(a.get("memoire_mio"), lg),
            "disques": _gio_octets(_taille_disques(a), lg), "reseaux": ", ".join(reseaux),
            "ips": _txt(a.get("ips")), "modele": _t("oui", lg) if a.get("modele_vm") else "",
            "etat": traduire(_txt(m.get("etat")), lg)}})
    return r


def _l_stockage(v: Vue, lg, ch):
    r = []
    for o in v.de("datastore", ch.get("plateformes")):
        a, m = o["a"], o["m"]
        cap, ut = m.get("capacite_octets"), m.get("utilise_octets")
        libre = m.get("libre_octets")
        if not isinstance(libre, (int, float)) and isinstance(cap, (int, float)) and isinstance(ut, (int, float)):
            libre = cap - ut
        pct = _nombre(100 * libre / cap, lg, 0) if isinstance(cap, (int, float)) and cap and \
            isinstance(libre, (int, float)) else ""
        partage = a.get("partage")
        r.append({"cle": f"o{o['id']}", "c": {
            "nom": o["nom"], "plateforme": _plateforme(v.plateforme(o), lg), "type": traduire(_txt(a.get("type")), lg),
            "partage": "" if partage is None else _t("oui" if partage else "non", lg),
            "hotes": _noms(v.depuis(o["id"], "monte")), "vm": str(len(v.depuis(o["id"], "stocke_sur"))),
            "capacite": _gio_octets(cap, lg), "libre": pct}})
    return r


def _l_reseau_virtuel(v: Vue, lg, ch):
    r = []
    for o in v.de("commutateur_virtuel", ch.get("plateformes")) + v.de("reseau", ch.get("plateformes")):
        a = o["a"]
        porte = []
        vl = []
        for t, d, la in v.sortants.get(o["id"], []):
            if t == "porte":
                porte.append(v.objets[d])
                if isinstance(la.get("vlan"), int):
                    vl.append(la["vlan"])
        for x in (a.get("vlan"), a.get("vlan_id")):
            if isinstance(x, int):
                vl.append(x)
        vl += [x for x in a.get("vlans_vus") or [] if isinstance(x, int)]
        vl += [x for x in a.get("vlans_etiquetes") or [] if isinstance(x, int)][:40]
        r.append({"cle": f"o{o['id']}", "c": {
            "nom": o["nom"], "genre": _t("commutateur" if o["type"] == "commutateur_virtuel" else "reseau", lg),
            "type": traduire(_txt(a.get("type")), lg), "vlan": ", ".join(str(x) for x in sorted(set(vl))),
            "porte": _noms(porte), "liaisons": _noms(v.vers(o["id"], "remonte_par")),
            "vm": str(len([x for x in v.depuis(o["id"], "connecte_a") if x["type"] in ("vm", "conteneur")]))
            if o["type"] == "reseau" else ""}})
    return r


def _l_switchs(v: Vue, lg, ch):
    r = []
    for o in v.de("switch"):
        a = o["a"]
        ports = v.depuis(o["id"], "interface_de", "port_switch")
        up = sum(1 for p in ports if p["m"].get("etat_lien") in ("up", "haut"))
        r.append({"cle": f"o{o['id']}", "c": {
            "nom": o["nom"], "modele": _txt(a.get("modele")), "systeme": _txt(a.get("systeme") or
                                                                            a.get("description"))[:200],
            "serie": _txt(a.get("serie")), "ports": str(len(ports)), "actifs": str(up)}})
    return r


def _l_vlans(v: Vue, lg, ch):
    r = []
    vus: dict[int, dict] = {}
    for o in v.de("vlan"):
        vid = o["a"].get("vlan_id")
        if not isinstance(vid, int):
            m = re.match(r"^vlan:(\d+)$", o["ref"])
            vid = int(m.group(1)) if m else None
        if vid is None:
            continue
        e = vus.setdefault(vid, {"noms": set(), "eqs": set()})
        nom = o["a"].get("nom")
        if isinstance(nom, str) and nom:
            e["noms"].add(nom)
        for x in v.depuis(o["id"], "membre_de") + v.depuis(o["id"], "vlan"):
            e["eqs"].add(v.equipement(x["id"])["nom"])
        if not e["eqs"]:
            e["eqs"].add(v.cibles[o["cible_id"]]["nom"])
    for vid in sorted(vus):
        e = vus[vid]
        r.append({"cle": f"v{vid}", "c": {"id": str(vid), "nom": ", ".join(sorted(e["noms"])),
                                          "equipements": ", ".join(sorted(e["eqs"], key=str.casefold))}})
    return r


def _l_cablage(v: Vue, lg, ch):
    r, vus = [], set()
    for s, sor in v.sortants.items():
        for t, d, a in sor:
            if t != "cable":
                continue
            k = tuple(sorted((s, d)))
            if k in vus:
                continue
            vus.add(k)
            ea, eb = v.equipement(s), v.equipement(d)
            # extrémité A = l'équipement au nom le plus petit (ordre stable d'une version à l'autre)
            if (ea["nom"].casefold(), s) > (eb["nom"].casefold(), d):
                s, d, ea, eb = d, s, eb, ea
            pa, pb = v.objets[s], v.objets[d]
            dec = v.cables.get((s, d)) or v.cables.get((d, s))
            r.append({"cle": f"c{min(s, d)}-{max(s, d)}", "c": {
                "a": ea["nom"], "port_a": pa["nom"] if pa is not ea else "", "b": eb["nom"],
                "port_b": pb["nom"] if pb is not eb else "",
                "origine": _t("manuel" if a.get("_origine") == "manuel" else "deduit", lg),
                "etiquette": (dec or {}).get("etiquette", "")}})
    r.sort(key=lambda x: (x["c"]["a"].casefold(), x["c"]["port_a"], x["c"]["b"].casefold(), x["c"]["port_b"]))
    return r


def _l_materiel(v: Vue, lg, ch):
    r = []
    for o in v.de("serveur"):
        a = o["a"]
        bmc = v.depuis(o["id"], "gere", "bmc")
        hote = [v.objets[d] for t, d, _ in v.sortants.get(o["id"], []) + v.entrants.get(o["id"], [])
                if t == "meme_materiel"]
        r.append({"cle": f"o{o['id']}", "c": {
            "nom": o["nom"], "fabricant": _txt(a.get("fabricant")), "modele": _txt(a.get("modele")),
            "serie": _txt(a.get("serie")), "bios": _txt(a.get("bios")),
            "bmc": ", ".join(" ".join(x for x in (_txt(b["a"].get("modele")), _txt(b["a"].get("ips"))) if x)
                             for b in bmc),
            "micrologiciel": ", ".join(_txt(b["a"].get("micrologiciel")) for b in bmc if b["a"].get("micrologiciel")),
            "hote": _noms(hote), "alimentation": _txt(o["m"].get("alimentation"))}})
    return r


def _l_baies(v: Vue, lg, ch):
    r = []
    for b in v.de("baie"):
        a = b["a"]
        r.append({"cle": f"o{b['id']}", "c": {"nom": b["nom"], "genre": _t("baie", lg), "modele": _materiel(a),
                                             "capacite": "", "detail": _txt(a.get("serie"))}})
        for x in v.vers(b["id"], "contient"):
            xa = x["a"]
            r.append({"cle": f"o{x['id']}", "c": {
                "nom": f"{b['nom']} / {x['nom']}", "genre": _t("volume" if x["type"] == "volume" else "disque", lg),
                "modele": _txt(xa.get("modele")), "capacite": _gio_octets(xa.get("capacite_octets"), lg),
                "detail": _txt(xa.get("raid") or xa.get("media") or xa.get("serie"))}})
    return r


def _l_changements(base: Base, v: Vue, lg, ch, maintenant: float):
    j = ch.get("jours", 30)
    lignes = []
    for c in base.lire("SELECT id, date, cible_id, objet_type, objet_nom, nature, diff FROM changements WHERE date>=? "
                       "ORDER BY date DESC, id DESC LIMIT ?", (maintenant - j * 86400, ch.get("limite", 500))):
        if c["cible_id"] is not None and c["cible_id"] not in v.cibles:
            continue
        nat = T["nature"].get(c["nature"], (c["nature"], c["nature"]))
        d = dj(c["diff"], {}) or {}
        detail = ""
        if c["nature"] == "modification" and isinstance(d, dict):
            parts = []
            for k in sorted(d)[:4]:
                x = d[k]
                if isinstance(x, list) and len(x) == 2:
                    parts.append(f"{k} : {_cell(x[0])[:60] or '∅'} → {_cell(x[1])[:60] or '∅'}")
            detail = " ; ".join(parts) + (" …" if len(d) > 4 else "")
        elif c["nature"].startswith("lien") and isinstance(d, dict):
            detail = " ".join(x for x in (TYPES_LIENS.get(d.get("type"), (d.get("type"),) * 2)[1 if lg == "en" else 0]
                                          if d.get("type") else "", _txt(d.get("autre"))) if x)
        typ = TYPES_OBJETS.get(c["objet_type"], (c["objet_type"],) * 2)
        lignes.append({"cle": f"h{c['id']}", "c": {"date": _date(c["date"], lg), "objet": c["objet_nom"],
                                                   "type": typ[1 if lg == "en" else 0],
                                                   "nature": nat[1 if lg == "en" else 0], "detail": detail}})
    return lignes


# ---------------------------------------------------------------------------------------------- textes libres
def remplacer(s: str, variables: dict) -> str:
    return _VAR.sub(lambda m: str(variables[m.group(1)]) if m.group(1) in variables else m.group(0), s or "")


def blocs_texte(s: str) -> list[dict]:
    """Texte libre du modèle → blocs : « ## » sous-titre, « - » liste, ligne vide = nouveau paragraphe."""
    blocs: list[dict] = []
    para: list[str] = []
    liste: list[str] = []

    def vider():
        if para:
            blocs.append({"t": "para", "texte": " ".join(x.strip() for x in para)})
            para.clear()
        if liste:
            blocs.append({"t": "liste", "elements": list(liste)})
            liste.clear()
    for ligne in (s or "").split("\n"):
        x = ligne.strip()
        if not x:
            vider()
        elif x.startswith("## "):
            vider()
            blocs.append({"t": "sous_titre", "texte": x[3:].strip()})
        elif x.startswith(("- ", "* ")):
            if para:
                vider()
            liste.append(x[2:].strip())
        else:
            if liste:
                vider()
            para.append(x)
    vider()
    return blocs


# ---------------------------------------------------------------------------------------------- assemblage
def _tableau(type_: str, ch: dict, lignes, lg: str, budget: list | None = None) -> dict:
    """`lignes` : liste, ou fonction qui la rend (pas appelée quand le budget du dossier est déjà épuisé) ;
    `budget` : [lignes, caractères] restant pour tout le dossier, décrémentés."""
    defs = {c[0]: c for c in M.CHAPITRES[type_]["colonnes"]}
    cols = ch.get("colonnes") or list(defs)
    if ch.get("mesures") is False:
        cols = [c for c in cols if not defs[c][3]]
    reste = budget[0] if budget is not None else MAX_LIGNES
    if callable(lignes):
        if budget is not None and min(budget) <= 0:
            m = _t("epuise", lg)
            return {"t": "tableau", "colonnes": [{"cle": c, "titre": defs[c][2 if lg == "en" else 1], "mesure": defs[c][3]}
                                                 for c in cols], "lignes": [], "vide": m, "note": m}
        lignes = lignes()
    total = len(lignes)
    lim = min(ch.get("limite", MAX_LIGNES), MAX_LIGNES)
    coupe_budget = reste < min(lim, total)
    lim = min(lim, max(0, reste))
    rangees, coupe_car = [], False
    for x in lignes[:lim]:
        cellules = [_cell(x["c"].get(c, "")) for c in cols]
        if budget is not None:
            n = len(str(x["cle"])) + sum(map(len, map(str, cellules)))
            if n > budget[1]:
                budget[1], coupe_car, lim = 0, True, len(rangees)      # tableaux suivants coupés eux aussi
                break
            budget[1] -= n
        rangees.append({"cle": x["cle"], "cellules": cellules})
    if budget is not None:
        budget[0] -= len(rangees)
    t = {"t": "tableau", "colonnes": [{"cle": c, "titre": defs[c][2 if lg == "en" else 1], "mesure": defs[c][3]}
                                      for c in cols],
         "lignes": rangees,
         "vide": _t("aucun", lg)}
    if coupe_budget or coupe_car:
        t["note"] = _t("budget_car", lg, n=lim, t=total, m=round(MAX_CARACTERES_DOSSIER / 1e6, 1)) if coupe_car else \
            _t("budget", lg, n=lim, t=total, m=MAX_LIGNES_DOSSIER)
        if not lim:
            t["vide"] = t["note"]              # tableau vide par le budget : jamais « aucun élément relevé »
    elif total > lim:
        t["note"] = _t("tronque", lg, n=lim, t=total)
    return t


LIGNES = {"clusters": _l_clusters, "hotes": _l_hotes, "vm": _l_vm, "stockage": _l_stockage,
          "reseau_virtuel": _l_reseau_virtuel, "reseau_physique": _l_switchs, "vlans": _l_vlans,
          "cablage": _l_cablage, "materiel": _l_materiel, "baies": _l_baies, "synthese": _l_synthese}


def compter(v: Vue) -> dict:
    return {"nb_cibles": len(v.cibles), "nb_hotes": len(v.de("hote")), "nb_vm": len(v.de("vm")),
            "nb_clusters": len(v.de("cluster")), "nb_stockages": len(v.de("datastore")),
            "nb_switchs": len(v.de("switch")), "nb_serveurs": len(v.de("serveur"))}


def construire(base: Base, modele: dict, langue: str = "fr", perimetre: list[int] | None = None,
               contexte: dict | None = None) -> dict:
    """Contenu complet du dossier. `perimetre` : identifiants de cibles (None ou [] = toutes) ; `contexte` :
    {"dossier", "kompendo", "connecteurs": {type: libellé}, "maintenant": horodatage}."""
    ctx = contexte or {}
    lg = "en" if langue == "en" else "fr"
    m = M.valider(modele)
    cibles = set(perimetre) if perimetre else None
    v = Vue(base, cibles)
    maintenant = ctx.get("maintenant") or dt.datetime.now().timestamp()
    pg = m["page_de_garde"]
    variables = compter(v) | {
        "organisation": M.texte(pg.get("organisation"), lg), "auteur": M.texte(pg.get("auteur"), lg),
        # date et numéro de version : laissés en place, posés au rendu (l'empreinte ne bouge pas d'un jour à l'autre)
        "date": "{{date}}", "version": "{{version}}", "dossier": ctx.get("dossier", "")}
    garde = {k: remplacer(M.texte(pg.get(k), lg), variables) for k in ("titre", "sous_titre", "organisation",
                                                                        "auteur", "classification", "mention")}
    graphe = None
    chapitres = []
    budget = [MAX_LIGNES_DOSSIER, MAX_CARACTERES_DOSSIER]
    dessins: dict = {}
    for ch in m["chapitres"]:
        t = ch["type"]
        titre = remplacer(M.texte(ch.get("titre"), lg), variables) or M.CHAPITRES[t]["titre"][1 if lg == "en" else 0]
        blocs: list[dict] = []
        if ch.get("intro"):
            blocs += blocs_texte(remplacer(M.texte(ch["intro"], lg), variables))
        if t == "texte":
            blocs += blocs_texte(remplacer(M.texte(ch.get("texte"), lg), variables))
        elif t == "schema":
            if graphe is None:
                graphe = schemas.Graphe(base, cibles)
            if ch["vue"] not in dessins:                  # une vue dessinée une fois par dossier (KP-ATK-04)
                toile = schemas.dessiner(base, ch["vue"], "clair", lg, graphe=graphe)
                if len(toile.prims) > MAX_PRIMITIVES:     # schéma illisible et coûteux à rendre : note à la place
                    dessins[ch["vue"]] = {"t": "note", "texte": (
                        f"{toile.titre} : schema too large for the document ({len(toile.prims)} elements, at most "
                        f"{MAX_PRIMITIVES}); see the Diagrams page of kompendo, or narrow the scope."
                        if lg == "en" else
                        f"{toile.titre} : schéma trop grand pour le document ({len(toile.prims)} éléments, "
                        f"{MAX_PRIMITIVES} au plus) ; voir la page Schémas de kompendo, ou réduire le périmètre.")}
                else:
                    dessins[ch["vue"]] = {"t": "figure", "titre": toile.titre, "l": toile.l, "h": toile.h,
                                          "prims": toile.prims}
            blocs.append(dessins[ch["vue"]])
        elif t == "sources":
            blocs.append(_tableau(t, ch, lambda: _l_sources(v, lg, ch, ctx.get("connecteurs", {})), lg, budget))
            avert = _avertissements(base, v)
            if avert:
                blocs.append({"t": "sous_titre", "texte": _t("avertissements", lg)})
                blocs.append({"t": "liste", "elements": [traduire(x, lg) for x in avert]})
        elif t == "conteneurs":
            blocs.append(_tableau(t, ch, lambda: _l_vm(v, lg, ch, "conteneur"), lg, budget))
        elif t == "changements":
            blocs.append({"t": "note", "texte": _t("fenetre", lg, j=ch.get("jours", 30))})
            blocs.append(_tableau(t, ch, lambda: _l_changements(base, v, lg, ch, maintenant), lg, budget))
        elif t == "annexe":
            blocs += [{"t": "para", "texte": _t("annexe_date", lg, date=_date(maintenant, lg),
                                                v=ctx.get("kompendo", ""), n=len(v.objets), c=len(v.cibles))},
                      {"t": "para", "texte": _t("annexe_methode", lg)},
                      {"t": "para", "texte": _t("annexe_mesures", lg)}, {"t": "empreinte"}]
        else:
            blocs.append(_tableau(t, ch, lambda: LIGNES[t](v, lg, ch), lg, budget))
        chapitres.append({"id": ch["id"], "type": t, "titre": titre, "volatil": t in M.VOLATILS, "blocs": blocs})
    pied = remplacer(M.texte(m["options"].get("pied_de_page"), lg), variables)
    return {"format": FORMAT, "version": 1, "langue": lg,
            "meta": {"dossier": ctx.get("dossier", ""), "modele": m["nom"], "organisation": garde["organisation"],
                     "auteur": garde["auteur"], "date": _date(maintenant, lg), "horodatage": maintenant,
                     "kompendo": ctx.get("kompendo", ""), "objets": len(v.objets), "cibles": len(v.cibles)},
            "garde": garde, "options": {"table_des_matieres": m["options"]["table_des_matieres"],
                                        "numeroter": m["options"]["numeroter"]},
            "pied": pied, "chapitres": chapitres}


def _avertissements(base: Base, v: Vue) -> list[str]:
    r = []
    for c in v.cibles.values():
        col = base.un("SELECT avertissements FROM collectes WHERE cible_id=? AND etat='ok' ORDER BY id DESC LIMIT 1",
                      (c["id"],))
        for a in (dj(col["avertissements"], []) if col else [])[:10]:
            if isinstance(a, str):
                r.append(f"{c['nom']} : {a[:300]}")
    return r[:200]


def stable(doc: dict) -> dict:
    """Partie du contenu qui compte pour l'empreinte et les différences : sans date, sans chapitres volatils, sans
    les cellules des colonnes « mesure »."""
    chs = []
    for ch in doc.get("chapitres", []):
        if ch.get("volatil"):
            continue
        blocs = []
        for b in ch["blocs"]:
            if b.get("t") == "tableau":
                garde = [i for i, c in enumerate(b["colonnes"]) if not c.get("mesure")]
                blocs.append({"t": "tableau", "colonnes": [b["colonnes"][i]["cle"] for i in garde],
                              "lignes": [[x["cle"]] + [x["cellules"][i] for i in garde] for x in b["lignes"]]})
            else:
                blocs.append(b)
        chs.append({"id": ch["id"], "titre": ch["titre"], "blocs": blocs})
    return {"garde": doc.get("garde"), "langue": doc.get("langue"), "chapitres": chs}


def empreinte(doc: dict) -> str:
    return hashlib.sha256(json.dumps(stable(doc), ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()
