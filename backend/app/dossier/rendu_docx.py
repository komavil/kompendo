# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rendu Word (.docx, Office Open XML) d'un contenu de dossier, par python-docx.

Page de garde, table des matières (champ TOC, mise à jour proposée par Word à l'ouverture), chapitres numérotés
(styles Titre 1 / Titre 2 : le plan de Word et la table des matières les reprennent), tableaux avec ligne d'en-tête
répétée sur chaque page, schémas en PNG, en-tête (titre, classification) et pied de page (texte du modèle, numéro de
page). Les chapitres dont un tableau a plus de 7 colonnes passent en paysage.

Sortie déterministe : propriétés du document datées de la version, archive ZIP réécrite avec des dates fixes —
deux téléchargements de la même version donnent le même fichier (même SHA-256). Tout texte est passé à python-docx
comme texte (échappé en XML par lxml), caractères interdits en XML 1.0 retirés."""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import re
import zipfile

from . import figures

_INTERDITS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
PAYSAGE_COLONNES = 7
ENCRE = "1F2A44"
ACCENT = "4C50C8"       # couleur du signe de kompendo (indigo encre)
FOND_ENTETE = "E8EBF7"


def propre(s) -> str:
    return _INTERDITS.sub("", str(s if s is not None else ""))


def finir(doc: dict, s: str) -> str:
    """Variables laissées au rendu : {{date}} et {{version}} (numéro de la version figée). Les morceaux vides
    séparés par « — » (organisation non renseignée…) sont retirés."""
    m = doc.get("meta", {})
    s = propre(s).replace("{{date}}", str(m.get("date", "")).split(" ")[0]) \
        .replace("{{version}}", str(m.get("numero", "—")))
    if " — " in s or s.startswith("— ") or s.endswith(" —"):
        s = " — ".join(x.strip() for x in s.split("—") if x.strip())
    return s


def _libelles(lg: str) -> dict:
    en = lg == "en"
    return {"toc": "Contents" if en else "Sommaire",
            "toc_note": ("Right-click and choose « Update field » if the table of contents is empty." if en else
                         "Clic droit puis « Mettre à jour les champs » si le sommaire est vide."),
            "version": "Version" if en else "Version", "date": "Date" if en else "Date",
            "page": "Page" if en else "Page", "empreinte": ("Content fingerprint (SHA-256)" if en else
                                                           "Empreinte du contenu (SHA-256)"),
            "numero": "Document version" if en else "Version du dossier",
            "classification": "Classification" if en else "Classification",
            "auteur": "Author" if en else "Auteur", "organisation": "Organisation" if en else "Organisation"}


def _champ(paragraphe, instruction: str, texte: str | list[str] = "") -> None:
    """Champ Word simple (PAGE, TOC…) : w:fldSimple, recalculé par Word. Résultat affiché tant que le champ n'est
    pas mis à jour : `texte` (une ligne par élément d'une liste) — le sommaire liste déjà les chapitres dans un
    traitement de texte qui ne recalcule pas les champs."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    f = OxmlElement("w:fldSimple")
    f.set(qn("w:instr"), instruction)
    f.set(qn("w:dirty"), "true")
    r = OxmlElement("w:r")
    for i, ligne in enumerate([texte] if isinstance(texte, str) else texte):
        if i:
            r.append(OxmlElement("w:br"))
        t = OxmlElement("w:t")
        t.set(qn("xml:space"), "preserve")
        t.text = propre(ligne)
        r.append(t)
    f.append(r)
    paragraphe._p.append(f)


def _ombre(cellule, couleur: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    tc = cellule._tc.get_or_add_tcPr()
    s = OxmlElement("w:shd")
    s.set(qn("w:val"), "clear")
    s.set(qn("w:color"), "auto")
    s.set(qn("w:fill"), couleur)
    tc.append(s)


def _entete_repetee(ligne) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    tr = ligne._tr.get_or_add_trPr()
    h = OxmlElement("w:tblHeader")
    h.set(qn("w:val"), "true")
    tr.append(h)


def _largeurs(b: dict, total_cm: float) -> list[float]:
    """Largeur des colonnes proportionnelle à la longueur des textes (bornée), somme = largeur utile."""
    n = len(b["colonnes"])
    poids = []
    for i, c in enumerate(b["colonnes"]):
        lg = [len(c["titre"])] + [len(x["cellules"][i]) for x in b["lignes"][:300]]
        lg.sort()
        p = lg[int(len(lg) * 0.9)] if lg else 4
        poids.append(min(max(p, 7), 40))
    s = sum(poids) or n
    return [total_cm * p / s for p in poids]


def rendre(doc: dict) -> bytes:
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_BREAK
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    lg = doc.get("langue", "fr")
    L = _libelles(lg)
    meta, garde = doc.get("meta", {}), doc.get("garde", {})
    images: dict = {}
    d = Document()
    # styles de base : police lisible à l'écran et à l'impression
    st = d.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(10)
    for nom, taille in (("Heading 1", 16), ("Heading 2", 12.5), ("Title", 28)):
        s = d.styles[nom]
        s.font.color.rgb = RGBColor.from_string(ENCRE if nom != "Heading 1" else ACCENT)
        s.font.size = Pt(taille)
    sec = d.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    for s in ("left_margin", "right_margin"):
        setattr(sec, s, Cm(2))
    sec.top_margin, sec.bottom_margin = Cm(2), Cm(1.8)

    # en-tête et pied de page (tous les chapitres) ; première page (garde) sans en-tête
    sec.different_first_page_header_footer = True
    eh = sec.header.paragraphs[0]
    eh.text = propre(" — ".join(x for x in (finir(doc, garde.get("titre", "")),
                                             finir(doc, garde.get("classification", ""))) if x))
    eh.style.font.size = Pt(8)
    pp = sec.footer.paragraphs[0]
    pp.text = finir(doc, doc.get("pied", "")) + ("   ·   " if doc.get("pied") else "") + f"{L['page']} "
    _champ(pp, "PAGE", "1")

    # page de garde
    for _ in range(5):
        d.add_paragraph()
    t = d.add_paragraph(finir(doc, garde.get("titre", "")), style="Title")
    if garde.get("sous_titre"):
        p = d.add_paragraph(finir(doc, garde["sous_titre"]))
        p.runs[0].font.size = Pt(15)
        p.runs[0].font.color.rgb = RGBColor.from_string(ACCENT)
    d.add_paragraph()
    lignes = [(L["organisation"], garde.get("organisation")), (L["auteur"], garde.get("auteur")),
              (L["numero"], meta.get("numero")), (L["date"], meta.get("date")),
              (L["classification"], garde.get("classification"))]
    tg = d.add_table(rows=0, cols=2)
    for k, v in lignes:
        if v in (None, ""):
            continue
        r = tg.add_row().cells
        r[0].text, r[1].text = propre(k), finir(doc, str(v))
        r[0].paragraphs[0].runs[0].bold = True
        r[0].width, r[1].width = Cm(5), Cm(11)
    if garde.get("mention"):
        d.add_paragraph()
        p = d.add_paragraph(finir(doc, garde["mention"]))
        p.runs[0].italic = True
        p.runs[0].font.size = Pt(9)
    t.paragraph_format.space_after = Pt(6)

    # sommaire
    if doc.get("options", {}).get("table_des_matieres", True):
        d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        d.add_paragraph(L["toc"], style="Heading 1").paragraph_format.keep_with_next = True
        numeroter = doc.get("options", {}).get("numeroter", True)
        lignes_toc = [(f"{i}. " if numeroter else "") + finir(doc, ch["titre"])
                      for i, ch in enumerate(doc.get("chapitres", []), 1)]
        _champ(d.add_paragraph(), 'TOC \\o "1-2" \\h \\z \\u', lignes_toc or [L["toc_note"]])
        # Word propose de mettre les champs à jour à l'ouverture (sommaire rempli sans geste)
        upd = OxmlElement("w:updateFields")
        upd.set(qn("w:val"), "true")
        d.settings.element.append(upd)

    numeroter = doc.get("options", {}).get("numeroter", True)
    paysage_courant = False
    for n, ch in enumerate(doc.get("chapitres", []), 1):
        large = any(b.get("t") == "tableau" and len(b["colonnes"]) > PAYSAGE_COLONNES for b in ch["blocs"])
        if large != paysage_courant:
            s = d.add_section()
            s.orientation = WD_ORIENT.LANDSCAPE if large else WD_ORIENT.PORTRAIT
            s.page_width, s.page_height = (Cm(29.7), Cm(21)) if large else (Cm(21), Cm(29.7))
            paysage_courant = large
        elif n == 1:
            d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        sec = d.sections[-1]
        utile = (sec.page_width - sec.left_margin - sec.right_margin) / 360000      # EMU → cm
        d.add_heading(propre((f"{n}. " if numeroter else "") + finir(doc, ch["titre"])), level=1)
        for b in ch["blocs"]:
            _bloc(d, doc, b, utile, L, Cm, Pt, RGBColor, WD_TABLE_ALIGNMENT, images)

    p = d.core_properties
    p.title = finir(doc, garde.get("titre", ""))[:250]
    p.subject = finir(doc, garde.get("sous_titre", ""))[:250]
    p.author = propre(garde.get("auteur") or "kompendo")[:250]
    p.last_modified_by = "kompendo"
    p.comments = f"kompendo {meta.get('kompendo', '')}"
    p.keywords = propre(meta.get("empreinte", ""))
    p.revision = meta["numero"] if isinstance(meta.get("numero"), int) and meta["numero"] > 0 else 1
    quand = dt.datetime.fromtimestamp(float(meta.get("horodatage") or 0), dt.timezone.utc).replace(tzinfo=None)
    p.created = p.modified = quand
    p.last_printed = quand
    f = io.BytesIO()
    d.save(f)
    return zip_deterministe(f.getvalue(), quand)


def _bloc(d, doc, b, utile, L, Cm, Pt, RGBColor, WD_TABLE_ALIGNMENT, images: dict) -> None:
    t = b.get("t")
    if t == "para":
        d.add_paragraph(finir(doc, b["texte"]))
    elif t == "note":
        p = d.add_paragraph(finir(doc, b["texte"]))
        p.runs[0].italic = True
        p.runs[0].font.size = Pt(9)
    elif t == "sous_titre":
        d.add_heading(finir(doc, b["texte"]), level=2)
    elif t == "liste":
        for e in b["elements"]:
            d.add_paragraph(finir(doc, e), style="List Bullet")
    elif t == "empreinte":
        m = doc.get("meta", {})
        d.add_paragraph(f"{L['numero']} : {m.get('numero', '—')}")
        p = d.add_paragraph(f"{L['empreinte']} : {m.get('empreinte', '—')}")
        p.runs[0].font.size = Pt(8.5)
    elif t == "figure":
        # même figure (même vue dans plusieurs chapitres) : une seule image par rendu (KP-ATK-04)
        cle = hashlib.sha256(json.dumps([b.get("l"), b.get("h"), b.get("prims")], sort_keys=True,
                                        default=str).encode()).hexdigest()
        if cle not in images:
            images[cle] = figures.png(b)
        image = images[cle]
        l, h = max(1, b.get("l") or 1), max(1, b.get("h") or 1)
        largeur = min(utile, l / 37.8)               # 96 px par pouce → cm ; jamais agrandi
        hauteur_max = 17.0 if utile < 20 else 14.0
        if largeur * h / l > hauteur_max:
            largeur = hauteur_max * l / h
        d.add_picture(io.BytesIO(image), width=Cm(largeur))
    elif t == "tableau":
        if not b["lignes"]:
            p = d.add_paragraph(finir(doc, b.get("vide", "")))
            p.runs[0].italic = True
            return
        cols = b["colonnes"]
        tab = d.add_table(rows=1, cols=len(cols))
        tab.style = "Table Grid"
        tab.alignment = WD_TABLE_ALIGNMENT.CENTER
        taille = Pt(7.5 if len(cols) > 6 else 8.5)
        larg = _largeurs(b, utile)
        for i, c in enumerate(cols):
            cel = tab.rows[0].cells[i]
            cel.text = propre(c["titre"])
            r = cel.paragraphs[0].runs[0]
            r.bold, r.font.size = True, taille
            _ombre(cel, FOND_ENTETE)
        _entete_repetee(tab.rows[0])
        for x in b["lignes"]:
            cells = tab.add_row().cells
            for i, v in enumerate(x["cellules"]):
                cells[i].text = propre(v)
                for r in cells[i].paragraphs[0].runs:
                    r.font.size = taille
        # largeurs : grille du tableau (lue par LibreOffice) et chaque cellule (lue par Word)
        tab.autofit = False
        for i, col in enumerate(tab.columns):
            col.width = Cm(larg[i])
        for row in tab.rows:
            for i, cel in enumerate(row.cells):
                cel.width = Cm(larg[i])
        if b.get("note"):
            p = d.add_paragraph(finir(doc, b["note"]))
            p.runs[0].italic = True


def zip_deterministe(contenu: bytes, quand: dt.datetime) -> bytes:
    """Archive réécrite : mêmes fichiers, même ordre, date fixe (celle de la version), compression identique."""
    date = (max(quand.year, 1980), quand.month, quand.day, quand.hour, quand.minute, quand.second)
    src = zipfile.ZipFile(io.BytesIO(contenu))
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
        for info in src.infolist():
            zi = zipfile.ZipInfo(info.filename, date_time=date)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o600 << 16
            z.writestr(zi, src.read(info.filename))
    return f.getvalue()
