# SPDX-License-Identifier: AGPL-3.0-or-later
"""Modèle de dossier : page de garde, options et liste ordonnée de chapitres, chacun d'un type du catalogue
(CHAPITRES). Le modèle est modifiable dans l'interface (ajouter, retirer, renommer, réordonner les chapitres,
choisir les colonnes des tableaux, écrire les textes libres) et s'échange en fichier JSON :

    {"format": "kompendo-modele", "version": 1, "nom": "…",
     "page_de_garde": {"titre": {"fr": "…", "en": "…"}, "sous_titre": …, "organisation": "…", "auteur": "…",
                       "classification": …, "mention": …},
     "options": {"table_des_matieres": true, "numeroter": true, "pied_de_page": …},
     "chapitres": [{"id": "c1", "type": "hotes", "titre": …, "intro": …, "colonnes": ["nom", …],
                    "plateformes": ["vmware", …], "vue": "virtuel", "jours": 30, "texte": …}]}

Un texte est soit une chaîne (même texte en français et en anglais), soit {"fr": …, "en": …}. Les textes peuvent
citer des valeurs du dossier entre doubles accolades ({{organisation}}, {{date}}, {{nb_hotes}}…, liste VARIABLES) :
remplacées au rendu, jamais évaluées (aucune expression, aucun accès à un attribut).

Tout modèle reçu (interface ou fichier) passe par `valider` : clés connues seulement, types et bornes contrôlés,
identifiants de chapitre uniques ; ValueError lisible sinon."""
from __future__ import annotations

import copy
import re

PLATEFORMES = ("vmware", "proxmox", "hyperv", "xcpng", "kvm", "linux", "bmc", "reseau", "stockage", "autre")
VUES = ("reseau", "physique", "virtuel", "vlans")
VARIABLES = ("organisation", "auteur", "date", "version", "dossier", "nb_cibles", "nb_hotes", "nb_vm", "nb_clusters",
             "nb_stockages", "nb_switchs", "nb_serveurs")

MAX_CHAPITRES = 80
MAX_SCHEMAS = 8          # chapitres « schema » par modèle (chaque schéma coûte un dessin et une image : KP-ATK-04)
MAX_TITRE = 200
MAX_TEXTE = 20_000
MAX_NOM = 120

