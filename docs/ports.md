# kompendo — Ports et flux réseau

kompendo inventorie les équipements en lecture seule par leur API (HTTPS, certificat approuvé), par SSH (clé d'hôte approuvée) ou par SNMP (switchs), ou reçoit le fichier d'un script de collecte envoyé par le navigateur. Aucun agent. Appliance : 443 seulement ; conteneur : HTTP sur 8080 derrière un reverse proxy TLS.

### Appliance immuable (.ova ou .iso)

VM sur VMware, Proxmox, Hyper-V, XCP-ng ou KVM, ou serveur physique : interface en HTTPS sur 443, connexions sortantes vers les équipements inventoriés et les services.

![Appliance immuable (.ova ou .iso)](images/ports-appliance-fr.svg)

### Conteneur Docker derrière un reverse proxy TLS

Interface par le proxy (SSO possible) ; mêmes connexions sortantes que l'appliance.

![Conteneur Docker derrière un reverse proxy TLS](images/ports-conteneur-fr.svg)

_TCP ━━ · UDP ╍╍ · Autre (série, Bluetooth, local…) ┈┈ — la flèche part de qui ouvre la connexion ; pastille en tirets : optionnel._

## Flux

| Source → Destination | Port | Protocole |
|---|---|---|
| Poste de l'administrateur → kompendo _(optionnel)_ — appliance : accès système, fermé d'usine, ouvert pour une durée | 22 | TCP |
| Navigateur → kompendo — interface et API en HTTPS, dossiers Word / PDF, fichiers de collecte, exports kartovia | 443 | TCP |
| Reverse proxy (conteneur) → Conteneur kompendo — conteneur : interface et API en HTTP | 8104 → 8080 | TCP |
| kompendo → vCenter, ESXi, BMC, XCP-ng _(optionnel)_ — API vSphere (SOAP), Redfish (iDRAC, iLO, XCC), XenAPI | 443 | TCP |
| kompendo → Proxmox VE _(optionnel)_ — API Proxmox VE (jeton) | 8006 | TCP |
| kompendo → Linux, KVM, switchs _(optionnel)_ — SSH en lecture seule, clé d'hôte approuvée ; switchs : voisins LLDP, tables MAC | 22 | TCP |
| kompendo → Switchs _(optionnel)_ — SNMP v2c / v3 en lecture : LLDP-MIB, BRIDGE-MIB, Q-BRIDGE-MIB, IF-MIB | 161 | UDP |
| kompendo → Serveur SMTP _(optionnel)_ — alertes par e-mail | 587 / 465 / 25 | TCP |
| Navigateur → Fournisseur OIDC _(optionnel)_ | 443 | TCP |
| kompendo → Fournisseur OIDC _(optionnel)_ | 443 | TCP |
| kompendo → Contrôleurs AD _(optionnel)_ — connexion par l'AD : LDAPS, ou LDAP + StartTLS | 636 / 389 | TCP |
| kompendo → NAS / serveur de sauvegarde _(optionnel)_ — sauvegarde de l'application vers un partage SMB 2/3 | 445 | TCP |
| kompendo → NAS / serveur de sauvegarde _(optionnel)_ — sauvegarde vers un export NFS v3 | 111 / 2049 + mountd | TCP |
| kompendo → NAS / serveur de sauvegarde _(optionnel)_ — sauvegarde vers un serveur SFTP (clé d'hôte épinglée) | 22 | TCP |
| kompendo → github.com / api.github.com _(optionnel)_ — mises à jour (images signées de l'appliance) | 443 | TCP |
| kompendo → security-tracker.debian.org, api.osv.dev _(optionnel)_ — suivi des vulnérabilités | 443 | TCP |
| kompendo → Serveurs NTP _(optionnel)_ — appliance | 123 | UDP |
| kompendo → Serveurs DNS — résolution des noms des équipements | 53 | UDP |
| kompendo → Serveur syslog _(optionnel)_ — renvoi des journaux (option) | 514 | UDP |

**À savoir**

- Aucun agent sur les équipements : kompendo se connecte à eux avec un compte en lecture seule. Les hôtes Hyper-V et Linux / KVM que kompendo ne joint pas sont inventoriés par fichier : le script de collecte (PowerShell ou shell, en lecture seule) est lancé sur l'hôte, son fichier est envoyé depuis le navigateur sur 443 ; kompendo n'ouvre aucune connexion vers eux.
- kompendo n'écrit jamais sur un équipement : toutes les connexions vers les équipements sont des lectures.
- Appliance immuable : seul 443/TCP est ouvert (ping et réponse DHCP en plus) ; aucun port 80, SSH fermé d'usine (accès système). Le service écoute sur 8443, joignable seulement au travers de la redirection du pare-feu.

_Logos : Simple Icons (CC0). Les noms et logos cités sont des marques de leurs propriétaires respectifs, utilisés pour désigner les produits._

_Généré par tools/docs/schema-ports.py à partir de tools/docs/ports_data.py._
