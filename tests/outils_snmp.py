# SPDX-License-Identifier: AGPL-3.0-or-later
"""Faux agent SNMP local (UDP 127.0.0.1, port éphémère) pour les tests : v2c (communauté) ou v3 USM (découverte de
l'identifiant de moteur par rapport usmStatsUnknownEngineIDs, HMAC SHA-2 / SHA-1 / MD5, AES-128-CFB), GET / GETNEXT
/ GETBULK sur un arbre de variables donné. Construit avec le même codec BER que le client (app/snmp.py) ; les
vecteurs RFC 3414 testés à part garantissent la dérivation des clés. Garde chaque datagramme reçu, pour vérifier
qu'aucune requête authentifiée ne part vers un agent dont le moteur n'est pas celui approuvé."""
from __future__ import annotations

import hmac
import os
import socket
import threading
import time

from app import snmp as S


class AgentSNMP:
    def __init__(self, arbre: dict, version: str = "3", communaute: bytes = b"public", utilisateur: bytes = b"lecteur",
                 auth: str = "sha256", auth_mdp: str = "mot-de-passe-auth", priv: str = "aes",
                 priv_mdp: str = "mot-de-passe-priv", moteur: bytes = bytes.fromhex("80001f8880aabbccddeeff0011"),
                 boots: int = 3, decalage_temps: int = 1000):
        self.arbre = {S.parse_oid(k): v for k, v in arbre.items()}
        self.oids = sorted(self.arbre)
        self.version, self.communaute, self.utilisateur = version, communaute, utilisateur
        self.auth, self.priv, self.moteur, self.boots = auth, priv, moteur, boots
        self.t0 = time.monotonic() - decalage_temps
        self.ka = S.localiser(S.mdp_vers_cle(auth_mdp, auth), moteur, auth) if version == "3" else None
        self.kp = S.localiser(S.mdp_vers_cle(priv_mdp, auth), moteur, auth) if version == "3" and priv else None
        self.recus: list[bytes] = []
        self.requetes_authentifiees = 0
        self.pdus: list[int] = []
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.bind(("127.0.0.1", 0))
        self.port = self.s.getsockname()[1]
        self._fin = False
        self._t = threading.Thread(target=self._boucle, daemon=True)
        self._t.start()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.fermer()

    def fermer(self):
        self._fin = True
        self.s.close()

    # ------------------------------------------------------------------------------------------- arbre
    def _get(self, o):
        return self.arbre.get(o, S.Absent(S.NO_SUCH_OBJECT))

    def _suivant(self, o):
        for x in self.oids:
            if x > o:
                return x, self.arbre[x]
        return o, S.Absent(S.END_OF_MIB)

    def _repondre_pdu(self, tag, liaisons, e1, e2):
        self.pdus.append(tag)
        if tag == S.GET:
            return [(o, self._get(o)) for o, _ in liaisons]
        if tag == S.GETNEXT:
            return [self._suivant(o) for o, _ in liaisons]
        if tag == S.GETBULK:
            sortie = []
            for o, _ in liaisons[e1:]:
                cur = o
                for _ in range(max(1, e2)):
                    cur, v = self._suivant(cur)
                    sortie.append((cur, v))
                    if isinstance(v, S.Absent):
                        break
            return sortie
        raise ValueError("PDU refusé")

    # ------------------------------------------------------------------------------------------- transport
    def _boucle(self):
        while not self._fin:
            try:
                d, adr = self.s.recvfrom(65535)
            except OSError:
                return
            self.recus.append(d)
            try:
                r = self._traiter(d)
            except Exception:  # noqa: BLE001 - datagramme invalide : ignoré, comme un vrai agent
                r = None
            if r:
                try:
                    self.s.sendto(r, adr)
                except OSError:
                    return

    def _temps(self):
        return int(time.monotonic() - self.t0)

    def _traiter(self, d):
        if self.version == "2c":
            t, items, _ = S.decoder(d)
            if items[1][1] != self.communaute:
                return None
            tag, (rid, e1, e2, vbs) = items[2][0], S.lire_pdu(items[2][1])
            if tag not in S.PDUS_LECTURE:
                return None
            rep = self._repondre_pdu(tag, vbs, e1, e2)
            return S.tlv(S.SEQUENCE, S.enc_entier(1) + S.enc_octets(self.communaute) + S.pdu(S.RESPONSE, rid, rep))
        r = S.lire_message_v3(d)
        if not r["drapeaux"] & 0x01:                         # découverte : rapport sans authentification
            _m, _c, _t, items = S.lire_scoped(r["donnees"])
            rid = S.lire_pdu(items)[0]
            sp = S.scoped_pdu(self.moteur, b"", S.pdu(S.REPORT, rid, [(S.USM_STATS + (4, 0), ("app", S.COUNTER32, 1))]))
            return S.message_v3(r["msg_id"], 0, self.moteur, self.boots, self._temps(), b"", sp)
        self.requetes_authentifiees += 1
        n = S.AUTH[self.auth][1]
        nul = d[:r["pos_auth"]] + b"\x00" * n + d[r["pos_auth"] + n:]
        if r["utilisateur"] != self.utilisateur or r["moteur"] != self.moteur or \
                not hmac.compare_digest(S.empreinte_hmac(self.ka, nul, self.auth), r["auth"]):
            return None                                       # mauvais identifiants : silence (pas de rapport)
        if abs(r["temps"] - self._temps()) > 150 or r["boots"] != self.boots:
            sp = S.scoped_pdu(self.moteur, b"", S.pdu(S.REPORT, 0, [(S.USM_STATS + (2, 0), ("app", S.COUNTER32, 1))]))
            return S.message_v3(r["msg_id"], 0x01, self.moteur, self.boots, self._temps(), self.utilisateur, sp,
                                self.auth, self.ka)
        donnees = r["donnees"]
        if r["chiffre"]:
            t, a, b = S.lire_tlv(donnees, 0)
            donnees = S._aes(self.kp, r["boots"], r["temps"], r["priv"], donnees[a:b], False)
        _m, _c, tag, items = S.lire_scoped(donnees)
        rid, e1, e2, vbs = S.lire_pdu(items)
        if tag not in S.PDUS_LECTURE:
            return None
        rep = S.scoped_pdu(self.moteur, b"", S.pdu(S.RESPONSE, rid, self._repondre_pdu(tag, vbs, e1, e2)))
        drapeaux, sel = 0x01, b""
        if self.priv:
            drapeaux |= 0x02
            sel = os.urandom(8)
            rep = S.enc_octets(S._aes(self.kp, self.boots, self._temps(), sel, rep, True))
        return S.message_v3(r["msg_id"], drapeaux, self.moteur, self.boots, self._temps(), self.utilisateur, rep,
                            self.auth, self.ka, sel)


