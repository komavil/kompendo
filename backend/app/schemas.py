# SPDX-License-Identifier: AGPL-3.0-or-later
"""Schémas générés depuis l'inventaire (SVG autonomes, sans script) : réseau (switchs et équipements reliés par les
câbles découverts), physique (façade des switchs, ports occupés, câblage, serveurs et leurs contrôleurs), virtuel
(clusters, hôtes, VM, stockages), VLAN (matrice VLAN × équipement) et voisinage d'un objet.

Lisibilité (règle commune des applis) : texte de 12 px au moins (14 px pour les noms), jamais de gris sur fond
sombre : couleurs prises dans la charte commune (variables CSS de ksocle, avec une valeur de repli par thème pour
un fichier téléchargé seul), contraste AA. Mise en page déterministe (même inventaire = même schéma), noms trop
longs coupés avec « … » et donnés en entier dans une bulle (<title>).

Tout texte venu des équipements est échappé (xml.sax.saxutils.escape) : un nom d'objet ne peut pas injecter de
balise ni de script dans le SVG ; les caractères interdits en XML 1.0 sont remplacés par U+FFFD, et un attribut d'un
type inattendu (entier au lieu d'un texte…) est ignoré : rien ne fait tomber le schéma de tout le parc."""
from __future__ import annotations

import re
from xml.sax.saxutils import escape

from .connecteurs import TYPES_LIENS, TYPES_OBJETS
from .db import Base, dj
from .inventaire import port_canonique
from .textes import traduire

THEMES = {
    "sombre": {"surface": "#21333b", "surface-2": "#1c2c34", "surface-3": "#2a3f4b", "line": "#485764",
               "text": "#e9ecef", "text-2": "#c1cdd4", "cyan": "#4aaed9", "ok": "#7cc142", "ok-bg": "#2b4126",
               "warn": "#f0a03c", "danger": "#f77b65", "g0": "#f26ee0", "g4": "#f2c14e", "violet": "#a58cf0"},
    "clair": {"surface": "#ffffff", "surface-2": "#f6f8fa", "surface-3": "#e8eef2", "line": "#8a99a5",
              "text": "#14212b", "text-2": "#33434f", "cyan": "#0b6aa2", "ok": "#3b7d16", "ok-bg": "#e3efdc",
              "warn": "#9a5800", "danger": "#b8321c", "g0": "#a3178f", "g4": "#8a6100", "violet": "#6a4bc4"},
}
VUES = ("reseau", "physique", "virtuel", "vlans", "voisinage")
TEXTES = {
    "reseau": ("Schéma réseau — câbles découverts (LLDP / CDP), adresses MAC vues, câbles déclarés",
               "Network diagram — discovered cables (LLDP / CDP), seen MAC addresses, declared cables"),
    "physique": ("Schéma physique — façade des switchs et câblage", "Physical diagram — switch front panels and cabling"),
    "virtuel": ("Schéma virtuel — clusters, hôtes, VM et stockages", "Virtual diagram — clusters, hosts, VMs and storage"),
    "vlans": ("VLAN par équipement", "VLANs per device"),
    "voisinage": ("Liens de l'objet", "Object links"),
    "vide": ("Rien à dessiner pour l'instant : lancer une collecte, ou déclarer des câbles.",
             "Nothing to draw yet: run a collection, or declare cables."),
    "sans_cable": ("{n} équipement(s) sans câble découvert (non dessinés) : {liste}",
                   "{n} device(s) without a discovered cable (not drawn): {liste}"),
    "un_seul_cote": ("annoncé d'un seul côté", "reported from one side only"),
    "legende_reseau": ("Trait plein : câble (LLDP / CDP) · Pointillé : adresse MAC vue sur le port · Violet : câble "
                       "déclaré", "Solid: cable (LLDP / CDP) · Dashed: MAC address seen on the port · Purple: "
                       "declared cable"),
    "ports_occupes": ("{n} port(s) câblé(s) sur {t}", "{n} of {t} port(s) cabled"),
    "vm": ("{n} VM", "{n} VM(s)"),
    "hors_cluster": ("Hôtes hors cluster", "Standalone hosts"),
    "tronque": ("… {n} de plus", "… {n} more"),
    "legende_vlans": ("● non étiqueté (natif)   ○ étiqueté", "● untagged (native)   ○ tagged"),
    "aucun_vlan": ("Aucun VLAN relevé.", "No VLAN found."),
    "controleurs": ("Serveurs, hôtes et contrôleurs de gestion", "Servers, hosts and management controllers"),
    "entrants": ("Vers cet objet", "Towards this object"),
    "sortants": ("Depuis cet objet", "From this object"),
}
FORMES = {"switch": "cyan", "hote": "ok", "serveur": "g4", "baie": "violet", "bmc": "warn", "vm": "cyan",
          "cluster": "ok", "datastore": "violet"}


