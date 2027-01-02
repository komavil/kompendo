<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo/kompendo-logo-sombre.svg">
    <img alt="kompendo" src="docs/logo/kompendo-logo-clair.svg" height="64">
  </picture>
</h1>

**by [Komavil](https://komavil.eu)** · [GitHub](https://github.com/komavil) · [YouTube](https://www.youtube.com/@komavil)

**The operations manual that updates itself**, in Word and PDF.
Version 0.0.1-alpha. *[Français](README.fr.md)*

| Dashboard | Virtual diagram |
|---|---|
| ![Dashboard](docs/images/dashboard-en-dark.png) | ![Virtual diagram](docs/images/virtual-diagram-en-dark.png) |

## Install

[Latest release](https://github.com/komavil/kompendo/releases)

| System | File |
|---|---|
| VMware | `kompendo-<version>.ova` |
| Proxmox VE, Hyper-V, XCP-ng, KVM, server | `kompendo-<version>-amd64.iso` |
| USB drive, no installation | `kompendo-<version>-usb-amd64.img.xz` |
| Docker | `ghcr.io/komavil/kompendo` |

```sh
git clone https://github.com/komavil/kompendo && cd kompendo/deploiement && cp .env.exemple .env && docker compose up -d
```

## Features

- **Manual** in Word and PDF, diagrams included
- **Templates** you can edit
- **One manual** per customer, site or cluster
- **Versions** and differences
- **Scheduled**, or on every change
- **Inventory** with search
- **Import** from kartovia
- **Sign-in**: local accounts, two-factor codes, Active Directory, Keycloak
- **Backup**, encrypted, by hand or scheduled
- **Updates** from the interface
- **Theme**: light or dark
- **Languages**: English, French

## Works with

VMware vSphere, Proxmox VE, Hyper-V, XCP-ng, KVM, Linux, iDRAC, iLO, XCC, Cisco and Dell OS10 switches, Redfish storage arrays.

Tried in simulation only, not yet on real equipment.

## Documentation

[Network ports](docs/ports.en.md) · [Build](docs/building.md) · [Changelog](CHANGELOG.md)

## License

[AGPL-3.0-or-later](LICENSE) — Gregory Roche and Claude Code.

> **Artificial intelligence is amazing — don't trust it.** Written with the help of an AI: check your backups 😊
