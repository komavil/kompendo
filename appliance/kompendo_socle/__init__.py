# SPDX-License-Identifier: AGPL-3.0-or-later
"""Appliance immuable kompendo : ce qui lui est propre. Le moteur root (configuration signée, premier démarrage, socket de la page
« Système immuable », mises en service, console) est commun : ksocle.appliance, jamais recopié ici.

Un seul port public, 443 (interface et API) ; aucune action ni commande de console propre. La clé maîtresse du coffre
(identifiants des équipements inventoriés) est créée par le service dans son dossier de données (secrets/, 0600) et suit la
sauvegarde .kbak."""
from ksocle.appliance import Travail, declarer

declarer(
    nom='kompendo', uid=973, depot='komavil/kompendo',
    travaux={'collecte': Travail('collecte en cours', 'collection in progress', 2 * 3600),
             'dossier': Travail("dossier en cours d'écriture", 'document being written', 3600),
             'sauvegarde': Travail('sauvegarde en cours', 'backup in progress', 6 * 3600)})
