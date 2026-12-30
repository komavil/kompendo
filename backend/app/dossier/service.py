# SPDX-License-Identifier: AGPL-3.0-or-later
"""Service des dossiers d'exploitation : modèles, dossiers, versions, génération planifiée, fichiers Word / PDF,
différences.

Une version est figée : son contenu (JSON compressé) est gardé en base ; le .docx et le .pdf sont rendus à la
demande depuis ce contenu, identiques à chaque téléchargement. Une génération ne crée une version que si
l'empreinte du contenu a changé (sauf demande explicite ou planification `toujours`). Les versions au-delà de la
conservation du dossier sont effacées, la plus récente jamais.

Toutes les requêtes sont paramétrées ; les entrées venues de l'API sont validées ici (noms, langue, périmètre,
planification, conservation, modèle) avant toute écriture."""
from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import threading
import zlib
from collections import OrderedDict
from contextlib import contextmanager

from ksocle.appliance import travaux
from ..db import Base, dj, j, maintenant
from . import contenu as C
from . import difference, modele as M, planification as P, rendu_docx, rendu_pdf

log = logging.getLogger("kompendo.dossiers")

MAX_CONTENU = 64 * 1024 * 1024        # contenu JSON d'une version (non compressé)
FORMATS = {"docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", rendu_docx.rendre),
           "pdf": ("application/pdf", rendu_pdf.rendre)}
DECLENCHEURS = ("changement", "planifie", "manuel")
RENDUS_SIMULTANES = 2                 # constructions / rendus lourds en même temps (aperçu, génération, fichiers)
ATTENTE_RENDU = 30                    # secondes d'attente d'une place avant le refus 503
RESERVE_DISQUE = 1024 * 1024 * 1024   # place libre gardée sur le disque de données (même réserve que les MAJ)


class ErreurDossier(ValueError):
    def __init__(self, cle: str, detail: str, code: int = 400):
        super().__init__(detail)
        self.cle, self.detail, self.code = cle, detail, code


def _nom(v, quoi: str, maxi: int = 120) -> str:
    if not isinstance(v, str) or not v.strip() or len(v) > maxi or any(
            ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in v):
        raise ErreurDossier("dossier.invalide", f"{quoi} : 1 à {maxi} caractères imprimables")
    return v.strip()


def compresser(doc: dict) -> bytes:
    brut = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode()
    if len(brut) > MAX_CONTENU:
        raise ErreurDossier("dossier.trop_gros", f"contenu de plus de {MAX_CONTENU // 1048576} Mio", 413)
    return zlib.compress(brut, 6)


def decompresser(blob: bytes) -> dict:
    d = zlib.decompressobj()
    brut = d.decompress(blob, MAX_CONTENU + 1)
    if len(brut) > MAX_CONTENU or d.unconsumed_tail:
        raise ErreurDossier("dossier.trop_gros", "contenu de version trop gros", 500)
    return json.loads(brut)


