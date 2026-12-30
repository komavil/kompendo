# SPDX-License-Identifier: AGPL-3.0-or-later
"""Messages d'erreur FR/EN propres à kompendo, ajoutés à la table du socle (ksocle.admin.messages.MESSAGES) : l'API
répond `{"detail": <message dans la langue de la requête>, "key": <clé stable>}`, jamais une trace brute.

Les erreurs des moteurs (connecteur, SSH, SNMP, import) portent une clé précise (`connecteur.snmp.moteur_different`,
`import.format_plateforme`…) et un détail technique ; la clé est rattachée ici à sa famille, le détail est ajouté au
message."""
from __future__ import annotations

from ksocle.admin.messages import MESSAGES, Refus

from .textes import traduire

PROPRES: dict[str, tuple[str, str]] = {
    "kl.introuvable": ("{quoi} introuvable", "{quoi} not found"),
    "kl.invalide": ("Valeur invalide : {detail}", "Invalid value: {detail}"),
    "kl.existe": ("{quoi} existe déjà", "{quoi} already exists"),
    "kl.trop_gros": ("Contenu trop gros ({max})", "Content too large ({max})"),
    "kl.en_cours": ("Opération déjà en cours : {detail}", "Operation already in progress: {detail}"),
    "kl.identite_requise": ("Cible sans identité approuvée : relever puis approuver le certificat (TLS), la clé "
                            "d'hôte (SSH) ou l'identifiant de moteur (SNMPv3) de l'équipement",
                            "Target without an approved identity: read then approve the device certificate (TLS), "
                            "host key (SSH) or engine ID (SNMPv3)"),
    "import.format_plateforme": ("Ce fichier ne correspond pas à la plateforme de la cible : {detail}",
                                 "This file does not match the target platform: {detail}"),
    "import.trop_gros": ("Fichier trop gros ({max})", "File too large ({max})"),
    # familles des moteurs
    "connecteur": ("Équipement : {detail}", "Device: {detail}"),
    "collecte": ("Collecte : {detail}", "Collection: {detail}"),
    "import": ("Fichier importé : {detail}", "Imported file: {detail}"),
    "reglages": ("Réglages : {detail}", "Settings: {detail}"),
    "coffre": ("Coffre des secrets : {detail}", "Secret store: {detail}"),
    "certificat": ("Certificat illisible : {detail}", "Unreadable certificate: {detail}"),
    "schema": ("Schéma : {detail}", "Diagram: {detail}"),
    "dossier": ("Dossier : {detail}", "Document: {detail}"),
    "modele": ("Modèle de dossier : {detail}", "Document template: {detail}"),
    "dossier.en_cours": ("Génération déjà en cours pour ce dossier", "Generation already running for this document"),
    "modele.utilise": ("Modèle utilisé par un dossier : changer d'abord le modèle du dossier",
                       "Template used by a document: change the document's template first"),
    "modele.dernier": ("Il faut garder au moins un modèle", "At least one template must be kept"),
    "dossier.occupe": ("Rendus de dossier déjà en cours : réessayer dans un instant",
                       "Document renderings already running: try again in a moment"),
    "dossier.place": ("Moins de 1 Gio libre sur le disque de données : version du dossier non créée",
                      "Less than 1 GiB free on the data disk: document version not created"),
    "dossier.interdit": ("Réduire la conservation sous le nombre de versions gardées efface des versions : réservé à "
                         "l'administrateur", "Lowering retention below the number of kept versions deletes versions: "
                                             "administrators only"),
}

QUOI = {
    "cible": ("Cible", "Target"), "objet": ("Objet", "Object"), "collecte": ("Collecte", "Collection"),
    "cable": ("Câble", "Cable"), "collecteur": ("Script de collecte", "Collection script"),
    "port": ("Port", "Port"), "dossier": ("Dossier", "Document"), "modele": ("Modèle", "Template"),
    "version": ("Version", "Version"),
}


def installer() -> None:
    MESSAGES.update(PROPRES)


# champs des réponses écrits en français par les moteurs, traduits selon la langue de la requête (textes.py)
CHAMPS_MOTEUR = frozenset({"erreur", "detail", "avertissements"})


class RefusMoteur(Refus):
    """Refus dont le détail vient d'un moteur, en français : traduit avec le message (textes.py)."""

    def corps(self, langue: str) -> dict:
        r = Refus(self.code, self.cle, **{k: traduire(v, langue) for k, v in self.params.items()})
        r.extra = self.extra
        return r.corps(langue)


def refus(code: int, cle: str, detail: str = "", **params) -> Refus:
    """Refus lisible : clé exacte si elle a un message, sinon sa famille (préfixe avant le premier point)."""
    famille = cle if cle in MESSAGES else cle.split(".", 1)[0]
    if famille not in MESSAGES:
        famille = "kl.invalide"
    if famille == "kl.introuvable" and "quoi" not in params:
        params["quoi"] = detail or "?"
    if famille == "kl.existe" and "quoi" not in params:
        params["quoi"] = detail or "?"
    r = RefusMoteur(code, famille, detail=detail, **params)
    r.extra = {"key": cle}
    return r


def introuvable(quoi: str) -> Refus:
    fr, en = QUOI.get(quoi, (quoi, quoi))
    from ksocle.admin.routes import LANGUE
    return Refus(404, "kl.introuvable", quoi=en if LANGUE.get() == "en" else fr)
