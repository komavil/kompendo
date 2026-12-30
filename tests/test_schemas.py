# SPDX-License-Identifier: AGPL-3.0-or-later
"""Schémas SVG sur un inventaire vide et en anglais : état vide lisible, police ≥ 12 px, aucun script, objet de
voisinage absent ou invalide refusé."""
import re

import pytest
from test_api import H, client  # noqa: F401  (fixture partagée)


@pytest.mark.parametrize("vue", ["reseau", "physique", "virtuel", "vlans"])
@pytest.mark.parametrize("langue, mot", [("fr", "Rien à dessiner"), ("en", "Nothing to draw")])
def test_vide(client, vue, langue, mot):  # noqa: F811
    r = client.get(f"/api/v1/diagrams/{vue}", params={"langue": langue, "theme": "sombre"})
    assert r.status_code == 200
    svg = r.text
    assert (mot in svg or ("Aucun VLAN" if langue == "fr" else "No VLAN") in svg) and "<script" not in svg
    assert min(float(x) for x in re.findall(r"font-size:\s*([\d.]+)px", svg)) >= 12


@pytest.mark.parametrize("params", [{}, {"objet": 999999}])
def test_voisinage_sans_objet(client, params):  # noqa: F811
    r = client.get("/api/v1/diagrams/voisinage", params=params)
    assert r.status_code == 200 and "<script" not in r.text


def test_parametres_invalides(client):  # noqa: F811
    assert client.get("/api/v1/diagrams/voisinage", params={"objet": "x"}).status_code == 422
    for p in ({"theme": "rose"}, {"langue": "de"}):                 # repli sur le thème sombre / le français
        r = client.get("/api/v1/diagrams/reseau", params=p)
        assert r.status_code == 200 and "Rien à dessiner" in r.text
    assert H["X-Requested-With"] == "kompendo"
