# SPDX-License-Identifier: AGPL-3.0-or-later
"""Flux réseau de kompendo (source unique de la page Ports : schémas, tableau, docs, écran Infrastructure › Ports).

Relevé (2026-12-28) : Dockerfile (uvicorn 8080), deploiement/docker-compose.yml (KOMPENDO_PORT_HTTP=8104 → 8080),
appliance/nftables.conf (appliance : 443 → 8443 seulement, aucun port 80 ; sortie non filtrée), backend/app/connecteurs/
(API vSphere SOAP, Redfish et XenAPI sur 443, Proxmox VE sur 8006, SSH 22 vers Linux / KVM et switchs pour LLDP et
tables MAC, SNMP v2c / v3 sur 161/UDP vers les switchs : LLDP-MIB, BRIDGE-MIB, Q-BRIDGE-MIB, IF-MIB), collecteurs/ et
imports/ (fichiers envoyés par le navigateur, aucune connexion de kompendo), backend/app/_vendor/ksocle (OIDC, AD,
alertes SMTP, sauvegarde SMB / NFS / SFTP, mises à jour GitHub, suivi Debian + OSV, syslog). Adresses : exemples
RFC 5737 uniquement.
"""

NAV = {'fr': 'Navigateur', 'en': 'Browser'}
CONT = {'fr': 'Conteneur kompendo', 'en': 'kompendo container'}
APP = {'fr': 'kompendo', 'en': 'kompendo'}
CIBLES = {'fr': 'Équipements inventoriés', 'en': 'Inventoried devices'}
AD = {'fr': 'Contrôleurs AD', 'en': 'AD domain controllers'}
IDP = {'fr': 'Fournisseur OIDC', 'en': 'OIDC provider'}
SMTP = {'fr': 'Serveur SMTP', 'en': 'SMTP server'}
NAS = {'fr': 'NAS / serveur de sauvegarde', 'en': 'NAS / backup server'}
# Icône en trait 24×24 : un petit graphe (3 nœuds reliés) dans un disque ; à remplacer par le signe de la famille
# si besoin.
ICONE_KOMPENDO = ('M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0 -18 '
                  'M8.5 7.4a1.6 1.6 0 1 0 0 3.2a1.6 1.6 0 1 0 0 -3.2 '
                  'M15.5 7.4a1.6 1.6 0 1 0 0 3.2a1.6 1.6 0 1 0 0 -3.2 '
                  'M12 13.9a1.6 1.6 0 1 0 0 3.2a1.6 1.6 0 1 0 0 -3.2 '
                  'M10.1 9H13.9 M9.26 10.41L11.24 14.09 M14.74 10.41L12.76 14.09')


def _note(fr, en):
    return {'fr': fr, 'en': en}


