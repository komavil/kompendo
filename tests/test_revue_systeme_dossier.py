# SPDX-License-Identifier: AGPL-3.0-or-later
"""Revue de sécurité 0.0.1, expert système et livraison (constats KP-SYS-*) : dépendances du dossier d'exploitation
(reportlab, Pillow, python-docx, lxml), polices, ressources du rendu, image Docker, appliance et CI.

KP-SYS-01  reportlab exécute ~/.reportlab_settings à son import : HOME du service jamais inscriptible.
KP-SYS-02  schéma PNG borné en pixels quelle que soit la taille de la toile ; mémoire du conteneur suffisante.
KP-SYS-05  reportlab ne télécharge rien (RL_trustedSchemes / RL_trustedHosts de l'image et de l'appliance).
KP-SYS-06  surface Pillow / lxml : la justification des failles connues ignorées (CI) et de l'appliance (Pillow 11.1,
           lxml 5.4.0 de Debian 13) repose sur ce que kompendo n'appelle pas ; ce test l'impose."""
import ast
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
APP = RACINE / "backend" / "app"
# unité commune (ksocle) puis complément de kompendo : la dernière valeur d'une variable gagne, comme pour systemd
UNITE = (APP / "_vendor/ksocle/systeme/service.in").read_text().replace("@APPLI@", "kompendo") + \
    (RACINE / "appliance/systemd/kompendo.service.d/kompendo.conf").read_text()
DOCKERFILE = (RACINE / "Dockerfile").read_text()


def _env_unite() -> dict:
    return dict(re.findall(r"^Environment=([A-Za-z_]+)=(.*)$", UNITE, re.M))


def _env_docker() -> dict:
    bloc = re.search(r"^ENV (.*?)(?=^\S)", DOCKERFILE, re.M | re.S).group(1)
    return dict(re.findall(r"([A-Za-z_]+)=(\S+)", bloc.replace("\\\n", " ")))


def _python(code: str, env: dict) -> subprocess.CompletedProcess:
    e = {k: v for k, v in os.environ.items() if not k.startswith("RL_")} | env
    return subprocess.run([sys.executable, "-I", "-c", code], env=e, capture_output=True, text=True, timeout=120)


# ---------------------------------------------------------------------------------------------- KP-SYS-01
def test_sys01_reportlab_execute_le_fichier_de_reglages_de_home(tmp_path):
    """Le mécanisme existe bien (preuve) : un ~/.reportlab_settings est exécuté à l'import de reportlab."""
    temoin = tmp_path / "execute"
    (tmp_path / ".reportlab_settings").write_text(f"open({str(temoin)!r}, 'w').write('x')\n")
    r = _python("import reportlab.rl_config", {"HOME": str(tmp_path)})
    assert r.returncode == 0, r.stderr
    assert temoin.exists(), "reportlab n'exécute plus ~/.reportlab_settings : revoir KP-SYS-01"


@pytest.mark.parametrize("env", [_env_unite, _env_docker], ids=["appliance", "docker"])
def test_sys01_home_du_service_absent_et_hors_ecriture(env):
    home = env().get("HOME")
    assert home == "/nonexistent", f"HOME={home!r} : jamais un dossier inscriptible par le service"
    # jamais un dossier que le service peut écrire (appliance : ReadWritePaths, RuntimeDirectory, TMPDIR)
    rw = re.findall(r"^ReadWritePaths=(.*)$", UNITE, re.M)
    inscriptibles = " ".join(rw).split() + ["/run/kompendo", "/tmp", "/var/tmp", "/data", "/var/lib/kompendo"]
    assert not any(home == d or home.startswith(d.rstrip("/") + "/") for d in inscriptibles)


def test_sys01_compte_docker_sans_home_inscriptible():
    assert re.search(r"useradd -u 1000 -g 1000 -M -d /nonexistent ", DOCKERFILE)
    assert "-d /tmp" not in DOCKERFILE
    comptes = (RACINE / "appliance" / "sysusers.d" / "kompendo.conf").read_text()
    assert re.search(r'^u kompendo 973:973 "[^"]*" /nonexistent /usr/sbin/nologin$', comptes, re.M)