def _t(cle: str, langue: str, **k) -> str:
    fr, en = TEXTES[cle]
    return (en if langue == "en" else fr).format(**k)


# Caractères interdits en XML 1.0 (contrôles sauf tabulation / retours, substituts isolés, U+FFFE / U+FFFF) : un seul
# venu d'un attribut d'équipement rendrait le SVG mal formé, refusé par le navigateur (revue 0.0.1 KL-ATK-03).
_INTERDITS_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _e(s) -> str:
    return escape(_INTERDITS_XML.sub("\ufffd", str(s if s is not None else "")), {'"': "&quot;"})


def _txt(v) -> str:
    """Attribut lu comme texte (un entier ou une liste venus d'un équipement hostile ne font pas tomber le schéma de
    tout le parc : revue 0.0.1 KL-ATK-02)."""
    return v if isinstance(v, str) else ""


def _lst(v) -> list:
    return v if isinstance(v, list) else []


def _coupe(s: str, n: int) -> str:
    s = str(s or "")
    return s if len(s) <= n else s[:n - 1] + "…"


def libelle_type(t: str, langue: str) -> str:
    fr, en = TYPES_OBJETS.get(t, (t, t))
    return en if langue == "en" else fr


class Toile:
    """Petit constructeur de SVG : éléments ajoutés dans l'ordre, taille finale calculée à la fin."""

    def __init__(self, theme: str, titre: str):
        self.p = THEMES.get(theme, THEMES["sombre"])
        self.el: list[str] = []
        # mêmes éléments en primitives (dossier Word / PDF : dossier.figures les redessine en PNG et en vectoriel)
        self.prims: list[list] = []
        self.l, self.h = 400, 120
        self.titre = titre

    def v(self, nom: str) -> str:
        return f"var(--{'ico-violet' if nom == 'violet' else nom}, {self.p[nom]})"

    def etendre(self, x, y):
        self.l, self.h = max(self.l, int(x) + 24), max(self.h, int(y) + 24)

    def texte(self, x, y, s, classe="t", ancre="start", titre=None, poids=None):
        t = f"<title>{_e(titre)}</title>" if titre else ""
        w = f' font-weight="{poids}"' if poids else ""
        self.el.append(f'<text class="{classe}" x="{x:.0f}" y="{y:.0f}" text-anchor="{ancre}"{w}>{t}{_e(s)}</text>')
        self.prims.append(["texte", round(x), round(y), str(s if s is not None else ""), classe, ancre, poids or ""])

    def rect(self, x, y, w, h, classe="n", rx=4, titre=None, style=""):
        t = f"<title>{_e(titre)}</title>" if titre else ""
        st = f' style="{style}"' if style else ""
        self.el.append(f'<rect class="{classe}" x="{x:.0f}" y="{y:.0f}" width="{w:.0f}" height="{h:.0f}" rx="{rx}"{st}>'
                       f"{t}</rect>")
        self.prims.append(["rect", round(x), round(y), round(w), round(h), classe, rx])
        self.etendre(x + w, y + h)

    def ligne(self, x1, y1, x2, y2, classe="l-cable", titre=None):
        t = f"<title>{_e(titre)}</title>" if titre else ""
        self.el.append(f'<path class="{classe}" d="M{x1:.0f} {y1:.0f} C{x1:.0f} {(y1 + y2) / 2:.0f} {x2:.0f} '
                       f'{(y1 + y2) / 2:.0f} {x2:.0f} {y2:.0f}" fill="none">{t}</path>')
        self.prims.append(["ligne", round(x1), round(y1), round(x2), round(y2), classe])

    def svg(self) -> str:
        v = self.v
        style = (f".fond{{fill:{v('surface')}}} .n{{fill:{v('surface-2')};stroke:{v('line')};stroke-width:1.5}} "
                 f".t{{fill:{v('text')};font-size:14px}} .t2{{fill:{v('text-2')};font-size:12px}} "
                 f".titre{{fill:{v('text')};font-size:16px;font-weight:600}} "
                 f".l-cable{{stroke:{v('cyan')};stroke-width:2}} .l-mac{{stroke:{v('warn')};stroke-width:2;"
                 f"stroke-dasharray:6 4}} .l-manuel{{stroke:{v('violet')};stroke-width:2.5}} "
                 f".l-lien{{stroke:{v('line')};stroke-width:1.5}} "
                 f".p-up{{fill:{v('ok-bg')};stroke:{v('ok')};stroke-width:1.5}} "
                 f".p-down{{fill:{v('surface-3')};stroke:{v('line')};stroke-width:1}} "
                 f".p-cable{{fill:{v('ok-bg')};stroke:{v('cyan')};stroke-width:2.5}} "
                 f".etq{{fill:{v('surface')};stroke:none}} "
                 + " ".join(f".k-{k}{{stroke:{v(c)};stroke-width:2}}" for k, c in FORMES.items())
                 + f" .barre{{fill:{v('surface-3')}}} .barre-ok{{fill:{v('ok')}}} .barre-warn{{fill:{v('warn')}}} "
                 f".barre-danger{{fill:{v('danger')}}}")
        return ('<svg xmlns="http://www.w3.org/2000/svg" role="img" '
                f'viewBox="0 0 {self.l} {self.h}" width="{self.l}" height="{self.h}" '
                'font-family="Inter, \'Segoe UI\', Roboto, \'Helvetica Neue\', Arial, sans-serif">'
                f"<title>{_e(self.titre)}</title><style>{style}</style>"
                f'<rect class="fond" x="0" y="0" width="{self.l}" height="{self.h}"/>' + "".join(self.el) + "</svg>")