DONNEES = {
    'id': 'kompendo',
    'name': 'kompendo',
    'icon_app': ICONE_KOMPENDO,
    'intro': {
        'fr': "kompendo inventorie les équipements en lecture seule par leur API (HTTPS, certificat approuvé), par SSH "
              "(clé d'hôte approuvée) ou par SNMP (switchs), ou reçoit le fichier d'un script de collecte envoyé par "
              "le navigateur. Aucun agent. Appliance : 443 seulement ; conteneur : HTTP sur 8080 derrière un reverse "
              "proxy TLS.",
        'en': "kompendo inventories devices read-only through their API (HTTPS, approved certificate), over SSH "
              "(approved host key) or SNMP (switches), or receives a collection-script file sent from the browser. "
              "No agent. Appliance: 443 only; container: HTTP on 8080 behind a TLS reverse proxy.",
    },
    'flows': [
        {'id': 'acces-ssh', 'src': {'fr': "Poste de l'administrateur", 'en': "Administrator's computer"}, 'dst': {'fr': 'kompendo', 'en': 'kompendo'},
         'port': '22', 'proto': 'TCP', 'required': False,
         'note': {'fr': "appliance : accès système, fermé d'usine, ouvert pour une durée",
                  'en': 'appliance: system access, closed by default, opened for a set time'}},
        # entrants
        {'id': 'ui', 'src': NAV, 'dst': APP, 'port': '443', 'proto': 'TCP', 'required': True,
         'note': _note('interface et API en HTTPS, dossiers Word / PDF, fichiers de collecte, exports kartovia',
                       'UI and API over HTTPS, Word / PDF documents, collection files, kartovia exports')},
        {'id': 'ui-http', 'src': {'fr': 'Reverse proxy (conteneur)', 'en': 'Reverse proxy (container)'},
         'dst': CONT, 'port': '8104 → 8080', 'proto': 'TCP', 'required': True,
         'note': _note('conteneur : interface et API en HTTP', 'container: UI and API over HTTP')},
        # sortants vers les équipements inventoriés (lecture seule)
        {'id': 't-443', 'src': APP, 'dst': {'fr': 'vCenter, ESXi, BMC, XCP-ng', 'en': 'vCenter, ESXi, BMC, XCP-ng'},
         'port': '443', 'proto': 'TCP', 'required': False,
         'note': _note('API vSphere (SOAP), Redfish (iDRAC, iLO, XCC), XenAPI',
                       'vSphere (SOAP), Redfish (iDRAC, iLO, XCC), XenAPI APIs')},
        {'id': 't-pve', 'src': APP, 'dst': 'Proxmox VE', 'port': '8006', 'proto': 'TCP', 'required': False,
         'note': _note('API Proxmox VE (jeton)', 'Proxmox VE API (token)')},
        {'id': 't-ssh', 'src': APP, 'dst': {'fr': 'Linux, KVM, switchs', 'en': 'Linux, KVM, switches'}, 'port': '22',
         'proto': 'TCP', 'required': False,
         'note': _note('SSH en lecture seule, clé d\'hôte approuvée ; switchs : voisins LLDP, tables MAC',
                       'read-only SSH, approved host key; switches: LLDP neighbours, MAC tables')},
        {'id': 't-snmp', 'src': APP, 'dst': {'fr': 'Switchs', 'en': 'Switches'}, 'port': '161', 'proto': 'UDP',
         'required': False,
         'note': _note('SNMP v2c / v3 en lecture : LLDP-MIB, BRIDGE-MIB, Q-BRIDGE-MIB, IF-MIB',
                       'read-only SNMP v2c / v3: LLDP-MIB, BRIDGE-MIB, Q-BRIDGE-MIB, IF-MIB')},
        # communs du socle
        {'id': 'smtp', 'src': APP, 'dst': SMTP, 'port': '587 / 465 / 25', 'proto': 'TCP', 'required': False,
         'note': _note('alertes par e-mail', 'e-mail alerts')},
        {'id': 'oidc-nav', 'src': NAV, 'dst': IDP, 'port': '443', 'proto': 'TCP', 'required': False},
        {'id': 'oidc-srv', 'src': APP, 'dst': IDP, 'port': '443', 'proto': 'TCP', 'required': False},
        {'id': 'ad', 'src': APP, 'dst': AD, 'port': '636 / 389', 'proto': 'TCP', 'required': False,
         'note': _note('connexion par l\'AD : LDAPS, ou LDAP + StartTLS', 'AD sign-in: LDAPS, or LDAP + StartTLS')},
        {'id': 'appbackup-smb', 'src': APP, 'dst': NAS, 'port': '445', 'proto': 'TCP', 'required': False,
         'note': _note('sauvegarde de l\'application vers un partage SMB 2/3', 'application backup to an SMB 2/3 share')},
        {'id': 'appbackup-nfs', 'src': APP, 'dst': NAS, 'port': '111 / 2049 + mountd', 'proto': 'TCP', 'required': False,
         'note': _note('sauvegarde vers un export NFS v3', 'backup to an NFS v3 export')},
        {'id': 'appbackup-sftp', 'src': APP, 'dst': NAS, 'port': '22', 'proto': 'TCP', 'required': False,
         'note': _note('sauvegarde vers un serveur SFTP (clé d\'hôte épinglée)', 'backup to an SFTP server (pinned host key)')},
        {'id': 'github', 'src': APP, 'dst': 'github.com / api.github.com', 'port': '443', 'proto': 'TCP', 'required': False,
         'note': _note('mises à jour (images signées de l\'appliance)', 'updates (signed appliance images)')},
        {'id': 'securite', 'src': APP, 'dst': 'security-tracker.debian.org, api.osv.dev', 'port': '443', 'proto': 'TCP',
         'required': False, 'note': _note('suivi des vulnérabilités', 'vulnerability tracking')},
        {'id': 'ntp', 'src': APP, 'dst': {'fr': 'Serveurs NTP', 'en': 'NTP servers'}, 'port': '123', 'proto': 'UDP',
         'required': False, 'note': _note('appliance', 'appliance')},
        {'id': 'dns', 'src': APP, 'dst': {'fr': 'Serveurs DNS', 'en': 'DNS servers'}, 'port': '53', 'proto': 'UDP',
         'required': True, 'note': _note('résolution des noms des équipements', 'device name resolution')},
        {'id': 'syslog', 'src': APP, 'dst': {'fr': 'Serveur syslog', 'en': 'Syslog server'}, 'port': '514', 'proto': 'UDP',
         'required': False, 'note': _note('renvoi des journaux (option)', 'log forwarding (option)')},
    ],
    'notes': [
        {'fr': "Aucun agent sur les équipements : kompendo se connecte à eux avec un compte en lecture seule. Les hôtes "
               "Hyper-V et Linux / KVM que kompendo ne joint pas sont inventoriés par fichier : le script de collecte "
               "(PowerShell ou shell, en lecture seule) est lancé sur l'hôte, son fichier est envoyé depuis le "
               "navigateur sur 443 ; kompendo n'ouvre aucune connexion vers eux.",
         'en': 'No agent on the devices: kompendo connects to them with a read-only account. Hyper-V and Linux / KVM '
               'hosts that kompendo cannot reach are inventoried by file: the read-only collection script (PowerShell '
               'or shell) runs on the host and its file is sent from the browser on 443; kompendo opens no '
               'connection to them.'},
        {'fr': "kompendo n'écrit jamais sur un équipement : toutes les connexions vers les équipements sont des lectures.",
         'en': 'kompendo never writes to a device: every connection to a device is a read.'},
        {'fr': "Appliance immuable : seul 443/TCP est ouvert (ping et réponse DHCP en plus) ; aucun port 80, SSH fermé d'usine (accès système). "
               "Le service écoute sur 8443, joignable seulement au travers de la redirection du pare-feu.",
         'en': 'Immutable appliance: only 443/TCP is open (plus ping and DHCP replies); no port 80, SSH closed by default (system access). The service '
               'listens on 8443, reachable only through the firewall redirection.'},
    ],
    'deployments': [
        {'id': 'appliance', 'title': {'fr': 'Appliance immuable (.ova ou .iso)', 'en': 'Immutable appliance (.ova or .iso)'},
         'desc': {'fr': 'VM sur VMware, Proxmox, Hyper-V, XCP-ng ou KVM, ou serveur physique : interface en HTTPS sur 443, '
                        'connexions sortantes vers les équipements inventoriés et les services.',
                  'en': 'VM on VMware, Proxmox, Hyper-V, XCP-ng or KVM, or physical server: UI over HTTPS on 443, '
                        'outbound connections to the inventoried devices and services.'},
         'nodes': [
             {'id': 'nav', 'col': 0, 'row': 0, 'rows': 2, 'icon': 'navigateur', 'label': NAV, 'sub': ['192.0.2.50']},
             {'id': 'dns', 'col': 0, 'row': 2, 'rows': 2, 'icon': 'dns', 'label': 'DNS', 'sub': ['192.0.2.53']},
             {'id': 'ntp', 'col': 0, 'row': 4, 'rows': 2, 'icon': 'horloge', 'label': 'NTP', 'sub': ['ntp.example.org']},
             {'id': 'smtp', 'col': 0, 'row': 6, 'rows': 2, 'icon': 'mail', 'label': 'SMTP', 'sub': [{'fr': 'alertes', 'en': 'alerts'}]},
             {'id': 'idp', 'col': 0, 'row': 8, 'rows': 2, 'icon': 'annuaire', 'label': 'OIDC, AD', 'sub': [{'fr': 'connexion', 'en': 'sign-in'}]},
             {'id': 'nas', 'col': 0, 'row': 10, 'rows': 2, 'icon': 'stockage', 'label': 'NAS', 'sub': ['SMB, NFS, SFTP']},
             {'id': 'gh', 'col': 0, 'row': 12, 'rows': 2, 'icon': 'github', 'label': 'GitHub', 'sub': [{'fr': 'mises à jour', 'en': 'updates'}]},
             {'id': 'sec', 'col': 0, 'row': 14, 'rows': 2, 'icon': 'internet', 'label': 'Debian, OSV', 'sub': [{'fr': 'vulnérabilités', 'en': 'vulnerabilities'}]},
             {'id': 'slog', 'col': 0, 'row': 16, 'rows': 2, 'icon': 'journal', 'label': 'Syslog', 'sub': [{'fr': 'option', 'en': 'optional'}]},
             {'id': 'k', 'col': 1, 'row': 0, 'rows': 18, 'icon': 'self', 'label': 'kompendo',
              'sub': [{'fr': 'appliance immuable', 'en': 'immutable appliance'}, '198.51.100.30']},
             {'id': 'vmw', 'col': 2, 'row': 0, 'rows': 3, 'icon': 'vmware', 'label': 'vCenter / ESXi', 'sub': ['vSphere API']},
             {'id': 'bmc', 'col': 2, 'row': 3, 'rows': 3, 'icon': 'bmc', 'label': 'BMC', 'sub': ['Redfish']},
             {'id': 'xcp', 'col': 2, 'row': 6, 'rows': 3, 'icon': 'hyperviseur', 'label': 'XCP-ng', 'sub': ['XenAPI']},
             {'id': 'pve', 'col': 2, 'row': 9, 'rows': 3, 'icon': 'proxmox', 'label': 'Proxmox VE', 'sub': [{'fr': 'jeton d\'API', 'en': 'API token'}]},
             {'id': 'lnx', 'col': 2, 'row': 12, 'rows': 3, 'icon': 'linux', 'label': 'Linux, KVM', 'sub': ['SSH']},
             {'id': 'net', 'col': 2, 'row': 15, 'rows': 3, 'icon': 'reseau', 'label': {'fr': 'Switchs', 'en': 'Switches'},
              'sub': ['SSH, SNMP']},
         ],
         'links': [
             {'from': 'nav', 'to': 'k', 'port': '443', 'proto': 'tcp', 'flow': 'ui'},
             {'from': 'nav', 'to': 'k', 'port': '22', 'proto': 'tcp', 'flow': 'acces-ssh'},
             {'from': 'k', 'to': 'vmw', 'port': '443', 'proto': 'tcp', 'flow': 't-443'},
             {'from': 'k', 'to': 'bmc', 'port': '443', 'proto': 'tcp', 'flow': 't-443'},
             {'from': 'k', 'to': 'xcp', 'port': '443', 'proto': 'tcp', 'flow': 't-443'},
             {'from': 'k', 'to': 'pve', 'port': '8006', 'proto': 'tcp', 'flow': 't-pve'},
             {'from': 'k', 'to': 'lnx', 'port': '22', 'proto': 'tcp', 'flow': 't-ssh'},
             {'from': 'k', 'to': 'net', 'port': '22', 'proto': 'tcp', 'flow': 't-ssh'},
             {'from': 'k', 'to': 'net', 'port': '161', 'proto': 'udp', 'flow': 't-snmp'},
             {'from': 'k', 'to': 'dns', 'port': '53', 'proto': 'udp', 'flow': 'dns'},
             {'from': 'k', 'to': 'ntp', 'port': '123', 'proto': 'udp', 'flow': 'ntp'},
             {'from': 'k', 'to': 'smtp', 'port': '587', 'proto': 'tcp', 'flow': 'smtp'},
             {'from': 'k', 'to': 'idp', 'port': '443', 'proto': 'tcp', 'flow': 'oidc-srv'},
             {'from': 'k', 'to': 'idp', 'port': '636', 'proto': 'tcp', 'flow': 'ad'},
             {'from': 'k', 'to': 'nas', 'port': '445', 'proto': 'tcp', 'flow': 'appbackup-smb'},
             {'from': 'k', 'to': 'gh', 'port': '443', 'proto': 'tcp', 'flow': 'github'},
             {'from': 'k', 'to': 'sec', 'port': '443', 'proto': 'tcp', 'flow': 'securite'},
             {'from': 'k', 'to': 'slog', 'port': '514', 'proto': 'udp', 'flow': 'syslog'},
         ]},
        {'id': 'conteneur', 'title': {'fr': 'Conteneur Docker derrière un reverse proxy TLS', 'en': 'Docker container behind a TLS reverse proxy'},
         'desc': {'fr': 'Interface par le proxy (SSO possible) ; mêmes connexions sortantes que l\'appliance.',
                  'en': 'UI through the proxy (SSO possible); same outbound connections as the appliance.'},
         'nodes': [
             {'id': 'nav', 'col': 0, 'row': 0, 'rows': 6, 'icon': 'navigateur', 'label': NAV},
             {'id': 'proxy', 'col': 1, 'row': 0, 'rows': 4, 'icon': 'reseau', 'label': 'Proxy', 'sub': ['TLS, SSO']},
             {'id': 'idp', 'col': 1, 'row': 4, 'rows': 2, 'icon': 'keycloak', 'label': 'OIDC', 'sub': ['Keycloak…']},
             {'id': 'k', 'col': 2, 'row': 0, 'rows': 12, 'icon': 'self', 'label': 'kompendo',
              'sub': ['8080', {'fr': 'hôte : 8104', 'en': 'host: 8104'}]},
             {'id': 'api', 'col': 3, 'row': 0, 'rows': 2, 'icon': 'serveur', 'label': {'fr': 'API des équipements', 'en': 'Device APIs'},
              'sub': ['443, 8006']},
             {'id': 'ssh', 'col': 3, 'row': 2, 'rows': 2, 'icon': 'linux', 'label': 'Linux, KVM', 'sub': ['SSH 22']},
             {'id': 'net', 'col': 3, 'row': 4, 'rows': 2, 'icon': 'reseau', 'label': {'fr': 'Switchs', 'en': 'Switches'},
              'sub': ['SSH 22, SNMP 161']},
             {'id': 'smtp', 'col': 3, 'row': 6, 'rows': 2, 'icon': 'mail', 'label': 'SMTP', 'sub': [{'fr': 'alertes', 'en': 'alerts'}]},
             {'id': 'nas', 'col': 3, 'row': 8, 'rows': 2, 'icon': 'stockage', 'label': 'NAS', 'sub': ['SMB, NFS, SFTP']},
             {'id': 'gh', 'col': 3, 'row': 10, 'rows': 2, 'icon': 'github', 'label': 'GitHub', 'sub': [{'fr': 'mises à jour', 'en': 'updates'}]},
         ],
         'zones': [{'label': {'fr': 'Hôte Docker', 'en': 'Docker host'}, 'nodes': ['k']}],
         'links': [
             {'from': 'nav', 'to': 'proxy', 'port': '443', 'proto': 'tcp', 'flow': 'ui'},
             {'from': 'nav', 'to': 'idp', 'port': '443', 'proto': 'tcp', 'flow': 'oidc-nav'},
             {'from': 'proxy', 'to': 'k', 'port': '8104', 'proto': 'tcp', 'flow': 'ui-http'},
             {'from': 'k', 'to': 'api', 'port': '443', 'proto': 'tcp', 'flow': 't-443'},
             {'from': 'k', 'to': 'api', 'port': '8006', 'proto': 'tcp', 'flow': 't-pve'},
             {'from': 'k', 'to': 'ssh', 'port': '22', 'proto': 'tcp', 'flow': 't-ssh'},
             {'from': 'k', 'to': 'net', 'port': '22', 'proto': 'tcp', 'flow': 't-ssh'},
             {'from': 'k', 'to': 'net', 'port': '161', 'proto': 'udp', 'flow': 't-snmp'},
             {'from': 'k', 'to': 'smtp', 'port': '587', 'proto': 'tcp', 'flow': 'smtp'},
             {'from': 'k', 'to': 'nas', 'port': '2049', 'proto': 'tcp', 'flow': 'appbackup-nfs'},
             {'from': 'k', 'to': 'nas', 'port': '22', 'proto': 'tcp', 'flow': 'appbackup-sftp'},
             {'from': 'k', 'to': 'gh', 'port': '443', 'proto': 'tcp', 'flow': 'github'},
         ]},
    ],
}
