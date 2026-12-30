# SPDX-License-Identifier: AGPL-3.0-or-later
"""Moteur d'inventaire : collecte d'une cible (connecteur en lecture seule ou fichier importé), rangement des objets
et des liens, historique des changements, corrélation entre cibles.

Historique : à chaque collecte, chaque objet relevé est comparé à sa dernière version (attributs seulement ; les
`mesures` changent sans cesse et ne comptent pas). Un objet nouveau, modifié, disparu ou réapparu, et chaque lien
ajouté ou retiré, donne une ligne de `changements` avec la différence clé par clé (avant, après). La première
collecte d'une cible donne une seule ligne « première collecte » (pas des milliers d'ajouts).

Corrélation (`correler`, après chaque collecte) — liens déduits, jamais écrits par un connecteur :
- **câble** : le voisin LLDP / CDP vu par une interface (ou un port de switch) désigne un équipement inventorié
  (nom système, ou adresse MAC du châssis) et l'un de ses ports (nom, nom abrégé « Gi1/0/1 », description ou
  adresse MAC) → lien `cable` entre les deux extrémités (un seul lien quel que soit le côté qui l'a vu) ; refusé si
  le port d'en face voit lui-même un autre voisin, ou si plusieurs équipements se disent branchés sur un même port
  muet (annonces contredites) ; à homonymie, un objet collecté l'emporte sur un objet importé d'un fichier ;
- **adresse MAC vue sur un port** : un port d'accès (au plus `macs_max_port` adresses apprises, et aucun câble
  vers un autre switch) qui a appris l'adresse MAC d'une interface ou d'une VM inventoriée → lien `mac_vue_sur` ;
  vue en accès sur deux switchs à la fois, elle n'est gardée que là où l'équipement voit lui-même le switch ;
- **même matériel** : un serveur vu par son BMC (Redfish) et un hôte vu par son hyperviseur qui ont le même
  numéro de série ou le même UUID SMBIOS → lien `meme_materiel`.
Sources : modèle de câble de NetBox (terminaisons A / B, https://netboxlabs.com/docs/netbox/models/dcim/cable/),
LLDP-MIB (IEEE 802.1AB) et BRIDGE-MIB (RFC 4188) ; détail dans docs/etude-technique.md."""
from __future__ import annotations

import hashlib
import logging
import re
import shutil
import sqlite3
import threading

from ksocle.appliance import travaux
from .coffre import Coffre
from .connecteurs import (LIENS_DEDUITS, ErreurConnecteur, Releve, echeance_collecte, normaliser_mac,
                          verifier_releve)
from .db import Base, dj, j, maintenant

log = logging.getLogger("kompendo.inventaire")
LIMITE_DIFF = 8192                     # taille d'une valeur gardée dans une différence (au-delà : résumé)
LIMITE_LIGNE = 16384                   # taille d'une ligne d'historique (au-delà : chaque valeur résumée)
ESPACE_MIN = 1024 ** 3                 # place libre exigée avant de ranger une collecte (et 5 % du disque)
IMPORTS_HEURE = 30                     # imports de fichiers acceptés par cible et par heure glissante
SERIES_BIDON = {"", "0", "none", "null", "n/a", "na", "unknown", "to be filled by o.e.m.", "default string",
                "system serial number", "not specified", "0123456789", "123456789"}


def sceau(attributs: dict) -> str:
    return hashlib.sha256(j(attributs).encode()).hexdigest()


def _borne(v):
    s = j(v)
    if len(s) <= LIMITE_DIFF:
        return v
    return {"_resume": f"{len(s)} caractères", "_sha256": hashlib.sha256(s.encode()).hexdigest()[:16]}


def _ligne(d: dict) -> dict:
    """Différence d'une ligne d'historique bornée à LIMITE_LIGNE : au-delà, chaque valeur devient un résumé (taille,
    empreinte). Un équipement qui change 300 attributs de 8 Kio à chaque collecte ne gonfle plus l'historique de
    quelques Mio par objet (revue 0.0.1 KL-ATK-07)."""
    if len(j(d)) <= LIMITE_LIGNE:
        return d
    def r(v):
        s = j(v)
        return v if len(s) <= 64 else {"_resume": f"{len(s)} caractères", "_sha256": hashlib.sha256(s.encode()).hexdigest()[:16]}
    d = {k: [r(a) for a in v] if isinstance(v, list) and len(v) == 2 else r(v) for k, v in d.items()}
    if len(j(d)) > LIMITE_LIGNE:
        d = {"_resume": [None, f"{len(d)} attributs"]}
    return d


def difference(avant: dict, apres: dict) -> dict:
    """{clé: [avant, après]} des attributs de premier niveau qui diffèrent (valeurs trop longues résumées)."""
    d = {}
    for k in sorted(set(avant) | set(apres)):
        a, b = avant.get(k), apres.get(k)
        if j(a) != j(b):
            d[k] = [_borne(a), _borne(b)]
    return d


