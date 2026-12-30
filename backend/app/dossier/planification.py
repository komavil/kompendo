# SPDX-License-Identifier: AGPL-3.0-or-later
"""Planification de la régénération d'un dossier :

- `changement` (défaut) : après chaque collecte réussie d'une source du périmètre, le dossier est reconstruit ; une
  nouvelle version n'est créée que si son contenu a changé (empreinte) ;
- `quotidien` (heure), `hebdomadaire` (jour 1 = lundi … 7, heure), `mensuel` (jour 1 à 28, heure) : reconstruit à
  l'échéance ; nouvelle version si le contenu a changé, ou à chaque échéance si `toujours` est vrai (dossier daté
  pour un comité, un audit…) ;
- `manuel` : seulement sur demande (bouton « Générer »).

Heures en heure locale de l'appliance (TZ). `prochaine` rend l'échéance suivante strictement après l'instant donné."""
from __future__ import annotations

import datetime as dt

MODES = ("changement", "quotidien", "hebdomadaire", "mensuel", "manuel")
DEFAUT = {"mode": "changement", "heure": 6, "jour": 1, "toujours": False}


def valider(p) -> dict:
    if p is None:
        return dict(DEFAUT)
    if not isinstance(p, dict) or set(p) - set(DEFAUT):
        raise ValueError("planification : mode, heure, jour, toujours")
    r = dict(DEFAUT) | p
    if r["mode"] not in MODES:
        raise ValueError(f"planification : mode parmi {', '.join(MODES)}")
    for k, mini, maxi in (("heure", 0, 23), ("jour", 1, 28)):
        v = r[k]
        if not isinstance(v, int) or isinstance(v, bool) or not mini <= v <= maxi:
            raise ValueError(f"planification : {k} de {mini} à {maxi}")
    if r["mode"] == "hebdomadaire" and r["jour"] > 7:
        raise ValueError("planification : jour de la semaine de 1 (lundi) à 7 (dimanche)")
    if not isinstance(r["toujours"], bool):
        raise ValueError("planification : toujours = vrai ou faux")
    return r


def prochaine(p: dict, apres: float) -> float | None:
    """Prochaine échéance (horodatage) strictement après `apres` ; None pour les modes sans échéance."""
    p = valider(p)
    if p["mode"] in ("changement", "manuel"):
        return None
    t = dt.datetime.fromtimestamp(apres)
    base = t.replace(hour=p["heure"], minute=0, second=0, microsecond=0)
    if p["mode"] == "quotidien":
        c = base if base > t else base + dt.timedelta(days=1)
    elif p["mode"] == "hebdomadaire":
        decal = (p["jour"] - 1 - base.weekday()) % 7
        c = base + dt.timedelta(days=decal)
        if c <= t:
            c += dt.timedelta(days=7)
    else:
        c = base.replace(day=p["jour"])
        if c <= t:
            mois = c.month % 12 + 1
            c = c.replace(year=c.year + (c.month == 12), month=mois)
    return c.timestamp()