def mac_oid(mac: str) -> str:
    return ".".join(str(int(x, 16)) for x in mac.split(":"))


def arbre_switch() -> dict:
    """Switch inventé de 4 ports : LLDP (2 voisins), CDP (1), VLAN 10 / 20, FDB Q-BRIDGE (MAC apprises + 1 statique)."""
    t = {"1.3.6.1.2.1.1.1.0": b"Switch de test 4 ports", "1.3.6.1.2.1.1.2.0": (1, 3, 6, 1, 4, 1, 99999, 1),
         "1.3.6.1.2.1.1.5.0": b"sw-essai-01", "1.3.6.1.2.1.1.6.0": b"Salle de test",
         "1.0.8802.1.1.2.1.3.1.0": 4, "1.0.8802.1.1.2.1.3.2.0": bytes.fromhex("024b10000009")}
    for i in range(1, 5):
        t[f"1.3.6.1.2.1.2.2.1.2.{i}"] = f"ethernet1/1/{i}".encode()
        t[f"1.3.6.1.2.1.2.2.1.3.{i}"] = 6
        t[f"1.3.6.1.2.1.2.2.1.6.{i}"] = bytes.fromhex(f"024b1000010{i}")
        t[f"1.3.6.1.2.1.2.2.1.7.{i}"] = 1
        t[f"1.3.6.1.2.1.2.2.1.8.{i}"] = 1 if i < 4 else 2
        t[f"1.3.6.1.2.1.31.1.1.1.1.{i}"] = f"ethernet1/1/{i}".encode()
        t[f"1.3.6.1.2.1.31.1.1.1.15.{i}"] = ("app", S.GAUGE32, 10000)
        t[f"1.3.6.1.2.1.31.1.1.1.18.{i}"] = f"alias {i}".encode()
        t[f"1.3.6.1.2.1.17.1.4.1.2.{i}"] = i                    # port de pont i = ifIndex i
        t[f"1.0.8802.1.1.2.1.3.7.1.3.{i}"] = f"ethernet1/1/{i}".encode()
    t["1.3.6.1.2.1.2.2.1.2.1000"] = b"Vlan10"                     # interface VLAN : ignorée (type 136)
    t["1.3.6.1.2.1.2.2.1.3.1000"] = 136
    # VLAN 10 sur 1-4 (non étiqueté 3-4), VLAN 20 étiqueté sur 1-2
    t["1.3.6.1.2.1.17.7.1.4.3.1.1.10"] = b"administration"
    t["1.3.6.1.2.1.17.7.1.4.3.1.2.10"] = bytes([0b11110000])
    t["1.3.6.1.2.1.17.7.1.4.3.1.4.10"] = bytes([0b00110000])
    t["1.3.6.1.2.1.17.7.1.4.3.1.1.20"] = b"production"
    t["1.3.6.1.2.1.17.7.1.4.3.1.2.20"] = bytes([0b11000000])
    t["1.3.6.1.2.1.17.7.1.4.3.1.4.20"] = bytes([0])
    for i, p in ((1, 10), (2, 10), (3, 10), (4, 10)):
        t[f"1.3.6.1.2.1.17.7.1.4.5.1.1.{i}"] = ("app", S.GAUGE32, p)
    # FDB : 2 MAC apprises sur le port 3, 1 statique (mgmt) ignorée
    for m, port, etat in (("02:4b:41:00:00:01", 3, 3), ("02:4b:41:00:00:02", 3, 3), ("02:4b:99:00:00:01", 4, 4)):
        t[f"1.3.6.1.2.1.17.7.1.2.2.1.2.10.{mac_oid(m)}"] = port
        t[f"1.3.6.1.2.1.17.7.1.2.2.1.3.10.{mac_oid(m)}"] = etat
    # LLDP : port 1 → hôte (MAC de châssis, port en nom d'interface), port 2 → autre switch
    for loc, rem, (ct, cid, pt, pid, pdesc, nom) in (
            (1, 1, (4, bytes.fromhex("024b20000100"), 5, b"vmnic0", b"vmnic0", b"hote-essai-01.exemple.test")),
            (2, 1, (4, bytes.fromhex("024b10000002"), 5, b"ethernet1/1/16", b"", b"sw-acces-essai"))):
        for col, v in ((4, ct), (5, cid), (6, pt), (7, pid), (8, pdesc), (9, nom), (10, b"Systeme de test")):
            t[f"1.0.8802.1.1.2.1.4.1.1.{col}.0.{loc}.{rem}"] = v
    # CDP sur le port 4
    t["1.3.6.1.4.1.9.9.23.1.2.1.1.4.4.1"] = bytes([192, 0, 2, 99])
    t["1.3.6.1.4.1.9.9.23.1.2.1.1.6.4.1"] = b"routeur-essai"
    t["1.3.6.1.4.1.9.9.23.1.2.1.1.7.4.1"] = b"GigabitEthernet0/1"
    t["1.3.6.1.4.1.9.9.23.1.2.1.1.8.4.1"] = b"Routeur de test"
    return t