# ---------------------------------------------------------------------------------------------- données
class Graphe:
    def __init__(self, base: Base, cibles: "set[int] | None" = None):
        """`cibles` : périmètre d'un dossier (objets de ces cibles seulement) ; None = tout l'inventaire."""
        self.objets = {r["id"]: r | {"a": dj(r["attributs"], {}), "m": dj(r["mesures"], {})} for r in base.lire(
            "SELECT id, cible_id, type, nom, attributs, mesures FROM objets WHERE present=1")
            if cibles is None or r["cible_id"] in cibles}
        self.liens = [r | {"a": dj(r["attributs"], {})} for r in base.lire(
            "SELECT id, source_id, type, dest_id, origine, attributs FROM liens WHERE present=1")
            if r["source_id"] in self.objets and r["dest_id"] in self.objets]
        self.parent: dict[int, int] = {}
        self.hote_de: dict[int, int] = {}
        self.cluster_de: dict[int, int] = {}
        for li in self.liens:
            if li["type"] == "interface_de":
                self.parent[li["source_id"]] = li["dest_id"]
            elif li["type"] == "heberge_par":
                self.hote_de[li["source_id"]] = li["dest_id"]
            elif li["type"] == "membre_de" and self.objets[li["dest_id"]]["type"] == "cluster":
                self.cluster_de[li["source_id"]] = li["dest_id"]

    def equipement(self, oid: int) -> int:
        o = self.objets[oid]
        if o["type"] in ("interface", "port_switch"):
            return self.parent.get(oid, oid)
        if o["type"] in ("vm", "conteneur"):
            return self.hote_de.get(oid, oid)
        return oid


def _boite(t: Toile, x, y, o, langue, w=210, h=58):
    t.rect(x, y, w, h, f"n k-{o['type']}" if o["type"] in FORMES else "n", titre=o["nom"])
    t.texte(x + 10, y + 23, _coupe(o["nom"], 24), "t", titre=o["nom"], poids="600")
    sous = " · ".join(x for x in (libelle_type(o["type"], langue), _txt(o["a"].get("modele"))) if x)
    t.texte(x + 10, y + 43, _coupe(sous, 30), "t2", titre=sous)


