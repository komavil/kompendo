# SPDX-License-Identifier: AGPL-3.0-or-later
"""Client SNMP en lecture seule (v2c et v3 USM), écrit ici sans bibliothèque tierce : seuls GetRequest, GetNextRequest
et GetBulkRequest sont émis — jamais SetRequest (aucun code ne sait en fabriquer un).

Pourquoi pas pysnmp : Debian 13 livre pysnmp 4.4 (ancienne API) et PyPI la 7.x (asyncio, autre API) ; l'appliance
immuable prend les paquets Debian. Le sous-ensemble utile (BER, trois PDU de lecture, USM avec HMAC et AES-128) tient
dans ce fichier et se teste contre les vecteurs officiels de la RFC 3414 (annexe A.3).

Sources (consultées le 2026-12-28) :
- RFC 3416 (PDU SNMPv2 : GetRequest A0, GetNextRequest A1, Response A2, GetBulkRequest A5 {non-repeaters,
  max-repetitions}, Report A8 ; exceptions noSuchObject 80, noSuchInstance 81, endOfMibView 82),
  https://www.rfc-editor.org/rfc/rfc3416 ; types d'application RFC 2578 (IpAddress 40, Counter32 41, Gauge32 42,
  TimeTicks 43, Opaque 44, Counter64 46) ; RFC 1901 / 3584 (message v2c : version 1, communauté) ;
- RFC 3412 (message v3 : msgVersion 3, msgGlobalData {msgID, msgMaxSize, msgFlags, msgSecurityModel = 3}),
  https://www.rfc-editor.org/rfc/rfc3412 ;
- RFC 3414 (USM : UsmSecurityParameters, découverte de l'engineID par un Report usmStatsUnknownEngineIDs, fenêtre de
  temps, localisation de clé « password to key » sur 1 048 576 octets, annexe A.3 : vecteurs de test),
  https://www.rfc-editor.org/rfc/rfc3414 ;
- RFC 7860 (HMAC-SHA-2 : usmHMAC128SHA224AuthProtocol 16 octets, usmHMAC192SHA256 24, usmHMAC256SHA384 32,
  usmHMAC384SHA512 48), https://www.rfc-editor.org/rfc/rfc7860 ;
- RFC 3826 (AES-128 en mode CFB-128 : IV = engineBoots ‖ engineTime ‖ sel de 64 bits, privParameters = sel),
  https://www.rfc-editor.org/rfc/rfc3826.
DES (RFC 3414 § 8) n'est pas proposé (cassé) ; AES-192 / 256 « Blumenthal » ne sont pas normalisés par l'IETF.

Identité (v3) : l'identifiant de moteur faisant autorité (snmpEngineID) est relevé SANS identifiants
(`relever_moteur`), approuvé par l'administrateur, puis comparé à chaque découverte, AVANT toute requête
authentifiée : un agent qui présente un autre moteur ne reçoit rien. Limite : l'engineID est public (n'importe qui le
relève sans identifiant) ; un usurpateur placé sur le chemin qui recopie celui de l'agent reçoit des requêtes signées
et peut tenter hors ligne de deviner le mot de passe d'authentification (1 Mio de SHA par essai, RFC 3414 A.2). La
vraie garantie est la clé partagée : mots de passe SNMPv3 longs et aléatoires (16 caractères ou plus) recommandés. v2c n'a pas d'identité vérifiable et sa communauté circule en clair :
réservé à un réseau d'administration, accepté explicitement (option `v2c_accepte`), signalé dans l'interface.

Bornes : datagramme de 65 507 octets au plus, analyse BER sans longueur indéfinie, profondeur ≤ 16, nombre de lignes
d'un parcours borné, 32 Mio de réponses par session au plus (un agent hostile qui rend une variable de 60 Ko par
réponse, OID croissants, aurait sinon fait garder 20 000 × 60 Ko = 1,2 Gio en mémoire), durée bornée par l'échéance de la collecte (`connecteurs.temps_restant`)."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import secrets as _alea
import socket
import time

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms

try:                                     # AES-CFB128 (RFC 3826) : rangé dans « decrepit » depuis cryptography 47
    from cryptography.hazmat.decrepit.ciphers.modes import CFB
except ImportError:                      # pragma: no cover - cryptography plus ancienne
    from cryptography.hazmat.primitives.ciphers.modes import CFB

from .connecteurs import ErreurConnecteur, temps_restant

T = "snmp"
DELAI = 5.0
ESSAIS = 2
TAILLE_MAX = 65507
PROFONDEUR_MAX = 16
LIGNES_MAX = 100_000
OCTETS_MAX = 32 * 1024 * 1024            # réponses reçues par une session, en tout (revue 0.0.1 KL-ATK-06)
REPETITIONS = 25

# étiquettes BER
INTEGER, OCTETS, NUL, OID, SEQUENCE = 0x02, 0x04, 0x05, 0x06, 0x30
IPADDR, COUNTER32, GAUGE32, TIMETICKS, OPAQUE, COUNTER64 = 0x40, 0x41, 0x42, 0x43, 0x44, 0x46
NO_SUCH_OBJECT, NO_SUCH_INSTANCE, END_OF_MIB = 0x80, 0x81, 0x82
GET, GETNEXT, RESPONSE, GETBULK, REPORT = 0xA0, 0xA1, 0xA2, 0xA5, 0xA8
PDUS_LECTURE = (GET, GETNEXT, GETBULK)

AUTH = {  # nom → (fonction de hachage, longueur de la troncature HMAC)
    "md5": (hashlib.md5, 12), "sha": (hashlib.sha1, 12), "sha224": (hashlib.sha224, 16),
    "sha256": (hashlib.sha256, 24), "sha384": (hashlib.sha384, 32), "sha512": (hashlib.sha512, 48),
}
PRIV = ("aes",)
USM_STATS = (1, 3, 6, 1, 6, 3, 15, 1, 1)
RAPPORTS = {1: "niveau de sécurité non pris en charge", 2: "hors de la fenêtre de temps", 3: "utilisateur inconnu",
            4: "identifiant de moteur inconnu", 5: "empreinte d'authentification fausse (mot de passe ?)",
            6: "déchiffrement impossible (mot de passe de chiffrement ?)"}


class Absent:
    """Valeur d'exception d'une variable (noSuchObject, noSuchInstance, endOfMibView)."""
    __slots__ = ("tag",)

    def __init__(self, tag):
        self.tag = tag

    def __repr__(self):
        return {NO_SUCH_OBJECT: "noSuchObject", NO_SUCH_INSTANCE: "noSuchInstance", END_OF_MIB: "endOfMibView"}.get(
            self.tag, "exception")

    def __eq__(self, o):
        return isinstance(o, Absent) and o.tag == self.tag

    def __hash__(self):
        return hash(self.tag)


def _erreur(cas: str, detail: str) -> ErreurConnecteur:
    return ErreurConnecteur(f"connecteur.{T}.{cas}", detail)


# ---------------------------------------------------------------------------------------------------- BER
def _longueur(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def tlv(tag: int, valeur: bytes) -> bytes:
    return bytes([tag]) + _longueur(len(valeur)) + valeur


def enc_entier(n: int, tag: int = INTEGER) -> bytes:
    if tag in (COUNTER32, GAUGE32, TIMETICKS, COUNTER64) and n < 0:
        raise ValueError("entier non signé attendu")
    b = n.to_bytes(max(1, (n.bit_length() + 8) // 8), "big", signed=True)
    if tag != INTEGER and len(b) > 1 and b[0] == 0 and not b[1] & 0x80:
        b = b[1:]
    return tlv(tag, b)


def enc_octets(b: bytes | str) -> bytes:
    return tlv(OCTETS, b.encode() if isinstance(b, str) else bytes(b))


def enc_oid(oid) -> bytes:
    o = parse_oid(oid)
    if len(o) < 2 or o[0] > 2 or (o[0] < 2 and o[1] > 39):
        raise ValueError("OID invalide")
    corps = bytearray(_base128(o[0] * 40 + o[1]))
    for x in o[2:]:
        corps += _base128(x)
    return tlv(OID, bytes(corps))


def _base128(n: int) -> bytes:
    if n < 0:
        raise ValueError("OID invalide")
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


def parse_oid(oid) -> tuple[int, ...]:
    if isinstance(oid, tuple):
        return oid
    s = str(oid).strip().lstrip(".")
    try:
        t = tuple(int(x) for x in s.split("."))
    except ValueError:
        raise ValueError(f"OID invalide : {s[:60]}") from None
    if any(x < 0 or x >= 2**32 for x in t):
        raise ValueError("OID invalide")
    return t


def oid_texte(o: tuple[int, ...]) -> str:
    return ".".join(str(x) for x in o)


def enc_valeur(v) -> bytes:
    """Valeur d'une variable : None → NULL (requêtes), types simples pour le faux agent des tests."""
    if v is None:
        return tlv(NUL, b"")
    if isinstance(v, Absent):
        return tlv(v.tag, b"")
    if isinstance(v, bool):
        raise ValueError("booléen non SNMP")
    if isinstance(v, int):
        return enc_entier(v)
    if isinstance(v, (bytes, str)):
        return enc_octets(v)
    if isinstance(v, tuple) and v and v[0] == "app":          # ("app", tag, valeur)
        _, tag, x = v
        if tag == IPADDR:
            return tlv(IPADDR, ipaddress.IPv4Address(x).packed)
        return enc_entier(x, tag)
    if isinstance(v, tuple):
        return enc_oid(v)
    raise ValueError("valeur non SNMP")


