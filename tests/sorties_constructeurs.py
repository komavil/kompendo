# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorties RÉELLES publiées par les éditeurs (copie mot pour mot, aucune adresse ni aucun nom remplacé), pour les
tests de correspondance des ports LLDP / CDP (tests/test_correspondance_ports.py). Chaque bloc cite sa source ;
détail et observations : docs/etude/reseau-snmp-lldp.md § Correspondance des ports (0.0.2). Quand un bloc a dû être
remis en lignes (lignes collées dans la page source), c'est dit."""

# --- Cisco IOS-XE (Catalyst), voisin téléphone IP — guide Cisco ISE « Device Sensor » :
# https://www.cisco.com/c/en/us/support/docs/security/identity-services-engine/200292-Configure-Device-Sensor-for-ISE-Profilin.html
IOS_XE_LLDP_DETAIL = """Switch#show lldp neighbors GigabitEthernet1/0/1 details
------------------------------------------------
Local Intf: Gi1/0/1
Local Intf service instance: -
Chassis id: 0.0.0.0
Port id: E8EB34D9B8F7:P1
Port Description: SW PORT
System Name: SEPE8EB34D9B8F7

System Description:
Cisco IP Phone 8811, V1, sip88xx.12-8-1-0101-482.loads

Time remaining: 175 seconds
System Capabilities: B,T
Enabled Capabilities: B,T
Management Addresses - not advertised
Auto Negotiation - supported, enabled
"""

# --- Cisco IOS (12.2), référence des commandes Carrier Ethernet — `show lldp neighbors detail` sans « Local Intf » :
# https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/cether/command/ce-cr-book/ce-s1.html
IOS_LLDP_DETAIL_ANCIEN = """Device# show lldp neighbors detail

------------------------------------------------
Chassis id: aabb.cc00.6502
Port id: Et2/0
Port Description: Ethernet2/0
System Name: r101
"""

# --- Cisco IOS, référence des commandes CDP — `show cdp neighbors detail` :
# https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/cdp/command/cdp-cr-book/cdp-cr-a1.html
IOS_CDP_DETAIL = """Device# show cdp neighbors detail

Device ID: device.cisco.com
Entry address(es):
  IPv6 address: FE80::203:E3FF:FE6A:BF81  (link-local)
  IPv6 address: 4000::BC:0:0:C0A8:BC06  (global unicast)
Platform: cisco 3640,  Capabilities: Router
Interface: Ethernet0/1,  Port ID (outgoing port): Ethernet0/1
Holdtime : 160 sec
"""
# ligne du même guide ISE que IOS_XE_LLDP_DETAIL
IOS_CDP_ISE = "Interface: GigabitEthernet1/0/1,  Port ID (outgoing port): Port 1"

# --- Dell EMC SmartFabric OS10 10.3.0E, guide utilisateur (PDF officiel, p. 120-121 et p. 36) :
# https://dl.dell.com/manuals/all-products/esuprt_networking_int/esuprt_networking_operating_systems/dell-emc-smartfabric-os10_reference-guide3_en-us.pdf
OS10_LLDP_DETAIL = """OS10# show lldp neighbors interface ethernet 1/1/1 detail

Remote Chassis ID Subtype: Mac address (4)
Remote Chassis ID: 00:13:21:57:ca:40
Remote Port Subtype: Interface name (5)
Remote Port ID: ethernet1/1/10
Remote Port Description: Ethernet port 1
Local Port ID: ethernet1/1/1
Locally assigned remote Neighbor Index: 3
Remote TTL: 120
Remote System Name: LLDP-pkt-gen
"""
OS10_ETAT = """OS10# showint status
---------------------------------------------------------------------------------
Port            Description     Status   Speed    Duplex   Mode Vlan Tagged-Vlans
---------------------------------------------------------------------------------
Eth 1/1/1                       up       40G               A    1    -
Eth 1/1/2                       up       40G               A    1    -
"""
OS10_LLDP_TABLEAU = """OS10# show lldp neighbors
Loc PortID        Rem Host Name   Rem Port Id         Rem Chassis Id
----------------------------------------------------------------------
ethernet1/1/2     Not Advertised  fortyGigE 0/56      00:01:e8:8a:fd:35
ethernet1/1/20:1  Not Advertised  GigabitEthernet 1/0 00:01:e8:05:db:05
"""

# --- Dell PowerSwitch SmartFabric OS10 avec Cisco ACI, guide de déploiement (lignes du tableau collées sur une ligne
# dans la page : remises une par ligne, contenu inchangé) :
# https://www.dell.com/en-us/infohub/articles/dell-powerswitch-smartfabric-os10-with-cisco-aci-deployment-guide
OS10_ACI_LLDP_TABLEAU = """S5248F-1# show lldp neighbors
Loc PortID          Rem Host Name        Rem Port Id           Rem Chassis Id
--------------------------------------------------------------------------------
ethernet1/1/3       Not Advertised       24:8a:07:28:07:fa     24:8a:07:28:07:fc
ethernet1/1/4       Not Advertised       24:8a:07:3b:ec:e4     24:8a:07:3b:ec:e6
ethernet1/1/53      S5248F-2             ethernet1/1/54        54:bf:64:ba:33:c0
ethernet1/1/54      S5248F-2             ethernet1/1/53        54:bf:64:ba:33:c0
ethernet1/1/55      Leaf1                Eth1/51               00:be:75:19:40:13
ethernet1/1/56      Leaf2                Eth1/51               4c:77:6d:f1:ee:7d
mgmt1/1/1           OS10                 ethernet1/1/5         64:00:6a:c6:f4:a0
"""

