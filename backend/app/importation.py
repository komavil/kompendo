# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import d'un inventaire par fichier, pour ce que kompendo ne joint pas lui-même : hôtes Hyper-V (script PowerShell
`collecteurs/windows-hyperv.ps1`), hôtes Linux / KVM sans accès SSH entrant (`collecteurs/linux-kvm.sh`), ou tout
outil tiers qui produit le même format.

Format (JSON UTF-8, 8 Mio au plus) :

    {"format": "kompendo-collecte", "version": 1, "plateforme": "hyperv", "collecteur": "windows-hyperv",
     "version_collecteur": "0.0.1", "date": "2026-12-28T10:00:00Z",
     "objets": [{"type": "hote", "ref": "…", "nom": "…", "attributs": {…}, "mesures": {…}}],
     "liens": [{"source": ["vm", "…"], "type": "heberge_par", "dest": ["hote", "…"], "attributs": {}}]}

Second format, « kompendo-brut » version 1 (script `collecteurs/linux-kvm.sh`) : {"format": "kompendo-brut",
"version": 1, "plateforme": "linux", "sorties": {nom de commande: sortie texte}} — sorties brutes des commandes de
lecture du connecteur ssh_linux (CMD), analysées par le même code qu'une collecte SSH (SSHLinux.inventaire) ; une
clé inconnue est ignorée, une sortie dépasse rarement quelques Mio (fichier borné à 8 Mio).

Troisième format : **export JSON de kartovia** (cartographie vivante de l'infrastructure, bouton « Exporter » →
JSON : {"kartovia": "<version>", "date": …, "objets": [{id, cible, plateforme, type, ref, nom, attributs, mesures}],
"liens": [{source_id, type, dest_id, origine, attributs}]}) : l'inventaire de tout le parc qu'a relevé kartovia
devient une source de kompendo, sans reprendre ses identifiants ni rejoindre ses équipements. Réservé à une source
« import » de plateforme « autre ». Références préfixées par la source kartovia d'origine (« <cible>|<ref> », 400
caractères au plus ; id en double, « | » dans la source ou référence en double : fichier refusé) ;
liens déduits (câbles LLDP / CDP, MAC vues, même matériel) recalculés par kompendo et non repris, câbles déclarés
à la main dans kartovia repris comme câbles déclarés (`entete["cables"]`).

