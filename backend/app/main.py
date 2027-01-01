# SPDX-License-Identifier: AGPL-3.0-or-later
"""kompendo — API FastAPI + interface : dossier d'exploitation automatique (DTSI). Inventaire relevé en lecture
seule (vSphere, Proxmox VE, XCP-ng, KVM / Linux, Hyper-V par fichier de collecte, switchs en SNMP ou SSH, BMC et
baies Redfish / Swordfish, export kartovia), câblage déduit de LLDP / CDP et des tables MAC, schémas générés ; à
partir de cet inventaire, dossiers d'exploitation en Word et PDF selon un modèle modifiable, versions figées
régénérées à chaque changement ou selon une planification, différences entre deux versions.

Administration commune : ksocle (copie figée dans app/_vendor) — premier démarrage, Accès & sécurité, Système,
Mises à jour, Sécurité, Configuration (fichier unique : section `settings`), Alertes, Journal d'audit, Sauvegarde de
l'application (.kbak), Ports, À propos. Tables du socle dans <données>/socle.sqlite, celles de kompendo dans
<données>/kompendo.sqlite.

API : /api/v1/* ; sans identité : 401 (public : /api/v1/health). Rôles : reader (consultation, schémas, export) ⊂
operator (+ lancer une collecte, importer un fichier de collecte, déclarer ou retirer un câble, créer et modifier
modèles et dossiers, générer une version) ⊂ admin (tout le reste : cibles et identifiants, réglages, suppression
d'un modèle ou d'un dossier).

Aucune route n'écrit sur un équipement : les seules écritures sont dans la base de kompendo."""
from __future__ import annotations

import asyncio
import csv
import functools
import datetime as dt
import hashlib
import inspect
import io
import ipaddress
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path

import ksocle
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from ksocle.admin import Appli, Socle, restauration_au_demarrage, assainir_au_demarrage
from ksocle.admin.routes import lire_ports_js
from ksocle.cache import installer_cache

from . import identite, importation, messages, schemas, surveillance, textes
from ksocle.appliance import sante as sante_service
from ksocle.appliance import travaux
from .dossier import modele as dossier_modele
from .dossier.service import Dossiers, ErreurDossier
from .coffre import Coffre, ErreurCoffre, cle_maitresse, verifier_temoin
from .connecteurs import TYPES_LIENS, TYPES_OBJETS, ErreurConnecteur, charger, normaliser_mac
from .db import Base, chemin, dj, j, maintenant
from .inventaire import Inventaire
from .snmp import normaliser_moteur
from .ssh import normaliser_empreinte as normaliser_cle_hote
from .transport import normaliser_empreinte

VERSION = "0.0.1-alpha"
HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"
# scripts de collecte : <dépôt>/collecteurs en développement, /app/app/collecteurs dans l'image
COLLECTEURS = HERE / "collecteurs" if (HERE / "collecteurs").is_dir() else HERE.parent.parent / "collecteurs"
MAX_CORPS = 2 * 1024 * 1024

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("kompendo")
messages.installer()

HOTE_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
PLATEFORMES = ("vmware", "proxmox", "hyperv", "xcpng", "kvm", "linux", "bmc", "reseau", "stockage", "autre")
CHAMPS_IDENTIFIANTS = ("utilisateur", "mot_de_passe", "jeton_id", "jeton", "cle_privee", "phrase", "communaute",
                       "auth_protocole", "auth_mdp", "priv_protocole", "priv_mdp")


def secrets_en_fichiers(noms: tuple[str, ...], env=os.environ) -> None:
    """Secrets Docker : <NOM>_FILE lu au démarrage quand <NOM> est vide (4 Kio au plus, absent = erreur)."""
    for nom in noms:
        f = env.get(f"{nom}_FILE", "").strip()
        if not f or env.get(nom, "").strip():
            continue
        with open(f, "rb") as h:
            v = h.read(4097)
        if len(v) > 4096:
            raise RuntimeError(f"{nom}_FILE : fichier de plus de 4 Kio")
        env[nom] = v.decode().strip()


secrets_en_fichiers(("KOMPENDO_CLE_PASSERELLE",))


def donnees() -> Path:
    return Path(os.environ.get("KOMPENDO_DONNEES") or "/data")


# ---------------------------------------------------------------------------------------------- assemblage
DONNEES = donnees()
DONNEES.mkdir(parents=True, exist_ok=True)
os.environ["KOMPENDO_DONNEES"] = str(DONNEES)
os.environ.setdefault("KOMPENDO_DEPOT_MAJ", "komavil/kompendo")
restauration_au_demarrage(DONNEES)                    # restauration posée en attente : avant d'ouvrir les bases
assainir_au_demarrage("kompendo", DONNEES / "socle.sqlite")     # appliance : base écrite machine éteinte, avant de l'ouvrir
base = Base(chemin(DONNEES))
coffre = Coffre(cle_maitresse(DONNEES))
verifier_temoin(coffre, base)
TYPES = charger()
appli = Appli.depuis_env("kompendo", VERSION, base=DONNEES / "socle.sqlite")
appli.confirmer_acces = True             # identité redemandée pour ouvrir un accès, changer ou lire une sauvegarde
appli.corps_max = MAX_CORPS
socle = Socle(appli, surveillance.TITRES)
# script de collecte ou export kartovia : la route compte elle-même (importation.LIMITE_FICHIER)
socle.envois["/api/v1/imports/{cid}"] = None


def reglages() -> dict:
    v = socle.stock.reglage("kompendo_reglages") or {}
    try:
        return surveillance.valider_reglages(v)
    except ValueError:
        return dict(surveillance.REGLAGES_DEFAUT)


def _ecrire_reglages(v: dict) -> None:
    socle.stock.poser("kompendo_reglages", surveillance.valider_reglages(v))


inventaire = Inventaire(base, coffre, TYPES, reglages)
dossiers = Dossiers(base, VERSION, {k: getattr(v, "libelle", k) or k for k, v in TYPES.items()})

socle.config.section("settings", reglages, _ecrire_reglages, surveillance.SCHEMA_REGLAGES)
socle.alertes.verifier = lambda: surveillance.problemes(base, reglages())
socle.alertes.rapport_texte = lambda langue: surveillance.rapport(base, reglages(), langue)
socle.ports = lambda: lire_ports_js(STATIC / "ports-data.js")
socle.publiques |= {"/api/v1/health"}
socle.regles += [
    (("POST",), "/api/v1/run", "operator"),           # lancer une collecte (une cible ou toutes)
    (("POST",), "/api/v1/imports", "operator"),       # importer le fichier d'un script de collecte
    (("POST", "DELETE"), "/api/v1/cables", "operator"),   # câbles déclarés (base kompendo seulement)
    (("POST", "PUT"), "/api/v1/templates", "operator"),   # modèles de dossier (suppression : admin)
    (("POST", "PUT"), "/api/v1/documents", "operator"),   # dossiers, génération (suppression : admin)
]


def _decrire(racine: Path) -> list:
    """Aperçu d'une sauvegarde (.kbak) : contenu de kompendo.sqlite."""
    import sqlite3
    f = racine / "kompendo.sqlite"
    if not f.is_file():
        return []
    c = sqlite3.connect(f"file:{f}?mode=ro", uri=True)
    try:
        return [(fr, en, c.execute(f"SELECT count(*) FROM {t}").fetchone()[0])
                for t, fr, en in (("cibles", "Cibles", "Targets"), ("objets", "Objets inventoriés",
                                                                    "Inventoried objects"),
                                  ("liens", "Liens", "Links"), ("changements", "Changements", "Changes"),
                                  ("collectes", "Collectes", "Collections"), ("cables", "Câbles déclarés",
                                                                              "Declared cables"),
                                  ("modeles", "Modèles de dossier", "Document templates"),
                                  ("dossiers", "Dossiers", "Documents"),
                                  ("versions", "Versions de dossier", "Document versions"))]
    except sqlite3.Error:
        return []
    finally:
        c.close()


