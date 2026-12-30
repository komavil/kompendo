# SPDX-License-Identifier: AGPL-3.0-or-later
"""kompendo : dossier d'exploitation automatique — inventaire en lecture seule des hyperviseurs, systèmes, switchs,
BMC et baies (moteur repris de kartovia), transformé en dossier d'exploitation Word et PDF, schémas compris, avec
versions, différences entre versions, modèle modifiable et planification."""
import os as _os
import sys as _sys

_VENDOR = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '_vendor')
if _VENDOR not in _sys.path:
    _sys.path.insert(0, _VENDOR)       # ksocle figé (docs/ksocle.md) : prioritaire sur toute copie installée
