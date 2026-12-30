# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorties `show` inventées de deux switchs (Cisco IOS, Dell OS10) pour les tests du connecteur ssh_switch.

Mise en page : celle des éditeurs (docs/etude/reseau-snmp-lldp.md § 6.2 et 6.3). Cisco `show interfaces status` :
Duplex et Speed alignés à droite sous leur en-tête (« a-1000 » commence avant la colonne « Speed ») ; OS10 `show
interface status` : colonnes alignées à gauche, nom de port avec espace (« Eth 1/1/1 »), Mode A / T."""


def _ios_etat(lignes) -> str:
    t = f"{'Port':<10}{'Name':<19}{'Status':<13}{'Vlan':<11}{'Duplex':<8}{'Speed':<6}Type\n"
    for port, nom, etat, vlan, duplex, vitesse, type_ in lignes:
        t += f"{port:<10}{nom:<19}{etat:<13}{vlan:<11}{duplex:>6} {vitesse:>6} {type_}".rstrip() + "\n"
    return t


def _os10_etat(lignes) -> str:
    trait = "-" * 99 + "\n"
    t = trait + f"{'Port':<16}{'Description':<16}{'Status':<9}{'Speed':<9}{'Duplex':<9}{'Mode':<5}{'Vlan':<5}" \
                "Tagged-Vlans\n" + trait
    for port, desc, etat, vitesse, duplex, mode, vlan, tag in lignes:
        t += f"{port:<16}{desc:<16}{etat:<9}{vitesse:<9}{duplex:<9}{mode:<5}{vlan:<5}{tag}".rstrip() + "\n"
    return t


IOS_VERSION = """Cisco IOS Software, C2960X Software (C2960X-UNIVERSALK9-M), Version 15.2(7)E4, RELEASE SOFTWARE (fc2)
Technical Support: http://www.cisco.com/techsupport
Copyright (c) 1986-2021 by Cisco Systems, Inc.

ROM: Bootstrap program is C2960X boot loader
BOOTLDR: C2960X Boot Loader (C2960X-HBOOT-M) Version 15.2(7r)E, RELEASE SOFTWARE (fc1)

sw-acces-01 uptime is 12 weeks, 3 days, 4 hours, 1 minute
System returned to ROM by power-on
System image file is "flash:c2960x-universalk9-mz.152-7.E4.bin"

cisco WS-C2960X-24TS-L (APM86XXX) processor (revision B0) with 524288K bytes of memory.
Processor board ID FOC0000X0AA
24 GigabitEthernet interfaces
2 Ten Gigabit Ethernet interfaces

Base ethernet MAC Address       : 02:00:00:00:00:01
Motherboard assembly number     : 73-00000-00
Model revision number           : B0
Model number                    : WS-C2960X-24TS-L
System serial number            : FOC0000X0AA

Switch Ports Model                     SW Version            SW Image
------ ----- -----                     ----------            ----------
*    1 26    WS-C2960X-24TS-L          15.2(7)E4             C2960X-UNIVERSALK9-M

Configuration register is 0xF
"""

IOS_ETAT = _ios_etat([
    ("Gi1/0/1", "kvm-a eno1", "connected", "10", "a-full", "a-1000", "10/100/1000BaseTX"),
    ("Gi1/0/2", "", "notconnect", "1", "auto", "auto", "10/100/1000BaseTX"),
    ("Gi1/0/3", "esx-a vmnic0", "connected", "trunk", "full", "1000", "10/100/1000BaseTX"),
    ("Gi1/0/4", "", "disabled", "1", "auto", "auto", "10/100/1000BaseTX"),
    ("Te1/0/1", "vers sw-coeur", "connected", "trunk", "full", "10G", "SFP-10GBase-SR"),
    ("Te1/0/2", "", "notconnect", "1", "full", "10G", "Not Present"),
    ("Po1", "agregat", "connected", "trunk", "a-full", "a-1000", ""),
])

IOS_LLDP = """Capability codes:
    (R) Router, (B) Bridge, (T) Telephone, (C) DOCSIS Cable Device
    (W) WLAN Access Point, (P) Repeater, (S) Station, (O) Other

------------------------------------------------
Local Intf: Gi1/0/1
Chassis id: 0200.000b.0001
Port id: eno1
Port Description: eno1
System Name: kvm-a.exemple.test

System Description:
Debian GNU/Linux 13 (trixie) Linux 6.12.0-0-amd64

Time remaining: 101 seconds
System Capabilities: B,R
Enabled Capabilities: R
Management Addresses:
    IP: 192.0.2.81
Auto Negotiation - supported, enabled
Physical media capabilities:
    1000baseT(FD)
Media Attachment Unit type: 30
Vlan ID: - not advertised

------------------------------------------------
Local Intf: Te1/0/1
Chassis id: 0200.0000.00aa
Port id: Te1/0/48
Port Description: vers sw-acces-01
System Name: sw-coeur

System Description:
Cisco IOS Software, Catalyst L3 Switch Software

Time remaining: 95 seconds
System Capabilities: B,R
Enabled Capabilities: B,R
Management Addresses:
    IP: 192.0.2.2
