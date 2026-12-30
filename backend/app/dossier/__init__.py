# SPDX-License-Identifier: AGPL-3.0-or-later
"""Dossier d'exploitation : le document (DTSI / dossier d'exploitation) tiré de l'inventaire relevé en lecture seule.

Chaîne : modèle (`modele`, chapitres modifiables) + périmètre (cibles) + inventaire → contenu structuré
(`contenu.construire` : titres, paragraphes, listes, tableaux, schémas en primitives) → version figée (contenu gardé
en base, compressé, avec son empreinte) → rendu Word (`rendu_docx`) et PDF (`rendu_pdf`) à la demande, identiques à
chaque téléchargement (dates et métadonnées prises dans la version). Différences entre deux versions
(`difference`), planification (`planification`) et service (`service.Dossiers`).

Aucun module de ce paquet ne joint un équipement : tout est lu dans la base de kompendo."""