# Colonnes : (clé, libellé FR, libellé EN, mesure). Une colonne « mesure » (état, espace libre…) bouge sans que
# l'infrastructure change : affichée dans le dossier, jamais comptée dans l'empreinte ni dans les différences
# (sauf demande explicite).
C = tuple
CHAPITRES: dict[str, dict] = {
    "texte": {"titre": ("Texte libre", "Free text"), "colonnes": ()},
    "synthese": {"titre": ("Synthèse de l'infrastructure", "Infrastructure summary"), "colonnes": (
        C(("plateforme", "Plateforme", "Platform", False)), C(("cibles", "Sources", "Sources", False)),
        C(("clusters", "Clusters", "Clusters", False)), C(("hotes", "Hôtes", "Hosts", False)),
        C(("vm", "VM", "VMs", False)), C(("conteneurs", "Conteneurs", "Containers", False)),
        C(("stockages", "Stockages", "Storage", False)), C(("switchs", "Switchs", "Switches", False)),
        C(("serveurs", "Serveurs (BMC)", "Servers (BMC)", False)))},
    "sources": {"titre": ("Sources de la collecte", "Collection sources"), "colonnes": (
        C(("nom", "Source", "Source", False)), C(("type", "Connecteur", "Connector", False)),
        C(("plateforme", "Plateforme", "Platform", False)), C(("hote", "Adresse", "Address", False)),
        C(("derniere", "Dernière collecte", "Last collection", True)), C(("etat", "État", "State", True)))},
    "clusters": {"titre": ("Clusters et pools", "Clusters and pools"), "colonnes": (
        C(("nom", "Cluster", "Cluster", False)), C(("plateforme", "Plateforme", "Platform", False)),
        C(("source", "Source", "Source", False)), C(("hotes", "Hôtes", "Hosts", False)),
        C(("vm", "VM", "VMs", False)), C(("coeurs", "Cœurs", "Cores", False)),
        C(("memoire", "Mémoire (Gio)", "Memory (GiB)", False)))},
    "hotes": {"titre": ("Hôtes de virtualisation", "Virtualization hosts"), "colonnes": (
        C(("nom", "Hôte", "Host", False)), C(("plateforme", "Plateforme", "Platform", False)),
        C(("cluster", "Cluster", "Cluster", False)), C(("materiel", "Matériel", "Hardware", False)),
        C(("serie", "N° de série", "Serial number", False)), C(("processeur", "Processeur", "CPU", False)),
        C(("coeurs", "Cœurs", "Cores", False)), C(("memoire", "Mémoire (Gio)", "Memory (GiB)", False)),
        C(("systeme", "Système", "System", False)), C(("ips", "Adresses IP", "IP addresses", False)),
        C(("vm", "VM", "VMs", False)), C(("etat", "État", "State", True)))},
    "vm": {"titre": ("Machines virtuelles", "Virtual machines"), "colonnes": (
        C(("nom", "VM", "VM", False)), C(("plateforme", "Plateforme", "Platform", False)),
        C(("hote", "Hôte", "Host", False)), C(("systeme", "Système invité", "Guest OS", False)),
        C(("vcpu", "vCPU", "vCPU", False)), C(("memoire", "Mémoire (Gio)", "Memory (GiB)", False)),
        C(("disques", "Disques (Gio)", "Disks (GiB)", False)), C(("reseaux", "Réseaux", "Networks", False)),
        C(("ips", "Adresses IP", "IP addresses", False)), C(("modele", "Modèle de VM", "Template", False)),
        C(("etat", "État", "Power state", True)))},
    "conteneurs": {"titre": ("Conteneurs système", "System containers"), "colonnes": (
        C(("nom", "Conteneur", "Container", False)), C(("hote", "Hôte", "Host", False)),
        C(("systeme", "Système", "System", False)), C(("vcpu", "vCPU", "vCPU", False)),
        C(("memoire", "Mémoire (Gio)", "Memory (GiB)", False)), C(("etat", "État", "State", True)))},
    "stockage": {"titre": ("Stockage", "Storage"), "colonnes": (
        C(("nom", "Stockage", "Storage", False)), C(("plateforme", "Plateforme", "Platform", False)),
        C(("type", "Type", "Type", False)), C(("partage", "Partagé", "Shared", False)),
        C(("hotes", "Hôtes qui le montent", "Hosts mounting it", False)),
        C(("vm", "VM", "VMs", False)), C(("capacite", "Capacité (Gio)", "Capacity (GiB)", True)),
        C(("libre", "Libre (%)", "Free (%)", True)))},
    "reseau_virtuel": {"titre": ("Réseau virtuel", "Virtual networking"), "colonnes": (
        C(("nom", "Réseau / commutateur", "Network / switch", False)), C(("genre", "Nature", "Kind", False)),
        C(("type", "Type", "Type", False)), C(("vlan", "VLAN", "VLAN", False)),
        C(("porte", "Porté par", "Carried by", False)), C(("liaisons", "Cartes montantes", "Uplinks", False)),
        C(("vm", "VM connectées", "Connected VMs", False)))},
    "reseau_physique": {"titre": ("Réseau physique : switchs", "Physical network: switches"), "colonnes": (
        C(("nom", "Switch", "Switch", False)), C(("modele", "Modèle", "Model", False)),
        C(("systeme", "Système", "System", False)), C(("serie", "N° de série", "Serial number", False)),
        C(("ports", "Ports", "Ports", False)), C(("actifs", "Ports actifs", "Ports up", True)))},
    "vlans": {"titre": ("VLAN", "VLANs"), "colonnes": (
        C(("id", "VLAN", "VLAN", False)), C(("nom", "Nom", "Name", False)),
        C(("equipements", "Vu sur", "Seen on", False)))},
    "cablage": {"titre": ("Câblage", "Cabling"), "colonnes": (
        C(("a", "Extrémité A", "End A", False)), C(("port_a", "Port A", "Port A", False)),
        C(("b", "Extrémité B", "End B", False)), C(("port_b", "Port B", "Port B", False)),
        C(("origine", "Origine", "Origin", False)), C(("etiquette", "Étiquette", "Label", False)))},
    "materiel": {"titre": ("Serveurs physiques et contrôleurs de gestion", "Physical servers and management "
                           "controllers"), "colonnes": (
        C(("nom", "Serveur", "Server", False)), C(("fabricant", "Fabricant", "Manufacturer", False)),
        C(("modele", "Modèle", "Model", False)), C(("serie", "N° de série", "Serial number", False)),
        C(("bios", "BIOS", "BIOS", False)), C(("bmc", "Contrôleur", "Controller", False)),
        C(("micrologiciel", "Micrologiciel du contrôleur", "Controller firmware", False)),
        C(("hote", "Hôte de virtualisation", "Virtualization host", False)),
        C(("alimentation", "Alimentation", "Power", True)))},
    "baies": {"titre": ("Baies de stockage", "Storage arrays"), "colonnes": (
        C(("nom", "Baie / volume", "Array / volume", False)), C(("genre", "Nature", "Kind", False)),
        C(("modele", "Modèle", "Model", False)), C(("capacite", "Capacité (Gio)", "Capacity (GiB)", False)),
        C(("detail", "Détail", "Detail", False)))},
    "schema": {"titre": ("Schéma", "Diagram"), "colonnes": ()},
    "changements": {"titre": ("Changements récents", "Recent changes"), "colonnes": (
        C(("date", "Date", "Date", False)), C(("objet", "Objet", "Object", False)),
        C(("type", "Type", "Type", False)), C(("nature", "Nature", "Kind", False)),
        C(("detail", "Détail", "Detail", False)))},
    "annexe": {"titre": ("Annexe : établissement du dossier", "Appendix: how this document was produced"),
               "colonnes": ()},
}
# Chapitres dont le contenu bouge avec le temps sans changement de l'infrastructure (fenêtre glissante des
# changements, date de la génération) : hors empreinte.
VOLATILS = ("changements", "annexe")

