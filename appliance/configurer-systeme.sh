#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Réglages de l'image de l'appli kompendo, exécutés dans la racine de construction (chroot, socle dessous) par
# build-appli.sh. Usage : configurer-systeme.sh <version>
# Tout ce qui est écrit ici part dans l'image de l'appli : seulement des fichiers à elle. Les fichiers du socle qu'elle
# remplace sont ceux de socle/repris ; nom, fuseau, réseau et /etc/hosts viennent de la configuration signée, appliquée
# à chaque démarrage (kompendo-socle-config). Comptes : sysusers.d/kompendo.conf (service kompendo, uid/gid 973, sans shell ni
# mot de passe).
set -e
V="$1"
chown -R root:root /usr/lib/kompendo /usr/lib/kompendo-socle /etc/nftables.conf
chmod -R u=rwX,go=rX /usr/lib/kompendo /usr/lib/kompendo-socle
chmod 644 /etc/nftables.conf
systemd-sysusers /usr/lib/sysusers.d/kompendo.conf
# état de l'appli (persistant : disque de données, SOCLE_PERSISTE) ; droits remis à chaque démarrage par kompendo-premier
mkdir -p /etc/kompendo /var/lib/kompendo /var/lib/kompendo-coupure
chmod 700 /etc/kompendo /var/lib/kompendo-coupure
chmod 755 /var/lib/kompendo
# unités communes (service, moteur root, configuration, coupure sur faille) fabriquées par ksocle : la commande rend celles à activer
UNITES="$(kompendo-ctl unites /etc/systemd/system)"
systemctl enable $UNITES nftables.service
chown root:root /etc/systemd/system/kompendo*
chmod 644 /etc/systemd/system/kompendo*.service /etc/systemd/system/kompendo*.path /etc/systemd/system/kompendo*.timer
# bannière : /etc/issue minimal, le détail (adresse, empreinte, compte, code de premier accès, secours) est écrit par
# kompendo-premier dans /etc/issue.d/kompendo.issue
# sans numéro de version : /etc n'est pas remplacé par la voie « services », un fichier changé ici l'écarterait à chaque version
printf '\nkompendo \\l\n' > /etc/issue
mkdir -p /etc/issue.d
printf '\nInterface : https://\\4/\n\n' > /etc/issue.d/kompendo.issue
echo "$V" > /usr/lib/kompendo/VERSION
