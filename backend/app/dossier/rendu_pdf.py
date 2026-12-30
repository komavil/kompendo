# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rendu PDF d'un contenu de dossier, par reportlab (Platypus), sans passer par Word.

Mêmes parties que le rendu Word : page de garde, sommaire (TableOfContents : deux passes de mise en page pour les
numéros de page), chapitres numérotés avec signets PDF, tableaux (ligne d'en-tête répétée, cellules qui passent à
la ligne), schémas vectoriels (dessin reportlab : nets à toute échelle), en-tête et pied de page. Chapitres à tableau
large en paysage.

Sortie déterministe (invariant=1, dates de la version) : même version = même fichier. Tout texte est échappé
(xml.sax.saxutils.escape) avant d'entrer dans un Paragraph : un nom d'objet ne peut pas injecter de balise reportlab
(<a href>, <img>…)."""
from __future__ import annotations

import datetime as dt
import io
from functools import lru_cache
from xml.sax.saxutils import escape

from . import figures
from .rendu_docx import ACCENT, ENCRE, FOND_ENTETE, PAYSAGE_COLONNES, _largeurs, _libelles, finir

INTERLIGNE = 1.25


@lru_cache(maxsize=1)
def polices() -> tuple[str, str]:
    """Police TTF du système (Unicode complet) ou Helvetica (Latin-1)."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    p = figures.police_systeme()
    if p:
        try:
            pdfmetrics.registerFont(TTFont("KDoc", p[0]))
            pdfmetrics.registerFont(TTFont("KDoc-Bold", p[1]))
            from reportlab.lib.fonts import addMapping
            addMapping("KDoc", 0, 0, "KDoc")
            addMapping("KDoc", 1, 0, "KDoc-Bold")
            addMapping("KDoc", 0, 1, "KDoc")
            addMapping("KDoc", 1, 1, "KDoc-Bold")
            return "KDoc", "KDoc-Bold"
        except Exception:        # police illisible : repli, jamais d'échec du rendu
            pass
    return "Helvetica", "Helvetica-Bold"


def _sans_ressources_externes() -> None:
    """reportlab n'ouvre aucune URL (http, https, ftp, file) : seul data: reste permis. Doublé dans le code, quel que
    soit l'environnement (RL_trustedSchemes / RL_trustedHosts posés aussi par l'image et l'unité, revue KP-SYS-05).
    Un chemin local nu n'est fermé que par l'échappement des textes (KP-APP-01)."""
    from reportlab import rl_config
    rl_config.trustedSchemes = ["data"]
    rl_config.trustedHosts = ["aucun.invalid"]


def _e(doc, s) -> str:
    return escape(finir(doc, s)).replace("\n", "<br/>")


