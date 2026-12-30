# SPDX-License-Identifier: AGPL-3.0-or-later
"""Schémas du dossier : les primitives d'une Toile (schemas.Toile.prims : rect, texte, ligne) redessinées en PNG
(Pillow, pour Word) et en dessin vectoriel reportlab (PDF). Couleurs du thème clair des schémas (impression),
mêmes classes que le SVG de l'interface : un schéma du dossier ressemble à celui de l'écran.

Polices : DejaVu Sans, Noto Sans ou Liberation Sans si le système en a une (paquet fonts-dejavu-core dans l'image
et l'appliance) ; sinon la police intégrée de Pillow et Helvetica (PDF). Le rendu ne lit aucun fichier fourni par
l'utilisateur."""
from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path

from .. import schemas

P = schemas.THEMES["clair"]
FORMES = schemas.FORMES

POLICES = (
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
     "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
)
MAX_PIXELS = 40_000_000          # PNG d'un schéma : au-delà, l'échelle est réduite (parc très grand), sans plancher
MAX_TEXTE = 512                  # caractères d'un texte de schéma (avance cumulée bornée, CVE Pillow < 12.2)


@lru_cache(maxsize=1)
def police_systeme() -> tuple[str, str] | None:
    for n, g in POLICES:
        if Path(n).is_file() and Path(g).is_file():
            return n, g
    return None


def style(classe: str) -> dict:
    """Classes CSS du SVG → {fill, stroke, width, dash, taille, gras, couleur}."""
    s: dict = {"fill": None, "stroke": None, "width": 1.0, "dash": None, "taille": 14, "gras": False,
               "couleur": P["text"]}
    for c in (classe or "").split():
        if c == "n":
            s |= {"fill": P["surface-2"], "stroke": P["line"], "width": 1.5}
        elif c.startswith("k-") and c[2:] in FORMES:
            s |= {"stroke": P[FORMES[c[2:]]], "width": 2.0}
        elif c == "t":
            s |= {"taille": 14, "couleur": P["text"]}
        elif c == "t2":
            s |= {"taille": 12, "couleur": P["text-2"]}
        elif c == "titre":
            s |= {"taille": 16, "gras": True, "couleur": P["text"]}
        elif c == "l-cable":
            s |= {"stroke": P["cyan"], "width": 2.0}
        elif c == "l-mac":
            s |= {"stroke": P["warn"], "width": 2.0, "dash": (6, 4)}
        elif c == "l-manuel":
            s |= {"stroke": P["violet"], "width": 2.5}
        elif c == "l-lien":
            s |= {"stroke": P["line"], "width": 1.5}
        elif c == "p-up":
            s |= {"fill": P["ok-bg"], "stroke": P["ok"], "width": 1.5}
        elif c == "p-down":
            s |= {"fill": P["surface-3"], "stroke": P["line"], "width": 1.0}
        elif c == "p-cable":
            s |= {"fill": P["ok-bg"], "stroke": P["cyan"], "width": 2.5}
        elif c == "etq":
            s |= {"fill": P["surface"], "stroke": None}
        elif c == "barre":
            s |= {"fill": P["surface-3"]}
        elif c in ("barre-ok", "barre-warn", "barre-danger"):
            s |= {"fill": P[c[6:] if c != "barre-ok" else "ok"]}
    return s


def _bezier(x1, y1, x2, y2, n=24):
    """Même courbe que le SVG : M x1 y1 C x1 ym, x2 ym, x2 y2."""
    ym = (y1 + y2) / 2
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        x = u**3 * x1 + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t**3 * x2
        y = u**3 * y1 + 3 * u * u * t * ym + 3 * u * t * t * ym + t**3 * y2
        pts.append((x, y))
    return pts


def _court(txt) -> str:
    """Texte d'une primitive borné (revue KP-SYS-06) : un nom d'objet géant n'arrive jamais entier à FreeType."""
    s = str(txt)
    return s if len(s) <= MAX_TEXTE else s[:MAX_TEXTE - 1] + "…"


def _valide(fig: dict) -> tuple[int, int, list]:
    l, h = int(fig.get("l") or 400), int(fig.get("h") or 120)
    return max(1, min(l, 20000)), max(1, min(h, 40000)), [p for p in fig.get("prims") or [] if isinstance(p, list)]