_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")


def colonnes(type_: str) -> list[str]:
    return [c[0] for c in CHAPITRES[type_]["colonnes"]]


def _texte(v, quoi: str, maxi: int, vide=True):
    """Texte simple ou {"fr", "en"} ; caractères de contrôle refusés (sauf retours à la ligne et tabulations)."""
    def un(s):
        if not isinstance(s, str):
            raise ValueError(f"{quoi} : texte attendu")
        if len(s) > maxi:
            raise ValueError(f"{quoi} : {maxi} caractères au plus")
        if any((ord(c) < 32 and c not in "\n\t") or 0xD800 <= ord(c) <= 0xDFFF for c in s):
            raise ValueError(f"{quoi} : caractère de contrôle ou demi-codet isolé refusé")
        if not vide and not s.strip():
            raise ValueError(f"{quoi} : texte vide")
        return s.replace("\r", "")
    if isinstance(v, dict):
        if not set(v) <= {"fr", "en"} or not v:
            raise ValueError(f"{quoi} : clés « fr » et « en » seulement")
        return {k: un(x) for k, x in v.items()}
    return un(v)


def texte(v, langue: str) -> str:
    """Valeur d'un texte du modèle dans une langue (repli sur l'autre langue)."""
    if isinstance(v, dict):
        return v.get(langue) or v.get("en" if langue == "fr" else "fr") or ""
    return v or ""