def rendre(doc: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (BaseDocTemplate, Frame, KeepTogether, NextPageTemplate, PageBreak,
                                    PageTemplate, Paragraph, Spacer, Table, TableStyle)
    from reportlab.platypus.tableofcontents import TableOfContents

    _sans_ressources_externes()
    lg = doc.get("langue", "fr")
    L = _libelles(lg)
    meta, garde = doc.get("meta", {}), doc.get("garde", {})
    n, g = polices()
    encre, accent = colors.HexColor("#" + ENCRE), colors.HexColor("#" + ACCENT)
    S = {
        "corps": ParagraphStyle("corps", fontName=n, fontSize=10, leading=10 * INTERLIGNE * 1.1, alignment=TA_LEFT,
                                spaceAfter=5),
        "note": ParagraphStyle("note", fontName=n, fontSize=8.5, leading=11, textColor=colors.HexColor("#3a4a5c"),
                               spaceAfter=5),
        "h1": ParagraphStyle("h1", fontName=g, fontSize=16, leading=20, textColor=accent, spaceAfter=10,
                             keepWithNext=1),
        "h2": ParagraphStyle("h2", fontName=g, fontSize=12.5, leading=16, textColor=encre, spaceBefore=8,
                             spaceAfter=6, keepWithNext=1),
        "titre": ParagraphStyle("titre", fontName=g, fontSize=28, leading=34, textColor=encre, spaceAfter=10),
        "sous": ParagraphStyle("sous", fontName=n, fontSize=15, leading=20, textColor=accent, spaceAfter=24),
        "puce": ParagraphStyle("puce", fontName=n, fontSize=10, leading=13, leftIndent=14, bulletIndent=4,
                               spaceAfter=2),
        "cel": ParagraphStyle("cel", fontName=n, fontSize=7.5, leading=9),
        "cel_t": ParagraphStyle("cel_t", fontName=g, fontSize=7.5, leading=9),
        "fig": ParagraphStyle("fig", fontName=g, fontSize=10, leading=13, spaceAfter=4),
    }
    S["toc1"] = ParagraphStyle("toc1", fontName=n, fontSize=10.5, leading=15, leftIndent=0)
    S["toc2"] = ParagraphStyle("toc2", fontName=n, fontSize=9.5, leading=13, leftIndent=16)

    entete = " — ".join(x for x in (finir(doc, garde.get("titre", "")), finir(doc, garde.get("classification", "")))
                        if x)
    pied = finir(doc, doc.get("pied", ""))

    def cadre(c, d):
        if d.page == 1:
            return
        c.saveState()
        w, h = d.pagesize
        c.setFont(n, 8)
        c.setFillColor(colors.HexColor("#3a4a5c"))
        c.drawString(2 * cm, h - 1.2 * cm, entete[:160])
        c.drawString(2 * cm, 1.0 * cm, pied[:160])
        c.drawRightString(w - 2 * cm, 1.0 * cm, f"{L['page']} {d.page}")
        c.setStrokeColor(colors.HexColor("#c7ccd8"))
        c.line(2 * cm, h - 1.35 * cm, w - 2 * cm, h - 1.35 * cm)
        c.restoreState()

    class Dossier(BaseDocTemplate):
        def afterFlowable(self, f):
            niveau = getattr(f, "_kniveau", None)
            if niveau is not None:
                texte = f.getPlainText()
                cle = f"k{id(f)}"
                self.canv.bookmarkPage(cle)
                self.canv.addOutlineEntry(texte, cle, level=niveau, closed=niveau > 0)
                # getPlainText rend le texte DÉSÉCHAPPÉ et TableOfContents le remet tel quel dans un Paragraph :
                # ré-échappé ici, sinon un titre « <img src=…> » ferait lire un fichier local (revue KP-APP-01)
                self.notify("TOCEntry", (niveau, escape(texte), self.page, cle))

    f = io.BytesIO()
    quand = dt.datetime.fromtimestamp(float(meta.get("horodatage") or 0))
    d = Dossier(f, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm, bottomMargin=1.8 * cm,
                title=finir(doc, garde.get("titre", ""))[:250], author=finir(doc, garde.get("auteur") or "kompendo"),
                subject=finir(doc, garde.get("sous_titre", ""))[:250], creator=f"kompendo {meta.get('kompendo', '')}",
                keywords=str(meta.get("empreinte", "")), invariant=1, lang=lg)
    pw, ph = A4
    lw, lh = landscape(A4)
    d.addPageTemplates([
        PageTemplate("portrait", [Frame(2 * cm, 1.8 * cm, pw - 4 * cm, ph - 3.8 * cm, id="p")], onPage=cadre,
                     pagesize=A4),
        PageTemplate("paysage", [Frame(2 * cm, 1.8 * cm, lw - 4 * cm, lh - 3.8 * cm, id="l")], onPage=cadre,
                     pagesize=landscape(A4)),
    ])

    def titre(texte, niveau):
        p = Paragraph(texte, S["h1" if niveau == 0 else "h2"])
        p._kniveau = niveau
        return p

    els: list = [Spacer(1, 4 * cm), Paragraph(_e(doc, garde.get("titre", "")), S["titre"])]
    if garde.get("sous_titre"):
        els.append(Paragraph(_e(doc, garde["sous_titre"]), S["sous"]))
    lignes = [(L["organisation"], garde.get("organisation")), (L["auteur"], garde.get("auteur")),
              (L["numero"], meta.get("numero")), (L["date"], meta.get("date")),
              (L["classification"], garde.get("classification"))]
    t = [[Paragraph(f"<b>{escape(k)}</b>", S["corps"]), Paragraph(_e(doc, str(v)), S["corps"])]
         for k, v in lignes if v not in (None, "")]
    if t:
        els.append(Table(t, colWidths=[5 * cm, 11 * cm], hAlign="LEFT"))
    if garde.get("mention"):
        els += [Spacer(1, 1 * cm), Paragraph(_e(doc, garde["mention"]), S["note"])]
    if doc.get("options", {}).get("table_des_matieres", True):
        toc = TableOfContents()
        toc.levelStyles = [S["toc1"], S["toc2"]]
        els += [PageBreak(), Paragraph(escape(L["toc"]), S["h1"]), toc]

    numeroter = doc.get("options", {}).get("numeroter", True)
    courant = "portrait"
    for i, ch in enumerate(doc.get("chapitres", []), 1):
        large = any(b.get("t") == "tableau" and len(b["colonnes"]) > PAYSAGE_COLONNES for b in ch["blocs"])
        voulu = "paysage" if large else "portrait"
        # nouvelle page au premier chapitre et à chaque changement d'orientation ; sinon les chapitres s'enchaînent
        # (un titre n'est jamais laissé seul en bas de page : keepWithNext)
        if voulu != courant:
            els += [NextPageTemplate(voulu), PageBreak()]
            courant = voulu
        elif i == 1:
            els.append(PageBreak())
        else:
            els.append(Spacer(1, 0.5 * cm))
        utile = ((lw if large else pw) - 4 * cm)
        hmax = ((lh if large else ph) - 3.8 * cm) - 2.5 * cm
        els.append(titre(_e(doc, (f"{i}. " if numeroter else "") + ch["titre"]), 0))
        for b in ch["blocs"]:
            els += _bloc(doc, b, S, L, utile, hmax, Paragraph, Table, TableStyle, KeepTogether, colors, titre, n, g)
    d.multiBuild(els, maxPasses=6)
    return f.getvalue()


def _bloc(doc, b, S, L, utile, hmax, Paragraph, Table, TableStyle, KeepTogether, colors, titre, n, g) -> list:
    t = b.get("t")
    if t == "para":
        return [Paragraph(_e(doc, b["texte"]), S["corps"])]
    if t == "note":
        return [Paragraph(f"<i>{_e(doc, b['texte'])}</i>", S["note"])]
    if t == "sous_titre":
        return [titre(_e(doc, b["texte"]), 1)]
    if t == "liste":
        return [Paragraph(_e(doc, e), S["puce"], bulletText="•") for e in b["elements"]]
    if t == "empreinte":
        m = doc.get("meta", {})
        return [Paragraph(f"{escape(L['numero'])} : {escape(str(m.get('numero', '—')))}", S["corps"]),
                Paragraph(f"{escape(L['empreinte'])} : {escape(str(m.get('empreinte', '—')))}", S["note"])]
    if t == "figure":
        # le titre de la vue est dessiné dans le schéma lui-même
        return [figures.dessin(b, utile, hmax, (n, g))]
    if t == "tableau":
        if not b["lignes"]:
            return [Paragraph(f"<i>{_e(doc, b.get('vide', ''))}</i>", S["note"])]
        from reportlab.lib.units import cm
        larg = [x * cm for x in _largeurs(b, utile / cm)]
        data = [[Paragraph(escape(c["titre"]), S["cel_t"]) for c in b["colonnes"]]]
        data += [[Paragraph(escape(v).replace("\n", "<br/>"), S["cel"]) for v in x["cellules"]] for x in b["lignes"]]
        tab = Table(data, colWidths=larg, repeatRows=1, hAlign="LEFT")
        tab.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + FOND_ENTETE)),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9aa3b5")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        r = [tab]
        if b.get("note"):
            r.append(Paragraph(f"<i>{_e(doc, b['note'])}</i>", S["note"]))
        return r
    return []
