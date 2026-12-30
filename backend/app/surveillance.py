# SPDX-License-Identifier: AGPL-3.0-or-later
"""Réglages de kompendo (section `settings` du fichier de configuration unique) et problèmes remontés à la page
Alertes du socle (e-mail à chaque nouveau problème, rapport du jour).

Les problèmes sont groupés (un pour les cibles en erreur, un pour les identités refusées…) : cent objets disparus
font une alerte, pas cent e-mails."""
from __future__ import annotations

from .db import Base, maintenant

REGLAGES_DEFAUT = {
    "intervalle_collecte_h": 6,          # collecte automatique de chaque cible active
    "delai_connexion_s": 15,             # délai des connexions aux équipements
    "macs_max_port": 3,                  # au-delà, un port de switch est un lien montant : pas de « MAC vue sur »
    "conservation_jours": 400,           # historique des changements et des collectes
    "oubli_disparus_jours": 90,          # un objet disparu depuis plus longtemps est oublié (historique gardé)
    "quota_cible_mio": 1024,             # volume gardé par cible (objets et historique) ; au-delà, collecte refusée
    "alerte_disparitions": 10,           # alerte si une collecte voit disparaître au moins ce nombre d'objets
    "alerte_cible_muette_h": 48,         # alerte si une cible active n'a pas été collectée depuis ce délai
}

SCHEMA_REGLAGES = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "intervalle_collecte_h": {"type": "integer", "minimum": 1, "maximum": 720},
        "delai_connexion_s": {"type": "integer", "minimum": 2, "maximum": 120},
        "macs_max_port": {"type": "integer", "minimum": 1, "maximum": 64},
        "conservation_jours": {"type": "integer", "minimum": 30, "maximum": 3650},
        "oubli_disparus_jours": {"type": "integer", "minimum": 1, "maximum": 3650},
        "quota_cible_mio": {"type": "integer", "minimum": 16, "maximum": 1048576},
        "alerte_disparitions": {"type": "integer", "minimum": 1, "maximum": 100000},
        "alerte_cible_muette_h": {"type": "integer", "minimum": 1, "maximum": 8760},
    },
}

TITRES = {
    "cibles_erreur": ("{n} cible(s) non collectée(s) : {liste}", "{n} target(s) could not be collected: {liste}"),
    "identite": ("{n} cible(s) présentent un certificat, une clé d'hôte ou un moteur SNMP non approuvés (connexion "
                 "refusée) : {liste}",
                 "{n} target(s) present an unapproved certificate, host key or SNMP engine (connection refused): "
                 "{liste}"),
    "muettes": ("{n} cible(s) sans collecte réussie depuis plus de {h} h : {liste}",
                "{n} target(s) without a successful collection for more than {h} h: {liste}"),
    "disparitions": ("{n} objet(s) disparu(s) en une collecte : {liste}",
                     "{n} object(s) disappeared in a single collection: {liste}"),
}

IDENTITE = ("empreinte_differente", "cle_hote_differente", "moteur_different")


def valider_reglages(d: dict) -> dict:
    """Contrôle côté serveur (types et bornes du schéma) ; ValueError avec un message lisible."""
    if not isinstance(d, dict):
        raise ValueError("réglages : objet attendu")
    r = dict(REGLAGES_DEFAUT)
    for k, v in d.items():
        if k not in REGLAGES_DEFAUT:
            raise ValueError(f"réglage inconnu : {k}")
        p = SCHEMA_REGLAGES["properties"][k]
        if not isinstance(v, int) or isinstance(v, bool) or not p["minimum"] <= v <= p["maximum"]:
            raise ValueError(f"{k} : entier de {p['minimum']} à {p['maximum']}")
        r[k] = v
    return r


def _liste(noms: list[str], n: int = 5) -> str:
    return ", ".join(noms[:n]) + (f" (+{len(noms) - n})" if len(noms) > n else "")


def problemes(base: Base, reglages: dict) -> list[dict]:
    p = []
    t = maintenant()
    err = base.lire("SELECT nom, erreur_cle FROM cibles WHERE actif=1 AND etat='erreur' ORDER BY nom")
    ident = [c["nom"] for c in err if (c["erreur_cle"] or "").endswith(IDENTITE)]
    autres = [c["nom"] for c in err if c["nom"] not in ident]
    if ident:
        p.append({"cle": "identite", "niveau": "danger", "code": "identite",
                  "params": {"n": len(ident), "liste": _liste(ident)}})
    if autres:
        p.append({"cle": "cibles_erreur", "niveau": "warn", "code": "cibles_erreur",
                  "params": {"n": len(autres), "liste": _liste(autres)}})
    h = reglages.get("alerte_cible_muette_h", 48)
    muettes = [c["nom"] for c in base.lire(
        "SELECT nom FROM cibles WHERE actif=1 AND type<>'import' AND cree<? AND "
        "(derniere_collecte IS NULL OR derniere_collecte<?) ORDER BY nom", (t - h * 3600, t - h * 3600))]
    if muettes:
        p.append({"cle": "muettes", "niveau": "warn", "code": "muettes",
                  "params": {"n": len(muettes), "h": h, "liste": _liste(muettes)}})
    seuil = reglages.get("alerte_disparitions", 10)
    gros = []
    for c in base.lire("SELECT c.id, k.nom FROM collectes c JOIN cibles k ON k.id=c.cible_id WHERE c.etat='ok' AND "
                       "c.fin>? AND c.id IN (SELECT max(id) FROM collectes WHERE etat='ok' GROUP BY cible_id)",
                       (t - 7 * 86400,)):
        n = base.un("SELECT count(*) AS n FROM changements WHERE collecte_id=? AND nature='disparition'",
                    (c["id"],))["n"]
        if n >= seuil:
            gros.append((c["nom"], n))
    if gros:
        p.append({"cle": "disparitions", "niveau": "warn", "code": "disparitions",
                  "params": {"n": sum(n for _, n in gros), "liste": _liste([f"{c} ({n})" for c, n in gros])}})
    return p


def totaux(base: Base) -> dict:
    par_type = {r["type"]: r["n"] for r in base.lire(
        "SELECT type, count(*) AS n FROM objets WHERE present=1 GROUP BY type")}
    return {"objets": sum(par_type.values()), "par_type": par_type,
            "cables": base.un("SELECT count(*) AS n FROM liens WHERE type='cable' AND present=1")["n"],
            "cibles": base.un("SELECT count(*) AS n FROM cibles WHERE actif=1")["n"]}


def rapport(base: Base, reglages: dict, langue: str) -> tuple[str, str]:
    ps = problemes(base, reglages)
    tot = totaux(base)
    jour = maintenant() - 86400
    ch = base.un("SELECT count(*) AS n FROM changements WHERE date>?", (jour,))["n"]
    if langue == "en":
        titre = (f"kompendo — daily report: {tot['objets']} object(s), {ch} change(s) in 24 h, "
                 f"{len(ps)} problem(s)")
        lignes = [TITRES[p["code"]][1].format(**p["params"]) for p in ps] or ["Nothing to report."]
    else:
        titre = (f"kompendo — rapport du jour : {tot['objets']} objet(s), {ch} changement(s) en 24 h, "
                 f"{len(ps)} problème(s)")
        lignes = [TITRES[p["code"]][0].format(**p["params"]) for p in ps] or ["Rien à signaler."]
    return titre, "\n".join(f"- {x}" for x in lignes) + "\n"