# ---------------------------------------------------------------------------------------------- PNG (Word)
def png(fig: dict, echelle: float = 2.0) -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    l, h, prims = _valide(fig)
    # aucune échelle plancher : 20000 × 40000 à l'échelle 0,5 faisait encore 200 Mpx (≈ 600 Mo de RAM) et dépassait
    # la mémoire du conteneur (revue KP-SYS-02)
    while l * h * echelle * echelle > MAX_PIXELS:
        echelle /= 1.25
    im = Image.new("RGB", (max(1, int(l * echelle)), max(1, int(h * echelle))), P["surface"])
    d = ImageDraw.Draw(im)
    pol = police_systeme()
    cache: dict = {}

    def police(taille, gras):
        k = (taille, gras)
        if k not in cache:
            px = max(6, int(round(taille * echelle)))
            try:
                cache[k] = ImageFont.truetype(pol[1 if gras else 0], px) if pol else ImageFont.load_default(px)
            except OSError:
                cache[k] = ImageFont.load_default(px)
        return cache[k]
    e = echelle
    for p in prims:
        try:
            if p[0] == "rect":
                _, x, y, w, hh, classe, rx = p[:7]
                s = style(classe)
                d.rounded_rectangle([x * e, y * e, (x + w) * e, (y + hh) * e], radius=float(rx or 0) * e,
                                    fill=s["fill"], outline=s["stroke"],
                                    width=max(1, int(round(s["width"] * e))) if s["stroke"] else 0)
            elif p[0] == "ligne":
                _, x1, y1, x2, y2, classe = p[:6]
                s = style(classe)
                pts = [(a * e, b * e) for a, b in _bezier(x1, y1, x2, y2)]
                w = max(1, int(round(s["width"] * e)))
                if s["dash"]:
                    for i in range(0, len(pts) - 1, 2):
                        d.line([pts[i], pts[i + 1]], fill=s["stroke"], width=w)
                else:
                    d.line(pts, fill=s["stroke"] or P["line"], width=w, joint="curve")
            elif p[0] == "texte":
                _, x, y, txt, classe, ancre, poids = p[:7]
                s = style(classe)
                f = police(s["taille"], s["gras"] or str(poids) in ("600", "700", "bold"))
                a = {"start": "ls", "middle": "ms", "end": "rs"}.get(ancre, "ls")
                d.text((x * e, y * e), _court(txt), fill=s["couleur"], font=f, anchor=a)
        except (ValueError, TypeError, IndexError):
            continue                     # primitive mal formée (contenu ancien ou abîmé) : ignorée, jamais d'échec
    f = io.BytesIO()
    im.save(f, "PNG", optimize=True)
    return f.getvalue()


# ---------------------------------------------------------------------------------------------- PDF (vectoriel)
def dessin(fig: dict, largeur_max: float, hauteur_max: float, polices: tuple[str, str] = ("Helvetica",
                                                                                         "Helvetica-Bold")):
    """reportlab Drawing à l'échelle de la page (jamais agrandi) ; coordonnées SVG (y vers le bas) retournées."""
    from reportlab.graphics.shapes import Drawing, Group, Path as RPath, Rect, String
    from reportlab.lib.colors import HexColor
    l, h, prims = _valide(fig)
    k = min(1.0, largeur_max / l, hauteur_max / h)
    dr = Drawing(l * k, h * k)
    g = Group()
    g.transform = (k, 0, 0, -k, 0, h * k)          # y SVG vers le bas → y PDF vers le haut
    g.add(Rect(0, 0, l, h, fillColor=HexColor(P["surface"]), strokeColor=None))

    def c(v):
        return HexColor(v) if v else None
    for p in prims:
        try:
            if p[0] == "rect":
                _, x, y, w, hh, classe, rx = p[:7]
                s = style(classe)
                g.add(Rect(x, y, w, hh, rx=rx or 0, ry=rx or 0, fillColor=c(s["fill"]), strokeColor=c(s["stroke"]),
                           strokeWidth=s["width"] if s["stroke"] else 0))
            elif p[0] == "ligne":
                _, x1, y1, x2, y2, classe = p[:6]
                s = style(classe)
                ym = (y1 + y2) / 2
                pa = RPath(strokeColor=c(s["stroke"] or P["line"]), strokeWidth=s["width"], fillColor=None,
                           strokeDashArray=list(s["dash"]) if s["dash"] else None)
                pa.moveTo(x1, y1)
                pa.curveTo(x1, ym, x2, ym, x2, y2)
                g.add(pa)
            elif p[0] == "texte":
                _, x, y, txt, classe, ancre, poids = p[:7]
                s = style(classe)
                gras = s["gras"] or str(poids) in ("600", "700", "bold")
                # texte dans un groupe retourné de nouveau (sinon les lettres seraient à l'envers)
                tg = Group(String(0, 0, _court(txt), fontName=polices[1 if gras else 0], fontSize=s["taille"],
                                  fillColor=c(s["couleur"]),
                                  textAnchor={"start": "start", "middle": "middle", "end": "end"}.get(ancre, "start")))
                tg.transform = (1, 0, 0, -1, x, y)
                g.add(tg)
        except (ValueError, TypeError, IndexError):
            continue
    dr.add(g)
    return dr
