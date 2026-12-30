# SPDX-License-Identifier: AGPL-3.0-or-later
"""Client SNMP (app/snmp.py) et connecteur `snmp` : vecteurs de la RFC 3414 (annexe A.3), encodage BER, découverte
et épinglage de l'identifiant de moteur SNMPv3 (aucune requête authentifiée vers un moteur non approuvé), v2c refusé
sans accord explicite, HMAC-MD5 refusé sans accord, lecture d'un switch inventé (LLDP, CDP, VLAN, table MAC) par
un faux agent local (127.0.0.1)."""
import pytest
from app import snmp as S
from app.connecteurs import ErreurConnecteur
from app.connecteurs.snmp_switch import SNMPSwitch, identifiant_lldp, ports_de_liste
from app.identite import relever
from outils_snmp import AgentSNMP, arbre_switch

MOTEUR_RFC = bytes.fromhex("000000000000000000000002")


@pytest.mark.parametrize("auth, ku, kul", [
    ("md5", "9faf3283884e92834ebc9847d8edd963", "526f5eed9fcce26f8964c2930787d82b"),
    ("sha", "9fb5cc0381497b3793528939ff788d5d79145211", "6695febc9288e36282235fc7151f128497b38f3f"),
])
def test_vecteurs_rfc3414(auth, ku, kul):
    k = S.mdp_vers_cle("maplesyrup", auth)
    assert k.hex() == ku
    assert S.localiser(k, MOTEUR_RFC, auth).hex() == kul


def test_sha256_localise_longueur_et_troncature():
    k = S.localiser(S.mdp_vers_cle("maplesyrup", "sha256"), MOTEUR_RFC, "sha256")
    assert len(k) == 32
    assert S.AUTH["sha256"][1] == 24 and S.AUTH["sha512"][1] == 48 and S.AUTH["sha"][1] == 12


def test_mot_de_passe_trop_court():
    with pytest.raises(ValueError):
        S.mdp_vers_cle("court", "sha256")


def test_ber_aller_retour():
    p = S.pdu(S.GET, 1234, [(S.parse_oid("1.3.6.1.2.1.1.5.0"), None), (S.parse_oid("1.0.8802.1.1.2.1.3.2.0"), None)])
    m = S.tlv(S.SEQUENCE, S.enc_entier(1) + S.enc_octets(b"public") + p)
    t, items, _ = S.decoder(m)
    assert t == S.SEQUENCE and items[1][1] == b"public"
    rid, st, ix, vbs = S.lire_pdu(items[2][1])
    assert rid == 1234 and vbs[1][0] == (1, 0, 8802, 1, 1, 2, 1, 3, 2, 0)
    assert S.enc_oid((1, 0, 8802))[:3] == bytes([0x06, 0x03, 0x28])      # 1.0 → premier octet 0x28
    assert S.enc_entier(-1) == bytes([0x02, 0x01, 0xFF]) and S.enc_entier(128) == bytes([0x02, 0x02, 0x00, 0x80])


def test_ber_refuse_les_longueurs_menteuses():
    with pytest.raises(ValueError):
        S.decoder(bytes([0x30, 0x84, 0x7F, 0xFF, 0xFF, 0xFF, 0x02, 0x01, 0x00]))
    with pytest.raises(ValueError):
        S.decoder(bytes([0x30, 0x05, 0x02, 0x01]))


def test_normaliser_moteur():
    assert S.normaliser_moteur("80:00:1F:88:80:aa") == "80001f8880aa"
    assert S.normaliser_moteur("0x80001f8880aa") == "80001f8880aa"
    for mauvais in ("", "8000", "zz" * 6, "800"):
        with pytest.raises(ValueError):
            S.normaliser_moteur(mauvais)


def test_requetes_de_lecture_seulement():
    c = S.Client.__new__(S.Client)
    with pytest.raises(ValueError):
        S.Client._requete(c, 0xA3, [])                                   # SetRequest


def _cible(agent, **options):
    return {"hote": "127.0.0.1", "port": agent.port, "moteur_snmp": agent.moteur.hex(),
            "options": {"snmp_version": "3", **options}}


SECRET = {"utilisateur": "lecteur", "auth_protocole": "sha256", "auth_mdp": "mot-de-passe-auth",
          "priv_protocole": "aes", "priv_mdp": "mot-de-passe-priv"}


def test_decouverte_sans_identifiant():
    with AgentSNMP(arbre_switch()) as a:
        r = relever({"hote": "127.0.0.1", "port": a.port, "options": {}}, "snmp", 161, 3)
        assert r == {"transport": "snmp", "version": "3", "moteur": a.moteur.hex()}
        assert a.requetes_authentifiees == 0
        assert all(b"lecteur" not in d for d in a.recus)


def test_v3_lecture_authpriv():
    with AgentSNMP(arbre_switch()) as a, S.Client(_cible(a), SECRET, delai=2) as c:
        v = c.get(["1.3.6.1.2.1.1.5.0", "1.3.6.1.2.1.1.9.0"])
        assert v[S.parse_oid("1.3.6.1.2.1.1.5.0")] == b"sw-essai-01"
        assert v[S.parse_oid("1.3.6.1.2.1.1.9.0")] is None
        lignes = c.parcourir("1.3.6.1.2.1.31.1.1.1.1")
        assert [x[1] for x in lignes] == [f"ethernet1/1/{i}".encode() for i in range(1, 5)]
        assert set(a.pdus) <= set(S.PDUS_LECTURE)
        assert all(b"sw-essai-01" not in d for d in a.recus)            # requêtes chiffrées