Auto Negotiation - not supported
Vlan ID: 1


Total entries displayed: 2

"""

IOS_CDP = """-------------------------
Device ID: sw-coeur.exemple.test
Entry address(es):
  IP address: 192.0.2.2
Platform: cisco WS-C3850-24T,  Capabilities: Switch IGMP
Interface: TenGigabitEthernet1/0/1,  Port ID (outgoing port): TenGigabitEthernet1/0/48
Holdtime : 140 sec

Version :
Cisco IOS Software, IOS-XE Software, Catalyst L3 Switch Software

advertisement version: 2
VTP Management Domain: ''
Native VLAN: 1
Duplex: full
Management address(es):
  IP address: 192.0.2.2

-------------------------
Device ID: esx-a.exemple.test
Entry address(es):
  IP address: 192.0.2.11
Platform: VMware ESX,  Capabilities: Switch
Interface: GigabitEthernet1/0/3,  Port ID (outgoing port): vmnic0
Holdtime : 167 sec


Total cdp entries displayed : 2
"""

IOS_MAC = """          Mac Address Table
-------------------------------------------

Vlan    Mac Address       Type        Ports
----    -----------       --------    -----
 All    0100.0ccc.cccc    STATIC      CPU
 All    ffff.ffff.ffff    STATIC      CPU
  10    0200.0000.0400    DYNAMIC     Gi1/0/1
  10    0200.000b.0001    DYNAMIC     Gi1/0/1
  20    0200.0000.0500    DYNAMIC     Gi1/0/3
   1    0200.0000.0600    DYNAMIC     Po1
  10    0200.0000.0700    STATIC      Gi1/0/2
Total Mac Addresses for this criterion: 7
"""

IOS_VLAN = """
VLAN Name                             Status    Ports
---- -------------------------------- --------- -------------------------------
1    default                          active    Gi1/0/2, Gi1/0/4, Gi1/0/5, Gi1/0/6
                                                Gi1/0/7, Gi1/0/8
10   serveurs                         active    Gi1/0/1
20   stockage                         active
1002 fddi-default                     act/unsup
1003 token-ring-default               act/unsup
"""

OS10_VERSION = """Dell EMC Networking OS10 Enterprise
Copyright (c) 1999-2024 by Dell Inc. All Rights Reserved.
OS Version: 10.5.6.2
Build Version: 10.5.6.2.48
Build Time: 2024-06-03T15:48:23+0000
System Type: S5248F-ON
Architecture: x86_64
Up Time: 3 weeks 1 day 02:11:42
"""

OS10_SYSTEME = """Node Id               : 1
MAC                   : 02:00:00:00:00:aa
Number of MACs        : 256
Up Time               : 3 weeks 1 day 02:11:42

-- Unit 1 --
Status                : up
System Identifier     : 1
Down Reason           : unknown
Service Tag           : TAGOS10
Required Type         : S5248F
Current Type          : S5248F
Hardware Revision     : A01
Software Version      : 10.5.6.2
Physical Ports        : 48x25GbE, 4x100GbE, 2x200GbE
"""

OS10_ETAT = _os10_etat([
    ("Eth 1/1/1", "kvm-a eno2", "up", "25G", "full", "A", "10", "-"),
    ("Eth 1/1/2", "esx-a vmnic1", "up", "25G", "full", "T", "1", "20,30-32"),
    ("Eth 1/1/3", "", "down", "0", "auto", "A", "1", "-"),
    ("Eth 1/1/49:1", "uplink", "up", "100G", "full", "T", "1", "10,20"),
])

OS10_LLDP = """Remote Chassis ID Subtype: Mac address (4)
Remote Chassis ID: 02:00:00:0b:00:01
Remote Port Subtype: Interface name (5)
Remote Port ID: eno2
Remote Port Description: eno2
Local Port ID: ethernet1/1/1
Locally assigned remote Neighbor Index: 1
Remote TTL: 120
Information valid for next 105 seconds
Time since last information change of this neighbor: 1 weeks
Remote System Name: kvm-a.exemple.test
Remote System Desc: Debian GNU/Linux 13 (trixie)
Remote Management Address (IPv4): 192.0.2.81
---------------------------------------------------------------------------
Remote Chassis ID Subtype: Mac address (4)
Remote Chassis ID: 02:00:00:00:00:cc
Remote Port Subtype: Interface name (5)
Remote Port ID: vmnic1
Remote Port Description: port 1 on dvSwitch dvs-a (Etherswitch)
Local Port ID: ethernet1/1/2
Locally assigned remote Neighbor Index: 2
Remote TTL: 180
Remote System Name: esx-a.exemple.test
---------------------------------------------------------------------------
"""

OS10_MAC = """VlanId        Mac Address           Type          Interface
1             02:00:00:00:0a:01     dynamic       ethernet1/1/2
10            02:00:00:0b:00:01     dynamic       ethernet1/1/1
10            02:00:00:00:0a:02     static        ethernet1/1/3
20            02:00:00:00:0a:03     dynamic       port-channel1
"""
