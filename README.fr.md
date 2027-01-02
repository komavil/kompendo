<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo/kompendo-logo-sombre.svg">
    <img alt="kompendo" src="docs/logo/kompendo-logo-clair.svg" height="64">
  </picture>
</h1>

**by [Komavil](https://komavil.eu)** · [GitHub](https://github.com/komavil) · [YouTube](https://www.youtube.com/@komavil)

**Le dossier d'exploitation qui se met à jour tout seul**, en Word et en PDF.
Version 0.0.1-alpha. *[English](README.md)*

| Tableau de bord | Schéma virtuel |
|---|---|
| ![Tableau de bord](docs/images/dashboard-fr-dark.png) | ![Schéma virtuel](docs/images/virtual-diagram-fr-dark.png) |

## Installation

[Dernière version](https://github.com/komavil/kompendo/releases)

| Système | Fichier |
|---|---|
| VMware | `kompendo-<version>.ova` |
| Proxmox VE, Hyper-V, XCP-ng, KVM, serveur | `kompendo-<version>-amd64.iso` |
| Clé USB, sans installation | `kompendo-<version>-usb-amd64.img.xz` |
| Docker | `ghcr.io/komavil/kompendo` |

```sh
git clone https://github.com/komavil/kompendo && cd kompendo/deploiement && cp .env.exemple .env && docker compose up -d
```

## Fonctions

- **Dossier** Word et PDF, schémas compris
- **Modèles** modifiables
- **Un dossier** par client, site ou cluster
- **Versions** et différences
- **Planification** ou à chaque changement
- **Inventaire** avec recherche
- **Import** depuis kartovia
- **Connexion** : comptes locaux, double authentification, Active Directory, Keycloak
- **Sauvegarde** chiffrée, à la main ou planifiée
- **Mises à jour** depuis l'interface
- **Thème** : clair ou sombre
- **Langues** : français, anglais

## Compatible avec

VMware vSphere, Proxmox VE, Hyper-V, XCP-ng, KVM, Linux, iDRAC, iLO, XCC, switchs Cisco et Dell OS10, baies Redfish.

Essayé en simulation seulement, pas encore sur de vrais équipements.

## Documentation

[Ports réseau](docs/ports.md) · [Construction](docs/building.md) · [Versions](CHANGELOG.md)

## Licence

[AGPL-3.0-or-later](LICENSE) — Gregory Roche et Claude Code.

> **L'intelligence artificielle est formidable, ne lui faites pas confiance.** Écrit avec l'aide d'une IA : vérifiez vos sauvegardes 😊