socle.sauvegarde.decrire = _decrire


def _durcissement() -> list[dict]:
    return [{"id": "kompendo_coffre", "etat": "ok", "titre_fr": "Identifiants chiffrés",
             "titre_en": "Encrypted credentials",
             "detail_fr": "mots de passe, jetons, clés SSH et secrets SNMPv3 des cibles : AES-256-GCM",
             "detail_en": "target passwords, tokens, SSH keys and SNMPv3 secrets: AES-256-GCM"},
            {"id": "kompendo_identite", "etat": "ok", "titre_fr": "Connexions aux équipements vérifiées",
             "titre_en": "Verified device connections",
             "detail_fr": "certificat, clé d'hôte ou moteur SNMPv3 approuvés avant tout envoi d'identifiant",
             "detail_en": "approved certificate, host key or SNMPv3 engine before any credential is sent"},
            {"id": "kompendo_lecture_seule", "etat": "ok", "titre_fr": "Lecture seule sur les équipements",
             "titre_en": "Read-only on devices",
             "detail_fr": "aucune méthode d'écriture dans les connecteurs (GET, get_all_records, commandes show, "
                          "SNMP GET / GETNEXT / GETBULK)",
             "detail_en": "no write method in connectors (GET, get_all_records, show commands, SNMP GET / GETNEXT / "
                          "GETBULK)"}]


socle.securite.durcissement = _durcissement


# ---------------------------------------------------------------------------------------------- tâches de fond
def collecter_dues() -> int:
    if travaux.en_pause():               # mise à jour en train d'être mise en service : au tour suivant
        return 0
    r = reglages()
    h = r["intervalle_collecte_h"] * 3600
    t = maintenant()
    n = 0
    for c in base.lire("SELECT id, type, derniere_collecte, derniere_tentative FROM cibles WHERE actif=1"):
        if travaux.en_pause():
            return n
        if c["type"] == "import":
            continue                     # fichiers importés : rangés à chaque import
        # une cible en échec n'est retentée qu'après min(intervalle, 1 h) : jamais de boucle de collectes
        if c["derniere_tentative"] is not None and t - c["derniere_tentative"] < min(h, 3600):
            continue
        if c["derniere_collecte"] is None or t - c["derniere_collecte"] >= h:
            try:
                inventaire.collecter(c["id"], "auto", "")
            except ErreurConnecteur:
                continue                 # déjà en cours (collecte manuelle)
            n += 1
    inventaire.purger(r["conservation_jours"], r["oubli_disparus_jours"])
    return n


async def boucle_collecte():
    """Collectes dues toutes les 5 min."""
    await asyncio.sleep(30)
    while True:
        try:
            await asyncio.to_thread(collecter_dues)
        except Exception:
            log.exception("tour de collecte en échec")
        await asyncio.sleep(300)


async def boucle_dossiers():
    """Dossiers dus (changement après une collecte, échéances) toutes les minutes ; tâche à part : une génération
    longue ne retarde jamais les collectes planifiées (revue KP-ATK-01)."""
    await asyncio.sleep(45)
    while True:
        try:
            await asyncio.to_thread(dossiers.tour)
        except Exception:
            log.exception("tour des dossiers en échec")
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(_app):
    socle.demarre = time.time()
    # ici et pas à l'import : kompendo-ctl importe ce module pendant que le service tourne
    travaux.demarrer(DONNEES, "kompendo")
    base.ecrire("UPDATE collectes SET fin=?, etat='erreur', erreur_cle='collecte.interrompue', erreur='service arrêté "
                "pendant la collecte' WHERE etat='en_cours'", (maintenant(),))
    log.info("kompendo %s : %d connecteur(s)", VERSION, len(TYPES))
    app.state.taches = taches = [asyncio.create_task(x) for x in (
        sante_service.relancee(socle.maj.boucle), socle.alertes.boucle(), socle.sauvegarde.boucle(), sante_service.relancee(socle.securite.boucle), sante_service.relancee(socle.coupure.boucle), boucle_collecte(), boucle_dossiers())]
    yield
    for t in taches:
        t.cancel()


