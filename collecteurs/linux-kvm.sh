#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# kompendo — script de collecte Linux / KVM (lecture seule), version 0.0.1.
#
# Pour un hôte que kompendo ne joint pas en SSH : lance sur l'hôte les MÊMES commandes de lecture que le connecteur
# ssh_linux (hostname, /etc/os-release, /sys/class/dmi/id, ip -j, lldpctl -f json0, virsh -r en lecture seule) et
# écrit leurs sorties brutes dans un fichier JSON « kompendo-brut » version 1, à importer dans kompendo (Cibles >
# la cible Linux / KVM > Importer un fichier). kompendo analyse ces sorties avec le même code qu'une collecte SSH.
# Aucune modification de l'hôte ; rien n'est envoyé sur le réseau.
#
# Avant de lancer : comparer l'empreinte à celle affichée par kompendo (Cibles > Scripts de collecte) :
#   sha256sum linux-kvm.sh
# Usage : sh linux-kvm.sh [fichier.json]     (défaut : kompendo-linux-<hôte>-<date>.json)
# Droits : utilisateur ordinaire ; numéro de série et UUID SMBIOS par « virsh -r sysinfo » si libvirt est là, sinon
# root seulement (/sys/class/dmi/id en 0400).
# Le fichier produit n'est lisible que par vous (umask 077) ; il n'est jamais écrasé : un fichier ou un lien de ce nom
# déjà présent arrête le script (un lien posé dans un dossier partagé ne fait pas écrire root ailleurs).
set -u
# PATH fixe : jamais celui de l'appelant (root par « su » sans « - » lancerait ses outils ; revue 0.0.1 KL-SYS-01)
PATH="/usr/sbin:/usr/bin:/sbin:/bin"
export PATH
umask 077
SEP='#kompendo-suivant'
VIRSH='virsh -r -c qemu:///system'
SORTIE=${1:-kompendo-linux-$(hostname 2>/dev/null || echo hote)-$(date +%Y%m%d-%H%M).json}
if [ -e "$SORTIE" ] || [ -L "$SORTIE" ]; then
    echo "kompendo : $SORTIE existe déjà (fichier ou lien) : choisir un autre nom" >&2
    exit 1
fi
set -C                   # noclobber : création exclusive (O_EXCL), jamais d'écriture au travers d'un lien

# Chaîne JSON (RFC 8259) : \ " et caractères de contrôle échappés, octets non ASCII laissés tels quels (UTF-8).
json() {
    awk 'BEGIN { ORS = ""; print "\"" }
         { if (NR > 1) print "\\n"
           gsub(/\\/, "\\\\"); gsub(/"/, "\\\""); gsub(/\t/, "\\t"); gsub(/\r/, "\\r")
           gsub(/[\001-\010\013\014\016-\037]/, "")
           print }
         END { print "\"" }'
}

lancer() { sh -c "$1" 2>/dev/null; }

{
    printf '{"format":"kompendo-brut","version":1,"plateforme":"linux","collecteur":"linux-kvm",'
    printf '"version_collecteur":"0.0.1","date":"%s","sorties":{' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf '"nom":'; lancer 'hostname -f 2>/dev/null || hostname' | json
    printf ',"os":'; lancer 'cat /etc/os-release' | json
    printf ',"dmi":'; lancer "for f in sys_vendor product_name product_serial product_uuid; do printf '%s=' \"\$f\"; cat /sys/class/dmi/id/\$f 2>/dev/null || echo; done" | json
    printf ',"cpu":'; lancer 'nproc; grep -m1 MemTotal /proc/meminfo' | json
    printf ',"liens":'; lancer 'ip -j -d link show' | json
    printf ',"adresses":'; lancer 'ip -j addr show' | json
    printf ',"lldp":'; lancer 'lldpctl -f json0 2>/dev/null' | json
    VIRSH_OK=$(command -v virsh >/dev/null 2>&1 && echo oui || echo non)
    printf ',"virsh":'; echo "$VIRSH_OK" | json
    if [ "$VIRSH_OK" = oui ]; then
        printf ',"sysinfo":'; lancer "$VIRSH sysinfo" | json
        printf ',"domaines":'; lancer "for u in \$($VIRSH list --all --uuid); do echo '$SEP'; echo \"#etat \$($VIRSH domstate \"\$u\")\"; $VIRSH dumpxml \"\$u\"; done" | json
        printf ',"reseaux":'; lancer "for n in \$($VIRSH net-list --all --name); do echo '$SEP'; $VIRSH net-dumpxml \"\$n\"; done" | json
        printf ',"pools":'; lancer "for p in \$($VIRSH pool-list --all --name); do echo '$SEP'; $VIRSH pool-dumpxml \"\$p\"; done" | json
    fi
    printf '}}\n'
} > "$SORTIE"
echo "kompendo : sorties écrites dans $SORTIE"