def test_sys01_home_piege_sans_effet_avec_home_du_service(tmp_path):
    temoin = tmp_path / "execute"
    (tmp_path / ".reportlab_settings").write_text(f"open({str(temoin)!r}, 'w').write('x')\n")
    r = _python("import reportlab.rl_config", {"HOME": _env_unite()["HOME"]})
    assert r.returncode == 0, r.stderr
    assert not temoin.exists()


# ---------------------------------------------------------------------------------------------- KP-SYS-05
@pytest.mark.parametrize("env", [_env_unite, _env_docker], ids=["appliance", "docker"])
def test_sys05_reportlab_ne_telecharge_rien(env):
    e = env()
    assert e.get("RL_trustedSchemes") == "data" and e.get("RL_trustedHosts") == "aucun.invalid"
    code = """
import reportlab.lib.utils as u
appels = []
u.rlUrlRead = lambda nom: appels.append(nom) or b''
for url in ("http://192.0.2.1/x.png", "https://192.0.2.1/x.png", "ftp://192.0.2.1/x", "file:///etc/hostname"):
    try:
        u.open_for_read(url)
    except OSError:
        pass
    else:
        raise SystemExit("ouvert : " + url)
assert not appels, appels
u.open_for_read("data:text/plain;base64,eA==")
print("ok")
"""
    r = _python(code, {"RL_trustedSchemes": e["RL_trustedSchemes"], "RL_trustedHosts": e["RL_trustedHosts"],
                       "HOME": "/nonexistent"})
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stdout + r.stderr


# ---------------------------------------------------------------------------------------------- KP-SYS-02
def test_sys02_schema_png_borne_en_pixels(monkeypatch):
    """La toile la plus grande que figures._valide laisse passer ne doit jamais donner plus de MAX_PIXELS (mesuré :
    20000 × 40000 donnait 200 Mpx, ≈ 600 Mo de RAM, au-delà du mem_limit du conteneur)."""
    from PIL import Image

    from app.dossier import figures
    vus = []

    def new(mode, taille, *a, **k):
        vus.append(taille)
        raise MemoryError("arrêt du test")         # jamais d'allocation réelle
    monkeypatch.setattr(Image, "new", new)
    for l, h in ((20000, 40000), (40000, 20000), (10**9, 10**9), (20000, 1)):
        with pytest.raises(MemoryError):
            figures.png({"l": l, "h": h, "prims": []})
    assert vus and all(w * h <= figures.MAX_PIXELS for w, h in vus), (vus, figures.MAX_PIXELS)
    assert figures.MAX_PIXELS * 3 <= 128 * 1024 * 1024       # RGB : une image ≤ 128 Mo


def test_sys02_memoire_du_conteneur():
    c = (RACINE / "deploiement" / "docker-compose.yml").read_text()
    svc = c.split("\n  kompendo:\n", 1)[1].split("\n  ksocle-maj-init:", 1)[0]
    m = re.search(r"^\s+mem_limit: (\d+)([mg])$", svc, re.M)
    assert m and int(m.group(1)) * (1024 if m.group(2) == "g" else 1) >= 1024, "mem_limit ≥ 1g (rendu des dossiers)"
    assert re.search(r"^\s+pids_limit: \d+$", svc, re.M) and "read_only: true" in svc
    assert re.search(r"^MemoryMax=\d+%$", UNITE, re.M) and re.search(r"^TasksMax=\d+$", UNITE, re.M)