def lire_tlv(d: bytes, pos: int, fin: int | None = None) -> tuple[int, int, int]:
    """(étiquette, début de la valeur, fin de la valeur) du TLV qui commence à `pos` ; ValueError si hors bornes."""
    fin = len(d) if fin is None else fin
    if pos + 2 > fin:
        raise ValueError("BER tronqué")
    tag = d[pos]
    if tag & 0x1F == 0x1F:
        raise ValueError("BER : étiquette longue non prise en charge")
    n = d[pos + 1]
    p = pos + 2
    if n & 0x80:
        k = n & 0x7F
        if k == 0 or k > 4:
            raise ValueError("BER : longueur indéfinie ou trop grande")
        if p + k > fin:
            raise ValueError("BER tronqué")
        n = int.from_bytes(d[p:p + k], "big")
        p += k
    if p + n > fin:
        raise ValueError("BER tronqué")
    return tag, p, p + n


def decoder(d: bytes, pos: int = 0, fin: int | None = None, profondeur: int = 0):
    """TLV → (étiquette, valeur Python, position suivante). SEQUENCE et PDU → liste de (étiquette, valeur)."""
    if profondeur > PROFONDEUR_MAX:
        raise ValueError("BER trop imbriqué")
    tag, a, b = lire_tlv(d, pos, fin)
    v = d[a:b]
    if tag in (SEQUENCE, GET, GETNEXT, RESPONSE, GETBULK, REPORT, 0xA3, 0xA6, 0xA7):
        items, p = [], a
        while p < b:
            t2, v2, p = decoder(d, p, b, profondeur + 1)
            items.append((t2, v2))
        return tag, items, b
    if tag == INTEGER:
        if not v or len(v) > 9:
            raise ValueError("BER : entier invalide")
        return tag, int.from_bytes(v, "big", signed=True), b
    if tag in (COUNTER32, GAUGE32, TIMETICKS, COUNTER64):
        if not v or len(v) > 9:
            raise ValueError("BER : entier invalide")
        return tag, int.from_bytes(v, "big", signed=False), b
    if tag in (OCTETS, OPAQUE):
        return tag, bytes(v), b
    if tag == NUL:
        return tag, None, b
    if tag == IPADDR:
        if len(v) != 4:
            raise ValueError("BER : IpAddress invalide")
        return tag, str(ipaddress.IPv4Address(bytes(v))), b
    if tag == OID:
        return tag, _dec_oid(bytes(v)), b
    if tag in (NO_SUCH_OBJECT, NO_SUCH_INSTANCE, END_OF_MIB):
        return tag, Absent(tag), b
    raise ValueError(f"BER : étiquette {tag:#x} inattendue")


