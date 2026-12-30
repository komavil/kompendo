# SPDX-License-Identifier: AGPL-3.0-or-later
"""Différences entre deux versions d'un dossier (contenus figés), chapitre par chapitre :

- chapitres ajoutés, retirés, renommés (même identifiant de chapitre) ;
- tableaux : lignes ajoutées, retirées, modifiées (même clé de ligne = même objet inventorié), avec l'ancienne et la
  nouvelle valeur de chaque cellule changée ; colonnes « mesure » ignorées sauf `mesures=True` ;
- textes (paragraphes, listes, sous-titres) : lignes retirées / ajoutées (différence de multiensembles, temps linéaire) ;
- schémas : modifié ou non (primitives comparées), avec le nombre d'éléments avant / après.

Le résultat (JSON) s'affiche dans l'interface et se rend aussi en Word / PDF (`rapport` → même forme qu'un contenu
de dossier, passée aux mêmes moteurs de rendu). Chapitres volatils (changements récents, annexe) : jamais comparés."""
from __future__ import annotations

import hashlib
import json

from . import contenu as _contenu
from .contenu import FORMAT

MAX_ELEMENTS = 5000          # lignes listées par chapitre (au-delà : compte seulement)

T = {
    "titre": ("Différences entre deux versions du dossier", "Differences between two document versions"),
    "sous": ("Version {a} ({da}) → version {b} ({db})", "Version {a} ({da}) → version {b} ({db})"),
    "resume": ("Résumé", "Summary"),
    "aucune": ("Aucune différence entre ces deux versions.", "No difference between these two versions."),
    "ch_ajoute": ("Chapitre ajouté", "Chapter added"), "ch_retire": ("Chapitre retiré", "Chapter removed"),
    "ch_renomme": ("Chapitre renommé : « {a} » → « {b} »", "Chapter renamed: “{a}” → “{b}”"),
    "ajouts": ("Lignes ajoutées", "Rows added"), "retraits": ("Lignes retirées", "Rows removed"),
    "modifs": ("Lignes modifiées", "Rows changed"), "textes": ("Texte modifié", "Text changed"),
    "schema": ("Schéma modifié : {a} → {b} élément(s).", "Diagram changed: {a} → {b} element(s)."),
    "col": ("Colonne", "Column"), "avant": ("Avant", "Before"), "apres": ("Après", "After"),
    "element": ("Élément", "Item"), "retire": ("Retiré", "Removed"), "ajoute": ("Ajouté", "Added"),
    "colonnes": ("Colonnes du tableau modifiées.", "Table columns changed."),
    "plus": ("… {n} de plus.", "… {n} more."),
    "l_resume": ("{ca} chapitre(s) ajouté(s), {cr} retiré(s), {cm} modifié(s) ; lignes : {la} ajoutée(s), "
                 "{lr} retirée(s), {lm} modifiée(s) ; {t} texte(s) et {s} schéma(s) modifié(s).",
                 "{ca} chapter(s) added, {cr} removed, {cm} changed; rows: {la} added, {lr} removed, {lm} changed; "
                 "{t} text(s) and {s} diagram(s) changed."),
}


def _t(cle, lg, **k):
    fr, en = T[cle]
    return (en if lg == "en" else fr).format(**k)