def _chapitre(c, vus: set) -> dict:
    if not isinstance(c, dict):
        raise ValueError("chapitre : objet attendu")
    connues = {"id", "type", "titre", "intro", "texte", "colonnes", "plateformes", "vue", "jours", "mesures",
               "limite"}
    inconnues = set(c) - connues
    if inconnues:
        raise ValueError(f"chapitre : clé inconnue {sorted(inconnues)[0][:40]}")
    t = c.get("type")
    if t not in CHAPITRES:
        raise ValueError(f"type de chapitre inconnu : {str(t)[:40]}")
    i = c.get("id")
    if not isinstance(i, str) or not _ID.match(i):
        raise ValueError("identifiant de chapitre : 1 à 40 caractères a-z, 0-9, - et _")
    if i in vus:
        raise ValueError(f"identifiant de chapitre en double : {i}")
    vus.add(i)
    r = {"id": i, "type": t}
    if "titre" in c:
        r["titre"] = _texte(c["titre"], f"titre du chapitre {i}", MAX_TITRE, vide=False)
    for k in ("intro", "texte"):
        if k in c:
            r[k] = _texte(c[k], f"{k} du chapitre {i}", MAX_TEXTE)
    if "colonnes" in c:
        cols = c["colonnes"]
        possibles = colonnes(t)
        if not isinstance(cols, list) or not cols or len(cols) > len(possibles) or len(set(cols)) != len(cols) \
                or not all(x in possibles for x in cols):
            raise ValueError(f"colonnes du chapitre {i} : liste non vide parmi {', '.join(possibles) or '(aucune)'}")
        r["colonnes"] = list(cols)
    if "plateformes" in c:
        p = c["plateformes"]
        if not isinstance(p, list) or len(set(p)) != len(p) or not all(x in PLATEFORMES for x in p):
            raise ValueError(f"plateformes du chapitre {i} : parmi {', '.join(PLATEFORMES)}")
        r["plateformes"] = list(p)
    if t == "schema" or "vue" in c:
        if c.get("vue") not in VUES:
            raise ValueError(f"vue du chapitre {i} : {', '.join(VUES)}")
        r["vue"] = c["vue"]
    for k, mini, maxi in (("jours", 1, 366), ("limite", 1, 20000)):
        if k in c:
            v = c[k]
            if not isinstance(v, int) or isinstance(v, bool) or not mini <= v <= maxi:
                raise ValueError(f"{k} du chapitre {i} : entier de {mini} à {maxi}")
            r[k] = v
    if "mesures" in c:
        if not isinstance(c["mesures"], bool):
            raise ValueError(f"mesures du chapitre {i} : vrai ou faux")
        r["mesures"] = c["mesures"]
    return r


def valider(m) -> dict:
    """Modèle complet contrôlé et normalisé (copie) ; ValueError lisible sinon."""
    if not isinstance(m, dict):
        raise ValueError("modèle : objet JSON attendu")
    if m.get("format", "kompendo-modele") != "kompendo-modele" or m.get("version", 1) != 1:
        raise ValueError("modèle : « format »: \"kompendo-modele\", « version »: 1 attendus")
    inconnues = set(m) - {"format", "version", "nom", "page_de_garde", "options", "chapitres"}
    if inconnues:
        raise ValueError(f"modèle : clé inconnue {sorted(inconnues)[0][:40]}")
    nom = m.get("nom")
    if not isinstance(nom, str) or not nom.strip() or len(nom) > MAX_NOM or any(
            ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in nom):
        raise ValueError(f"nom du modèle : 1 à {MAX_NOM} caractères imprimables")
    pg = m.get("page_de_garde", {})
    if not isinstance(pg, dict):
        raise ValueError("page de garde : objet attendu")
    champs_pg = {"titre": MAX_TITRE, "sous_titre": MAX_TITRE, "organisation": MAX_TITRE, "auteur": MAX_TITRE,
                 "classification": MAX_TITRE, "mention": 2000}
    inconnues = set(pg) - set(champs_pg)
    if inconnues:
        raise ValueError(f"page de garde : clé inconnue {sorted(inconnues)[0][:40]}")
    o = m.get("options", {})
    if not isinstance(o, dict) or set(o) - {"table_des_matieres", "numeroter", "pied_de_page"}:
        raise ValueError("options : table_des_matieres, numeroter, pied_de_page")
    for k in ("table_des_matieres", "numeroter"):
        if k in o and not isinstance(o[k], bool):
            raise ValueError(f"options.{k} : vrai ou faux")
    ch = m.get("chapitres")
    if not isinstance(ch, list) or not ch or len(ch) > MAX_CHAPITRES:
        raise ValueError(f"chapitres : liste de 1 à {MAX_CHAPITRES} chapitres")
    if sum(1 for c in ch if isinstance(c, dict) and c.get("type") == "schema") > MAX_SCHEMAS:
        raise ValueError(f"chapitres : {MAX_SCHEMAS} schémas au plus")
    vus: set = set()
    r = {"format": "kompendo-modele", "version": 1, "nom": nom.strip(),
         "page_de_garde": {k: _texte(v, f"page de garde : {k}", champs_pg[k]) for k, v in pg.items()},
         "options": {"table_des_matieres": o.get("table_des_matieres", True), "numeroter": o.get("numeroter", True)},
         "chapitres": [_chapitre(c, vus) for c in ch]}
    if "pied_de_page" in o:
        r["options"]["pied_de_page"] = _texte(o["pied_de_page"], "pied de page", MAX_TITRE)
    return r


def _t(fr: str, en: str) -> dict:
    return {"fr": fr, "en": en}