def texte_recherche(o: dict) -> str:
    """Texte indexé d'un objet : nom, type, valeurs des attributs (adresses, numéros de série, modèles…)."""
    morceaux: list[str] = []

    def aplatir(v, n=0):
        if n > 4 or len(morceaux) > 2000:
            return
        if isinstance(v, dict):
            for x in v.values():
                aplatir(x, n + 1)
        elif isinstance(v, list):
            for x in v:
                aplatir(x, n + 1)
        elif isinstance(v, str):
            morceaux.append(v[:200])
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            morceaux.append(str(v))
    aplatir(o.get("attributs") or {})
    return " ".join(morceaux)[:20000]


# ------------------------------------------------------------------------------------------- noms de ports
# Noms longs des interfaces (Cisco IOS / IOS-XE / NX-OS, Dell OS9 / OS10) → code court. Relevés dans les sorties
# publiées par les éditeurs (sources : docs/etude/reseau-snmp-lldp.md § Correspondance des ports) ; Cisco ne publie
# aucune table officielle des abréviations. Piège : « Tw » = TwoGigabitEthernet (2,5 G) mais « Twe » =
# TwentyFiveGigE (25 G) — une simple correspondance de préfixe les confondait (avant 0.0.2, « Tw1/0/1 » devenait
# « twe1/0/1 »).
_LONGS = {
    "fastethernet": "fa", "gigabitethernet": "gi", "twogigabitethernet": "tw", "fivegigabitethernet": "fi",
    "tengigabitethernet": "te", "tengige": "te", "twentyfivegige": "twe", "twentyfivegigabitethernet": "twe",
    "fortygigabitethernet": "fo", "fortygige": "fo", "hundredgigabitethernet": "hu", "hundredgige": "hu",
    "appgigabitethernet": "ap",
    "port-channel": "po", "portchannel": "po", "ethernet": "eth", "management": "mgmt", "mgmt": "mgmt",
}
# Codes courts reconnus tels quels (affichages « show interfaces status », LLDP, CDP « Gig 0 », OS10 « Eth 1/1/1 »).
_COURTS = {"fa": "fa", "gi": "gi", "gig": "gi", "tw": "tw", "fi": "fi", "te": "te", "ten": "te", "twe": "twe",
           "fo": "fo", "hu": "hu", "ap": "ap", "po": "po", "eth": "eth", "et": "eth", "mgmt": "mgmt"}
_NOM_PORT = re.compile(r"^([a-z][a-z-]*?)(\d.*)$")


def port_canonique(nom: str | None) -> str:
    """Forme comparable d'un nom de port, quelle que soit sa graphie : « GigabitEthernet1/0/1 » = « Gi1/0/1 » =
    « gi 1/0/1 » ; « ethernet1/1/3 » (OS10, LLDP) = « Eth 1/1/3 » (OS10, état des interfaces) = « Eth1/1/3 »
    (NX-OS) ; « TwentyFiveGigE1/0/1 » = « Twe 1/0/1 » (CDP) ≠ « Tw1/0/1 » (2,5 G) ; « fortyGigE 0/56 » (OS9) =
    « Fo0/56 ». Préfixe inconnu (« WGi 0 », « vmnic0 », « eth0 » de Linux…) : nom en minuscules sans espaces."""
    s = re.sub(r"\s+", "", _txt(nom).lower())[:200]
    m = _NOM_PORT.match(s)
    if not m:
        return s
    p, reste = m.groups()
    if p in _LONGS:
        return _LONGS[p] + reste
    if p in _COURTS:
        return _COURTS[p] + reste
    return s


def _txt(v) -> str:
    """Attribut lu comme texte : un équipement hostile ou un fichier importé peut y mettre un entier, une liste… qui
    ne doit jamais faire tomber la corrélation de tout le parc (revue 0.0.1 KL-ATK-02)."""
    return v if isinstance(v, str) else ""


def _lst(v) -> list:
    return v if isinstance(v, list) else []


def nom_court(nom: str | None) -> str:
    s = _txt(nom).strip().lower()
    return s.split(".", 1)[0] if s and not re.match(r"^\d+\.\d+\.\d+\.\d+$", s) else s