def vue_reseau(g: Graphe, t: Toile, langue: str) -> None:
    """Switchs en colonne à gauche, équipements reliés en colonne à droite (groupés par switch de rattachement) :
    chaque câble finit à la hauteur de son équipement, son étiquette (ports des deux bouts) ne chevauche aucune
    autre."""
    aretes: dict[tuple[int, int], list] = {}
    un_cote: set[tuple[str, str]] = set()
    for li in g.liens:
        if li["type"] not in ("cable", "mac_vue_sur"):
            continue
        a, b = g.equipement(li["source_id"]), g.equipement(li["dest_id"])
        if a == b:
            continue
        k = tuple(sorted((a, b)))
        nature = "manuel" if li["origine"] == "manuel" else ("mac" if li["type"] == "mac_vue_sur" else "cable")
        pa, pb = g.objets[li["source_id"]]["nom"], g.objets[li["dest_id"]]["nom"]
        if nature == "cable" and len(li["a"].get("vu_par") or []) == 1:      # KL-ATK-05 : annonce à vérifier
            un_cote.add((g.objets[li["source_id"]]["nom"], g.objets[li["dest_id"]]["nom"]))
        if k[0] != a:
            pa, pb = pb, pa
        aretes.setdefault(k, []).append((nature, pa, pb))
    noeuds = {x for k in aretes for x in k}
    t.texte(24, 34, _t("reseau", langue), "titre")
    t.texte(24, 56, _t("legende_reseau", langue), "t2")
    if not noeuds:
        t.texte(24, 96, _t("vide", langue), "t")
        return
    est_sw = {n: g.objets[n]["type"] == "switch" for n in noeuds}
    switches = sorted((n for n in noeuds if est_sw[n]), key=lambda n: g.objets[n]["nom"].lower())
    rang_sw = {n: i for i, n in enumerate(switches)}

    rang_min: dict[int, int] = {}                       # calculé une fois (pas une boucle sur les arêtes par nœud)
    for k in aretes:
        for n, x in (k, k[::-1]):
            if x in rang_sw:
                rang_min[n] = min(rang_min.get(n, len(switches)), rang_sw[x])

    def rattachement(n):
        return rang_min.get(n, len(switches))
    autres = sorted((n for n in noeuds if not est_sw[n]),
                    key=lambda n: (rattachement(n), g.objets.get(g.cluster_de.get(n, -1), {}).get("nom", "~"),
                                   g.objets[n]["nom"].lower()))
    w, h, pas = 210, 58, 78
    x_sw, x_eq = 24, 24 + w + 320
    pos = {}
    haut_eq = len(autres) * pas
    haut_sw = max(1, len(switches)) * 150
    y0 = 90 + max(0, (haut_eq - haut_sw) // 2)
    for i, n in enumerate(switches):
        pos[n] = (x_sw, y0 + i * 150)
    for i, n in enumerate(autres):
        pos[n] = (x_eq, 90 + i * pas)

    def court(p):
        c = port_canonique(p)
        return c if any(ch.isdigit() for ch in c) else p

    def etiquette(ports):
        if len(ports) == 1:
            return f"{court(ports[0][1])} ↔ {court(ports[0][2])}"
        return f"{len(ports)} liens" if langue != "en" else f"{len(ports)} links"
    for (a, b), ports in sorted(aretes.items()):
        nature = "manuel" if any(p[0] == "manuel" for p in ports) else (
            "cable" if any(p[0] == "cable" for p in ports) else "mac")
        detail = "\n".join(f"{g.objets[a]['nom']} {pa} ↔ {g.objets[b]['nom']} {pb}"
                           + (f" ({_t('un_seul_cote', langue)})" if {(pa, pb), (pb, pa)} & un_cote else "")
                           for _n, pa, pb in sorted(ports))
        (_xa, ya), (_xb, yb) = pos[a], pos[b]
        etq = _coupe(etiquette(ports), 36)
        if est_sw[a] and est_sw[b]:                         # switch ↔ switch : à gauche de la colonne des switchs
            y1, y2 = min(ya, yb) + h, max(ya, yb)
            t.el.append(f'<path class="l-{nature}" d="M{x_sw + 30} {y1} L{x_sw + 30} {y2}" fill="none">'
                        f"<title>{_e(detail)}</title></path>")
            t.texte(x_sw + 40, (y1 + y2) / 2 + 5, etq, "t2", titre=detail)
            continue
        sw, eq = (a, b) if est_sw[a] or not est_sw[b] and pos[a][0] < pos[b][0] else (b, a)
        (xs, ys), (xe, ye) = pos[sw], pos[eq]
        if xs == xe:                                        # deux équipements sans switch (câble déclaré)
            t.ligne(xs + w, ys + h / 2, xe + w, ye + h / 2, f"l-{nature}", titre=detail)
            continue
        x1, y1, x2, y2 = xs + w, ys + h / 2, xe, ye + h / 2
        xm = (x1 + x2) / 2
        t.el.append(f'<path class="l-{nature}" d="M{x1:.0f} {y1:.0f} C{xm:.0f} {y1:.0f} {xm:.0f} {y2:.0f} '
                    f'{x2:.0f} {y2:.0f}" fill="none"><title>{_e(detail)}</title></path>')
        lg = len(etq) * 7.2 + 10
        t.rect(x2 - 12 - lg, y2 - 25, lg, 20, "etq", rx=3)
        t.texte(x2 - 17, y2 - 10, etq, "t2", "end", titre=detail)
    for n, (x, y_) in pos.items():
        _boite(t, x, y_, g.objets[n], langue, w, h)
    seuls = sorted(o["nom"] for o in g.objets.values() if o["type"] in ("switch", "hote", "serveur", "baie")
                   and o["id"] not in noeuds)
    if seuls:
        y = t.h + 4
        t.texte(24, y, _coupe(_t("sans_cable", langue, n=len(seuls), liste=", ".join(seuls[:8]) +
                                 (" …" if len(seuls) > 8 else "")), 160), "t2")
        t.etendre(24 + 7 * min(160, len(seuls) * 12 + 60), y)


def vue_physique(g: Graphe, t: Toile, langue: str) -> None:
    t.texte(24, 34, _t("physique", langue), "titre")
    cables = {}
    for li in g.liens:
        if li["type"] == "cable":
            cables.setdefault(li["source_id"], []).append((li["dest_id"], li))
            cables.setdefault(li["dest_id"], []).append((li["source_id"], li))
    macs_vues: dict[int, list[int]] = {}
    for li in g.liens:
        if li["type"] == "mac_vue_sur":
            macs_vues.setdefault(li["dest_id"], []).append(li["source_id"])
    ports_de: dict[int, list[int]] = {}
    for p, e in g.parent.items():
        if g.objets[p]["type"] == "port_switch":
            ports_de.setdefault(e, []).append(p)
    y = 64
    switches = sorted((o for o in g.objets.values() if o["type"] == "switch"), key=lambda o: o["nom"].lower())
    if not switches:
        t.texte(24, y + 30, _t("vide", langue), "t")
    for sw in switches:
        ports = sorted(ports_de.get(sw["id"], []), key=lambda p: _cle_port(g.objets[p]["nom"]))
        occupes = [p for p in ports if p in cables]
        t.texte(24, y + 20, sw["nom"], "t", poids="600")
        t.texte(24, y + 40, _t("ports_occupes", langue, n=len(occupes), t=len(ports)) +
                (f" · {_txt(sw['a'].get('modele'))}" if _txt(sw["a"].get("modele")) else ""), "t2")
        y += 52
        par_rangee, pw, ph, gap = 24, 34, 30, 6
        rangs = max(1, (len(ports) - 1) // par_rangee + 1) if ports else 1
        t.rect(24, y, 24 + min(len(ports), par_rangee) * (pw + gap), 16 + rangs * (ph + 26), "n k-switch", rx=6)
        for i, p in enumerate(ports):
            r, c = divmod(i, par_rangee)
            x0, y0 = 36 + c * (pw + gap), y + 12 + r * (ph + 26)
            o = g.objets[p]
            etat = _txt(o["m"].get("etat_lien")).lower()
            classe = "p-cable" if p in cables else ("p-up" if etat in ("up", "haut", "connected", "connecte")
                                                    or p in macs_vues else "p-down")
            vis = " · ".join([f"{g.objets[x]['nom']} ({g.objets[g.equipement(x)]['nom']})" for x, _l in cables.get(p, [])]
                             + [f"MAC : {g.objets[g.equipement(x)]['nom']}" for x in macs_vues.get(p, [])])
            t.rect(x0, y0, pw, ph, classe, rx=3, titre=f"{o['nom']}" + (f" → {vis}" if vis else ""))
            t.texte(x0 + pw / 2, y0 + ph + 16, _coupe(_numero(o["nom"]), 5), "t2", "middle", titre=o["nom"])
        y += 16 + rangs * (ph + 26) + 18
        for p in occupes:
            for x, li in cables[p]:
                e = g.objets[g.equipement(x)]
                proto = "/".join(x for x in _lst(li["a"].get("protocoles")) if isinstance(x, str)) or ("déclaré" if langue != "en" else "declared") \
                    if li["origine"] == "manuel" or li["a"].get("protocoles") else ""
                t.texte(40, y, f"{g.objets[p]['nom']}  →  {e['nom']} · {g.objets[x]['nom']}"
                        + (f"  ({proto})" if proto else ""), "t2")
                t.etendre(700, y)
                y += 20
        for p in ports:
            if p in cables:
                continue
            for x in macs_vues.get(p, []):
                vue = "adresse MAC vue" if langue != "en" else "MAC address seen"
                t.texte(40, y, f"{g.objets[p]['nom']}  ⇢  {g.objets[g.equipement(x)]['nom']}  ({vue})", "t2")
                t.etendre(700, y)
                y += 20
        y += 28
    # serveurs / hôtes / contrôleurs
    paires = []
    for li in g.liens:
        if li["type"] in ("meme_materiel", "gere"):
            paires.append(li)
    if paires:
        t.texte(24, y + 10, _t("controleurs", langue), "t", poids="600")
        y += 30
        groupes: dict[int, set[int]] = {}
        for li in paires:
            srv = li["source_id"] if g.objets[li["source_id"]]["type"] == "serveur" else li["dest_id"]
            autre = li["dest_id"] if srv == li["source_id"] else li["source_id"]
            groupes.setdefault(srv, set()).add(autre)
        for srv, autres in sorted(groupes.items(), key=lambda kv: g.objets[kv[0]]["nom"].lower()):
            x = 24
            _boite(t, x, y, g.objets[srv], langue)
            for k, a in enumerate(sorted(autres, key=lambda i: g.objets[i]["type"])):
                xa = 24 + (k + 1) * 260
                t.ligne(xa - 50, y + 29, xa, y + 29, "l-lien")
                _boite(t, xa, y, g.objets[a], langue)
            y += 80


def _numero(nom: str) -> str:
    c = port_canonique(nom)
    return c.split("/")[-1] if "/" in c else "".join(ch for ch in c if ch.isdigit())[-4:] or c[:4]


def _cle_port(nom: str):
    import re
    c = port_canonique(nom)
    return (re.sub(r"[\d/.:]+$", "", c), [int(x) for x in re.findall(r"\d+", c)])


def vue_virtuel(g: Graphe, t: Toile, langue: str) -> None:
    t.texte(24, 34, _t("virtuel", langue), "titre")
    clusters = sorted((o for o in g.objets.values() if o["type"] == "cluster"), key=lambda o: o["nom"].lower())
    hotes_de: dict[int, list[int]] = {}
    for h, c in g.cluster_de.items():
        if g.objets[h]["type"] == "hote":
            hotes_de.setdefault(c, []).append(h)
    seuls = [o["id"] for o in g.objets.values() if o["type"] == "hote" and o["id"] not in g.cluster_de]
    vms_de: dict[int, list[int]] = {}
    for v, h in g.hote_de.items():
        vms_de.setdefault(h, []).append(v)
    ds_de: dict[int, set[int]] = {}
    for li in g.liens:
        if li["type"] == "monte":
            ds_de.setdefault(li["source_id"], set()).add(li["dest_id"])
    colonnes = [(c["id"], c["nom"], sorted(hotes_de.get(c["id"], []), key=lambda i: g.objets[i]["nom"].lower()))
                for c in clusters]
    if seuls:
        colonnes.append((None, _t("hors_cluster", langue), sorted(seuls, key=lambda i: g.objets[i]["nom"].lower())))
    if not colonnes:
        t.texte(24, 96, _t("vide", langue), "t")
        return
    x = 24
    for _cid, nom, hotes in colonnes:
        y = 64
        haut = 46 + sum(52 + 20 * min(len(vms_de.get(h, [])), 6) + (20 if len(vms_de.get(h, [])) > 6 else 0) + 14
                        for h in hotes)
        stock = sorted({d for h in hotes for d in ds_de.get(h, set())}, key=lambda i: g.objets[i]["nom"].lower())
        haut += 10 + 46 * len(stock[:12]) + 4
        t.rect(x, y, 300, haut, "n k-cluster", rx=8, titre=nom)
        t.texte(x + 14, y + 28, _coupe(nom, 30), "t", poids="600", titre=nom)
        y += 46
        for h in hotes:
            vms = sorted(vms_de.get(h, []), key=lambda i: g.objets[i]["nom"].lower())
            hh = 52 + 20 * min(len(vms), 6) + (20 if len(vms) > 6 else 0)
            t.rect(x + 12, y, 276, hh, "n k-hote", titre=g.objets[h]["nom"])
            t.texte(x + 24, y + 22, _coupe(g.objets[h]["nom"], 22), "t", titre=g.objets[h]["nom"])
            t.texte(x + 276, y + 22, _t("vm", langue, n=len(vms)), "t2", "end")
            for k, v in enumerate(vms[:6]):
                etat = traduire(g.objets[v]["m"].get("etat") or "", langue)
                t.texte(x + 32, y + 44 + 20 * k, _coupe(g.objets[v]["nom"], 30) + ("" if etat in ("", None) else
                                                                                   f"  · {etat}"), "t2",
                        titre=g.objets[v]["nom"])
            if len(vms) > 6:
                t.texte(x + 32, y + 44 + 120, _t("tronque", langue, n=len(vms) - 6), "t2")
            y += hh + 14
        y += 10
        for d in stock[:12]:
            o = g.objets[d]
            cap, libre = o["m"].get("capacite_octets"), o["m"].get("libre_octets")
            util = o["m"].get("utilise_octets")
            if util is None and isinstance(cap, (int, float)) and isinstance(libre, (int, float)):
                util = cap - libre
            t.texte(x + 14, y + 14, _coupe(o["nom"], 26), "t2", titre=o["nom"])
            if isinstance(cap, (int, float)) and cap > 0 and isinstance(util, (int, float)):
                r = max(0.0, min(1.0, util / cap))
                t.rect(x + 14, y + 22, 272, 10, "barre", rx=3)
                t.rect(x + 14, y + 22, max(2, 272 * r), 10, "barre-danger" if r > .9 else "barre-warn" if r > .8
                       else "barre-ok", rx=3, titre=f"{r * 100:.0f} %")
                t.texte(x + 286, y + 14, f"{r * 100:.0f} %", "t2", "end")
            y += 46
        x += 330


def _vlans_de(g: Graphe) -> dict[int, dict[int, str]]:
    """{équipement: {vlan: 'n' (non étiqueté) | 'e' (étiqueté)}}."""
    sortie: dict[int, dict[int, str]] = {}

    def poser(e, v, m):
        if isinstance(v, int) and 1 <= v <= 4094:
            d = sortie.setdefault(e, {})
            if d.get(v) != "n":
                d[v] = m
    for o in g.objets.values():
        a = o["a"]
        if o["type"] == "port_switch":
            e = g.equipement(o["id"])
            poser(e, a.get("vlan_natif"), "n")
            for v in _lst(a.get("vlans_etiquetes")):
                poser(e, v, "e")
        elif o["type"] == "interface" and a.get("vlan_id") is not None:
            poser(g.equipement(o["id"]), a.get("vlan_id"), "e")
    for li in g.liens:                                  # VLAN des VM → hôte qui les héberge
        o = g.objets[li["source_id"]]
        if li["type"] == "connecte_a" and o["type"] in ("vm", "conteneur") and o["id"] in g.hote_de:
            v = li["a"].get("vlan")
            if v is None:
                v = g.objets[li["dest_id"]]["a"].get("vlan")
            poser(g.hote_de[o["id"]], v, "e")
    for o in g.objets.values():
        if o["type"] in ("vm", "conteneur") and o["id"] in g.hote_de:
            for c in _lst(o["a"].get("cartes")):
                if isinstance(c, dict):
                    poser(g.hote_de[o["id"]], c.get("vlan"), "e")
    # commutateur virtuel → hôte qui le porte, calculé une fois (une boucle imbriquée sur les liens était
    # quadratique : 20 000 réseaux d'un fichier importé bloquaient la vue des minutes, revue 0.0.1 KL-ATK-04)
    hote_du: dict[int, int] = {}
    for x in g.liens:
        if x["type"] == "porte" and g.objets[x["dest_id"]]["type"] == "hote":
            hote_du[x["source_id"]] = x["dest_id"]
    for li in g.liens:
        o = g.objets[li["source_id"]]
        if o["type"] == "reseau" and li["type"] == "porte":
            v = li["a"].get("vlan")
            h = g.objets[li["dest_id"]]
            e = hote_du.get(h["id"], g.parent.get(h["id"], h["id"]))
            if g.objets[e]["type"] == "hote":
                poser(e, v, "e")
    return sortie


def vue_vlans(g: Graphe, t: Toile, langue: str) -> None:
    t.texte(24, 34, _t("vlans", langue), "titre")
    t.texte(24, 56, _t("legende_vlans", langue), "t2")
    m = _vlans_de(g)
    vlans = sorted({v for d in m.values() for v in d})[:80]
    equip = sorted(m, key=lambda e: (g.objets[e]["type"] != "switch", g.objets[e]["nom"].lower()))[:60]
    if not vlans:
        t.texte(24, 96, _t("aucun_vlan", langue), "t")
        return
    x0, y0, cw, rh = 230, 110, 46, 26
    noms = {}
    for v in g.objets.values():
        if v["type"] == "vlan" and isinstance(v["a"].get("vlan_id"), int) and v["a"].get("nom_vlan"):
            noms.setdefault(v["a"]["vlan_id"], v["a"]["nom_vlan"])
    for j, v in enumerate(vlans):
        t.texte(x0 + j * cw + cw / 2, y0 - 22, str(v), "t2", "middle", titre=noms.get(v, str(v)))
    for i, e in enumerate(equip):
        y = y0 + i * rh
        if i % 2 == 0:
            t.rect(20, y - 17, x0 + len(vlans) * cw - 10, rh, "barre", rx=2)
        t.texte(28, y, _coupe(g.objets[e]["nom"], 24), "t", titre=g.objets[e]["nom"])
        for j, v in enumerate(vlans):
            marque = m[e].get(v)
            if marque:
                t.texte(x0 + j * cw + cw / 2, y, "●" if marque == "n" else "○", "t", "middle",
                        titre=f"{g.objets[e]['nom']} — VLAN {v}")
    t.etendre(x0 + len(vlans) * cw, y0 + len(equip) * rh)


def vue_voisinage(g: Graphe, t: Toile, langue: str, oid: int) -> None:
    o = g.objets.get(oid)
    t.texte(24, 34, _t("voisinage", langue) + (f" — {o['nom']}" if o else ""), "titre")
    if o is None:
        t.texte(24, 96, _t("vide", langue), "t")
        return
    entrants = [li for li in g.liens if li["dest_id"] == oid][:40]
    sortants = [li for li in g.liens if li["source_id"] == oid][:40]
    n = max(len(entrants), len(sortants), 1)
    cy = 90 + (n * 74) / 2 - 29
    _boite(t, 420, cy, o, langue)
    t.texte(24, 70, _t("entrants", langue), "t2")
    t.texte(760, 70, _t("sortants", langue), "t2")
    for col, liste_, cote in ((24, entrants, "source_id"), (760, sortants, "dest_id")):
        for k, li in enumerate(liste_):
            y = 90 + k * 74
            autre = g.objets[li[cote]]
            fr, en = TYPES_LIENS.get(li["type"], (li["type"], li["type"]))
            classe = "l-manuel" if li["origine"] == "manuel" else ("l-mac" if li["type"] == "mac_vue_sur" else
                                                                  "l-cable" if li["type"] == "cable" else "l-lien")
            if col < 420:
                t.ligne(col + 210, y + 29, 420, cy + 29, classe, titre=en if langue == "en" else fr)
            else:
                t.ligne(630, cy + 29, col, y + 29, classe, titre=en if langue == "en" else fr)
            _boite(t, col, y, autre, langue)
            t.texte(col + 210 if col < 420 else col, y - 6, en if langue == "en" else fr, "t2",
                    "end" if col < 420 else "start")


def generer(base: Base, vue: str, theme: str = "sombre", langue: str = "fr", objet: int | None = None) -> str:
    return dessiner(base, vue, theme, langue, objet).svg()


def dessiner(base: Base, vue: str, theme: str = "sombre", langue: str = "fr", objet: int | None = None,
             graphe: "Graphe | None" = None) -> Toile:
    """Toile d'une vue (SVG pour l'interface, primitives pour le dossier Word / PDF)."""
    if vue not in VUES:
        raise ValueError("vue inconnue")
    g = graphe or Graphe(base)
    t = Toile(theme if theme in THEMES else "sombre", _t(vue, langue))
    if vue == "reseau":
        vue_reseau(g, t, langue)
    elif vue == "physique":
        vue_physique(g, t, langue)
    elif vue == "virtuel":
        vue_virtuel(g, t, langue)
    elif vue == "vlans":
        vue_vlans(g, t, langue)
    else:
        vue_voisinage(g, t, langue, int(objet or 0))
    return t
