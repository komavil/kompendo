# SPDX-License-Identifier: AGPL-3.0-or-later
<#
.SYNOPSIS
  kompendo — script de collecte Hyper-V (lecture seule), version 0.0.1.
.DESCRIPTION
  Relève l'inventaire d'un hôte Hyper-V (et de son cluster de basculement s'il en fait partie) au format
  « kompendo-collecte » version 1, à importer dans kompendo (Cibles > la cible Hyper-V > Importer un fichier).
  N'utilise que des commandes de lecture (Get-*) : aucune modification de l'hôte, des VM ni du réseau.
  Rien n'est envoyé sur le réseau : le fichier est écrit en local, l'administrateur le transfère lui-même.
  Droits : membre du groupe local « Hyper-V Administrators » (aucun rôle Hyper-V en lecture seule n'existe) ;
  Get-Cluster* demande en plus un accès en lecture au cluster (Grant-ClusterAccess -ReadOnly).
  Compatible Windows PowerShell 5.1 et PowerShell 7 (énumérations converties en texte par le script).
.PARAMETER Sortie
  Fichier JSON à écrire (défaut : kompendo-hyperv-<hôte>-<date>.json dans le dossier courant). Jamais écrasé sans
  -Remplacer ; créé de façon atomique (un lien ou une jonction posé à ce nom fait échouer le script).
.PARAMETER Remplacer
  Supprime d'abord le fichier de sortie s'il existe.
.NOTES
  Avant de lancer : comparer l'empreinte à celle affichée par kompendo (Cibles > Scripts de collecte) :
  Get-FileHash -Algorithm SHA256 .\windows-hyperv.ps1
.EXAMPLE
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\windows-hyperv.ps1 -Sortie C:\Temp\hv01.json
#>
[CmdletBinding()]
param([string]$Sortie, [switch]$Remplacer)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2

function Mac([string]$m) {
    if (-not $m) { return $null }
    $h = ($m -replace '[^0-9A-Fa-f]', '').ToLower()
    if ($h.Length -ne 12 -or $h -eq '000000000000') { return $null }
    return (($h -split '(..)' | Where-Object { $_ }) -join ':')
}
function Txt($v) { if ($null -eq $v) { return $null } return [string]$v }

$objets = New-Object System.Collections.ArrayList
$liens = New-Object System.Collections.ArrayList
function Ajouter($type, $ref, $nom, $attributs, $mesures) {
    [void]$objets.Add([ordered]@{ type = $type; ref = [string]$ref; nom = [string]$nom; attributs = $attributs; mesures = $mesures })
}
function Lier($st, $sr, $type, $dt, $dr, $attributs) {
    if (-not $attributs) { $attributs = @{} }
    [void]$liens.Add([ordered]@{ source = @($st, [string]$sr); type = $type; dest = @($dt, [string]$dr); attributs = $attributs })
}

$hote = Get-VMHost
$cs = Get-CimInstance Win32_ComputerSystem
$csp = Get-CimInstance Win32_ComputerSystemProduct
$bios = Get-CimInstance Win32_BIOS
$os = Get-CimInstance Win32_OperatingSystem
$cpu = @(Get-CimInstance Win32_Processor)
$nomHote = $env:COMPUTERNAME.ToLower()
$fqdn = if ($cs.PartOfDomain) { "$($env:COMPUTERNAME).$($cs.Domain)".ToLower() } else { $nomHote }

$cartes = @(Get-NetAdapter -IncludeHidden:$false -ErrorAction SilentlyContinue)
$macsPhysiques = @($cartes | Where-Object { $_.HardwareInterface } | ForEach-Object { Mac $_.MacAddress } | Where-Object { $_ } | Sort-Object -Unique)
Ajouter 'hote' $fqdn $nomHote ([ordered]@{
        plateforme = 'hyperv'; nom_systeme = $fqdn; fabricant = Txt $cs.Manufacturer; modele = Txt $cs.Model
        serie = Txt $bios.SerialNumber; uuid = (Txt $csp.UUID).ToLower(); systeme = Txt $os.Caption; version = Txt $os.Version
        processeur = Txt $cpu[0].Name; coeurs = [int](($cpu | Measure-Object NumberOfLogicalProcessors -Sum).Sum)
        memoire_mio = [int64]($cs.TotalPhysicalMemory / 1MB); macs = $macsPhysiques
    }) ([ordered]@{})

$ipsParIndex = @{}
foreach ($ip in @(Get-NetIPAddress -ErrorAction SilentlyContinue)) {
    if ($ip.IPAddress -like 'fe80*' -or $ip.IPAddress -eq '127.0.0.1' -or $ip.IPAddress -eq '::1') { continue }
    if (-not $ipsParIndex.ContainsKey($ip.InterfaceIndex)) { $ipsParIndex[$ip.InterfaceIndex] = @() }
    $ipsParIndex[$ip.InterfaceIndex] += "$($ip.IPAddress)/$($ip.PrefixLength)"
}
foreach ($c in $cartes) {
    $m = Mac $c.MacAddress
    Ajouter 'interface' "$fqdn/$($c.Name)" $c.Name ([ordered]@{
            type = if ($c.HardwareInterface) { 'physique' } else { 'virtuelle' }; macs = @($m | Where-Object { $_ })
            description = Txt $c.InterfaceDescription; ips = @($ipsParIndex[$c.ifIndex] | Where-Object { $_ }); voisins = @()
        }) ([ordered]@{ etat_lien = Txt $c.Status; vitesse = Txt $c.LinkSpeed })
    Lier 'interface' "$fqdn/$($c.Name)" 'interface_de' 'hote' $fqdn
}

$parDescription = @{}
foreach ($c in $cartes) { $parDescription[[string]$c.InterfaceDescription] = $c.Name }
foreach ($s in @(Get-VMSwitch)) {
    $ref = "$fqdn/switch/$($s.Id)"
    Ajouter 'commutateur_virtuel' $ref "$($s.Name) ($nomHote)" ([ordered]@{
            type = "vSwitch Hyper-V $([string]$s.SwitchType)"; set = [bool]$s.EmbeddedTeamingEnabled
        }) ([ordered]@{})
    Lier 'commutateur_virtuel' $ref 'porte' 'hote' $fqdn
    $descs = @()
    if ($s.PSObject.Properties['NetAdapterInterfaceDescriptions'] -and $s.NetAdapterInterfaceDescriptions) { $descs = @($s.NetAdapterInterfaceDescriptions) }
    elseif ($s.NetAdapterInterfaceDescription) { $descs = @($s.NetAdapterInterfaceDescription) }
    foreach ($d in $descs) {
        if ($parDescription.ContainsKey([string]$d)) { Lier 'commutateur_virtuel' $ref 'remonte_par' 'interface' "$fqdn/$($parDescription[[string]$d])" }
    }
}

$cluster = $null
try { $cluster = Get-Cluster -ErrorAction Stop } catch { $cluster = $null }
if ($cluster) {
    Ajouter 'cluster' "cluster/$($cluster.Name)".ToLower() $cluster.Name ([ordered]@{ plateforme = 'hyperv'; domaine = Txt $cluster.Domain }) ([ordered]@{})
    Lier 'hote' $fqdn 'membre_de' 'cluster' "cluster/$($cluster.Name)".ToLower()
    try {
        foreach ($v in @(Get-ClusterSharedVolume -ErrorAction Stop)) {
            $p = $v.SharedVolumeInfo | Select-Object -First 1
            Ajouter 'datastore' "csv/$($v.Id)" $v.Name ([ordered]@{ type = 'CSV'; partage = $true; chemin = Txt $p.FriendlyVolumeName }) ([ordered]@{
                    capacite_octets = [int64]$p.Partition.Size; libre_octets = [int64]$p.Partition.FreeSpace })
            Lier 'hote' $fqdn 'monte' 'datastore' "csv/$($v.Id)"
        }
    } catch { }
}

foreach ($vm in @(Get-VM)) {
    $ref = [string]$vm.Id
    $adaptateurs = @(Get-VMNetworkAdapter -VM $vm)
    $cartesVm = @(); $macs = @(); $ips = @()
    foreach ($a in $adaptateurs) {
        $m = Mac $a.MacAddress
        $vl = $null
        try { $vl = Get-VMNetworkAdapterVlan -VMNetworkAdapter $a } catch { $vl = $null }
        $vlan = $null
        if ($vl -and [string]$vl.OperationMode -eq 'Access') { $vlan = [int]$vl.AccessVlanId }
        $cartesVm += [ordered]@{ nom = Txt $a.Name; mac = $m; vswitch = Txt $a.SwitchName; vlan = $vlan; mode_vlan = if ($vl) { [string]$vl.OperationMode } else { $null } }
        if ($m) { $macs += $m }
        $ips += @($a.IPAddresses | Where-Object { $_ -and $_ -notlike 'fe80*' })
        if ($a.SwitchId) { Lier 'vm' $ref 'connecte_a' 'commutateur_virtuel' "$fqdn/switch/$($a.SwitchId)" ([ordered]@{ vlan = $vlan }) }
    }
    $disques = @()
    foreach ($d in @(Get-VMHardDiskDrive -VM $vm)) {
        $disques += [ordered]@{ periph = "$([string]$d.ControllerType) $($d.ControllerNumber):$($d.ControllerLocation)"; chemin = Txt $d.Path }
    }
    Ajouter 'vm' $ref $vm.Name ([ordered]@{
            plateforme = 'hyperv'; uuid = $ref.ToLower(); generation = [int]$vm.Generation; version = Txt $vm.Version
            vcpu = [int]$vm.ProcessorCount; memoire_mio = [int64]($vm.MemoryStartup / 1MB); macs = @($macs | Sort-Object -Unique)
            ips = @($ips | Sort-Object -Unique); cartes = $cartesVm; disques = $disques
        }) ([ordered]@{ etat = [string]$vm.State })
    Lier 'vm' $ref 'heberge_par' 'hote' $fqdn
}

$doc = [ordered]@{
    format = 'kompendo-collecte'; version = 1; plateforme = 'hyperv'; collecteur = 'windows-hyperv'
    version_collecteur = '0.0.1'; date = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    objets = $objets; liens = $liens
}
if (-not $Sortie) { $Sortie = "kompendo-hyperv-$nomHote-$((Get-Date).ToString('yyyyMMdd-HHmm')).json" }
$json = $doc | ConvertTo-Json -Depth 8 -Compress
# chemin résolu depuis le dossier courant de PowerShell (pas celui du processus .NET)
$chemin = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Sortie)
# création atomique (CreateNew) : jamais d'écriture au travers d'un lien ou d'une jonction posé entre le contrôle et
# l'écriture (revue 0.0.1 KL-SYS-02) ; -Remplacer supprime d'abord le fichier existant
if ($Remplacer -and [IO.File]::Exists($chemin)) { [IO.File]::Delete($chemin) }
try {
    $flux = [IO.File]::Open($chemin, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
} catch [IO.IOException] {
    Write-Error ('{0} existe déjà (ajouter -Remplacer pour l''écraser)' -f $chemin)
    exit 2
}
try {
    $octets = (New-Object System.Text.UTF8Encoding($false)).GetBytes($json)
    $flux.Write($octets, 0, $octets.Length)
} finally {
    $flux.Dispose()
}
Write-Output "kompendo : $($objets.Count) objet(s), $($liens.Count) lien(s) -> $chemin"