# --- Cisco Nexus 3548 NX-OS 10.6(x), guide Layer 2 — `show lldp neighbors` (voisin IOS-XE en forme courte, voisins
# NX-OS en forme longue) :
# https://www.cisco.com/c/en/us/td/docs/dcn/nx-os/nexus3548/106x/configuration/layer-2-switching/cisco-nexus-3548-nx-os-layer-2-switching-configuration-guide-106x/m-configuring-lldp.html
NXOS_LLDP_TABLEAU = """Device ID            Local Intf      Hold-time  Capability  Port ID
SW-INSBU-JWALA-PP52.cisco.com
                     mgmt0           120        B           Gi1/0/37
MTC-2                Eth1/41         120        BR          Ethernet1/43
MTC-CR2              Eth1/42         120        BR          Ethernet1/43
"""

# --- lldpd, sortie attendue des tests officiels du projet (`lldpcli show neighbors details`, `-f json`) :
# https://raw.githubusercontent.com/lldpd/lldpd/master/tests/integration/test_lldpcli.py
# (kompendo lit `lldpctl -f json0` : mêmes valeurs, toutes en listes ; le bloc json0 ci-dessous est la forme json0 de
# ces valeurs, reconstruite d'après la documentation du format, pas copiée d'une sortie)
LLDPD_TEXTE = """Interface:    eth0, via: LLDP, RID: 1, Time: 0 day, 00:00:{seconds}
  Chassis:
    ChassisID:    mac 00:00:00:00:00:02
    SysName:      ns-2.example.com
  Port:
    PortID:       mac 00:00:00:00:00:02
    PortDescr:    eth1
    TTL:          120{dot3}
"""
LLDPD_JSON0 = {"lldp": [{"interface": [{
    "name": "eth0", "via": "LLDP", "rid": "1",
    "chassis": [{"id": [{"type": "mac", "value": "00:00:00:00:00:02"}], "name": [{"value": "ns-2.example.com"}]}],
    "port": [{"id": [{"type": "mac", "value": "00:00:00:00:00:02"}], "descr": [{"value": "eth1"}],
              "ttl": [{"value": "120"}]}]}]}]}

# --- Noms longs ↔ courts relevés dans les sorties Cisco publiées (aucune table officielle des abréviations) :
# C9300 17.16 https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9300/software/release/17-16/command_reference/b_1716_9300_cr/interface_and_hardware_commands.html
# C9500 17.14 https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9500/software/release/17-14/command_reference/b_1714_9500_cr/interface_and_hardware_commands.html
# Catalyst 9000, boucles de niveau 2 https://www.cisco.com/c/en/us/support/docs/switches/catalyst-9200-series-switches/221191-troubleshoot-layer-2-loops.html
# App hosting 17.16 https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/prog/configuration/1716/b_1716_programmability_cg/m_1716_prog_app_hosting.html
PAIRES_NOMS = [
    ("GigabitEthernet1/0/1", "Gi1/0/1"),
    ("TenGigabitEthernet1/1/1", "Te1/1/1"),
    ("TwoGigabitEthernet1/0/1", "Tw1/0/1"),              # 2,5 G
    ("TwentyFiveGigE1/1/1", "Twe 1/1/1"),                # 25 G ; tableau CDP avec espace
    ("FiveGigabitEthernet1/0/36", "Fi1/0/36"),
    ("FortyGigabitEthernet1/1/1", "Fo1/1/1"),
    ("HundredGigE1/0/45", "Hu1/0/45"),
    ("AppGigabitEthernet3/0/1", "Ap3/0/1"),
    ("Port-channel1", "Po1"),
    ("Ethernet1/43", "Eth1/43"),                         # NX-OS
    ("ethernet1/1/1", "Eth 1/1/1"),                      # OS10 : LLDP / état des interfaces
    ("ethernet1/1/20:1", "Eth 1/1/20:1"),                # OS10, port éclaté
    ("ethernet1/1/55", "Eth 1/1/55"),                    # OS10 : LLDP / agrégat
    ("fortyGigE 0/56", "Fo0/56"),                        # OS9 annoncé à un OS10
    ("GigabitEthernet 1/0", "Gi1/0"),                    # OS9
    ("Ethernet0/1", "Et0/1"),                           # IOS ancien : « Et2/0 » / « Ethernet2/0 »
    ("Gig 0", "Gi0"),                                    # tableau CDP
]
PAIRES_DIFFERENTES = [("Tw1/0/1", "Twe1/0/1"), ("Fi1/0/1", "Fo1/0/1"), ("Te1/0/1", "Twe1/0/1"),
                      ("Gi1/0/1", "Gi1/0/10"), ("eth0", "eth1")]