MODELE_DEFAUT = valider({
    "nom": "Dossier d'exploitation (DTSI)",
    "page_de_garde": {
        "titre": _t("Dossier d'exploitation", "Operations manual"),
        "sous_titre": _t("Dossier technique du système d'information", "Information system technical file"),
        "organisation": "", "auteur": "",
        "classification": _t("Diffusion restreinte", "Restricted distribution"),
        "mention": _t("Document établi automatiquement à partir de l'inventaire relevé en lecture seule sur les "
                      "équipements. Les chapitres de texte libre sont tenus par l'exploitant.",
                      "Document produced automatically from the inventory read (read-only) from the devices. Free "
                      "text chapters are maintained by the operations team.")},
    "options": {"table_des_matieres": True, "numeroter": True,
                "pied_de_page": _t("{{organisation}} — dossier d'exploitation — version {{version}}",
                                   "{{organisation}} — operations manual — version {{version}}")},
    "chapitres": [
        {"id": "objet", "type": "texte", "titre": _t("Objet du document", "Purpose of this document"),
         "texte": _t("Ce dossier décrit l'infrastructure telle qu'elle a été relevée le {{date}} : "
                     "plateformes de virtualisation, hôtes, machines virtuelles, stockage, réseau virtuel et physique, "
                     "matériel et câblage.\n\nIl sert de référence à l'exploitation au quotidien, aux changements et "
                     "à la reprise après incident.",
                     "This document describes the infrastructure as read on {{date}}: "
                     "virtualization platforms, hosts, virtual machines, storage, virtual and physical networking, "
                     "hardware and cabling.\n\nIt is the reference for day-to-day operations, changes and incident "
                     "recovery.")},
        {"id": "contacts", "type": "texte", "titre": _t("Contacts et responsabilités", "Contacts and "
                                                                                       "responsibilities"),
         "texte": _t("- Responsable de l'exploitation : à compléter\n- Astreinte : à compléter\n- Support des "
                     "éditeurs et contrats de maintenance : à compléter",
                     "- Operations manager: to be completed\n- On-call: to be completed\n- Vendor support and "
                     "maintenance contracts: to be completed")},
        {"id": "synthese", "type": "synthese"},
        {"id": "schema-virtuel", "type": "schema", "vue": "virtuel",
         "titre": _t("Vue d'ensemble de la virtualisation", "Virtualization overview")},
        {"id": "clusters", "type": "clusters"},
        {"id": "hotes", "type": "hotes"},
        {"id": "vm", "type": "vm"},
        {"id": "conteneurs", "type": "conteneurs"},
        {"id": "stockage", "type": "stockage"},
        {"id": "reseau-virtuel", "type": "reseau_virtuel"},
        {"id": "schema-reseau", "type": "schema", "vue": "reseau",
         "titre": _t("Schéma du réseau", "Network diagram")},
        {"id": "switchs", "type": "reseau_physique"},
        {"id": "vlans", "type": "vlans"},
        {"id": "schema-vlans", "type": "schema", "vue": "vlans", "titre": _t("VLAN par équipement",
                                                                            "VLANs per device")},
        {"id": "cablage", "type": "cablage"},
        {"id": "schema-physique", "type": "schema", "vue": "physique",
         "titre": _t("Façade des switchs et câblage", "Switch front panels and cabling")},
        {"id": "materiel", "type": "materiel"},
        {"id": "baies", "type": "baies"},
        {"id": "procedures", "type": "texte", "titre": _t("Procédures d'exploitation", "Operating procedures"),
         "texte": _t("## Arrêt et redémarrage\nÀ compléter : ordre d'arrêt et de redémarrage des services.\n\n"
                     "## Sauvegarde et restauration\nÀ compléter : outil, fréquence, rétention, tests de "
                     "restauration.\n\n## Supervision\nÀ compléter : outils, seuils, destinataires des alertes.",
                     "## Shutdown and restart\nTo be completed: shutdown and restart order of the services.\n\n"
                     "## Backup and restore\nTo be completed: tool, frequency, retention, restore tests.\n\n"
                     "## Monitoring\nTo be completed: tools, thresholds, alert recipients.")},
        {"id": "changements", "type": "changements", "jours": 30},
        {"id": "sources", "type": "sources"},
        {"id": "annexe", "type": "annexe"},
    ],
})


def defaut() -> dict:
    return copy.deepcopy(MODELE_DEFAUT)