def test_moteur_different_refuse_avant_toute_requete_authentifiee():
    with AgentSNMP(arbre_switch()) as a:
        cible = _cible(a) | {"moteur_snmp": "80001f8880" + "00" * 8}
        with S.Client(cible, SECRET, delai=2) as c, pytest.raises(ErreurConnecteur) as e:
            c.get(["1.3.6.1.2.1.1.5.0"])
        assert e.value.cle.endswith("moteur_different")
        assert a.requetes_authentifiees == 0


def test_mauvais_mot_de_passe():
    with AgentSNMP(arbre_switch()) as a:
        with S.Client(_cible(a), SECRET | {"auth_mdp": "autre-mot-de-passe"}, delai=0.3, essais=0) as c, \
                pytest.raises(ErreurConnecteur) as e:
            c.get(["1.3.6.1.2.1.1.5.0"])
        assert e.value.cle.endswith("injoignable")


def test_horloge_resynchronisee():
    with AgentSNMP(arbre_switch(), decalage_temps=50000) as a, S.Client(_cible(a), SECRET, delai=2) as c:
        c._preparer_v3()
        c._temps = 5                                                    # horloge locale fausse : rapport puis rejeu
        assert c.get(["1.3.6.1.2.1.1.5.0"])[S.parse_oid("1.3.6.1.2.1.1.5.0")] == b"sw-essai-01"


def test_v2c_refuse_sans_accord_puis_accepte():
    with AgentSNMP(arbre_switch(), version="2c") as a:
        cible = {"hote": "127.0.0.1", "port": a.port, "options": {"snmp_version": "2c"}}
        with pytest.raises(ErreurConnecteur) as e:
            S.Client(cible, {"communaute": "public"})
        assert e.value.cle.endswith("v2c_refuse")
        cible["options"]["v2c_accepte"] = True
        with S.Client(cible, {"communaute": "public"}, delai=2) as c:
            assert c.get(["1.3.6.1.2.1.1.5.0"])[S.parse_oid("1.3.6.1.2.1.1.5.0")] == b"sw-essai-01"
        assert relever(cible, "snmp", 161)["moteur"] is None


def test_md5_refuse_sans_accord():
    with AgentSNMP(arbre_switch(), auth="md5") as a:
        with pytest.raises(ErreurConnecteur):
            S.Client(_cible(a), SECRET | {"auth_protocole": "md5"})
        with S.Client(_cible(a, md5_accepte=True), SECRET | {"auth_protocole": "md5"}, delai=2) as c:
            assert c.get(["1.3.6.1.2.1.1.5.0"])


def test_sans_moteur_approuve():
    with pytest.raises(ErreurConnecteur) as e:
        S.Client({"hote": "127.0.0.1", "port": 1, "options": {}}, SECRET)
    assert e.value.cle.endswith("moteur_requis")


def test_ports_de_liste_et_identifiants():
    assert ports_de_liste(bytes([0b10000001, 0b01000000])) == {1, 8, 10}
    assert identifiant_lldp("mac", bytes.fromhex("024b10000002")) == "02:4b:10:00:00:02"
    assert identifiant_lldp("reseau", bytes([1, 192, 0, 2, 1])) == "192.0.2.1"
    assert identifiant_lldp("", b"Gi1/0/1") == "Gi1/0/1"


def test_connecteur_switch():
    with AgentSNMP(arbre_switch()) as a:
        rel = SNMPSwitch(_cible(a), SECRET).collecter()
    par = {(o.type, o.ref): o for o in rel.objets}
    sw = par[("switch", "switch")]
    assert sw.nom == "sw-essai-01" and sw.attributs["chassis"] == "02:4b:10:00:00:09"
    ports = {o.nom: o for o in rel.objets if o.type == "port_switch"}
    assert sorted(ports) == [f"ethernet1/1/{i}" for i in range(1, 5)]
    p1, p2, p3, p4 = (ports[f"ethernet1/1/{i}"] for i in range(1, 5))
    assert p1.attributs["voisins"][0] | {} == {"protocole": "lldp", "chassis": "02:4b:20:00:01:00", "port": "vmnic0",
                                             "port_desc": "vmnic0", "systeme": "hote-essai-01.exemple.test",
                                             "description": "Systeme de test"}
    assert p2.attributs["voisins"][0]["systeme"] == "sw-acces-essai"
    assert p4.attributs["voisins"][0] == {"protocole": "cdp", "chassis": None, "systeme": "routeur-essai",
                                          "port": "GigabitEthernet0/1", "port_desc": None,
                                          "plateforme": "Routeur de test", "adresse": "192.0.2.99"}
    assert p3.mesures["macs_vues"] == ["02:4b:41:00:00:01", "02:4b:41:00:00:02"]
    assert p4.mesures["macs_vues"] == []                                 # entrée statique ignorée
    assert p1.attributs["vlans_etiquetes"] == [10, 20] or p1.attributs["vlans_etiquetes"] == [20, 10] \
        or set(p1.attributs["vlans_etiquetes"]) == {10, 20}
    assert p3.attributs["vlans_non_etiquetes"] == [10] and p3.attributs["vlan_natif"] == 10
    assert p4.mesures["etat_lien"] == "down" and p1.mesures["etat_lien"] == "up"
    vlans = {o.attributs["vlan_id"]: o for o in rel.objets if o.type == "vlan"}
    assert vlans[20].attributs["nom_vlan"] == "production"
    assert any(li.type == "vlan" and li.attributs["mode"] == "non_etiquete" for li in rel.liens)