# ---------------------------------------------------------------------------------------------- polices
def test_polices_chemins_systeme_fixes():
    """Polices lues à des chemins absolus du système (image en lecture seule), jamais dans HOME, le dossier courant
    ou le disque de données : une police déposée par un attaquant n'est jamais chargée."""
    from app.dossier import figures
    for paire in figures.POLICES:
        for p in paire:
            assert p.startswith("/usr/share/fonts/truetype/") and ".." not in p and Path(p).is_absolute()
    src = (APP / "dossier" / "figures.py").read_text() + (APP / "dossier" / "rendu_pdf.py").read_text()
    assert not re.search(r"os\.environ|getenv\(|expanduser|getcwd|Path\.home|KOMPENDO_DONNEES|fc-match|fontconfig|"
                          r"TTFSearchPath", src)
    assert "fonts-dejavu-core" in DOCKERFILE
    b = (RACINE / "appliance" / "build-appli.sh").read_text()
    assert "fonts-dejavu-core" in b and "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf" in b


# ---------------------------------------------------------------------------------------------- KP-SYS-06
INTERDITS_MODULES = {"PIL.ImageMath", "PIL.ImageFilter", "PIL.ImageCms", "PIL.ImageMorph", "PIL.TarIO",
                     "PIL.PdfParser", "PIL.EpsImagePlugin", "lxml", "lxml.etree", "defusedxml"}
INTERDITS_NOMS = {"ImageMath", "ImageFilter", "ImageCms", "ImageMorph", "iterparse", "XMLParser", "parse_xml",
                  "ETCompatXMLParser", "ImageReader", "load_path"}


def _fichiers():
    return [p for p in APP.rglob("*.py") if "_vendor" not in p.parts]


def test_sys06_surface_pillow_lxml_limitee():
    """Pillow : dessin + PNG seulement (aucune image ouverte, ni ImageMath / filtres / ICC) ; lxml : jamais appelé
    directement (python-docx l'emploie pour écrire, son propre modèle avec resolve_entities=False) ; python-docx :
    Document() sans argument (jamais un fichier reçu). Le XML reçu passe par xml.etree + connecteurs/_xml.py."""
    fautes = []
    for f in _fichiers():
        arbre = ast.parse(f.read_text(), str(f))
        for n in ast.walk(arbre):
            ou = f"{f.relative_to(RACINE)}:{getattr(n, 'lineno', 0)}"
            if isinstance(n, ast.Import):
                fautes += [f"{ou} import {a.name}" for a in n.names if a.name in INTERDITS_MODULES
                           or a.name.split(".")[0] == "lxml"]
            elif isinstance(n, ast.ImportFrom):
                mod = n.module or ""
                if mod in INTERDITS_MODULES or mod.split(".")[0] == "lxml":
                    fautes.append(f"{ou} from {mod}")
                fautes += [f"{ou} {mod}.{a.name}" for a in n.names if a.name in INTERDITS_NOMS]
            elif isinstance(n, ast.Attribute) and (n.attr in INTERDITS_NOMS or (
                    isinstance(n.value, ast.Name) and n.value.id == "Image"
                    and n.attr in ("open", "frombytes", "frombuffer", "fromarray"))):
                fautes.append(f"{ou} .{n.attr}")
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "Document" \
                    and (n.args or n.keywords):
                fautes.append(f"{ou} Document(fichier)")
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "save" \
                    and len(n.args) >= 2 and not (isinstance(n.args[1], ast.Constant) and n.args[1].value == "PNG"):
                fautes.append(f"{ou} save hors PNG")
            elif isinstance(n, ast.keyword) and n.arg == "stroke_width":
                fautes.append(f"{ou} stroke_width")
    assert not fautes, fautes


def test_sys06_failles_ignorees_justifiees():
    if not (RACINE / ".gitlab-ci.yml").exists():
        pytest.skip("copie publique : intégration GitLab non publiée")
    ci = (RACINE / ".gitlab-ci.yml").read_text()
    ignorees = re.findall(r"--ignore-vuln (\S+)", ci)
    job = ci.split("\npip-audit:", 1)[1].split("\nsecret-scan:", 1)[0]
    for cve in ignorees:
        commentaire = "\n".join(l for l in job.splitlines() if l.strip().startswith("#"))
        assert cve in commentaire, f"{cve} ignorée sans justification dans le job pip-audit"
        assert "tests/test_revue_systeme_dossier.py" in commentaire