def _empreinte(x) -> str:
    return hashlib.sha256(json.dumps(x, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _lignes_texte(blocs: list) -> list[str]:
    r = []
    for b in blocs:
        if b.get("t") in ("para", "note"):
            r.append(b["texte"])
        elif b.get("t") == "sous_titre":
            r.append("## " + b["texte"])
        elif b.get("t") == "liste":
            r += ["- " + e for e in b["elements"]]
    return r


def _tableaux(blocs: list, mesures: bool) -> list[dict]:
    r = []
    for b in blocs:
        if b.get("t") != "tableau":
            continue
        garde = [i for i, c in enumerate(b["colonnes"]) if mesures or not c.get("mesure")]
        r.append({"colonnes": [b["colonnes"][i]["titre"] for i in garde],
                  "cles": [b["colonnes"][i]["cle"] for i in garde],
                  "lignes": {x["cle"]: [x["cellules"][i] for i in garde] for x in b["lignes"]},
                  "ordre": [x["cle"] for x in b["lignes"]]})
    return r


def _diff_lignes(la: list[str], lb: list[str]) -> tuple[list[str], list[str]]:
    """Lignes retirées / ajoutées (différence de multiensembles, ordre du texte gardé), en temps linéaire. Jamais
    difflib.ndiff ni SequenceMatcher : ndiff compare aussi les caractères des lignes voisines (fancy_replace) et
    SequenceMatcher devient quadratique sur des lignes répétées — 400 lignes proches = 36 s, un texte de modèle de
    10 000 lignes bloquait la génération des versions (revue KP-APP-04)."""
    from collections import Counter
    ca, cb = Counter(la), Counter(lb)
    ret, aj = [], []
    reste = cb.copy()
    for x in la:
        if reste[x] > 0:
            reste[x] -= 1
        else:
            ret.append(x)
    reste = ca
    for x in lb:
        if reste[x] > 0:
            reste[x] -= 1
        else:
            aj.append(x)
    return ret, aj


def _figures(blocs: list) -> list[dict]:
    return [b for b in blocs if b.get("t") == "figure"]


def _cmp_tableau(a: dict | None, b: dict | None) -> dict:
    a = a or {"colonnes": [], "cles": [], "lignes": {}, "ordre": []}
    b = b or {"colonnes": [], "cles": [], "lignes": {}, "ordre": []}
    r = {"colonnes": b["colonnes"] or a["colonnes"], "colonnes_changees": a["cles"] != b["cles"],
         "ajouts": [], "retraits": [], "modifs": [], "n_ajouts": 0, "n_retraits": 0, "n_modifs": 0}
    for k in b["ordre"]:
        if k not in a["lignes"]:
            r["n_ajouts"] += 1
            if len(r["ajouts"]) < MAX_ELEMENTS:
                r["ajouts"].append({"cle": k, "cellules": b["lignes"][k]})
    for k in a["ordre"]:
        if k not in b["lignes"]:
            r["n_retraits"] += 1
            if len(r["retraits"]) < MAX_ELEMENTS:
                r["retraits"].append({"cle": k, "cellules": a["lignes"][k]})
    ia = {c: i for i, c in enumerate(a["cles"])}
    for k in b["ordre"]:
        if k in a["lignes"]:
            champs = []
            for j, c in enumerate(b["cles"]):
                av = a["lignes"][k][ia[c]] if c in ia else ""
                ap = b["lignes"][k][j]
                if av != ap:
                    champs.append({"colonne": b["colonnes"][j], "avant": av, "apres": ap})
            if champs:
                r["n_modifs"] += 1
                if len(r["modifs"]) < MAX_ELEMENTS:
                    r["modifs"].append({"cle": k, "nom": (b["lignes"][k] or [""])[0], "champs": champs})
    return r


def comparer(doc_a: dict, doc_b: dict, mesures: bool = False) -> dict:
    """Différences de la version A (ancienne) vers la version B (nouvelle)."""
    for d in (doc_a, doc_b):
        if not isinstance(d, dict) or d.get("format") != FORMAT:
            raise ValueError("contenu de dossier attendu")
    ca = {c["id"]: c for c in doc_a["chapitres"] if not c.get("volatil")}
    cb = {c["id"]: c for c in doc_b["chapitres"] if not c.get("volatil")}
    ordre = [c["id"] for c in doc_b["chapitres"] if c["id"] in cb] + \
        [c["id"] for c in doc_a["chapitres"] if c["id"] in ca and c["id"] not in cb]
    res = {"a": doc_a["meta"].get("numero"), "b": doc_b["meta"].get("numero"), "date_a": doc_a["meta"].get("date"),
           "date_b": doc_b["meta"].get("date"), "mesures": mesures, "garde": [], "chapitres": []}
    for k in sorted(set(doc_a.get("garde", {})) | set(doc_b.get("garde", {}))):
        av, ap = doc_a.get("garde", {}).get(k, ""), doc_b.get("garde", {}).get(k, "")
        if av != ap:
            res["garde"].append({"champ": k, "avant": av, "apres": ap})
    s = {"ca": 0, "cr": 0, "cm": 0, "la": 0, "lr": 0, "lm": 0, "t": 0, "s": 0}
    for cid in ordre:
        a, b = ca.get(cid), cb.get(cid)
        e = {"id": cid, "titre": (b or a)["titre"], "etat": "ajoute" if a is None else "retire" if b is None else
             "modifie", "tableaux": [], "textes": None, "schemas": []}
        if a and b and a["titre"] != b["titre"]:
            e["ancien_titre"] = a["titre"]
        ba, bb = (a or {}).get("blocs", []), (b or {}).get("blocs", [])
        ta, tb = _tableaux(ba, mesures), _tableaux(bb, mesures)
        for i in range(max(len(ta), len(tb))):
            c = _cmp_tableau(ta[i] if i < len(ta) else None, tb[i] if i < len(tb) else None)
            if c["n_ajouts"] or c["n_retraits"] or c["n_modifs"] or c["colonnes_changees"]:
                e["tableaux"].append(c)
                s["la"] += c["n_ajouts"]
                s["lr"] += c["n_retraits"]
                s["lm"] += c["n_modifs"]
        la, lb = _lignes_texte(ba), _lignes_texte(bb)
        if la != lb:
            ret, aj = _diff_lignes(la, lb)
            e["textes"] = {"retire": ret[:MAX_ELEMENTS], "ajoute": aj[:MAX_ELEMENTS]}
            s["t"] += 1
        fa, fb = _figures(ba), _figures(bb)
        for i in range(max(len(fa), len(fb))):
            x, y = (fa[i] if i < len(fa) else {}), (fb[i] if i < len(fb) else {})
            if _empreinte(x.get("prims")) != _empreinte(y.get("prims")):
                e["schemas"].append({"titre": (y or x).get("titre", ""), "avant": len(x.get("prims") or []),
                                     "apres": len(y.get("prims") or [])})
                s["s"] += 1
        change = e["etat"] != "modifie" or e["tableaux"] or e["textes"] or e["schemas"] or "ancien_titre" in e
        if change:
            s["ca" if e["etat"] == "ajoute" else "cr" if e["etat"] == "retire" else "cm"] += 1
            res["chapitres"].append(e)
    res["resume"] = s
    res["identique"] = not res["chapitres"] and not res["garde"]
    return res


def rapport(diff: dict, langue: str = "fr", meta: dict | None = None) -> dict:
    """Différences → contenu de dossier (Word / PDF par les mêmes moteurs de rendu)."""
    lg = "en" if langue == "en" else "fr"
    m = meta or {}
    s = diff["resume"]
    chapitres = [{"id": "resume", "type": "texte", "titre": _t("resume", lg), "volatil": False, "blocs": [
        {"t": "para", "texte": _t("aucune", lg) if diff.get("identique") else
         _t("l_resume", lg, ca=s["ca"], cr=s["cr"], cm=s["cm"], la=s["la"], lr=s["lr"], lm=s["lm"], t=s["t"],
            s=s["s"])}]}]
    if diff["garde"]:
        chapitres[0]["blocs"].append({"t": "tableau", "colonnes": [
            {"cle": "c", "titre": _t("col", lg), "mesure": False}, {"cle": "a", "titre": _t("avant", lg),
                                                                     "mesure": False},
            {"cle": "b", "titre": _t("apres", lg), "mesure": False}],
            "lignes": [{"cle": g["champ"], "cellules": [g["champ"], g["avant"], g["apres"]]} for g in diff["garde"]],
            "vide": ""})
    for e in diff["chapitres"]:
        blocs: list = []
        if e["etat"] != "modifie":
            blocs.append({"t": "note", "texte": _t("ch_ajoute" if e["etat"] == "ajoute" else "ch_retire", lg)})
        if "ancien_titre" in e:
            blocs.append({"t": "note", "texte": _t("ch_renomme", lg, a=e["ancien_titre"], b=e["titre"])})
        for tb in e["tableaux"]:
            if tb["colonnes_changees"]:
                blocs.append({"t": "note", "texte": _t("colonnes", lg)})
            cols = [{"cle": f"c{i}", "titre": c, "mesure": False} for i, c in enumerate(tb["colonnes"])]
            for cle, n in (("ajouts", "n_ajouts"), ("retraits", "n_retraits")):
                if tb[cle]:
                    blocs.append({"t": "sous_titre", "texte": f"{_t(cle, lg)} ({tb[n]})"})
                    blocs.append({"t": "tableau", "colonnes": cols, "lignes": [
                        {"cle": x["cle"], "cellules": (x["cellules"] + [""] * len(cols))[:len(cols)]}
                        for x in tb[cle]], "vide": ""})
                    if tb[n] > len(tb[cle]):
                        blocs.append({"t": "note", "texte": _t("plus", lg, n=tb[n] - len(tb[cle]))})
            if tb["modifs"]:
                blocs.append({"t": "sous_titre", "texte": f"{_t('modifs', lg)} ({tb['n_modifs']})"})
                blocs.append({"t": "tableau", "colonnes": [
                    {"cle": "o", "titre": _t("element", lg), "mesure": False},
                    {"cle": "c", "titre": _t("col", lg), "mesure": False},
                    {"cle": "a", "titre": _t("avant", lg), "mesure": False},
                    {"cle": "b", "titre": _t("apres", lg), "mesure": False}],
                    "lignes": [{"cle": f"{x['cle']}/{c['colonne']}", "cellules": [x["nom"], c["colonne"], c["avant"],
                                                                                  c["apres"]]}
                               for x in tb["modifs"] for c in x["champs"]], "vide": ""})
        if e["textes"]:
            blocs.append({"t": "sous_titre", "texte": _t("textes", lg)})
            blocs.append({"t": "tableau", "colonnes": [{"cle": "n", "titre": "", "mesure": False},
                                                       {"cle": "x", "titre": _t("element", lg), "mesure": False}],
                          "lignes": [{"cle": f"r{i}", "cellules": [_t("retire", lg), x]}
                                     for i, x in enumerate(e["textes"]["retire"])] +
                                    [{"cle": f"a{i}", "cellules": [_t("ajoute", lg), x]}
                                     for i, x in enumerate(e["textes"]["ajoute"])], "vide": ""})
        for sc in e["schemas"]:
            blocs.append({"t": "para", "texte": f"{sc['titre']} — " + _t("schema", lg, a=sc["avant"], b=sc["apres"])})
        chapitres.append({"id": e["id"], "type": "texte", "titre": e["titre"], "volatil": False, "blocs": blocs})
    # même budget de lignes de tableau qu'un dossier (revue KP-ATK-01) : « lignes modifiées » = une ligne par cellule
    reste = _contenu.MAX_LIGNES_DOSSIER
    for ch in chapitres:
        blocs = []
        for b in ch["blocs"]:
            blocs.append(b)
            if b.get("t") == "tableau" and len(b["lignes"]) > reste:
                coupe = len(b["lignes"]) - max(0, reste)
                b["lignes"] = b["lignes"][:max(0, reste)]
                blocs.append({"t": "note", "texte": _t("plus", lg, n=coupe)})
            if b.get("t") == "tableau":
                reste -= len(b["lignes"])
        ch["blocs"] = blocs
    titre = _t("titre", lg)
    return {"format": FORMAT, "version": 1, "langue": lg,
            "meta": {"dossier": m.get("dossier", ""), "date": m.get("date", ""), "horodatage": m.get("horodatage", 0),
                     "kompendo": m.get("kompendo", ""), "numero": f"{diff['a']} → {diff['b']}", "empreinte": ""},
            "garde": {"titre": titre, "sous_titre": _t("sous", lg, a=diff["a"], b=diff["b"], da=diff["date_a"],
                                                       db=diff["date_b"]),
                      "organisation": m.get("organisation", ""), "auteur": "", "classification":
                          m.get("classification", ""), "mention": m.get("dossier", "")},
            "options": {"table_des_matieres": False, "numeroter": False}, "pied": f"{m.get('dossier', '')} — {titre}",
            "chapitres": chapitres}