class Inventaire:
    def __init__(self, base: Base, coffre: Coffre, types: dict, reglages=lambda: {}):
        self.base, self.coffre, self.types, self.reglages = base, coffre, types, reglages
        self._en_cours: set[int] = set()
        self._verrou = threading.Lock()
        self._correlation = threading.Lock()

    # ------------------------------------------------------------------------------------- collecte
    def octets_gardes(self, cid: int) -> int:
        """Volume gardé en base pour une cible : objets (disparus compris) et historique."""
        # octet_length (SQLite 3.43) lit la taille dans l'en-tête de la ligne, sans charger la valeur
        n = "octet_length({0})" if sqlite3.sqlite_version_info >= (3, 43) else "length(CAST({0} AS BLOB))"
        o = " + ".join(n.format(k) for k in ("attributs", "mesures", "ref", "nom"))
        return (self.base.un(f"SELECT COALESCE(sum({o}), 0) AS n FROM objets WHERE cible_id=?", (cid,))["n"]
                + self.base.un(f"SELECT COALESCE(sum({n.format('diff')}), 0) AS n FROM changements WHERE cible_id=?",
                               (cid,))["n"])

    def verifier_quota(self, cid: int) -> None:
        """Refuse de ranger une collecte ou un import quand la cible occupe déjà son quota (réglage
        `quota_cible_mio`) : un équipement ou un fichier qui change toutes ses références à chaque passage est arrêté
        seul, sans priver les autres cibles de disque. Rien n'est effacé pour faire de la place : l'historique,
        qui porte la trace de l'attaque, reste jusqu'à sa durée de conservation (KL-ATK-07)."""
        quota = int((self.reglages() or {}).get("quota_cible_mio", 1024))
        n = self.octets_gardes(cid)
        if n >= quota * 1048576:
            raise ErreurConnecteur("collecte.quota", f"cible : {n // 1048576} Mio gardés, quota de {quota} Mio atteint")

    def collecter(self, cid: int, declencheur: str, auteur: str) -> dict:
        with self._verrou:
            if cid in self._en_cours:
                raise ErreurConnecteur("kl.en_cours", f"collecte de la cible {cid} déjà en cours")
            self._en_cours.add(cid)
        try:
            with travaux.en_cours("collecte"):
                return self._collecter(cid, declencheur, auteur)
        finally:
            with self._verrou:
                self._en_cours.discard(cid)

    def _collecter(self, cid: int, declencheur: str, auteur: str) -> dict:
        c = self.base.un("SELECT * FROM cibles WHERE id=?", (cid,))
        if c is None:
            raise ErreurConnecteur("kl.introuvable", "cible introuvable")
        t0 = maintenant()
        self.base.ecrire("UPDATE cibles SET derniere_tentative=? WHERE id=?", (t0, cid))
        col = self.base.ecrire("INSERT INTO collectes (cible_id, debut, etat, declencheur, auteur) "
                               "VALUES (?, ?, 'en_cours', ?, ?)", (cid, t0, declencheur, auteur))
        try:
            self.verifier_place()
            self.verifier_quota(cid)
            if c["type"] not in self.types:
                raise ErreurConnecteur("kl.invalide", f"type de cible {c['type']} : se collecte par import de fichier")
            cible = dict(c)
            cible["options"] = dj(c["options"], {})
            identifiants = self.coffre.dechiffrer(c["secret"], f"cibles:secret:{cid}") if c["secret"] else {}
            with echeance_collecte():
                releve = self.types[c["type"]](cible, identifiants).collecter()
            try:
                verifier_releve(releve)
            except ValueError as e:
                raise ErreurConnecteur("collecte.releve_invalide", str(e)) from None
        except ErreurConnecteur as e:
            return self._echec(cid, col, e.cle, e.detail)
        except Exception as e:  # noqa: BLE001 - un connecteur ne fait jamais tomber le service
            log.exception("collecte de la cible %s", cid)
            return self._echec(cid, col, "collecte.interne", f"erreur interne ({type(e).__name__})")
        return self._terminer(cid, col, releve, auteur)

    def _echec(self, cid: int, col: int, cle: str, detail: str) -> dict:
        t = maintenant()
        self.base.ecrire("UPDATE collectes SET fin=?, etat='erreur', erreur_cle=?, erreur=? WHERE id=?",
                         (t, cle, detail[:500], col))
        self.base.ecrire("UPDATE cibles SET etat='erreur', erreur_cle=?, erreur=? WHERE id=?", (cle, detail[:500], cid))
        return self.collecte(col)

    def _terminer(self, cid: int, col: int, releve: Releve, auteur: str) -> dict:
        totaux = self.enregistrer(cid, col, releve, auteur)
        t = maintenant()
        self.base.ecrire("UPDATE collectes SET fin=?, etat='ok', totaux=?, avertissements=? WHERE id=?",
                         (t, j(totaux), j(releve.avertissements), col))
        self.base.ecrire("UPDATE cibles SET etat='ok', erreur_cle=NULL, erreur=NULL, derniere_collecte=? WHERE id=?",
                         (t, cid))
        try:
            self.correler()
        except Exception:  # noqa: BLE001
            log.exception("corrélation")
        return self.collecte(col)

    def importer(self, cid: int, releve: Releve, auteur: str) -> dict:
        """Relevé venu d'un fichier (script de collecte) : même rangement et même historique qu'une collecte."""
        with travaux.en_cours("collecte"):
            return self._importer(cid, releve, auteur)

    def _importer(self, cid: int, releve: Releve, auteur: str) -> dict:
        self.verifier_place()
        self.verifier_quota(cid)
        t0 = maintenant()
        with self._verrou:                      # compté et inscrit d'un seul geste : pas de course entre deux envois
            n = self.base.un("SELECT count(*) AS n FROM collectes WHERE cible_id=? AND declencheur='import' AND debut>?",
                             (cid, t0 - 3600))["n"]
            if n >= IMPORTS_HEURE:
                raise ErreurConnecteur("import.trop_frequent",
                                       f"{IMPORTS_HEURE} imports au plus par cible et par heure")
            col = self.base.ecrire("INSERT INTO collectes (cible_id, debut, etat, declencheur, auteur) "
                                   "VALUES (?, ?, 'en_cours', 'import', ?)", (cid, t0, auteur))
        self.base.ecrire("UPDATE cibles SET derniere_tentative=? WHERE id=?", (t0, cid))
        return self._terminer(cid, col, releve, auteur)

    def verifier_place(self) -> None:
        """Refuse de ranger une collecte quand le disque des données a moins de ESPACE_MIN (ou 5 %) de libre : chaque
        collecte d'objets nouveaux ajoute des objets (gardés `oubli_disparus_jours`), de l'historique et de l'index ;
        un équipement hostile qui change toutes ses références, ou des imports en boucle, rempliraient le disque de
        l'appliance (revue 0.0.1 KL-ATK-07). La purge et la consultation continuent de fonctionner."""
        try:
            u = shutil.disk_usage(self.base.fichier.parent)
        except OSError:
            return
        if u.free < max(ESPACE_MIN, u.total // 20):
            raise ErreurConnecteur("collecte.disque_plein",
                                   f"espace disque insuffisant ({u.free // 1048576} Mio libres) : collecte non rangée")

    def collecte(self, col: int) -> dict:
        r = self.base.un("SELECT c.*, k.nom AS cible FROM collectes c LEFT JOIN cibles k ON k.id=c.cible_id "
                         "WHERE c.id=?", (col,))
        r["totaux"] = dj(r["totaux"], {})
        r["avertissements"] = dj(r["avertissements"], [])
        return r

    # ------------------------------------------------------------------------------------- rangement
    def enregistrer(self, cid: int, col: int | None, releve: Releve, auteur: str = "") -> dict:
        t = maintenant()
        tot = {"objets": len(releve.objets), "liens": len(releve.liens), "ajouts": 0, "modifications": 0,
               "disparitions": 0, "reapparitions": 0, "liens_ajoutes": 0, "liens_retires": 0}
        with self.base.transaction() as c:
            exist = {(r["type"], r["ref"]): dict(r) for r in c.execute(
                "SELECT id, type, ref, nom, attributs, sceau, present FROM objets WHERE cible_id=?", (cid,))}
            premiere = not exist
            ids: dict[tuple[str, str], int] = {}
            touches: list[int] = []

            def changement(oid, typ, nom, nature, diff):
                if not premiere:
                    c.execute("INSERT INTO changements (date, collecte_id, cible_id, objet_id, objet_type, objet_nom, "
                              "nature, diff, auteur) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                              (t, col, cid, oid, typ, nom, nature, j(_ligne(diff)), auteur))

            for o in releve.objets:
                k = (o.type, o.ref)
                s = sceau(o.attributs)
                a = exist.get(k)
                if a is None:
                    cur = c.execute("INSERT INTO objets (cible_id, type, ref, nom, attributs, mesures, sceau, present, "
                                    "premier_vu, dernier_vu) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
                                    (cid, o.type, o.ref, o.nom, j(o.attributs), j(o.mesures), s, t, t))
                    oid = cur.lastrowid
                    tot["ajouts"] += 1
                    changement(oid, o.type, o.nom, "ajout",
                               {kk: [None, _borne(v)] for kk, v in sorted(o.attributs.items())})
                    touches.append(oid)
                else:
                    oid = a["id"]
                    if not a["present"]:
                        tot["reapparitions"] += 1
                        changement(oid, o.type, o.nom, "reapparition", {})
                    if a["sceau"] != s or a["nom"] != o.nom:
                        d = difference(dj(a["attributs"], {}), o.attributs)
                        if a["nom"] != o.nom:
                            d["nom"] = [a["nom"], o.nom]
                        if d:
                            tot["modifications"] += 1
                            changement(oid, o.type, o.nom, "modification", d)
                        touches.append(oid)
                    elif not a["present"]:
                        touches.append(oid)
                    c.execute("UPDATE objets SET nom=?, attributs=?, mesures=?, sceau=?, present=1, dernier_vu=?, "
                              "disparu_le=NULL WHERE id=?", (o.nom, j(o.attributs), j(o.mesures), s, t, oid))
                ids[k] = oid
            for k, a in exist.items():
                if k not in ids and a["present"]:
                    c.execute("UPDATE objets SET present=0, disparu_le=? WHERE id=?", (t, a["id"]))
                    tot["disparitions"] += 1
                    changement(a["id"], a["type"], a["nom"], "disparition", {})
            # liens relevés par cette cible
            voulus = {}
            for li in releve.liens:
                s_id, d_id = ids[li.source], ids[li.dest]
                voulus[(s_id, li.type, d_id)] = li.attributs
            actuels = {(r["source_id"], r["type"], r["dest_id"]): dict(r) for r in c.execute(
                "SELECT id, source_id, type, dest_id, present, attributs FROM liens WHERE cible_id=? AND "
                "origine='collecte'", (cid,))}
            noms = {v: k for k, v in ids.items()}
            for k, attrs in voulus.items():
                a = actuels.get(k)
                if a is None:
                    c.execute("INSERT INTO liens (source_id, type, dest_id, origine, cible_id, attributs, present, "
                              "premier_vu, dernier_vu) VALUES (?, ?, ?, 'collecte', ?, ?, 1, ?, ?)",
                              (k[0], k[1], k[2], cid, j(attrs), t, t))
                elif not a["present"] or a["attributs"] != j(attrs):
                    c.execute("UPDATE liens SET present=1, attributs=?, dernier_vu=? WHERE id=?", (j(attrs), t, a["id"]))
                else:
                    c.execute("UPDATE liens SET dernier_vu=? WHERE id=?", (t, a["id"]))
                if a is None or not a["present"]:
                    tot["liens_ajoutes"] += 1
                    self._changement_lien(c, t, col, cid, k, "lien_ajout", "collecte", noms, auteur, premiere)
            for k, a in actuels.items():
                if k not in voulus and a["present"]:
                    c.execute("UPDATE liens SET present=0 WHERE id=?", (a["id"],))
                    tot["liens_retires"] += 1
                    self._changement_lien(c, t, col, cid, k, "lien_retrait", "collecte", noms, auteur, premiere)
            if premiere:
                c.execute("INSERT INTO changements (date, collecte_id, cible_id, objet_id, objet_type, objet_nom, "
                          "nature, diff, auteur) VALUES (?, ?, ?, NULL, 'cible', ?, 'premiere_collecte', ?, ?)",
                          (t, col, cid, self._nom_cible(c, cid), j({"objets": [None, tot["objets"]],
                                                                    "liens": [None, tot["liens"]]}), auteur))
            for oid in touches:
                self._indexer(c, oid)
        return tot

    @staticmethod
    def _nom_cible(c, cid) -> str:
        r = c.execute("SELECT nom FROM cibles WHERE id=?", (cid,)).fetchone()
        return r["nom"] if r else str(cid)

    @staticmethod
    def _changement_lien(c, t, col, cid, k, nature, origine, noms, auteur, premiere=False):
        if premiere:
            return
        s_id, typ, d_id = k
        rs = c.execute("SELECT type, nom FROM objets WHERE id=?", (s_id,)).fetchone()
        rd = c.execute("SELECT type, nom FROM objets WHERE id=?", (d_id,)).fetchone()
        if rs is None or rd is None:
            return
        c.execute("INSERT INTO changements (date, collecte_id, cible_id, objet_id, objet_type, objet_nom, nature, diff, "
                  "auteur) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (t, col, cid, s_id, rs["type"], rs["nom"], nature,
                   j({"lien": typ, "autre_id": d_id, "autre": rd["nom"], "autre_type": rd["type"], "origine": origine}),
                   auteur))

    @staticmethod
    def _indexer(c, oid: int) -> None:
        r = c.execute("SELECT id, type, nom, attributs FROM objets WHERE id=?", (oid,)).fetchone()
        c.execute("DELETE FROM recherche WHERE rowid=?", (oid,))
        if r is not None:
            c.execute("INSERT INTO recherche (rowid, nom, type, texte) VALUES (?, ?, ?, ?)",
                      (oid, r["nom"], r["type"], texte_recherche({"attributs": dj(r["attributs"], {})})))

    # ------------------------------------------------------------------------------------- corrélation
    def correler(self) -> dict:
        """Recalcule les liens déduits (câbles LLDP / CDP, adresses MAC vues, même matériel) ; historise les écarts."""
        with self._correlation:
            voulus = self._liens_deduits()
            t = maintenant()
            tot = {"ajoutes": 0, "retires": 0}
            with self.base.transaction() as c:
                actuels = {(r["source_id"], r["type"], r["dest_id"]): dict(r) for r in c.execute(
                    "SELECT id, source_id, type, dest_id, present, attributs FROM liens WHERE origine='deduit'")}
                for k, attrs in voulus.items():
                    a = actuels.get(k)
                    if a is None:
                        c.execute("INSERT INTO liens (source_id, type, dest_id, origine, attributs, present, "
                                  "premier_vu, dernier_vu) VALUES (?, ?, ?, 'deduit', ?, 1, ?, ?)",
                                  (k[0], k[1], k[2], j(attrs), t, t))
                    else:
                        c.execute("UPDATE liens SET present=1, attributs=?, dernier_vu=? WHERE id=?",
                                  (j(attrs), t, a["id"]))
                    if a is None or not a["present"]:
                        tot["ajoutes"] += 1
                        self._changement_lien(c, t, None, None, k, "lien_ajout", "deduit", {}, "")
                for k, a in actuels.items():
                    if k not in voulus and a["present"]:
                        c.execute("UPDATE liens SET present=0 WHERE id=?", (a["id"],))
                        tot["retires"] += 1
                        self._changement_lien(c, t, None, None, k, "lien_retrait", "deduit", {}, "")
            return tot

    def _liens_deduits(self) -> dict:
        objets = {r["id"]: r | {"a": dj(r["attributs"], {}), "m": dj(r["mesures"], {})} for r in self.base.lire(
            "SELECT id, cible_id, type, nom, attributs, mesures FROM objets WHERE present=1")}
        parent: dict[int, int] = {}            # interface / port → équipement
        for r in self.base.lire("SELECT source_id, dest_id FROM liens WHERE type='interface_de' AND present=1"):
            parent[r["source_id"]] = r["dest_id"]
        ports_de: dict[int, list[int]] = {}
        for p, e in parent.items():
            ports_de.setdefault(e, []).append(p)
        equipements = [o for o in objets.values() if o["type"] in ("switch", "hote", "serveur", "baie", "bmc")]
        par_nom: dict[str, list[int]] = {}
        par_mac: dict[str, set[int]] = {}
        for o in equipements:
            for n in {nom_court(o["nom"]), nom_court(o["a"].get("nom_systeme")), _txt(o["nom"]).lower()}:
                if n:
                    par_nom.setdefault(n, []).append(o["id"])
            for m in _lst(o["a"].get("macs")):
                par_mac.setdefault(m, set()).add(o["id"])
            ch = normaliser_mac(o["a"].get("chassis"))
            if ch:
                par_mac.setdefault(ch, set()).add(o["id"])
        mac_objets: dict[str, set[int]] = {}
        for o in objets.values():
            if o["type"] in ("interface", "vm", "conteneur", "bmc"):
                for m in _lst(o["a"].get("macs")):
                    mac_objets.setdefault(m, set()).add(o["id"])
        for pid, eid in parent.items():                     # une interface désigne aussi son équipement
            for m in _lst(objets.get(pid, {}).get("a", {}).get("macs")):
                par_mac.setdefault(m, set()).add(eid)

        # Cibles « import » : un fichier déposé par un opérateur ; les autres ont une identité approuvée par un
        # administrateur. À égalité, un objet collecté l'emporte sur un objet importé : un fichier ne peut ni prendre
        # la place d'un équipement collecté ni, par homonymie, faire disparaître ses liens (KL-ATK-05).
        imports = {r["id"] for r in self.base.lire("SELECT id FROM cibles WHERE type='import'")}

        def importe(i: int) -> bool:
            return objets[i]["cible_id"] in imports

        def surs(ids: set[int]) -> set[int]:
            return {i for i in ids if not importe(i)} or set(ids)

        def cles(o: dict) -> set[tuple]:
            s = _txt(o["a"].get("serie")).strip().lower()
            u = _txt(o["a"].get("uuid")).strip().lower()
            return ({("s", s)} if s not in SERIES_BIDON else set()) | ({("u", u)} if len(u) >= 16 else set())

        macs_equip: dict[int, set[str]] = {}
        for m, es in par_mac.items():
            for e in es:
                macs_equip.setdefault(e, set()).add(m)

        def meme_equipement(a: int, b: int) -> bool:
            """Un même matériel vu par deux cibles (vCenter et BMC, SNMP et SSH) : série, UUID ou MAC en commun."""
            if a == b:
                return True
            if a not in objets or b not in objets:
                return False
            return bool(cles(objets[a]) & cles(objets[b]) or macs_equip.get(a, set()) & macs_equip.get(b, set()))

        voulus: dict[tuple[int, str, int], dict] = {}

        def cable(x: int, y: int, attrs: dict):
            a, b = sorted((x, y))
            k = (a, "cable", b)
            if k in voulus:
                vus = set(voulus[k].get("vu_par", [])) | set(attrs.get("vu_par", []))
                voulus[k]["vu_par"] = sorted(vus)
                voulus[k]["protocoles"] = sorted(set(voulus[k]["protocoles"]) | set(attrs["protocoles"]))
            else:
                voulus[k] = attrs

        def designes(v: dict) -> set[int]:
            equip = set()
            for n in {nom_court(v.get("systeme")), _txt(v.get("systeme")).lower()}:
                if n:
                    equip |= set(par_nom.get(n, []))
            ch = normaliser_mac(v.get("chassis"))
            if ch:
                equip |= par_mac.get(ch, set())
            return equip

        # 1. câbles LLDP / CDP
        seuls: dict[int, set[int]] = {}         # port sans voisin connu → ports qui s'y disent branchés
        for o in objets.values():
            if o["type"] not in ("interface", "port_switch"):
                continue
            for v in _lst(o["a"].get("voisins")):
                if not isinstance(v, dict):
                    continue
                equip = surs(designes(v) - {parent.get(o["id"])})
                if len(equip) != 1:
                    continue                                 # inconnu ou ambigu : pas de câble inventé
                eid = next(iter(equip))
                port = self._port_distant(v, ports_de.get(eid, []), objets)
                if port is None or port == o["id"]:
                    continue
                # Le port d'en face voit lui-même un voisin LLDP / CDP qui n'est pas cet équipement : l'annonce est
                # contredite (équipement ou fichier importé qui se déclare branché sur le port d'un autre), pas de
                # câble (revue 0.0.1 KL-ATK-05). Un port d'en face sans voisin connu garde le câble vu d'un seul côté.
                siens = [x for x in _lst(objets[port]["a"].get("voisins")) if isinstance(x, dict)]
                if siens and parent.get(o["id"], o["id"]) not in set().union(*(designes(x) for x in siens)):
                    continue
                if not siens:
                    seuls.setdefault(port, set()).add(o["id"])
                cable(o["id"], port, {"protocoles": [_txt(v.get("protocole"))[:20] or "lldp"], "vu_par": [o["id"]]})
        # Un port physique n'a qu'un câble : plusieurs équipements différents qui se disent branchés sur le même port
        # muet se contredisent. Les annonces de cibles collectées l'emportent sur celles des fichiers ; s'il en reste
        # de plusieurs équipements, aucun câble (KL-ATK-05).
        for port, annonces in seuls.items():
            gardees = surs(annonces)
            equips = [parent.get(x, x) for x in gardees]
            if any(not meme_equipement(equips[0], e) for e in equips[1:]):
                gardees = set()
            gardees |= {x for x in annonces if any(meme_equipement(parent.get(x, x), parent.get(y, y))
                                                   for y in gardees)}
            for x in annonces - gardees:
                a, b = sorted((x, port))
                voulus.pop((a, "cable", b), None)
        cables_de: dict[int, set[int]] = {}
        manuels = [(r["a_id"], "cable", r["b_id"]) for r in self.base.lire("SELECT a_id, b_id FROM cables")]
        for (a, _t, b) in list(voulus) + manuels:
            cables_de.setdefault(a, set()).add(b)
            cables_de.setdefault(b, set()).add(a)

        # 2. adresses MAC vues sur les ports d'accès
        vues: dict[str, set[int]] = {}
        seuil = int((self.reglages() or {}).get("macs_max_port", 3))
        for o in objets.values():
            if o["type"] != "port_switch":
                continue
            macs = _lst(o["m"].get("macs_vues"))
            if not macs or len(macs) > seuil:
                continue
            vers_switch = any(objets.get(parent.get(p, -1), {}).get("type") == "switch" or
                              objets.get(p, {}).get("type") == "port_switch" for p in cables_de.get(o["id"], ()))
            if vers_switch:
                continue
            for m in {normaliser_mac(m) for m in macs} - {None, ""}:
                vues.setdefault(m, set()).add(o["id"])

        def switch(p: int) -> int:
            return parent.get(p, p)

        # Câbles dont l'équipement témoigne lui-même (il voit le switch) ou déclarés à la main : un switch ne peut pas
        # confirmer seul sa propre annonce.
        temoins: dict[int, set[int]] = {}      # équipement ou port → switchs auxquels il est câblé
        relies: set[frozenset] = {frozenset((switch(a), switch(b))) for a, _t, b in manuels}
        for (a, t, b), at in voulus.items():
            if t == "cable" and len(at.get("vu_par", [])) > 1:
                relies.add(frozenset((switch(a), switch(b))))
        for a, b, vu in [(a, b, set(at.get("vu_par", []))) for (a, t, b), at in voulus.items() if t == "cable"] + \
                [(a, b, {a, b}) for a, _t, b in manuels]:
            for ici, la in ((a, b), (b, a)):
                if ici in vu and objets.get(la, {}).get("type") == "port_switch":
                    temoins.setdefault(ici, set()).add(switch(la))
                    temoins.setdefault(switch(ici), set()).add(switch(la))
        hote_de = {r["source_id"]: r["dest_id"] for r in self.base.lire(
            "SELECT source_id, dest_id FROM liens WHERE type='heberge_par' AND present=1")}

        def meme_attache(p: int, q: int) -> bool:
            """Deux ports pour une seule attache : même switch ; même switch relevé par deux cibles (même nom de
            port) ; même agrégat Po<n> de deux switchs reliés entre eux (vPC, VLT, MLAG)."""
            if switch(p) == switch(q):
                return True
            np, nq = port_canonique(objets[p]["nom"]), port_canonique(objets[q]["nom"])
            return np == nq and (meme_equipement(switch(p), switch(q)) or
                                 bool(re.fullmatch(r"po\d+", np)) and frozenset((switch(p), switch(q))) in relies)

        for m, ports in vues.items():
            for x in mac_objets.get(m, ()):
                # Une adresse n'est branchée qu'à un endroit. L'interface qui voit elle-même son switch tranche ;
                # sinon, vue en accès sur deux switchs à la fois, seuls ceux que l'équipement voit sont gardés, et
                # sans témoin aucun lien : l'un des deux se trompe ou ment (KL2-ATK-05).
                vus = {p for p in ports if any(meme_equipement(switch(p), s) for s in temoins.get(x, ()))}
                if temoins.get(x) and objets[x]["type"] == "interface":
                    retenus = vus
                else:
                    un = min(ports)
                    retenus = ports
                    if not all(meme_attache(p, un) for p in ports):
                        eq = temoins.get(parent.get(x, hote_de.get(x, x)), ())
                        retenus = {p for p in ports if any(meme_equipement(switch(p), s) for s in eq)}
                for p in retenus:
                    if x != p:
                        voulus[(x, "mac_vue_sur", p)] = {"mac": m}

        # 3. même matériel (BMC ↔ hyperviseur)
        index: dict[tuple, list[int]] = {}
        for o in objets.values():
            if o["type"] == "hote":
                for k in cles(o):
                    index.setdefault(k, []).append(o["id"])
        for o in objets.values():
            if o["type"] == "serveur":
                trouves = surs({h for k in cles(o) for h in index.get(k, [])})
                if len(trouves) == 1:
                    voulus[(o["id"], "meme_materiel", next(iter(trouves)))] = {}
        return voulus

    @staticmethod
    def _port_distant(v: dict, ports: list[int], objets: dict) -> int | None:
        cible_mac = normaliser_mac(v.get("port"))
        canon = {port_canonique(v.get("port")), port_canonique(v.get("port_desc"))} - {""}
        trouves = []
        for p in ports:
            o = objets.get(p)
            if o is None:
                continue
            a = o["a"]
            if cible_mac and cible_mac in _lst(a.get("macs")):
                trouves.append(p)
                continue
            noms = {port_canonique(o["nom"]), port_canonique(a.get("nom_court")), port_canonique(a.get("description")),
                    port_canonique(a.get("alias"))} - {""}
            if canon & noms:
                trouves.append(p)
        return trouves[0] if len(trouves) == 1 else None

    # ------------------------------------------------------------------------------------- câbles déclarés
    CABLABLES = ("interface", "port_switch")

    def cabler(self, a_id: int, b_id: int, etiquette: str, note: str, auteur: str) -> dict:
        """Câble déclaré à la main entre deux ports (interface d'équipement ou port de switch) : écrit seulement
        dans la base de kompendo (jamais sur un équipement), miroir dans `liens` (origine « manuel »), historisé."""
        if a_id == b_id:
            raise ErreurConnecteur("kl.invalide", "un câble relie deux ports différents")
        a_id, b_id = sorted((int(a_id), int(b_id)))
        t = maintenant()
        with self.base.transaction() as c:
            for oid in (a_id, b_id):
                r = c.execute("SELECT type FROM objets WHERE id=?", (oid,)).fetchone()
                if r is None:
                    raise ErreurConnecteur("kl.introuvable", "port introuvable")
                if r["type"] not in self.CABLABLES:
                    raise ErreurConnecteur("kl.invalide", "un câble relie une interface ou un port de switch")
            if c.execute("SELECT 1 FROM cables WHERE a_id=? AND b_id=?", (a_id, b_id)).fetchone():
                raise ErreurConnecteur("kl.existe", "câble déjà déclaré")
            cid = c.execute("INSERT INTO cables (a_id, b_id, etiquette, note, auteur, cree) VALUES (?, ?, ?, ?, ?, ?)",
                            (a_id, b_id, etiquette, note, auteur, t)).lastrowid
            c.execute("INSERT INTO liens (source_id, type, dest_id, origine, attributs, present, premier_vu, dernier_vu)"
                      " VALUES (?, 'cable', ?, 'manuel', ?, 1, ?, ?) ON CONFLICT (source_id, type, dest_id, origine) "
                      "DO UPDATE SET present=1, attributs=excluded.attributs, dernier_vu=excluded.dernier_vu",
                      (a_id, b_id, j({"etiquette": etiquette, "cable_id": cid}), t, t))
            self._changement_lien(c, t, None, None, (a_id, "cable", b_id), "lien_ajout", "manuel", {}, auteur)
        return self.cable(cid)

    def cable(self, cid: int) -> dict | None:
        return self.base.un("SELECT k.*, a.nom AS a_nom, b.nom AS b_nom FROM cables k JOIN objets a ON a.id=k.a_id "
                            "JOIN objets b ON b.id=k.b_id WHERE k.id=?", (cid,))

    def decabler(self, cid: int, auteur: str) -> None:
        t = maintenant()
        with self.base.transaction() as c:
            r = c.execute("SELECT a_id, b_id FROM cables WHERE id=?", (cid,)).fetchone()
            if r is None:
                raise ErreurConnecteur("kl.introuvable", "câble introuvable")
            c.execute("DELETE FROM cables WHERE id=?", (cid,))
            c.execute("DELETE FROM liens WHERE source_id=? AND dest_id=? AND type='cable' AND origine='manuel'",
                      (r["a_id"], r["b_id"]))
            self._changement_lien(c, t, None, None, (r["a_id"], "cable", r["b_id"]), "lien_retrait", "manuel", {},
                                  auteur)

    # ------------------------------------------------------------------------------------- purge
    def purger(self, conservation_jours: int, oubli_disparus_jours: int) -> None:
        t = maintenant()
        self.base.ecrire("DELETE FROM changements WHERE date < ?", (t - conservation_jours * 86400,))
        # la dernière collecte de chaque cible reste ; celles d'une cible supprimée (cible_id NULL) partent à l'échéance
        self.base.ecrire("DELETE FROM collectes WHERE fin IS NOT NULL AND fin < ? AND id NOT IN "
                         "(SELECT max(id) FROM collectes WHERE cible_id IS NOT NULL GROUP BY cible_id)",
                         (t - conservation_jours * 86400,))
        vieux = [r["id"] for r in self.base.lire("SELECT id FROM objets WHERE present=0 AND disparu_le < ?",
                                                 (t - oubli_disparus_jours * 86400,))]
        if vieux:
            with self.base.transaction() as c:
                for oid in vieux:
                    c.execute("DELETE FROM recherche WHERE rowid=?", (oid,))
                    c.execute("DELETE FROM objets WHERE id=?", (oid,))


__all__ = ["Inventaire", "LIENS_DEDUITS", "difference", "port_canonique", "nom_court", "sceau"]