travaux.suivre_sauvegarde(socle.sauvegarde)
app = FastAPI(title="kompendo", version=VERSION, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
socle.installer(app)

# appliance immuable (.iso / .ova) : page Système immuable, relais du moteur root (absent dans le conteneur)
from ksocle.appliance.page import installer as installer_immuable  # noqa: E402

immuable = installer_immuable(app, socle, "kompendo")
# administration du système de l'appliance : réservée à une personne, jamais à un jeton d'API (comme kuvago)
socle.humains.append((("POST", "PUT", "PATCH", "DELETE"), "/api/v1/immuable", False))
# réponses de l'API (inventaire, adresses, journal) jamais gardées par le navigateur ni un mandataire : no-store
# (ASVS 8.2.1, revue 0.0.1 KL-APP-02), posé avant le no-cache des fichiers d'interface (servis à la racine)
installer_cache(app, prefixes=("/api/",), pages=(), valeur="no-store")
installer_cache(app, prefixes=("/",), pages=())


@app.middleware("http")
async def hsts(request: Request, suite):
    """HTTPS (appliance : uvicorn sert le certificat ; Docker : X-Forwarded-Proto d'un mandataire autorisé) :
    Strict-Transport-Security, un an, sans includeSubDomains (le domaine de l'appliance peut porter d'autres sites)
    — ASVS 14.4.5, revue 0.0.1 KL-APP-06."""
    rep = await suite(request)
    if request.url.scheme == "https":
        rep.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return rep


def route(methode: str, *chemins: str):
    def deco(f):
        if inspect.iscoroutinefunction(f):
            @functools.wraps(f)
            async def servi(*a, **k):
                return textes.reponse(await f(*a, **k), messages.CHAMPS_MOTEUR)
        else:
            @functools.wraps(f)
            def servi(*a, **k):
                return textes.reponse(f(*a, **k), messages.CHAMPS_MOTEUR)
        for c in chemins:
            app.add_api_route(c, servi, methods=[methode])
        return f
    return deco


def ident(request: Request):
    return request.state.identite


def _ip(request: Request) -> str:
    return request.client.host if request.client else ""


def audit_journal(request: Request, action: str, objet: str = "", detail=None, resultat: str = "ok") -> None:
    i = ident(request)
    socle.audit.ecrire(i.utilisateur if i else "?", i.methode if i else "", action, objet, detail, resultat,
                       _ip(request))


async def lire_borne(request: Request, maxi: int, cle: str, taille: str) -> bytes:
    """Corps de la requête lu en flux et compté : refus 413 dès que `maxi` est dépassé, sans tout charger en
    mémoire ; Content-Length annoncé trop grand refusé avant toute lecture."""
    lg = request.headers.get("content-length", "")
    if lg.isdigit() and int(lg) > maxi:
        raise messages.refus(413, cle, max=taille)
    morceaux, n = [], 0
    async for m in request.stream():
        n += len(m)
        if n > maxi:
            raise messages.refus(413, cle, max=taille)
        morceaux.append(m)
    return b"".join(morceaux)


async def corps(request: Request) -> dict:
    brut = await lire_borne(request, MAX_CORPS, "kl.trop_gros", "2 Mio")
    if not brut:
        return {}
    try:
        d = json.loads(brut)
    except (ValueError, RecursionError):
        raise messages.refus(400, "kl.invalide", "JSON illisible") from None
    if not isinstance(d, dict):
        raise messages.refus(400, "kl.invalide", "objet JSON attendu")
    if not importation.utf8_valide(d):
        raise messages.refus(400, "kl.invalide", "demi-codet UTF-16 isolé (\\uD800-\\uDFFF) refusé")
    return d


def th(f, *a, **k):
    return asyncio.to_thread(f, *a, **k)


OPTIONS_BOOLEENNES = ("v2c_accepte", "md5_accepte")


def _err(e: Exception, code: int = 422):
    """Erreur d'un moteur → réponse lisible."""
    cle = getattr(e, "cle", "kl.invalide")
    return messages.refus(code, cle, getattr(e, "detail", str(e)))


def _entier(v, quoi: str, mini: int, maxi: int) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise messages.refus(400, "kl.invalide", f"{quoi} : entier") from None
    if isinstance(v, bool) or not mini <= n <= maxi:
        raise messages.refus(400, "kl.invalide", f"{quoi} : {mini} à {maxi}")
    return n


def _borne(v, mini: int, maxi: int, defaut: int) -> int:
    try:
        return max(mini, min(int(v), maxi))
    except (TypeError, ValueError):
        return defaut


# ---------------------------------------------------------------------------------------------- santé, types
@route("GET", "/api/v1/health")
def sante():
    return sante_service.reponse({"version": VERSION, "appli": "kompendo"},
                                 [lambda: base.un("SELECT count(*) AS n FROM cibles"), lambda: socle.stock.reglage("oidc")],
                                 getattr(app.state, "taches", ()), garde=socle.garde)


@route("GET", "/api/v1/types")
def types():
    return {
        "types": [{"id": k, "libelle": v.libelle, "plateformes": list(v.plateformes), "transport": v.transport,
                   "port": v.port_defaut} for k, v in sorted(TYPES.items())] +
                 [{"id": "import", "libelle": "Fichier importé", "plateformes": list(PLATEFORMES),
                   "transport": "aucun", "port": None}],
        "plateformes": list(PLATEFORMES),
        "objets": {k: {"fr": fr, "en": en} for k, (fr, en) in TYPES_OBJETS.items()},
        "liens": {k: {"fr": fr, "en": en} for k, (fr, en) in TYPES_LIENS.items()},
        "vues": list(schemas.VUES),
        "collecteurs": _collecteurs(),
    }


# ---------------------------------------------------------------------------------------------- tableau de bord
@route("GET", "/api/v1/dashboard")
def tableau():
    tot = surveillance.totaux(base)
    t = maintenant()
    cibles = base.lire("SELECT id, nom, plateforme, type, etat, derniere_collecte, erreur_cle, erreur FROM cibles "
                       "WHERE actif=1 ORDER BY nom")
    par_plateforme: dict[str, dict] = {}
    for c in cibles:
        p = par_plateforme.setdefault(c["plateforme"], {"cibles": 0, "erreur": 0})
        p["cibles"] += 1
        p["erreur"] += c["etat"] == "erreur"
    for r in base.lire("SELECT k.plateforme, count(*) AS n FROM objets o JOIN cibles k ON k.id=o.cible_id WHERE "
                       "o.present=1 GROUP BY k.plateforme"):
        par_plateforme.setdefault(r["plateforme"], {"cibles": 0, "erreur": 0})["objets"] = r["n"]
    natures = {r["nature"]: r["n"] for r in base.lire(
        "SELECT nature, count(*) AS n FROM changements WHERE date>? GROUP BY nature", (t - 7 * 86400,))}
    par_jour = base.lire("SELECT date(date, 'unixepoch', 'localtime') AS jour, count(*) AS n FROM changements "
                         "WHERE date>? GROUP BY jour ORDER BY jour", (t - 30 * 86400,))
    return {
        "totaux": tot, "cibles": cibles, "plateformes": par_plateforme,
        "changements_7j": natures, "changements_par_jour": par_jour,
        "derniers_changements": liste_changements(limite=15)["elements"],
        "problemes": surveillance.problemes(base, reglages()),
        "cables": {r["origine"]: r["n"] for r in base.lire(
            "SELECT origine, count(*) AS n FROM liens WHERE type='cable' AND present=1 GROUP BY origine")},
        # dossiers d'exploitation : dernière version de chacun, versions des 30 derniers jours
        "dossiers": dossiers.dossiers(),
        "versions_30j": base.lire("SELECT v.dossier_id, d.nom, v.numero, v.date, v.declencheur, v.resume FROM versions v "
                                  "JOIN dossiers d ON d.id=v.dossier_id WHERE v.date>? ORDER BY v.date DESC LIMIT 20",
                                  (t - 30 * 86400,)),
    }


# ---------------------------------------------------------------------------------------------- cibles
def _cible_publique(c: dict) -> dict:
    d = {k: v for k, v in c.items() if k != "secret"}
    d["options"] = dj(c.get("options"), {})
    d["identifiants"] = bool(c.get("secret"))
    d["nb_objets"] = base.un("SELECT count(*) AS n FROM objets WHERE cible_id=? AND present=1", (c["id"],))["n"]
    return d


def _valider_hote(h: str) -> str:
    h = (h or "").strip()
    try:
        return str(ipaddress.ip_address(h.strip("[]")))
    except ValueError:
        pass
    if not HOTE_RE.match(h) or ".." in h:
        raise messages.refus(400, "kl.invalide", "nom d'hôte ou adresse IP invalide")
    return h.lower()


def _transport(typ: str) -> str:
    return "aucun" if typ == "import" else TYPES[typ].transport


def _valider_cible(d: dict, ancienne: dict | None = None) -> dict:
    a = ancienne or {}
    nom = str(d.get("nom", a.get("nom", ""))).strip()
    if not 1 <= len(nom) <= 80 or any(ord(ch) < 32 for ch in nom):
        raise messages.refus(400, "kl.invalide", "nom : 1 à 80 caractères")
    typ = d.get("type", a.get("type", ""))
    if typ != "import" and typ not in TYPES:
        raise messages.refus(400, "kl.invalide", f"type : {', '.join(sorted(TYPES))}, import")
    plateforme = d.get("plateforme", a.get("plateforme", "autre"))
    if plateforme not in PLATEFORMES or (typ != "import" and plateforme not in TYPES[typ].plateformes):
        raise messages.refus(400, "kl.invalide", "plateforme inconnue ou non prise en charge par ce type")
    hote, port = None, None
    if typ != "import":
        hote = _valider_hote(d.get("hote", a.get("hote", "")))
        port = d.get("port", a.get("port"))
        port = None if port in ("", None) else _entier(port, "port", 1, 65535)
    verification = d.get("verification", a.get("verification", "epingle"))
    if verification not in ("epingle", "autorite"):
        raise messages.refus(400, "kl.invalide", "vérification : epingle ou autorite")
    autorites_pem = d.get("autorites_pem", a.get("autorites_pem")) or None
    if autorites_pem is not None:
        if not isinstance(autorites_pem, str) or len(autorites_pem) > 200_000 or \
                "-----BEGIN CERTIFICATE-----" not in autorites_pem:
            raise messages.refus(400, "kl.invalide", "autorites_pem : certificats PEM")
        try:
            import ssl
            ssl.create_default_context(cadata=autorites_pem)
        except (ssl.SSLError, ValueError):
            raise messages.refus(400, "certificat", "autorités PEM illisibles") from None
    options = d.get("options", dj(a.get("options"), {})) or {}
    if not isinstance(options, dict) or len(json.dumps(options)) > 4000 or \
            not all(isinstance(k, str) and (v is None or isinstance(v, (str, int, bool))) for k, v in options.items()):
        raise messages.refus(400, "kl.invalide", "options : objet simple de 4 Ko au plus")
    # options de sécurité : un vrai booléen, jamais une chaîne (« false » valait vrai : SNMP v2c ou MD5 acceptés)
    for k in OPTIONS_BOOLEENNES:
        if options.get(k) is not None and not isinstance(options[k], bool):
            raise messages.refus(400, "kl.invalide", f"{k} : true ou false")
    if _transport(typ) == "snmp" and str(options.get("snmp_version") or "3") not in ("2c", "3"):
        raise messages.refus(400, "kl.invalide", "snmp_version : 2c ou 3")
    return {"nom": nom, "type": typ, "plateforme": plateforme, "hote": hote, "port": port,
            "verification": verification, "autorites_pem": autorites_pem, "options": j(options),
            "actif": int(bool(d.get("actif", a.get("actif", True))))}


def _identifiants(d: dict) -> dict | None:
    v = d.get("identifiants")
    if v is None:
        return None
    if not isinstance(v, dict):
        raise messages.refus(400, "kl.invalide", "identifiants : objet")
    propres = {k: str(v[k]) for k in CHAMPS_IDENTIFIANTS if v.get(k)}
    if any(len(x) > (16384 if k == "cle_privee" else 1024) for k, x in propres.items()):
        raise messages.refus(400, "kl.invalide", "identifiant trop long")
    if "cle_privee" in propres:
        from .ssh import charger_cle_privee
        try:
            charger_cle_privee(propres["cle_privee"], propres.get("phrase"))
        except ValueError as e:
            raise messages.refus(400, "kl.invalide", str(e)) from None
    return propres


def _identite(v: dict, d: dict, ancienne: dict | None = None) -> dict:
    """Identité approuvée, exigée pour toute cible jointe par le réseau : empreinte TLS (mode epingle), clé d'hôte
    SSH ou identifiant de moteur SNMPv3. Changer d'hôte ou de port sans redonner l'identité la fait redemander."""
    a = ancienne or {}
    tr = _transport(v["type"])
    meme = (v["hote"], v["port"]) == (a.get("hote"), a.get("port"))
    v["empreinte"], v["cle_hote"], v["moteur_snmp"] = None, None, None
    try:
        if tr == "tls" and v["verification"] == "epingle":
            v["empreinte"] = normaliser_empreinte(str(d.get("empreinte") or (a.get("empreinte") if meme else "")))
        elif tr == "ssh":
            v["cle_hote"] = normaliser_cle_hote(str(d.get("cle_hote") or (a.get("cle_hote") if meme else "")))
        elif tr == "snmp" and str(dj(v["options"], {}).get("snmp_version") or "3") == "3":
            v["moteur_snmp"] = normaliser_moteur(str(d.get("moteur_snmp") or
                                                     (a.get("moteur_snmp") if meme else "")))
    except ValueError:
        raise messages.refus(400, "kl.identite_requise") from None
    return v


@route("GET", "/api/v1/targets")
def liste_cibles():
    return [_cible_publique(c) for c in base.lire("SELECT * FROM cibles ORDER BY nom")]


@route("GET", "/api/v1/targets/{cid}")
def une_cible(cid: int):
    c = base.un("SELECT * FROM cibles WHERE id=?", (cid,))
    if c is None:
        raise messages.introuvable("cible")
    return _cible_publique(c)


@route("POST", "/api/v1/targets/read-identity")
async def relever_identite(request: Request):
    """Certificat TLS, clé d'hôte SSH ou moteur SNMPv3 présentés par une cible (avant de les approuver) — aucun
    identifiant envoyé."""
    d = await corps(request)
    v = _valider_cible({**d, "nom": d.get("nom") or "relevé"})
    if v["type"] == "import":
        raise messages.refus(400, "kl.invalide", "une cible « import » ne se joint pas")
    v["options"] = dj(v["options"], {})
    # connexion sortante vers un hôte et un port choisis : journalisée, réussie ou non (revue 0.0.1 KL-APP-03)
    quoi = {"type": v["type"], "hote": v["hote"], "port": v["port"]}
    try:
        r = await th(identite.relever, v, _transport(v["type"]), TYPES[v["type"]].port_defaut,
                     float(reglages()["delai_connexion_s"]))
    except ErreurConnecteur as e:
        audit_journal(request, "target.read_identity", v["hote"], quoi | {"erreur": e.cle}, "echec")
        raise _err(e, 502) from None
    audit_journal(request, "target.read_identity", v["hote"], quoi)
    return r


@route("POST", "/api/v1/targets")
async def creer_cible(request: Request):
    d = await corps(request)
    v = _identite(_valider_cible(d), d)
    if base.un("SELECT 1 FROM cibles WHERE nom=?", (v["nom"],)):
        raise messages.refus(409, "kl.existe", quoi=v["nom"])
    ids = _identifiants(d)               # contrôlés avant toute écriture : un refus ne laisse aucune cible à moitié
    t = maintenant()
    cols = list(v) + ["cree", "modifie"]
    with base.transaction() as cx:
        cid = cx.execute(f"INSERT INTO cibles ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                         (*v.values(), t, t)).lastrowid
        if ids:
            cx.execute("UPDATE cibles SET secret=? WHERE id=?", (coffre.chiffrer(ids, f"cibles:secret:{cid}"), cid))
    audit_journal(request, "target.create", v["nom"], {"type": v["type"], "hote": v["hote"], "port": v["port"]})
    return une_cible(cid)


@route("PUT", "/api/v1/targets/{cid}")
async def modifier_cible(cid: int, request: Request):
    a = base.un("SELECT * FROM cibles WHERE id=?", (cid,))
    if a is None:
        raise messages.introuvable("cible")
    d = await corps(request)
    if "type" in d and d["type"] != a["type"]:
        raise messages.refus(400, "kl.invalide", "le type d'une cible ne change pas (en créer une autre)")
    v = _identite(_valider_cible(d, a), d, a)
    if v["nom"] != a["nom"] and base.un("SELECT 1 FROM cibles WHERE nom=? AND id<>?", (v["nom"], cid)):
        raise messages.refus(409, "kl.existe", quoi=v["nom"])
    # identifiants contrôlés AVANT d'écrire la cible (revue 0.0.1 KL-APP-01) : un refus après coup laissait la cible
    # repointée avec les identifiants de l'ancien équipement
    ids = _identifiants(d)
    # identifiants liés à l'équipement approuvé : changer d'hôte, de port ou de confiance (empreinte, clé d'hôte,
    # moteur SNMP, vérification, autorités) les efface, sauf s'ils sont redonnés dans la même requête ; cible et
    # identifiants écrits dans la même transaction
    confiance = (v["hote"], v["port"], v["verification"], v["empreinte"], v["cle_hote"], v["moteur_snmp"],
                 v["autorites_pem"]) != (a["hote"], a["port"], a["verification"], a["empreinte"], a["cle_hote"],
                                         a["moteur_snmp"], a["autorites_pem"])
    efface = ids is None and confiance and a["secret"] is not None
    sets = ", ".join(f"{k}=?" for k in v)
    with base.transaction() as cx:
        cx.execute(f"UPDATE cibles SET {sets}, modifie=? WHERE id=?", (*v.values(), maintenant(), cid))
        if ids is not None or efface:
            cx.execute("UPDATE cibles SET secret=? WHERE id=?",
                       (coffre.chiffrer(ids, f"cibles:secret:{cid}") if ids else None, cid))
    o_av, o_ap = dj(a["options"], {}), dj(v["options"], {})      # aucune option n'est secrète
    options_changees = {k: o_ap.get(k) for k in sorted(set(o_av) | set(o_ap)) if o_av.get(k) != o_ap.get(k)}
    audit_journal(request, "target.update", v["nom"], {"identite_changee": confiance,
                                                       "identifiants_changes": ids is not None,
                                                       "identifiants_effaces": efface}
                  | ({"options_changees": options_changees} if options_changees else {}))
    return une_cible(cid)


@route("DELETE", "/api/v1/targets/{cid}")
def supprimer_cible(cid: int, request: Request):
    a = base.un("SELECT nom FROM cibles WHERE id=?", (cid,))
    if a is None:
        raise messages.introuvable("cible")
    with base.transaction() as c:
        for (oid,) in c.execute("SELECT id FROM objets WHERE cible_id=?", (cid,)).fetchall():
            c.execute("DELETE FROM recherche WHERE rowid=?", (oid,))
        # historique gardé, détaché de la source, jusqu'à la fin de sa conservation (ON DELETE CASCADE l'effaçait)
        c.execute("UPDATE changements SET cible_id=NULL WHERE cible_id=?", (cid,))
        c.execute("UPDATE collectes SET cible_id=NULL WHERE cible_id=?", (cid,))
        c.execute("DELETE FROM cibles WHERE id=?", (cid,))
    inventaire.correler()
    audit_journal(request, "target.delete", a["nom"])
    return {"ok": True}


# ---------------------------------------------------------------------------------------------- collectes
@route("POST", "/api/v1/run/{cid}")
async def collecter_une(cid: int, request: Request):
    c = base.un("SELECT nom, type FROM cibles WHERE id=?", (cid,))
    if c is None:
        raise messages.introuvable("cible")
    if c["type"] == "import":
        raise messages.refus(400, "kl.invalide", "cible « import » : importer un fichier")
    try:
        r = await th(inventaire.collecter, cid, "manuel", ident(request).utilisateur)
    except ErreurConnecteur as e:
        raise _err(e, 409) from None
    audit_journal(request, "target.collect", c["nom"], {"etat": r["etat"], "totaux": r["totaux"]},
                  "ok" if r["etat"] == "ok" else "echec")
    return r


@route("POST", "/api/v1/run")
async def collecter_tout(request: Request):
    ids = [c["id"] for c in base.lire("SELECT id FROM cibles WHERE actif=1 AND type<>'import' ORDER BY id")]
    res = {"ok": 0, "erreur": 0, "en_cours": 0}
    for i in ids:
        try:
            res[(await th(inventaire.collecter, i, "manuel", ident(request).utilisateur))["etat"]] += 1
        except ErreurConnecteur:
            res["en_cours"] += 1
    audit_journal(request, "target.collect_all", str(len(ids)), res)
    return res


@route("GET", "/api/v1/collections")
def liste_collectes(cible: int | None = None, limite: int = 100):
    sql, p = ("SELECT c.id, c.cible_id, k.nom AS cible, c.debut, c.fin, c.etat, c.declencheur, c.auteur, c.totaux, "
              "c.avertissements, c.erreur_cle, c.erreur FROM collectes c LEFT JOIN cibles k ON k.id=c.cible_id"), []
    if cible is not None:
        sql += " WHERE c.cible_id=?"
        p.append(cible)
    sql += " ORDER BY c.id DESC LIMIT ?"
    p.append(_borne(limite, 1, 1000, 100))
    return [x | {"totaux": dj(x["totaux"], {}), "avertissements": dj(x["avertissements"], [])}
            for x in base.lire(sql, p)]


@route("GET", "/api/v1/collections/{col}")
def une_collecte(col: int):
    if base.un("SELECT 1 FROM collectes WHERE id=?", (col,)) is None:
        raise messages.introuvable("collecte")
    r = inventaire.collecte(col)
    r["changements"] = liste_changements(collecte=col, limite=1000)["elements"]
    return r


def _nom_fichier(request: Request) -> str:
    """Nom du fichier importé (en-tête X-Nom-Fichier, donné par le navigateur) : 120 caractères imprimables au plus
    dans le journal d'audit (revue 0.0.1 KL-APP-04)."""
    return "".join(ch for ch in request.headers.get("x-nom-fichier", "") if ch.isprintable())[:120]


@route("POST", "/api/v1/imports/{cid}")
async def importer(cid: int, request: Request):
    """Fichier d'un script de collecte (JSON « kompendo-collecte » ou « kompendo-brut ») : analysé, rangé, historisé.
    Le fichier lui-même n'est pas gardé."""
    c = base.un("SELECT * FROM cibles WHERE id=?", (cid,))
    if c is None:
        raise messages.introuvable("cible")
    if c["type"] != "import":
        raise messages.refus(400, "kl.invalide", "import réservé aux cibles de type « import »")
    brut = await lire_borne(request, importation.LIMITE_FICHIER, "import.trop_gros",
                            f"{importation.LIMITE_FICHIER // (1024 * 1024)} Mio")
    try:
        releve, entete = await th(importation.lire, brut, c["plateforme"])
    except importation.ErreurImport as e:
        audit_journal(request, "target.import", c["nom"], {"erreur": e.cle}, "echec")
        raise _err(e, 413 if e.cle == "import.trop_gros" else 400) from None
    cables = entete.pop("cables", [])
    try:
        r = await th(inventaire.importer, cid, releve, ident(request).utilisateur)
    except ErreurConnecteur as e:
        audit_journal(request, "target.import", c["nom"], {"erreur": e.cle}, "echec")
        raise _err(e, 429 if e.cle == "import.trop_frequent" else 409) from None
    if cables:
        r["cables_declares"] = await th(_cables_importes, cid, cables, ident(request).utilisateur)
        entete["cables"] = r["cables_declares"]
    audit_journal(request, "target.import", c["nom"], {**entete, "totaux": r["totaux"],
                                                       "fichier": _nom_fichier(request)})
    return r


def _cables_importes(cid: int, cables: list, auteur: str) -> int:
    """Câbles déclarés à la main dans kartovia (export JSON) : redéclarés entre les ports importés de cette source ;
    un câble déjà déclaré ou un port absent est ignoré."""
    ids = {(o["type"], o["ref"]): o["id"] for o in base.lire("SELECT id, type, ref FROM objets WHERE cible_id=?",
                                                             (cid,))}
    n = 0
    for a, b, etiquette in cables:
        if tuple(a) in ids and tuple(b) in ids:
            try:
                inventaire.cabler(ids[tuple(a)], ids[tuple(b)], etiquette, "kartovia", auteur)
                n += 1
            except ErreurConnecteur:
                continue
    return n


# ---------------------------------------------------------------------------------------------- objets
# équipement d'une interface / d'un port (lien interface_de), pour l'afficher à côté du nom
EQUIPEMENT_SQL = ("(SELECT e.nom FROM liens l JOIN objets e ON e.id=l.dest_id WHERE l.source_id=o.id AND l.type='interface_de' AND l.present=1 LIMIT 1) AS equipement")


def _objet_public(o: dict) -> dict:
    return o | {"attributs": dj(o.get("attributs"), {}), "mesures": dj(o.get("mesures"), {})}


@route("GET", "/api/v1/objects")
def liste_objets(type: str = "", cible: int | None = None, present: int = 1, q: str = "", tri: str = "nom",
                 limite: int = 200, debut: int = 0):
    sql = ("SELECT o.id, o.cible_id, k.nom AS cible, k.plateforme, o.type, o.ref, o.nom, o.attributs, o.mesures, "
           f"o.present, o.premier_vu, o.dernier_vu, o.disparu_le, {EQUIPEMENT_SQL} FROM objets o JOIN cibles k "
           "ON k.id=o.cible_id "
           "WHERE 1=1")
    p: list = []
    if type:
        if type not in TYPES_OBJETS:
            raise messages.refus(400, "kl.invalide", "type d'objet inconnu")
        sql += " AND o.type=?"
        p.append(type)
    if cible is not None:
        sql += " AND o.cible_id=?"
        p.append(cible)
    if present in (0, 1):
        sql += " AND o.present=?"
        p.append(present)
    if q:
        sql += " AND o.nom LIKE ? ESCAPE '\\'"
        p.append("%" + q[:100].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    total = base.un(f"SELECT count(*) AS n FROM ({sql})", p)["n"]
    ordre = {"nom": "o.nom COLLATE NOCASE", "type": "o.type, o.nom COLLATE NOCASE", "cible": "k.nom, o.nom",
             "vu": "o.dernier_vu DESC"}.get(tri, "o.nom COLLATE NOCASE")
    sql += f" ORDER BY {ordre} LIMIT ? OFFSET ?"
    p += [_borne(limite, 1, 2000, 200), _borne(debut, 0, 10**9, 0)]
    return {"total": total, "elements": [_objet_public(o) for o in base.lire(sql, p)]}


@route("GET", "/api/v1/objects/{oid}")
def un_objet(oid: int):
    o = base.un("SELECT o.*, k.nom AS cible, k.plateforme FROM objets o JOIN cibles k ON k.id=o.cible_id WHERE "
                "o.id=?", (oid,))
    if o is None:
        raise messages.introuvable("objet")
    o = _objet_public(o)
    o.pop("sceau", None)
    lien = ("SELECT l.id, l.type, l.origine, l.attributs, l.present, l.premier_vu, l.dernier_vu, x.id AS autre_id, "
            "x.type AS autre_type, x.nom AS autre_nom, x.present AS autre_present FROM liens l JOIN objets x ON "
            "x.id=l.{autre} WHERE l.{soi}=? AND l.present=1 ORDER BY l.type, x.nom")
    o["sortants"] = [x | {"attributs": dj(x["attributs"], {})}
                     for x in base.lire(lien.format(autre="dest_id", soi="source_id"), (oid,))]
    o["entrants"] = [x | {"attributs": dj(x["attributs"], {})}
                     for x in base.lire(lien.format(autre="source_id", soi="dest_id"), (oid,))]
    o["changements"] = liste_changements(objet=oid, limite=200)["elements"]
    o["cables"] = base.lire("SELECT id, a_id, b_id, etiquette, note, auteur, cree FROM cables WHERE a_id=? OR b_id=?",
                            (oid, oid))
    return o


# ---------------------------------------------------------------------------------------------- recherche
def requete_fts(q: str) -> str:
    """Texte libre → requête FTS5 sûre : chaque mot devient une phrase entre guillemets (guillemets doublés), le
    dernier en préfixe. Adresses MAC écrites autrement (aabb.ccdd.eeff, AA-BB-…) ramenées à aa:bb:cc:dd:ee:ff ; une
    adresse IP reste une phrase (« 10.1.2.3 » = 10 1 2 3 qui se suivent). Aucun opérateur FTS5 venu de
    l'utilisateur n'est interprété."""
    mots = []
    for m in q.split()[:12]:
        mac = normaliser_mac(m) if re.fullmatch(r"[0-9A-Fa-f:.\-]{12,17}", m) else None
        m = mac or m
        m = m[:100].replace('"', '""')
        if m:
            mots.append(f'"{m}"')
    if not mots:
        return ""
    mots[-1] += "*"
    return " ".join(mots)


@route("GET", "/api/v1/search")
def recherche(q: str = "", limite: int = 50):
    fts = requete_fts(q or "")
    if not fts:
        return {"q": q, "elements": []}
    try:
        lignes = base.lire("SELECT o.id, o.type, o.nom, o.present, o.attributs, k.nom AS cible, k.plateforme, "
                           f"{EQUIPEMENT_SQL}, snippet(recherche, 2, '[', ']', '…', 12) AS extrait FROM recherche r JOIN objets o ON "
                           "o.id=r.rowid JOIN cibles k ON k.id=o.cible_id WHERE recherche MATCH ? ORDER BY "
                           "o.present DESC, rank LIMIT ?", (fts, _borne(limite, 1, 500, 50)))
    except Exception:  # noqa: BLE001 - requête FTS refusée par SQLite : aucune correspondance
        lignes = []
    return {"q": q, "elements": [_objet_public(o) for o in lignes]}


@route("GET", "/api/v1/links")
def liste_liens(type: str = "cable", origine: str = "", limite: int = 2000, debut: int = 0):
    """Liens présents d'un type (câbles par défaut), avec le nom, le type et l'équipement de chaque extrémité."""
    if type not in TYPES_LIENS:
        raise messages.refus(400, "parametre", f"type : {', '.join(TYPES_LIENS)}")
    if origine and origine not in ("collecte", "deduit", "manuel"):
        raise messages.refus(400, "parametre", "origine : collecte, deduit, manuel")
    sql = ("SELECT l.id, l.type, l.origine, l.attributs, l.premier_vu, l.dernier_vu, "
           "l.source_id AS a_id, a.nom AS a_nom, a.type AS a_type, "
           "(SELECT e.nom FROM liens x JOIN objets e ON e.id=x.dest_id WHERE x.source_id=a.id AND "
           "x.type='interface_de' AND x.present=1 LIMIT 1) AS a_equipement, "
           "(SELECT x.dest_id FROM liens x WHERE x.source_id=a.id AND x.type='interface_de' AND x.present=1 "
           "LIMIT 1) AS a_equipement_id, a.present AS a_present, a.cible_id AS a_cible_id, "
           "l.dest_id AS b_id, b.nom AS b_nom, b.type AS b_type, "
           "(SELECT e.nom FROM liens x JOIN objets e ON e.id=x.dest_id WHERE x.source_id=b.id AND "
           "x.type='interface_de' AND x.present=1 LIMIT 1) AS b_equipement, "
           "(SELECT x.dest_id FROM liens x WHERE x.source_id=b.id AND x.type='interface_de' AND x.present=1 "
           "LIMIT 1) AS b_equipement_id, b.present AS b_present, b.cible_id AS b_cible_id "
           "FROM liens l JOIN objets a ON a.id=l.source_id JOIN objets b ON b.id=l.dest_id "
           "WHERE l.present=1 AND l.type=?")
    p: list = [type]
    if origine:
        sql += " AND l.origine=?"
        p.append(origine)
    total = base.lire(f"SELECT count(*) AS n FROM ({sql})", tuple(p))[0]["n"]
    sql += " ORDER BY a_equipement, a.nom LIMIT ? OFFSET ?"
    p += [_borne(limite, 1, 5000, 2000), max(0, int(debut))]
    return {"total": total, "elements": [r | {"attributs": dj(r["attributs"], {})} for r in base.lire(sql, tuple(p))]}


# ---------------------------------------------------------------------------------------------- changements
NATURES = ("premiere_collecte", "ajout", "modification", "disparition", "reapparition", "lien_ajout", "lien_retrait")


@route("GET", "/api/v1/changes")
def liste_changements(depuis: float | None = None, jusqu: float | None = None, nature: str = "", type: str = "",
                      cible: int | None = None, objet: int | None = None, collecte: int | None = None,
                      limite: int = 200, debut: int = 0):
    sql = ("SELECT c.id, c.date, c.collecte_id, c.cible_id, k.nom AS cible, c.objet_id, c.objet_type, c.objet_nom, "
           "c.nature, c.diff, c.auteur FROM changements c LEFT JOIN cibles k ON k.id=c.cible_id WHERE 1=1")
    p: list = []
    for cond, val in (("c.date>=?", depuis), ("c.date<?", jusqu), ("c.cible_id=?", cible), ("c.objet_id=?", objet),
                      ("c.collecte_id=?", collecte)):
        if val is not None:
            sql += f" AND {cond}"
            p.append(val)
    if nature:
        ns = [n for n in nature.split(",") if n in NATURES]
        if not ns:
            raise messages.refus(400, "kl.invalide", f"nature : {', '.join(NATURES)}")
        sql += f" AND c.nature IN ({','.join('?' * len(ns))})"
        p += ns
    if type:
        sql += " AND c.objet_type=?"
        p.append(type[:40])
    total = base.un(f"SELECT count(*) AS n FROM ({sql})", p)["n"]
    sql += " ORDER BY c.id DESC LIMIT ? OFFSET ?"
    p += [_borne(limite, 1, 2000, 200), _borne(debut, 0, 10**9, 0)]
    return {"total": total, "elements": [x | {"diff": dj(x["diff"], {})} for x in base.lire(sql, p)]}


# ---------------------------------------------------------------------------------------------- câbles déclarés
@route("GET", "/api/v1/cables")
def liste_cables():
    return base.lire("SELECT k.id, k.a_id, a.nom AS a_nom, k.b_id, b.nom AS b_nom, k.etiquette, k.note, k.auteur, "
                     "k.cree, (SELECT ea.nom FROM liens l JOIN objets ea ON ea.id=l.dest_id WHERE l.source_id=k.a_id "
                     "AND l.type='interface_de' LIMIT 1) AS a_equipement, (SELECT eb.nom FROM liens l JOIN objets eb "
                     "ON eb.id=l.dest_id WHERE l.source_id=k.b_id AND l.type='interface_de' LIMIT 1) AS "
                     "b_equipement FROM cables k JOIN objets a ON a.id=k.a_id JOIN objets b ON b.id=k.b_id "
                     "ORDER BY k.id DESC")


def _texte(v, quoi: str, maxi: int) -> str:
    s = "" if v is None else str(v).strip()
    if len(s) > maxi or any(ord(ch) < 32 and ch not in "\n\t" for ch in s):
        raise messages.refus(400, "kl.invalide", f"{quoi} : {maxi} caractères au plus")
    return s


@route("POST", "/api/v1/cables")
async def creer_cable(request: Request):
    d = await corps(request)
    a = _entier(d.get("a_id"), "a_id", 1, 2**62)
    b = _entier(d.get("b_id"), "b_id", 1, 2**62)
    try:
        r = await th(inventaire.cabler, a, b, _texte(d.get("etiquette"), "étiquette", 80),
                     _texte(d.get("note"), "note", 500), ident(request).utilisateur)
    except ErreurConnecteur as e:
        raise _err(e, 404 if e.cle == "kl.introuvable" else 409 if e.cle == "kl.existe" else 400) from None
    audit_journal(request, "cable.create", f"{r['a_nom']} ↔ {r['b_nom']}", {"etiquette": r["etiquette"]})
    return r


@route("DELETE", "/api/v1/cables/{kid}")
async def retirer_cable(kid: int, request: Request):
    r = inventaire.cable(kid)
    if r is None:
        raise messages.introuvable("cable")
    await th(inventaire.decabler, kid, ident(request).utilisateur)
    audit_journal(request, "cable.delete", f"{r['a_nom']} ↔ {r['b_nom']}")
    return {"ok": True}


# ---------------------------------------------------------------------------------------------- schémas
@route("GET", "/api/v1/diagrams/{vue}")
def schema(vue: str, theme: str = "sombre", langue: str = "fr", objet: int | None = None, telecharger: int = 0):
    vue = vue.removesuffix(".svg")
    if vue not in schemas.VUES:
        raise messages.refus(404, "schema", f"vue : {', '.join(schemas.VUES)}")
    svg = schemas.generer(base, vue, theme if theme in schemas.THEMES else "sombre",
                          "en" if langue == "en" else "fr", objet)
    h = {"Cache-Control": "no-store", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"}
    if telecharger:
        h["Content-Disposition"] = (f'attachment; filename="kompendo-{vue}-'
                                    f'{dt.datetime.now().strftime("%Y%m%d-%H%M")}.svg"')
    return Response(svg, media_type="image/svg+xml", headers=h)


# ---------------------------------------------------------------------------------------------- export
def _cellule(v) -> str:
    """Cellule CSV : jamais interprétée comme une formule par un tableur (=, +, -, @, tabulation, retour)."""
    s = "" if v is None else (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else str(v))
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


@route("GET", "/api/v1/export")
def exporter(format: str = "csv", type: str = "", langue: str = "fr"):
    objets = liste_objets(type=type, limite=2000)["elements"]
    while len(objets) < liste_objets(type=type, limite=1)["total"] and len(objets) < 200_000:
        objets += liste_objets(type=type, limite=2000, debut=len(objets))["elements"]
    horodatage = dt.datetime.now().strftime("%Y%m%d-%H%M")
    if format == "json":
        liens = base.lire("SELECT l.source_id, l.type, l.dest_id, l.origine, l.attributs FROM liens l WHERE "
                          "l.present=1")
        return Response(json.dumps({"kompendo": VERSION, "date": horodatage, "objets": objets,
                                    "liens": [x | {"attributs": dj(x["attributs"], {})} for x in liens]},
                                   ensure_ascii=False, indent=1), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="kompendo-{horodatage}.json"'})
    f = io.StringIO()
    w = csv.writer(f, delimiter=";")
    en = langue == "en"
    w.writerow(["id", "type", "name", "target", "platform", "serial", "model", "macs", "ips", "first_seen",
                "last_seen"] if en else ["id", "type", "nom", "cible", "plateforme", "serie", "modele", "macs", "ips",
                                         "premier_vu", "dernier_vu"])

    def date(t):
        return dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M") if t else ""
    def textes(v) -> str:
        # liste venue d'un équipement ou d'un fichier importé : seuls les textes sont gardés (revue 0.0.1 KL-ATK-02 :
        # un entier dans « ips » faisait tomber l'export de tout le parc)
        return " ".join(x for x in v if isinstance(x, str)) if isinstance(v, list) else ""
    for o in objets:
        a = o["attributs"] if isinstance(o["attributs"], dict) else {}
        w.writerow([_cellule(v) for v in (o["id"], o["type"], o["nom"], o["cible"], o["plateforme"], a.get("serie"),
                                          a.get("modele"), textes(a.get("macs")), textes(a.get("ips")),
                                          date(o["premier_vu"]), date(o["dernier_vu"]))])
    return Response("\ufeff" + f.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="kompendo-{horodatage}.csv"'})


# ---------------------------------------------------------------------------------------------- collecteurs
def _collecteurs() -> list[dict]:
    if not COLLECTEURS.is_dir():
        return []
    # empreinte SHA-256 affichée : à comparer (Get-FileHash / sha256sum) avant de lancer le script
    return [{"nom": f.name, "taille": f.stat().st_size, "sha256": hashlib.sha256(f.read_bytes()).hexdigest()}
            for f in sorted(COLLECTEURS.iterdir()) if f.is_file() and f.suffix in (".ps1", ".sh")]


@route("GET", "/api/v1/collectors/{nom}")
def collecteur(nom: str):
    """Scripts de collecte en lecture seule (Hyper-V, Linux / KVM), à lancer par l'exploitant puis importer."""
    if nom not in {c["nom"] for c in _collecteurs()}:
        raise messages.introuvable("collecteur")
    return FileResponse(COLLECTEURS / nom, media_type="text/plain; charset=utf-8", filename=nom,
                        headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------------------------------------- dossiers
def _dos(e: ErreurDossier):
    if e.code == 404:
        # « Modèle introuvable », « Version introuvable »… dans la langue de la requête (le détail du service est
        # déjà une phrase : jamais « version introuvable introuvable »)
        quoi = next((q for q in ("modele", "version") if q in e.detail.replace("è", "e")), "dossier")
        return messages.introuvable(quoi)
    return messages.refus(e.code, e.cle, e.detail)


def _fichier(octets: bytes, mime: str, nom: str) -> Response:
    return Response(octets, media_type=mime, headers={
        "Content-Disposition": f'attachment; filename="{nom}"', "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff", "X-Kompendo-Sha256": hashlib.sha256(octets).hexdigest()})


@route("GET", "/api/v1/templates/catalog")
def catalogue_modeles():
    """Types de chapitres, colonnes, vues de schéma et variables : ce que l'éditeur de modèle propose."""
    return {"chapitres": {k: {"titre": {"fr": v["titre"][0], "en": v["titre"][1]},
                              "colonnes": [{"cle": c[0], "fr": c[1], "en": c[2], "mesure": c[3]} for c in v["colonnes"]]}
                          for k, v in dossier_modele.CHAPITRES.items()},
            "vues": list(dossier_modele.VUES), "variables": list(dossier_modele.VARIABLES),
            "plateformes": list(dossier_modele.PLATEFORMES), "defaut": dossier_modele.defaut()}


@route("GET", "/api/v1/templates")
def liste_modeles():
    return dossiers.modeles()


@route("GET", "/api/v1/templates/{mid}")
def un_modele(mid: int):
    try:
        return dossiers.modele(mid)
    except ErreurDossier as e:
        raise _dos(e) from None


@route("POST", "/api/v1/templates")
async def creer_modele(request: Request):
    d = await corps(request)
    try:
        m = await th(dossiers.creer_modele, d, ident(request).utilisateur)
    except ErreurDossier as e:
        raise _dos(e) from None
    audit_journal(request, "template.create", m["nom"])
    return m


@route("POST", "/api/v1/templates/import")
async def importer_modele(request: Request):
    """Fichier JSON « kompendo-modele » (exporté d'une autre installation) : validé puis créé."""
    return await creer_modele(request)


@route("PUT", "/api/v1/templates/{mid}")
async def modifier_modele(mid: int, request: Request):
    d = await corps(request)
    try:
        m = await th(dossiers.modifier_modele, mid, d, ident(request).utilisateur)
    except ErreurDossier as e:
        raise _dos(e) from None
    audit_journal(request, "template.update", m["nom"])
    return m


@route("DELETE", "/api/v1/templates/{mid}")
def supprimer_modele(mid: int, request: Request):
    try:
        nom = dossiers.supprimer_modele(mid)
    except ErreurDossier as e:
        raise _dos(e) from None
    audit_journal(request, "template.delete", nom)
    return {"ok": True}


@route("GET", "/api/v1/templates/{mid}/export")
def exporter_modele(mid: int):
    try:
        m = dossiers.modele(mid)
    except ErreurDossier as e:
        raise _dos(e) from None
    from .dossier.service import nom_fichier
    return _fichier(json.dumps(m["contenu"], ensure_ascii=False, indent=1).encode(), "application/json",
                    f"modele-{nom_fichier(m['nom'])}.json")


@route("GET", "/api/v1/documents")
def liste_dossiers():
    return dossiers.dossiers()


@route("POST", "/api/v1/documents")
async def creer_dossier(request: Request):
    d = await corps(request)
    try:
        r = await th(dossiers.creer, d)
    except ErreurDossier as e:
        raise _dos(e) from None
    audit_journal(request, "document.create", r["nom"])
    return r


@route("GET", "/api/v1/documents/{did}")
def un_dossier(did: int):
    try:
        return dossiers.dossier(did)
    except ErreurDossier as e:
        raise _dos(e) from None


@route("PUT", "/api/v1/documents/{did}")
async def modifier_dossier(did: int, request: Request):
    d = await corps(request)
    try:
        r = await th(dossiers.modifier, did, d, ident(request).au_moins("admin"))
    except ErreurDossier as e:
        raise _dos(e) from None
    audit_journal(request, "document.update", r["nom"], d)
    return r


@route("DELETE", "/api/v1/documents/{did}")
def supprimer_dossier(did: int, request: Request):
    try:
        nom = dossiers.supprimer(did)
    except ErreurDossier as e:
        raise _dos(e) from None
    audit_journal(request, "document.delete", nom)
    return {"ok": True}


@route("POST", "/api/v1/documents/{did}/generate")
async def generer_dossier(did: int, request: Request, force: int = 0):
    """Reconstruit le dossier maintenant ; nouvelle version si le contenu a changé (ou force=1)."""
    try:
        r = await th(dossiers.generer, did, "manuel", ident(request).utilisateur, bool(force))
    except ErreurDossier as e:
        raise _dos(e) from None
    audit_journal(request, "document.generate", str(did), {"version": r["version"]["numero"], "cree": r["cree"]})
    return r


@route("GET", "/api/v1/documents/{did}/preview")
async def apercu_dossier(did: int):
    """Contenu que donnerait une génération maintenant (rien n'est enregistré)."""
    try:
        return await th(dossiers.apercu, did)
    except ErreurDossier as e:
        raise _dos(e) from None


@route("GET", "/api/v1/documents/{did}/versions")
def versions_dossier(did: int):
    try:
        return dossiers.versions(did)
    except ErreurDossier as e:
        raise _dos(e) from None


@route("GET", "/api/v1/documents/{did}/versions/{numero}")
def version_dossier(did: int, numero: int):
    try:
        return dossiers.version(did, numero)
    except ErreurDossier as e:
        raise _dos(e) from None


@route("GET", "/api/v1/documents/{did}/versions/{numero}/file")
async def fichier_version(did: int, numero: int, request: Request, format: str = "pdf"):
    try:
        octets, mime, nom = await th(dossiers.fichier, did, numero, format)
    except ErreurDossier as e:
        raise _dos(e) from None
    audit_journal(request, "document.download", nom)
    return _fichier(octets, mime, nom)


@route("GET", "/api/v1/documents/{did}/diff")
async def difference_dossier(did: int, a: int, b: int, mesures: int = 0):
    try:
        return await th(dossiers.difference, did, a, b, bool(mesures))
    except ErreurDossier as e:
        raise _dos(e) from None


@route("GET", "/api/v1/documents/{did}/diff/file")
async def fichier_difference(did: int, a: int, b: int, request: Request, format: str = "pdf", mesures: int = 0):
    try:
        octets, mime, nom = await th(dossiers.fichier_difference, did, a, b, format, bool(mesures))
    except ErreurDossier as e:
        raise _dos(e) from None
    audit_journal(request, "document.download", nom)
    return _fichier(octets, mime, nom)


# ---------------------------------------------------------------------------------------------- réglages
@route("GET", "/api/v1/settings")
def lire_reglages():
    return reglages()


@route("PUT", "/api/v1/settings")
async def poser_reglages(request: Request):
    d = await corps(request)
    nouveaux = reglages() | d               # PUT partiel : les autres réglages sont gardés
    try:
        _ecrire_reglages(nouveaux)
    except ValueError as e:
        raise messages.refus(400, "reglages", str(e)) from None
    audit_journal(request, "settings.update", "", d)
    return lire_reglages()


@app.exception_handler(ErreurCoffre)
async def erreur_coffre(request: Request, e: ErreurCoffre):
    log.error("coffre : %s", e)
    r = messages.refus(500, "coffre", str(e))
    from ksocle.admin.routes import LANGUE
    return JSONResponse(r.corps(LANGUE.get()), status_code=500)


@app.exception_handler(OverflowError)
async def erreur_entier(request: Request, e: OverflowError):
    """Identifiant ou paramètre entier hors des entiers SQLite (64 bits) : refus 400 au lieu d'une erreur 500
    (revue 0.0.1 KL-APP-05)."""
    r = messages.refus(400, "kl.invalide", "entier hors bornes")
    from ksocle.admin.routes import LANGUE
    return JSONResponse(r.corps(LANGUE.get()), status_code=400)


@app.exception_handler(ErreurConnecteur)
async def erreur_connecteur(request: Request, e: ErreurConnecteur):
    r = _err(e, 502)
    from ksocle.admin.routes import LANGUE
    return JSONResponse(r.corps(LANGUE.get()), status_code=502)


@app.get("/api/{rest:path}")
def api_404(rest: str):
    raise messages.introuvable(rest[:40])


# interface commune (socle d'administration, composant Ports) servie depuis la copie figée de ksocle
app.mount("/socle", StaticFiles(directory=Path(ksocle.chemin_web()) / "socle"), name="ksocle-socle")
app.mount("/charte", StaticFiles(directory=Path(ksocle.chemin_web()) / "charte"), name="ksocle-charte")


@app.get("/ports-view.js", include_in_schema=False)
def ports_view():
    return FileResponse(Path(ksocle.chemin_web()) / "ports-view.js", media_type="text/javascript")


app.mount("/", StaticFiles(directory=STATIC, html=True, check_dir=False), name="static")