def _dec_oid(v: bytes) -> tuple[int, ...]:
    if not v or len(v) > 512:
        raise ValueError("BER : OID invalide")
    nums, n = [], 0
    for i, c in enumerate(v):
        if n == 0 and c == 0x80:
            raise ValueError("BER : OID mal codé")
        n = (n << 7) | (c & 0x7F)
        if n >= 2**32:
            raise ValueError("BER : OID hors bornes")
        if not c & 0x80:
            nums.append(n)
            n = 0
        elif i == len(v) - 1:
            raise ValueError("BER : OID tronqué")
    premier = nums[0]
    tete = (0, premier) if premier < 40 else (1, premier - 40) if premier < 80 else (2, premier - 80)
    return tete + tuple(nums[1:])


def pdu(tag: int, rid: int, liaisons: list[tuple[tuple, object]], e1: int = 0, e2: int = 0) -> bytes:
    vb = b"".join(tlv(SEQUENCE, enc_oid(o) + enc_valeur(v)) for o, v in liaisons)
    return tlv(tag, enc_entier(rid) + enc_entier(e1) + enc_entier(e2) + tlv(SEQUENCE, vb))


def lire_pdu(items) -> tuple[int, int, int, list[tuple[tuple, object]]]:
    """[(INTEGER, rid), (INTEGER, statut), (INTEGER, index), (SEQUENCE, liaisons)] → (rid, statut, index, liaisons)."""
    if len(items) != 4 or any(items[i][0] != INTEGER for i in range(3)) or items[3][0] != SEQUENCE:
        raise ValueError("PDU illisible")
    vbs = []
    for t, v in items[3][1]:
        if t != SEQUENCE or len(v) != 2 or v[0][0] != OID:
            raise ValueError("liaison de variable illisible")
        vbs.append((v[0][1], v[1][1]))
    return items[0][1], items[1][1], items[2][1], vbs