Contrôles côté serveur : format et version exacts, plateforme du fichier = plateforme de la cible (un inventaire
Hyper-V ne remplace pas celui d'un switch), types d'objets de la plateforme seulement (TYPES_PAR_PLATEFORME : pas de
switch dans un fichier Hyper-V), types de liens connus (les liens déduits — câbles, MAC vues,
même matériel — sont refusés : kompendo les calcule), mêmes bornes qu'une collecte (verifier_releve). Le fichier
reçu n'est pas conservé : seul l'inventaire qui en est tiré est rangé."""
from __future__ import annotations

import json

from .connecteurs import (LIENS_DEDUITS, ErreurConnecteur, TYPES_LIENS, TYPES_OBJETS, Lien, Objet, Releve,
                          verifier_releve)

LIMITE_FICHIER = 32 * 1024 * 1024       # un export kartovia de tout un parc dépasse vite 8 Mio
FORMAT = "kompendo-collecte"
FORMAT_BRUT = "kompendo-brut"
PLATEFORMES = ("hyperv", "kvm", "linux", "vmware", "proxmox", "xcpng", "bmc", "reseau", "stockage", "autre")
_VIRT = {"hote", "vm", "cluster", "datastore", "reseau", "commutateur_virtuel", "interface", "vlan", "disque"}
# Types d'objets qu'un fichier d'une plateforme peut contenir (ceux que produit le connecteur de cette plateforme) :
# un inventaire Hyper-V ne crée ni switch, ni port de switch, ni serveur vu par un BMC — sinon un fichier piégé
# fabrique de faux câbles LLDP ou un faux « même matériel » vers les équipements des autres cibles (revue 0.0.1
# KL-ATK-05, même faille que KF-ATK-04 de konfora). « autre » (outil tiers) garde tous les types.
TYPES_PAR_PLATEFORME = {
    "hyperv": _VIRT, "kvm": _VIRT | {"conteneur"}, "linux": _VIRT | {"conteneur"}, "proxmox": _VIRT | {"conteneur"},
    "xcpng": _VIRT, "vmware": _VIRT | {"site"},
    "bmc": {"bmc", "serveur", "interface", "disque", "volume", "baie"},
    "stockage": {"baie", "volume", "disque", "interface", "bmc", "serveur"},
    "reseau": {"switch", "port_switch", "vlan", "interface"},
}


def utf8_valide(d) -> bool:
    """Faux si le JSON décodé contient un demi-codet UTF-16 isolé (« \\ud800 ») : json.loads l'accepte, l'écriture
    SQLite (UTF-8) lèverait UnicodeEncodeError → erreur 500 (revue KP-ATK-02)."""
    try:
        json.dumps(d, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


class ErreurImport(ValueError):
    def __init__(self, detail: str, cle: str = "import.invalide"):
        super().__init__(detail)
        self.cle, self.detail = cle, detail


def _paire(v, quoi: str) -> tuple[str, str]:
    if not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, str) for x in v)):
        raise ErreurImport(f"{quoi} : [type, ref] attendu")
    return v[0], v[1]


def lire(contenu: bytes, plateforme_cible: str) -> tuple[Releve, dict]:
    """Analyse le fichier ; rend (relevé contrôlé, en-tête {collecteur, version_collecteur, date, plateforme})."""
    if len(contenu) > LIMITE_FICHIER:
        raise ErreurImport(f"fichier de {LIMITE_FICHIER // 1048576} Mio au plus", "import.trop_gros")
    try:
        d = json.loads(contenu.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError, RecursionError):      # RecursionError : JSON imbriqué à l'excès
        raise ErreurImport("JSON UTF-8 illisible") from None
    if not utf8_valide(d):
        raise ErreurImport("demi-codet UTF-16 isolé (\\uD800-\\uDFFF) refusé")
    if isinstance(d, dict) and d.get("format") == FORMAT_BRUT and d.get("version") == 1:
        return _brut(d, plateforme_cible)
    if isinstance(d, dict) and "kartovia" in d and "format" not in d:
        return _kartovia(d, plateforme_cible)
    if not isinstance(d, dict) or d.get("format") != FORMAT or d.get("version") != 1:
        raise ErreurImport(f"format inconnu : « format »: \"{FORMAT}\", « version »: 1 attendus")
    p = d.get("plateforme")
    if p not in PLATEFORMES:
        raise ErreurImport(f"plateforme inconnue : {str(p)[:30]}")
    compatibles = {plateforme_cible} | ({"linux", "kvm"} if plateforme_cible in ("linux", "kvm") else set())
    if p not in compatibles:
        raise ErreurImport(f"fichier « {p} », cible « {plateforme_cible} »", "import.format_plateforme")
    objets, liens = d.get("objets"), d.get("liens", [])
    if not isinstance(objets, list) or not isinstance(liens, list):
        raise ErreurImport("« objets » et « liens » : listes attendues")
    r = Releve()
    for o in objets:
        if not isinstance(o, dict):
            raise ErreurImport("objet : dictionnaire attendu")
        t, ref, nom = o.get("type"), o.get("ref"), o.get("nom")
        if t not in TYPES_OBJETS:
            raise ErreurImport(f"type d'objet inconnu : {str(t)[:40]}", "import.type_inconnu")
        if t not in TYPES_PAR_PLATEFORME.get(p, TYPES_OBJETS):
            raise ErreurImport(f"type d'objet « {t} » hors de la plateforme « {p} »", "import.format_plateforme")
        if not isinstance(ref, str) or not 1 <= len(ref) <= 400 or not isinstance(nom, str) or not 1 <= len(nom) <= 200:
            raise ErreurImport("objet : ref (1 à 400 caractères) et nom (1 à 200) requis")
        a, m = o.get("attributs", {}), o.get("mesures", {})
        if not isinstance(a, dict) or not isinstance(m, dict):
            raise ErreurImport(f"{nom[:60]} : attributs et mesures sont des dictionnaires")
        r.ajouter(Objet(t, ref, nom, a, m))
    for li in liens:
        if not isinstance(li, dict):
            raise ErreurImport("lien : dictionnaire attendu")
        t = li.get("type")
        if t not in TYPES_LIENS:
            raise ErreurImport(f"type de lien inconnu : {str(t)[:40]}", "import.type_inconnu")
        a = li.get("attributs", {})
        if not isinstance(a, dict):
            raise ErreurImport("lien : attributs dictionnaire attendu")
        r.liens.append(Lien(_paire(li.get("source"), "source"), t, _paire(li.get("dest"), "dest"), a))
    try:
        verifier_releve(r)
    except ValueError as e:
        raise ErreurImport(str(e)) from None
    entete = {k: str(d.get(k))[:80] for k in ("collecteur", "version_collecteur", "date") if d.get(k) is not None}
    entete["plateforme"] = p
    return r, entete


def _brut(d: dict, plateforme_cible: str) -> tuple[Releve, dict]:
    from .connecteurs.ssh_linux import SSHLinux
    if plateforme_cible not in ("linux", "kvm"):
        raise ErreurImport(f"fichier « linux », cible « {plateforme_cible} »", "import.format_plateforme")
    sorties = d.get("sorties")
    if not isinstance(sorties, dict) or not all(isinstance(v, str) for v in sorties.values()):
        raise ErreurImport("« sorties » : dictionnaire {commande: texte} attendu")
    try:
        r = verifier_releve(SSHLinux({"hote": ""}, {}).inventaire(sorties))
    except ErreurConnecteur as e:
        raise ErreurImport(e.detail) from None
    except ValueError as e:
        raise ErreurImport(str(e)) from None
    entete = {k: str(d.get(k))[:80] for k in ("collecteur", "version_collecteur", "date") if d.get(k) is not None}
    entete["plateforme"] = "linux"
    return r, entete


PLATEFORMES_KARTOVIA = ("vmware", "proxmox", "hyperv", "xcpng", "kvm", "linux", "bmc", "reseau", "stockage", "autre")


def _kartovia(d: dict, plateforme_cible: str) -> tuple[Releve, dict]:
    """Export JSON de kartovia → relevé (voir l'en-tête du module)."""
    if plateforme_cible != "autre":
        raise ErreurImport("export kartovia : source « import » de plateforme « autre » attendue",
                           "import.format_plateforme")
    if not isinstance(d.get("kartovia"), str) or len(d["kartovia"]) > 40:
        raise ErreurImport("export kartovia : version illisible")
    objets, liens = d.get("objets"), d.get("liens", [])
    if not isinstance(objets, list) or not isinstance(liens, list):
        raise ErreurImport("« objets » et « liens » : listes attendues")
    r = Releve()
    par_id: dict[int, tuple[str, str]] = {}
    refs: set[tuple[str, str]] = set()
    for o in objets:
        if not isinstance(o, dict):
            raise ErreurImport("objet : dictionnaire attendu")
        t, ref, nom, oid, cible = o.get("type"), o.get("ref"), o.get("nom"), o.get("id"), o.get("cible")
        if t not in TYPES_OBJETS:
            raise ErreurImport(f"type d'objet inconnu : {str(t)[:40]}", "import.type_inconnu")
        if not isinstance(oid, int) or isinstance(oid, bool) or not isinstance(cible, str) or not cible \
                or len(cible) > 120 or not isinstance(ref, str) or not ref or not isinstance(nom, str) \
                or not 1 <= len(nom) <= 200:
            raise ErreurImport("objet kartovia : id, cible, ref et nom (1 à 200 caractères) requis")
        # références sans ambiguïté (revue KP-ATK-03) : un id en double rattacherait les liens du premier objet au
        # second ; « | » dans la source ou une référence coupée fusionneraient deux objets distincts
        if oid in par_id:
            raise ErreurImport(f"objet kartovia : id {oid} en double")
        if "|" in cible:
            raise ErreurImport("objet kartovia : « | » refusé dans le nom de la source")
        if len(cible) + 1 + len(ref) > 400:
            raise ErreurImport("objet kartovia : source et référence de 400 caractères au plus")
        if o.get("present", 1) in (0, False):
            continue                                  # objet disparu dans kartovia : pas dans le dossier
        a, m = o.get("attributs") or {}, o.get("mesures") or {}
        if not isinstance(a, dict) or not isinstance(m, dict):
            raise ErreurImport(f"{nom[:60]} : attributs et mesures sont des dictionnaires")
        p = o.get("plateforme")
        if p in PLATEFORMES_KARTOVIA and not isinstance(a.get("plateforme"), str):
            a = a | {"plateforme": p}
        a = a | {"source_kartovia": cible}
        cle = (t, f"{cible}|{ref}")
        if cle in refs:
            raise ErreurImport(f"objet kartovia : référence {cle[1][:80]} en double")
        refs.add(cle)
        par_id[oid] = cle
        r.ajouter(Objet(t, cle[1], nom, a, m))
    cables = []
    for li in liens:
        if not isinstance(li, dict):
            raise ErreurImport("lien : dictionnaire attendu")
        t, s_, d_ = li.get("type"), li.get("source_id"), li.get("dest_id")
        if t not in TYPES_LIENS:
            raise ErreurImport(f"type de lien inconnu : {str(t)[:40]}", "import.type_inconnu")
        if s_ not in par_id or d_ not in par_id:
            continue
        a = li.get("attributs") or {}
        if not isinstance(a, dict):
            raise ErreurImport("lien : attributs dictionnaire attendu")
        if t in LIENS_DEDUITS:
            if t == "cable" and li.get("origine") == "manuel" and len(cables) < 20000:
                e = a.get("etiquette")
                cables.append((par_id[s_], par_id[d_], e[:120] if isinstance(e, str) else ""))
            continue
        r.liens.append(Lien(par_id[s_], t, par_id[d_], a))
    try:
        verifier_releve(r)
    except ValueError as e:
        raise ErreurImport(str(e)) from None
    entete = {"collecteur": "kartovia", "version_collecteur": d["kartovia"][:40], "plateforme": "autre",
              "cables": cables}
    if d.get("date") is not None:
        entete["date"] = str(d["date"])[:80]
    return r, entete