class Dossiers:
    def __init__(self, base: Base, version_appli: str = "", connecteurs: dict | None = None):
        self.base = base
        self.version_appli = version_appli
        self.connecteurs = connecteurs or {}
        self._verrous: dict[int, threading.Lock] = {}
        self._v = threading.Lock()
        self._cache: OrderedDict = OrderedDict()     # (version id, format) → octets (4 fichiers au plus)
        self._cache_v = threading.Lock()
        # rendus bornés : un simple lecteur qui demande N fichiers en même temps ne lance pas N rendus de plusieurs
        # centaines de Mo (revue KP-SYS-03)
        self._rendus = threading.BoundedSemaphore(RENDUS_SIMULTANES)
        self.reserve = RESERVE_DISQUE
        if not self.base.un("SELECT id FROM modeles LIMIT 1"):
            self.base.ecrire("INSERT OR IGNORE INTO modeles (nom, contenu, auteur, cree, modifie) VALUES (?,?,?,?,?)",
                             (M.MODELE_DEFAUT["nom"], j(M.MODELE_DEFAUT), "kompendo", maintenant(), maintenant()))

    # ------------------------------------------------------------------------------------------ modèles
    def modeles(self) -> list[dict]:
        r = []
        for m in self.base.lire("SELECT m.id, m.nom, m.auteur, m.cree, m.modifie, m.contenu, (SELECT count(*) FROM "
                                "dossiers d WHERE d.modele_id=m.id) AS dossiers FROM modeles m ORDER BY m.nom"):
            c = dj(m.pop("contenu"), {}) or {}
            r.append(m | {"chapitres": len(c.get("chapitres", []))})
        return r

    def modele(self, mid: int) -> dict:
        m = self.base.un("SELECT id, nom, auteur, cree, modifie, contenu FROM modeles WHERE id=?", (mid,))
        if not m:
            raise ErreurDossier("dossier.introuvable", "modèle introuvable", 404)
        return m | {"contenu": dj(m["contenu"], {})}

    def _valider_modele(self, contenu) -> dict:
        try:
            return M.valider(contenu)
        except ValueError as e:
            raise ErreurDossier("modele.invalide", str(e)) from None

    def creer_modele(self, contenu, auteur: str) -> dict:
        m = self._valider_modele(contenu)
        if self.base.un("SELECT id FROM modeles WHERE nom=?", (m["nom"],)):
            raise ErreurDossier("dossier.doublon", f"un modèle s'appelle déjà « {m['nom']} »", 409)
        t = maintenant()
        mid = self.base.ecrire("INSERT INTO modeles (nom, contenu, auteur, cree, modifie) VALUES (?,?,?,?,?)",
                               (m["nom"], j(m), auteur, t, t))
        return self.modele(mid)

    def modifier_modele(self, mid: int, contenu, auteur: str) -> dict:
        self.modele(mid)
        m = self._valider_modele(contenu)
        autre = self.base.un("SELECT id FROM modeles WHERE nom=? AND id<>?", (m["nom"], mid))
        if autre:
            raise ErreurDossier("dossier.doublon", f"un modèle s'appelle déjà « {m['nom']} »", 409)
        with self.base.transaction() as c:
            c.execute("UPDATE modeles SET nom=?, contenu=?, auteur=?, modifie=? WHERE id=?",
                      (m["nom"], j(m), auteur, maintenant(), mid))
            # dossiers « au changement » qui utilisent ce modèle : reconstruits au prochain tour
            c.execute("UPDATE dossiers SET derniere_verification=NULL WHERE modele_id=?", (mid,))
        return self.modele(mid)

    def supprimer_modele(self, mid: int) -> str:
        m = self.modele(mid)
        if self.base.un("SELECT id FROM dossiers WHERE modele_id=? LIMIT 1", (mid,)):
            raise ErreurDossier("modele.utilise", "modèle utilisé par un dossier : changer le modèle du dossier "
                                                  "d'abord", 409)
        if self.base.un("SELECT count(*) AS n FROM modeles")["n"] <= 1:
            raise ErreurDossier("modele.dernier", "il faut garder au moins un modèle", 409)
        self.base.ecrire("DELETE FROM modeles WHERE id=?", (mid,))
        return m["nom"]

    # ------------------------------------------------------------------------------------------ dossiers
    def _public(self, d: dict) -> dict:
        der = self.base.un("SELECT numero, date, declencheur, resume FROM versions WHERE dossier_id=? ORDER BY "
                           "numero DESC LIMIT 1", (d["id"],))
        n = self.base.un("SELECT count(*) AS n FROM versions WHERE dossier_id=?", (d["id"],))["n"]
        return d | {"perimetre": dj(d["perimetre"], []), "planification": dj(d["planification"], {}) or P.DEFAUT,
                    "actif": bool(d["actif"]), "versions": n,
                    "derniere": der | {"resume": dj(der["resume"], {})} if der else None}

    def dossiers(self) -> list[dict]:
        return [self._public(d) for d in self.base.lire(
            "SELECT d.*, m.nom AS modele FROM dossiers d JOIN modeles m ON m.id=d.modele_id ORDER BY d.nom")]

    def dossier(self, did: int) -> dict:
        d = self.base.un("SELECT d.*, m.nom AS modele FROM dossiers d JOIN modeles m ON m.id=d.modele_id WHERE "
                         "d.id=?", (did,))
        if not d:
            raise ErreurDossier("dossier.introuvable", "dossier introuvable", 404)
        return self._public(d)

    def _valider(self, x: dict, ancien: dict | None = None) -> dict:
        if not isinstance(x, dict):
            raise ErreurDossier("dossier.invalide", "objet JSON attendu")
        inconnues = set(x) - {"nom", "modele_id", "langue", "perimetre", "planification", "conservation", "actif"}
        if inconnues:
            raise ErreurDossier("dossier.invalide", f"clé inconnue : {sorted(inconnues)[0][:40]}")
        a = ancien or {}
        r = {"nom": _nom(x.get("nom", a.get("nom")), "nom du dossier")}
        mid = x.get("modele_id", a.get("modele_id"))
        if not isinstance(mid, int) or isinstance(mid, bool) or not self.base.un("SELECT id FROM modeles WHERE id=?",
                                                                                (mid,)):
            raise ErreurDossier("dossier.invalide", "modèle inconnu")
        r["modele_id"] = mid
        lg = x.get("langue", a.get("langue", "fr"))
        if lg not in ("fr", "en"):
            raise ErreurDossier("dossier.invalide", "langue : fr ou en")
        r["langue"] = lg
        per = x.get("perimetre", a.get("perimetre", []))
        if not isinstance(per, list) or len(per) > 2000 or not all(
                isinstance(i, int) and not isinstance(i, bool) for i in per):
            raise ErreurDossier("dossier.invalide", "périmètre : liste d'identifiants de sources")
        connus = {c["id"] for c in self.base.lire("SELECT id FROM cibles")}
        if "perimetre" not in x:
            # périmètre gardé : une source supprimée depuis en sort (sinon plus aucune modification possible)
            per = [i for i in per if i in connus]
        if set(per) - connus:
            raise ErreurDossier("dossier.invalide", "périmètre : source inconnue")
        r["perimetre"] = sorted(set(per))
        try:
            r["planification"] = P.valider(x.get("planification", a.get("planification")))
        except ValueError as e:
            raise ErreurDossier("dossier.invalide", str(e)) from None
        cons = x.get("conservation", a.get("conservation", 50))
        if not isinstance(cons, int) or isinstance(cons, bool) or not 1 <= cons <= 1000:
            raise ErreurDossier("dossier.invalide", "conservation : 1 à 1000 versions")
        r["conservation"] = cons
        act = x.get("actif", a.get("actif", True))
        if not isinstance(act, bool):
            raise ErreurDossier("dossier.invalide", "actif : vrai ou faux")
        r["actif"] = act
        return r

    def creer(self, x: dict) -> dict:
        r = self._valider(x)
        if self.base.un("SELECT id FROM dossiers WHERE nom=?", (r["nom"],)):
            raise ErreurDossier("dossier.doublon", f"un dossier s'appelle déjà « {r['nom']} »", 409)
        t = maintenant()
        did = self.base.ecrire(
            "INSERT INTO dossiers (nom, modele_id, langue, perimetre, planification, conservation, actif, cree, "
            "modifie, prochaine) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (r["nom"], r["modele_id"], r["langue"], j(r["perimetre"]), j(r["planification"]), r["conservation"],
             int(r["actif"]), t, t, P.prochaine(r["planification"], t)))
        return self.dossier(did)

    def modifier(self, did: int, x: dict, admin: bool = True) -> dict:
        a = self.dossier(did)
        r = self._valider(x, a)
        if not admin and r["conservation"] < min(a["conservation"], a["versions"]):
            # réduire la conservation sous le nombre de versions gardées les efface : suppression, réservée à
            # l'administrateur comme la suppression d'un dossier (revue KP-APP-03)
            raise ErreurDossier("dossier.interdit", "réduire la conservation sous le nombre de versions gardées "
                                                    "efface des versions : réservé à l'administrateur", 403)
        if self.base.un("SELECT id FROM dossiers WHERE nom=? AND id<>?", (r["nom"], did)):
            raise ErreurDossier("dossier.doublon", f"un dossier s'appelle déjà « {r['nom']} »", 409)
        t = maintenant()
        self.base.ecrire("UPDATE dossiers SET nom=?, modele_id=?, langue=?, perimetre=?, planification=?, "
                         "conservation=?, actif=?, modifie=?, prochaine=?, derniere_verification=NULL WHERE id=?",
                         (r["nom"], r["modele_id"], r["langue"], j(r["perimetre"]), j(r["planification"]),
                          r["conservation"], int(r["actif"]), t, P.prochaine(r["planification"], t), did))
        self._elaguer(did, r["conservation"])
        return self.dossier(did)

    def supprimer(self, did: int) -> str:
        d = self.dossier(did)
        self.base.ecrire("DELETE FROM dossiers WHERE id=?", (did,))
        with self._cache_v:
            for k in [k for k in self._cache if k[1] == did]:
                del self._cache[k]
        return d["nom"]

    # ------------------------------------------------------------------------------------------ génération
    def _verrou(self, did: int) -> threading.Lock:
        with self._v:
            return self._verrous.setdefault(did, threading.Lock())

    @contextmanager
    def _lourd(self):
        if not self._rendus.acquire(timeout=ATTENTE_RENDU):
            raise ErreurDossier("dossier.occupe", "rendus déjà en cours, réessayer dans un instant", 503)
        try:
            with travaux.en_cours("dossier"):         # génération, aperçu, rendu Word / PDF, différences
                yield
        finally:
            self._rendus.release()

    def apercu(self, did: int) -> dict:
        """Contenu que donnerait une génération maintenant (rien n'est enregistré)."""
        self.dossier(did)
        with self._lourd():
            return self.construire(did)

    def construire(self, did: int, quand: float | None = None) -> dict:
        d = self.dossier(did)
        m = self.modele(d["modele_id"])["contenu"]
        try:
            return C.construire(self.base, m, d["langue"], d["perimetre"] or None,
                                {"dossier": d["nom"], "kompendo": self.version_appli, "connecteurs": self.connecteurs,
                                 "maintenant": quand or maintenant()})
        except ValueError as e:
            raise ErreurDossier("modele.invalide", str(e)) from None

    def generer(self, did: int, declencheur: str = "manuel", auteur: str = "", force: bool = False) -> dict:
        """Reconstruit le dossier ; nouvelle version si le contenu a changé (ou `force`). Rend {cree, version}."""
        if declencheur not in DECLENCHEURS:
            raise ErreurDossier("dossier.invalide", "déclencheur inconnu")
        self.dossier(did)                     # identifiant inconnu : 404 sans créer de verrou
        v = self._verrou(did)
        if not v.acquire(blocking=False):
            raise ErreurDossier("dossier.en_cours", "génération déjà en cours pour ce dossier", 409)
        try:
            with self._lourd():
                return self._generer(did, declencheur, auteur, force)
        finally:
            v.release()

    def _generer(self, did: int, declencheur: str, auteur: str, force: bool) -> dict:
        t = maintenant()
        d = self.dossier(did)
        doc = self.construire(did, t)
        e = C.empreinte(doc)
        der = self.base.un("SELECT id, numero, empreinte, contenu FROM versions WHERE dossier_id=? ORDER BY "
                           "numero DESC LIMIT 1", (did,))
        prochaine = P.prochaine(d["planification"], t)
        if der and der["empreinte"] == e and not force:
            self.base.ecrire("UPDATE dossiers SET derniere_verification=?, prochaine=?, erreur=NULL WHERE id=?",
                             (t, prochaine, did))
            return {"cree": False, "version": self.version(did, der["numero"], contenu=False)}
        numero = (der["numero"] if der else 0) + 1
        doc["meta"] |= {"numero": numero, "empreinte": e}
        resume = {}
        if der:
            try:
                resume = difference.comparer(decompresser(der["contenu"]), doc)["resume"]
            except (ValueError, ErreurDossier):
                resume = {}
        blob = compresser(doc)
        if shutil.disk_usage(self.base.fichier.parent).free < self.reserve + len(blob):
            # disque de données presque plein : la base et les sauvegardes passent avant (revue KP-SYS-04)
            raise ErreurDossier("dossier.place", "moins de 1 Gio libre sur le disque de données : version non "
                                                 "créée", 507)
        try:
            self._inserer(did, numero, t, declencheur, auteur, e, blob, resume, prochaine)
        except sqlite3.IntegrityError:            # dossier supprimé pendant la génération
            raise ErreurDossier("dossier.introuvable", "dossier introuvable", 404) from None
        self._elaguer(did, d["conservation"])
        log.info("dossier %s : version %d (%s)", d["nom"], numero, declencheur)
        return {"cree": True, "version": self.version(did, numero, contenu=False)}

    def _inserer(self, did, numero, t, declencheur, auteur, e, blob, resume, prochaine) -> None:
        with self.base.transaction() as c:
            c.execute("INSERT INTO versions (dossier_id, numero, date, declencheur, auteur, empreinte, contenu, "
                      "taille, resume) VALUES (?,?,?,?,?,?,?,?,?)",
                      (did, numero, t, declencheur, auteur, e, blob, len(blob), j(resume)))
            c.execute("UPDATE dossiers SET derniere_verification=?, prochaine=?, erreur=NULL WHERE id=?",
                      (t, prochaine, did))

    def _elaguer(self, did: int, garder: int) -> None:
        self.base.ecrire("DELETE FROM versions WHERE dossier_id=? AND numero NOT IN (SELECT numero FROM versions WHERE "
                         "dossier_id=? ORDER BY numero DESC LIMIT ?)", (did, did, max(1, garder)))

    def tour(self, quand: float | None = None) -> int:
        """Tâche de fond : dossiers dus (changement après une collecte du périmètre, ou échéance passée)."""
        t = quand or maintenant()
        n = 0
        for d in self.base.lire("SELECT id, nom, perimetre, planification, derniere_verification, prochaine FROM "
                                "dossiers WHERE actif=1"):
            if travaux.en_pause():                    # mise à jour en train d'être mise en service : au tour suivant
                return n
            p = dj(d["planification"], {}) or P.DEFAUT
            mode = p.get("mode", "changement")
            du, force, decl = False, False, "planifie"
            if mode == "changement":
                per = dj(d["perimetre"], []) or []
                sql = "SELECT max(fin) AS f FROM collectes WHERE etat='ok'"
                arg: tuple = ()
                if per:
                    sql += f" AND cible_id IN ({','.join('?' * len(per))})"
                    arg = tuple(per)
                f = (self.base.un(sql, arg) or {}).get("f")
                du = f is not None and (d["derniere_verification"] is None or f > d["derniere_verification"])
                decl = "changement"
            elif mode != "manuel" and d["prochaine"] is not None and d["prochaine"] <= t:
                du, force = True, bool(p.get("toujours"))
            if not du:
                continue
            try:
                if self.generer(d["id"], decl, "", force)["cree"]:
                    n += 1
            except ErreurDossier as e:
                if e.cle not in ("dossier.en_cours", "dossier.occupe"):     # occupé : repris au tour suivant
                    self.base.ecrire("UPDATE dossiers SET erreur=?, derniere_verification=?, prochaine=? WHERE id=?",
                                     (e.detail[:500], t, P.prochaine(p, t), d["id"]))
            except Exception as e:                       # jamais de boucle d'échecs : l'échéance avance
                if travaux.en_pause():                   # refus dû à la pause, pas un échec du dossier
                    return n
                log.exception("dossier %s : génération en échec", d["nom"])
                self.base.ecrire("UPDATE dossiers SET erreur=?, derniere_verification=?, prochaine=? WHERE id=?",
                                 (type(e).__name__, t, P.prochaine(p, t), d["id"]))
        return n

    # ------------------------------------------------------------------------------------------ versions
    def versions(self, did: int) -> list[dict]:
        self.dossier(did)
        return [v | {"resume": dj(v["resume"], {})} for v in self.base.lire(
            "SELECT id, numero, date, declencheur, auteur, empreinte, taille, resume FROM versions WHERE dossier_id=? "
            "ORDER BY numero DESC", (did,))]

    def _ligne(self, did: int, numero: int) -> dict:
        v = self.base.un("SELECT * FROM versions WHERE dossier_id=? AND numero=?", (did, numero))
        if not v:
            raise ErreurDossier("dossier.introuvable", "version introuvable", 404)
        return v

    def version(self, did: int, numero: int, contenu: bool = True) -> dict:
        v = self._ligne(did, numero)
        r = {k: v[k] for k in ("id", "numero", "date", "declencheur", "auteur", "empreinte", "taille")}
        r["resume"] = dj(v["resume"], {})
        if contenu:
            r["contenu"] = decompresser(v["contenu"])
        return r

    def fichier(self, did: int, numero: int, fmt: str) -> tuple[bytes, str, str]:
        """(octets, type MIME, nom de fichier) d'une version rendue en docx ou pdf."""
        if fmt not in FORMATS:
            raise ErreurDossier("dossier.invalide", "format : docx ou pdf")
        v = self._ligne(did, numero)
        # clé complète : l'identifiant SQLite d'une version effacée (dossier supprimé, élagage) peut être repris par
        # une autre version — jamais le fichier d'un autre dossier servi depuis le cache (revue KP-APP-02)
        cle = (v["id"], v["dossier_id"], v["numero"], v["date"], v["empreinte"], fmt)
        with self._cache_v:
            if cle in self._cache:
                self._cache.move_to_end(cle)
                octets = self._cache[cle]
            else:
                octets = None
        if octets is None:
            with self._lourd():
                octets = FORMATS[fmt][1](decompresser(v["contenu"]))
            with self._cache_v:
                self._cache[cle] = octets
                while len(self._cache) > 4:
                    self._cache.popitem(last=False)
        d = self.dossier(did)
        return octets, FORMATS[fmt][0], f"{nom_fichier(d['nom'])}-v{numero}.{fmt}"

    def difference(self, did: int, a: int, b: int, mesures: bool = False) -> dict:
        with self._lourd():
            return self._difference(did, a, b, mesures)

    def _difference(self, did: int, a: int, b: int, mesures: bool = False) -> dict:
        va, vb = self._ligne(did, a), self._ligne(did, b)
        return difference.comparer(decompresser(va["contenu"]), decompresser(vb["contenu"]), mesures)

    def fichier_difference(self, did: int, a: int, b: int, fmt: str, mesures: bool = False) -> tuple[bytes, str, str]:
        if fmt not in FORMATS:
            raise ErreurDossier("dossier.invalide", "format : docx ou pdf")
        d = self.dossier(did)
        with self._lourd():
            vb = self.version(did, b)
            diff = self._difference(did, a, b, mesures)
            m = vb["contenu"]["meta"]
            doc = difference.rapport(diff, vb["contenu"].get("langue", "fr"), {
                "dossier": d["nom"], "date": m.get("date"), "horodatage": m.get("horodatage"), "kompendo":
                    self.version_appli, "organisation": vb["contenu"].get("garde", {}).get("organisation", ""),
                "classification": vb["contenu"].get("garde", {}).get("classification", "")})
            octets = FORMATS[fmt][1](doc)
        return octets, FORMATS[fmt][0], f"{nom_fichier(d['nom'])}-v{a}-v{b}-differences.{fmt}"


def nom_fichier(s: str) -> str:
    """Nom de fichier sûr (en-tête Content-Disposition) : lettres, chiffres, - et _ seulement."""
    import unicodedata
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = "".join(c if c.isalnum() or c in "-_" else "-" for c in s).strip("-")
    while "--" in s:
        s = s.replace("--", "-")
    return (s or "dossier")[:80]