# ---------------------------------------------------------------------------------------------------- USM
def mdp_vers_cle(mdp: str | bytes, auth: str) -> bytes:
    """RFC 3414 A.2 : condensé de 1 048 576 octets formés en répétant le mot de passe (« Ku »)."""
    h = AUTH[auth][0]()
    m = mdp.encode() if isinstance(mdp, str) else mdp
    if len(m) < 8:
        raise ValueError("mot de passe SNMPv3 : 8 caractères au moins (RFC 3414)")
    bloc = (m * (64 // len(m) + 2))
    total, i = 0, 0
    while total < 1048576:
        morceau = bloc[i:i + 64]
        h.update(morceau)
        total += 64
        i = (i + 64) % len(m)
    return h.digest()


def localiser(ku: bytes, moteur: bytes, auth: str) -> bytes:
    """RFC 3414 A.2 : Kul = H(Ku ‖ snmpEngineID ‖ Ku)."""
    return AUTH[auth][0](ku + moteur + ku).digest()


def empreinte_hmac(cle: bytes, message: bytes, auth: str) -> bytes:
    fn, n = AUTH[auth]
    return hmac.new(cle, message, fn).digest()[:n]


def _aes(cle: bytes, boots: int, temps: int, sel: bytes, donnees: bytes, chiffrer: bool) -> bytes:
    iv = boots.to_bytes(4, "big") + temps.to_bytes(4, "big") + sel
    c = Cipher(algorithms.AES(cle[:16]), CFB(iv))
    x = c.encryptor() if chiffrer else c.decryptor()
    return x.update(donnees) + x.finalize()


def message_v3(msg_id: int, drapeaux: int, moteur: bytes, boots: int, temps: int, utilisateur: bytes,
               donnees: bytes, auth: str | None = None, cle_auth: bytes | None = None,
               priv_params: bytes = b"", taille_max: int = TAILLE_MAX) -> bytes:
    """Message SNMPv3 complet ; `donnees` = ScopedPDU BER, ou OCTET STRING déjà chiffré. Signé si `auth`."""
    n = AUTH[auth][1] if auth else 0
    usm_parts = [enc_octets(moteur), enc_entier(boots), enc_entier(temps), enc_octets(utilisateur),
                 enc_octets(b"\x00" * n), enc_octets(priv_params)]
    contenu = b"".join(usm_parts)
    usm = tlv(SEQUENCE, contenu)
    pos_auth_usm = (len(usm) - len(contenu)) + sum(len(p) for p in usm_parts[:4]) + (len(usm_parts[4]) - n)
    glob = tlv(SEQUENCE, enc_entier(msg_id) + enc_entier(taille_max) + enc_octets(bytes([drapeaux])) + enc_entier(3))
    parts = [enc_entier(3), glob, enc_octets(usm), donnees]
    corps = b"".join(parts)
    msg = tlv(SEQUENCE, corps)
    if auth:
        pos = (len(msg) - len(corps)) + len(parts[0]) + len(parts[1]) + (len(parts[2]) - len(usm)) + pos_auth_usm
        mac = empreinte_hmac(cle_auth, msg, auth)
        msg = msg[:pos] + mac + msg[pos + n:]
    return msg


def lire_message_v3(d: bytes) -> dict:
    """Message v3 → {msg_id, drapeaux, moteur, boots, temps, utilisateur, auth, pos_auth, priv, donnees (bytes du
    TLV ScopedPDU ou de l'OCTET STRING chiffré), chiffre}."""
    tag, a, b = lire_tlv(d, 0)
    if tag != SEQUENCE or b != len(d):
        raise ValueError("message SNMP illisible")
    t, va, vb = lire_tlv(d, a, b)
    if t != INTEGER or int.from_bytes(d[va:vb], "big", signed=True) != 3:
        raise ValueError("version SNMP inattendue")
    t, ga, gb = lire_tlv(d, vb, b)
    if t != SEQUENCE:
        raise ValueError("msgGlobalData illisible")
    _, items, _ = decoder(d, vb, b)
    if len(items) != 4 or items[2][0] != OCTETS or len(items[2][1]) != 1:
        raise ValueError("msgGlobalData illisible")
    msg_id, drapeaux, modele = items[0][1], items[2][1][0], items[3][1]
    if modele != 3:
        raise ValueError("modèle de sécurité non USM")
    t, ua, ub = lire_tlv(d, gb, b)
    if t != OCTETS:
        raise ValueError("paramètres USM illisibles")
    t, sa, sb = lire_tlv(d, ua, ub)
    if t != SEQUENCE:
        raise ValueError("paramètres USM illisibles")
    champs, p = [], sa
    for _ in range(6):
        t, x, y = lire_tlv(d, p, sb)
        champs.append((t, x, y))
        p = y
    if [c[0] for c in champs] != [OCTETS, INTEGER, INTEGER, OCTETS, OCTETS, OCTETS]:
        raise ValueError("paramètres USM illisibles")
    val = [d[x:y] for _, x, y in champs]
    return {"msg_id": msg_id, "drapeaux": drapeaux, "moteur": bytes(val[0]),
            "boots": int.from_bytes(val[1], "big", signed=True), "temps": int.from_bytes(val[2], "big", signed=True),
            "utilisateur": bytes(val[3]), "auth": bytes(val[4]), "pos_auth": champs[4][1], "priv": bytes(val[5]),
            "donnees": d[ub:b], "chiffre": bool(drapeaux & 0x02)}


def scoped_pdu(moteur: bytes, contexte: bytes, p: bytes) -> bytes:
    return tlv(SEQUENCE, enc_octets(moteur) + enc_octets(contexte) + p)


def lire_scoped(d: bytes) -> tuple[bytes, bytes, int, list]:
    tag, items, _ = decoder(d)
    if tag != SEQUENCE or len(items) != 3 or items[0][0] != OCTETS or items[1][0] != OCTETS:
        raise ValueError("ScopedPDU illisible")
    return items[0][1], items[1][1], items[2][0], items[2][1]


# ---------------------------------------------------------------------------------------------------- client
def normaliser_moteur(h: str) -> str:
    """engineID en hexadécimal (« 80:00:1f:88:… », « 0x80001f88… ») → minuscules sans séparateur ; ValueError."""
    s = (h or "").strip().lower().replace(":", "").replace(" ", "")
    s = s[2:] if s.startswith("0x") else s
    if not 10 <= len(s) <= 64 or len(s) % 2 or any(c not in "0123456789abcdef" for c in s):
        raise ValueError("identifiant de moteur SNMP attendu : 5 à 32 octets en hexadécimal")
    return s


class Client:
    """Session SNMP en lecture seule vers `cible` ({hote, port, moteur_snmp, options : {snmp_version, v2c_accepte}})
    avec `secret` (v2c : {communaute} ; v3 : {utilisateur, auth_protocole, auth_mdp, priv_protocole, priv_mdp})."""

    def __init__(self, cible: dict, secret: dict, delai: float = DELAI, essais: int = ESSAIS):
        o = cible.get("options") or {}
        self.version = str(o.get("snmp_version") or "3")
        if self.version not in ("2c", "3"):
            raise _erreur("cible_invalide", "version SNMP : 2c ou 3")
        self.delai, self.essais = delai, essais
        self.hote, self.port = cible["hote"].strip("[]"), int(cible.get("port") or 161)
        self.secret = secret or {}
        self.requetes, self.octets = 0, 0
        self._sock = None
        if self.version == "2c":
            if not o.get("v2c_accepte"):
                raise _erreur("v2c_refuse", "SNMP v2c : communauté en clair, sans identité vérifiable ; à accepter "
                                            "explicitement (option v2c_accepte) pour un réseau d'administration isolé")
            c = self.secret.get("communaute")
            if not c or len(c) > 255:
                raise _erreur("auth_refusee", "communauté SNMP v2c manquante")
            self.communaute = c.encode()
        else:
            if not cible.get("moteur_snmp"):
                raise _erreur("moteur_requis", "cible sans identifiant de moteur SNMP approuvé : relever puis approuver")
            self.attendu = bytes.fromhex(normaliser_moteur(cible["moteur_snmp"]))
            u = self.secret.get("utilisateur")
            if not u or len(u) > 32:
                raise _erreur("auth_refusee", "utilisateur SNMPv3 manquant (32 caractères au plus)")
            self.utilisateur = u.encode()
            self.auth = (self.secret.get("auth_protocole") or "sha256").lower()
            if self.auth not in AUTH:
                raise _erreur("cible_invalide", f"protocole d'authentification : {', '.join(AUTH)}")
            if self.auth == "md5" and not o.get("md5_accepte"):
                raise _erreur("cible_invalide", "HMAC-MD5 refusé (faible) : choisir SHA-2, ou l'accepter explicitement")
            self.priv = (self.secret.get("priv_protocole") or "aes").lower()
            if self.priv not in PRIV + ("aucun",):
                raise _erreur("cible_invalide", "protocole de chiffrement : aes (ou aucun)")
            if not self.secret.get("auth_mdp"):
                raise _erreur("auth_refusee", "mot de passe d'authentification SNMPv3 manquant")
            if self.priv != "aucun" and not self.secret.get("priv_mdp"):
                raise _erreur("auth_refusee", "mot de passe de chiffrement SNMPv3 manquant")
            self._moteur = None

    # --- transport UDP ---------------------------------------------------------------------------------------
    def _socket(self):
        if self._sock is None:
            try:
                infos = socket.getaddrinfo(self.hote, self.port, type=socket.SOCK_DGRAM)
                fam, _, _, _, adr = infos[0]
                s = socket.socket(fam, socket.SOCK_DGRAM)
                s.connect(adr)
            except OSError as e:
                raise _erreur("injoignable", f"adresse injoignable ({type(e).__name__})") from None
            self._sock = s
        return self._sock

    def fermer(self):
        if self._sock is not None:
            try:
                self._sock.close()
            finally:
                self._sock = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.fermer()

    def _echanger(self, message: bytes, accepte) -> object:
        """Envoie, attend une réponse qu'`accepte(datagramme)` reconnaît (sinon ignorée) ; ESSAIS renvois."""
        s = self._socket()
        for _ in range(self.essais + 1):
            delai = temps_restant(self.delai, T)
            self.requetes += 1
            if self.requetes > 20000:
                raise _erreur("trop_de_requetes", "plus de 20 000 requêtes SNMP pour une collecte : abandonnée")
            try:
                s.send(message)
            except OSError as e:
                raise _erreur("injoignable", f"envoi impossible ({type(e).__name__})") from None
            echeance = time.monotonic() + delai
            while True:
                reste = echeance - time.monotonic()
                if reste <= 0:
                    break
                s.settimeout(reste)
                try:
                    d = s.recv(TAILLE_MAX + 1)
                except TimeoutError:
                    break
                except OSError as e:
                    raise _erreur("injoignable", f"réception impossible ({type(e).__name__})") from None
                if len(d) > TAILLE_MAX:
                    continue
                try:
                    r = accepte(d)
                except ValueError:
                    continue                     # datagramme illisible ou d'une autre requête : ignoré
                if r is not None:
                    self.octets += len(d)
                    if self.octets > OCTETS_MAX:
                        raise _erreur("trop_grand", f"plus de {OCTETS_MAX // 1048576} Mio de réponses SNMP pour une "
                                                    "collecte : abandonnée")
                    return r
        raise _erreur("injoignable", f"aucune réponse SNMP (délai {self.delai:g} s, {self.essais + 1} essais)")

    # --- v2c -------------------------------------------------------------------------------------------------
    def _requete_v2c(self, tag: int, liaisons, e1=0, e2=0):
        rid = _alea.randbelow(2**31 - 1) + 1
        m = tlv(SEQUENCE, enc_entier(1) + enc_octets(self.communaute) + pdu(tag, rid, liaisons, e1, e2))

        def accepte(d):
            t, items, _ = decoder(d)
            if t != SEQUENCE or len(items) != 3 or items[0] != (INTEGER, 1) or items[2][0] != RESPONSE:
                raise ValueError("réponse v2c illisible")
            if not hmac.compare_digest(items[1][1] if isinstance(items[1][1], bytes) else b"", self.communaute):
                return None
            r = lire_pdu(items[2][1])
            return r if r[0] == rid else None
        return self._echanger(m, accepte)

    # --- v3 --------------------------------------------------------------------------------------------------
    def _decouvrir(self) -> tuple[bytes, int, int]:
        """Report usmStatsUnknownEngineIDs : (engineID, boots, temps) sans aucun identifiant."""
        mid = _alea.randbelow(2**31 - 1) + 1
        sp = scoped_pdu(b"", b"", pdu(GET, mid, []))
        m = message_v3(mid, 0x04, b"", 0, 0, b"", sp)

        def accepte(d):
            r = lire_message_v3(d)
            if r["msg_id"] != mid:
                return None
            return r["moteur"], r["boots"], r["temps"]
        moteur, boots, temps = self._echanger(m, accepte)
        if not 5 <= len(moteur) <= 32:
            raise _erreur("reponse_invalide", "identifiant de moteur SNMP absent de la réponse de découverte")
        return moteur, boots, temps

    def relever_moteur(self) -> str:
        return self._decouvrir()[0].hex()

    @classmethod
    def decouverte(cls, hote: str, port: int, delai: float = DELAI) -> str:
        """Relève l'identifiant de moteur SNMPv3 d'un agent sans aucun identifiant (message non authentifié,
        utilisateur vide, RFC 3414 §4) : sert à l'approbation de l'identité de la cible."""
        c = cls.__new__(cls)
        c.version, c.delai, c.essais = "3", delai, ESSAIS
        c.hote, c.port, c.secret, c.requetes, c.octets, c._sock = hote.strip("[]"), int(port), {}, 0, 0, None
        try:
            return c.relever_moteur()
        finally:
            c.fermer()

    def _cles(self, moteur: bytes):
        ka = localiser(mdp_vers_cle(self.secret["auth_mdp"], self.auth), moteur, self.auth)
        kp = localiser(mdp_vers_cle(self.secret["priv_mdp"], self.auth), moteur, self.auth) \
            if self.priv != "aucun" else None
        return ka, kp

    def _preparer_v3(self):
        if self._moteur is None:
            moteur, boots, temps = self._decouvrir()
            if not hmac.compare_digest(moteur, self.attendu):
                raise _erreur("moteur_different", f"l'agent SNMP présente le moteur {moteur.hex()}, pas celui qui a "
                                                  "été approuvé : aucune requête authentifiée envoyée")
            try:
                ka, kp = self._cles(moteur)
            except ValueError as e:
                raise _erreur("auth_refusee", str(e)) from None
            self._moteur, self._ka, self._kp = moteur, ka, kp
            self._horloge(boots, temps)

    def _horloge(self, boots: int, temps: int):
        self._boots, self._temps, self._t0 = boots, temps, time.monotonic()

    def _temps_moteur(self) -> int:
        return min(2**31 - 1, self._temps + int(time.monotonic() - self._t0))

    def _requete_v3(self, tag: int, liaisons, e1=0, e2=0, rejeu=True):
        self._preparer_v3()
        mid = _alea.randbelow(2**31 - 1) + 1
        sp = scoped_pdu(self._moteur, b"", pdu(tag, mid, liaisons, e1, e2))
        boots, temps = self._boots, self._temps_moteur()
        drapeaux = 0x04 | 0x01
        priv_params = b""
        if self.priv != "aucun":
            drapeaux |= 0x02
            priv_params = os.urandom(8)
            donnees = enc_octets(_aes(self._kp, boots, temps, priv_params, sp, True))
        else:
            donnees = sp
        m = message_v3(mid, drapeaux, self._moteur, boots, temps, self.utilisateur, donnees, self.auth, self._ka,
                       priv_params)

        def accepte(d):
            r = lire_message_v3(d)
            if r["msg_id"] != mid:
                return None
            if not r["drapeaux"] & 0x01:
                t, rid, _st, _ix, vbs = self._lire_donnees(r, False)
                if t == REPORT:
                    return ("rapport", vbs, r)
                raise ValueError("réponse non authentifiée")
            n = AUTH[self.auth][1]
            if len(r["auth"]) != n or r["moteur"] != self._moteur:
                raise ValueError("réponse mal signée")
            nul = d[:r["pos_auth"]] + b"\x00" * n + d[r["pos_auth"] + n:]
            if not hmac.compare_digest(empreinte_hmac(self._ka, nul, self.auth), r["auth"]):
                raise ValueError("empreinte de la réponse fausse")
            t, rid, st, ix, vbs = self._lire_donnees(r, True)
            if t == REPORT:
                return ("rapport", vbs, r)
            if t != RESPONSE or rid != mid:
                return None
            if self.priv != "aucun" and not r["chiffre"]:
                raise ValueError("réponse non chiffrée")
            return ("reponse", (rid, st, ix, vbs), r)
        genre, x, r = self._echanger(m, accepte)
        if genre == "rapport":
            code = next((o[-2] for o, _ in x if o[:9] == USM_STATS and len(o) == 11), None)
            if code == 2 and rejeu and r["drapeaux"] & 0x01:
                self._horloge(r["boots"], r["temps"])
                return self._requete_v3(tag, liaisons, e1, e2, rejeu=False)
            raise _erreur("auth_refusee" if code in (3, 5, 6) else "rapport",
                          f"l'agent SNMP refuse la requête : {RAPPORTS.get(code, 'rapport inattendu')}")
        return x

    def _lire_donnees(self, r: dict, authentifie: bool):
        d = r["donnees"]
        if r["chiffre"]:
            if not authentifie or self._kp is None:
                raise ValueError("données chiffrées inattendues")
            t, a, b = lire_tlv(d, 0)
            if t != OCTETS or b != len(d):
                raise ValueError("données chiffrées illisibles")
            d = _aes(self._kp, r["boots"], r["temps"], r["priv"], d[a:b], False)
            t, a, b = lire_tlv(d, 0)              # le remplissage éventuel après le ScopedPDU est ignoré
            d = d[:b]
        _m, _c, t, items = lire_scoped(d)
        rid, st, ix, vbs = lire_pdu(items)
        return t, rid, st, ix, vbs

    # --- API ---------------------------------------------------------------------------------------------------
    def _requete(self, tag: int, liaisons, e1=0, e2=0):
        if tag not in PDUS_LECTURE:
            raise ValueError("kompendo n'émet que des requêtes de lecture")
        try:
            if self.version == "2c":
                return self._requete_v2c(tag, liaisons, e1, e2)
            return self._requete_v3(tag, liaisons, e1, e2)
        except ValueError as e:
            raise _erreur("reponse_invalide", str(e)[:200]) from None

    def get(self, oids: list) -> dict[tuple, object]:
        liaisons = [(parse_oid(o), None) for o in oids]
        _rid, st, ix, vbs = self._requete(GET, liaisons)
        if st != 0:
            raise _erreur("erreur_agent", f"l'agent SNMP répond l'erreur {st} (variable {ix})")
        return {o: (None if isinstance(v, Absent) else v) for o, v in vbs}

    def parcourir(self, racine, maxi: int = LIGNES_MAX) -> list[tuple[tuple, object]]:
        """Toutes les variables sous `racine` (GetBulk ; GetNext pour v2c refusant GetBulk n'est pas tenté)."""
        r = parse_oid(racine)
        cur, sortie = r, []
        while True:
            _rid, st, ix, vbs = self._requete(GETBULK, [(cur, None)], 0, REPETITIONS)
            if st != 0:
                if st == 2 and not sortie:        # noSuchName (agent v1 strict) : table absente
                    return []
                raise _erreur("erreur_agent", f"l'agent SNMP répond l'erreur {st} (variable {ix})")
            if not vbs:
                return sortie
            for o, v in vbs:
                if isinstance(v, Absent) or o[:len(r)] != r:
                    return sortie
                if o <= cur:
                    raise _erreur("reponse_invalide", "l'agent SNMP renvoie des variables dans le désordre")
                sortie.append((o, v))
                cur = o
                if len(sortie) >= maxi:
                    raise _erreur("trop_grand", f"table SNMP de plus de {maxi} lignes : abandonnée")


__all__ = ["Client", "Absent", "normaliser_moteur", "mdp_vers_cle", "localiser", "parse_oid", "oid_texte"]
