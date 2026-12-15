"""Thème PharmaCheck : couleurs, CSS et petits blocs HTML de l'interface.

Aucune couleur n'est écrite ailleurs (sauf .streamlit/config.toml, que Streamlit
lit lui-même). Le corail sert aux boutons, aux onglets et aux accents, jamais à
un statut. Tout texte reçu ici est échappé : il peut venir de l'OCR.
"""

from html import escape

CORAIL = "#FF7F6B"
CORAIL_PALE = "#FFF3F0"
BLANC = "#FFFFFF"
TEXTE = "#2E2E2E"
TEXTE_DOUX = "#6F6663"
BORDURE = "#F0E0DC"
OMBRE = "0 2px 8px rgba(46, 46, 46, 0.07)"

VERT, VERT_PALE = "#2E9E5B", "#EAF6EF"
AMBRE, AMBRE_PALE = "#E5A800", "#FFF7DF"
ROUGE, ROUGE_PALE = "#B3261E", "#FBEBEA"
NEUTRE, NEUTRE_PALE = "#8A817E", "#F4F1F0"

# Ton -> (fond plein, texte sur ce fond, fond pâle, symbole)
TONS = {
    "ok": (VERT, BLANC, VERT_PALE, "✓"),
    "doute": (AMBRE, TEXTE, AMBRE_PALE, "!"),
    "refus": (ROUGE, BLANC, ROUGE_PALE, "✕"),
    "neutre": (NEUTRE, BLANC, NEUTRE_PALE, "…"),
}


def rvb(couleur: str) -> tuple[int, int, int]:
    return tuple(int(couleur[i : i + 2], 16) for i in (1, 3, 5))


CSS = f"""
<style>
.stMainBlockContainer {{ padding: 1.4rem 2.2rem 1rem; max-width: 1800px; }}
.stAppHeader {{ background: transparent; height: 0; min-height: 0; }}
h1, h2, h3, h4 {{ font-weight: 600 !important; letter-spacing: -0.01em; }}
[data-testid="stMarkdownContainer"] h3 {{ font-size: 1.35rem; padding: .2rem 0 .4rem; }}
button[kind="primary"], button[kind="primaryFormSubmit"] {{
  color: {TEXTE} !important; font-weight: 600; }}
button[data-baseweb="tab"] p, [role="tab"] p {{ font-size: 1.1rem; font-weight: 600; }}
[class*="st-key-unite_"], .st-key-zone_test {{
  background: {BLANC}; border: 1px solid {BORDURE} !important; border-radius: 12px;
  box-shadow: {OMBRE}; padding: 1.1rem 1.2rem; }}
[data-testid="stImage"] img {{ border-radius: 10px; border: 1px solid {BORDURE}; }}

[data-testid="stMarkdownContainer"]:has(> [class^="pc-"]) {{ margin-bottom: 0; }}
.st-key-interrupteur {{ align-items: flex-end; }}

.pc-logo {{ font-size: 1.75rem; font-weight: 700; white-space: nowrap; line-height: 1.2; }}
.pc-logo span {{ color: {CORAIL}; }}
.pc-patient {{ display: flex; align-items: center; gap: .9rem; flex-wrap: wrap; }}
.pc-patient b {{ font-size: 1.5rem; font-weight: 600; }}
.pc-patient i {{ font-style: normal; color: {TEXTE_DOUX}; font-size: 1.15rem; }}
.pc-trait {{ border-bottom: 1px solid {BORDURE}; margin: 0 0 .4rem; }}
.pc-pied {{ color: {TEXTE_DOUX}; font-size: .8rem; text-align: center;
  border-top: 1px solid {BORDURE}; padding-top: .6rem; margin-top: 1.2rem; }}

.pc-carte {{ background: {BLANC}; border: 1px solid {BORDURE}; border-radius: 12px;
  box-shadow: {OMBRE}; padding: .95rem 1.15rem; margin-bottom: .2rem; }}
.pc-carte.ok {{ background: {VERT_PALE}; border-color: {VERT}; }}
.pc-ligne {{ display: flex; justify-content: space-between; align-items: center; gap: .8rem; }}
.pc-nom {{ font-size: 1.25rem; font-weight: 600; line-height: 1.25; overflow-wrap: anywhere; }}
.pc-doux {{ color: {TEXTE_DOUX}; font-size: 1rem; }}
.pc-compte {{ font-size: 2.1rem; font-weight: 700; line-height: 1; white-space: nowrap; }}
.pc-carte.ok .pc-compte {{ color: {VERT}; }}
.pc-barre {{ height: 12px; border-radius: 6px; background: {NEUTRE_PALE};
  border: 1px solid {BORDURE}; overflow: hidden; margin: .6rem 0 .1rem; }}
.pc-barre div {{ height: 100%; background: {VERT}; }}
.pc-pastille {{ display: inline-block; border-radius: 999px; padding: .12rem .7rem;
  font-size: .95rem; font-weight: 600; white-space: nowrap; }}
.pc-mini {{ display: flex; justify-content: space-between; gap: .8rem; font-size: 1rem;
  padding: .22rem 0; border-top: 1px solid {BORDURE}; }}
.pc-mini:first-of-type {{ margin-top: .7rem; }}

.pc-bandeau {{ display: flex; align-items: center; gap: 1.5rem; border-radius: 12px;
  padding: 1.3rem 1.7rem; box-shadow: {OMBRE}; margin-bottom: .3rem; }}
.pc-symbole {{ flex: none; width: 4.4rem; height: 4.4rem; border-radius: 50%;
  border: 4px solid currentColor; display: flex; align-items: center;
  justify-content: center; font-size: 2.6rem; font-weight: 700; line-height: 1; }}
.pc-statut {{ font-size: 3.2rem; font-weight: 700; line-height: 1.05; }}
.pc-raison {{ font-size: 1.5rem; font-weight: 500; line-height: 1.3; margin-top: .3rem; }}
.pc-aussi {{ font-size: 1.1rem; line-height: 1.4; margin-top: .3rem; }}

.pc-tuiles {{ display: grid; gap: .8rem;
  grid-template-columns: repeat(auto-fit, minmax(185px, 1fr)); margin: .2rem 0 .4rem; }}
.pc-tuile {{ background: {BLANC}; border: 1px solid {BORDURE}; border-radius: 12px;
  box-shadow: {OMBRE}; padding: .75rem 1rem; min-width: 0; }}
.pc-tuile small {{ color: {TEXTE_DOUX}; font-size: .95rem; }}
.pc-tuile div.v {{ font-size: 1.45rem; font-weight: 600; line-height: 1.25;
  overflow-wrap: anywhere; }}
.pc-tuile div.absent {{ color: {NEUTRE}; font-weight: 500; }}
.pc-tuile div.grand {{ font-size: 2.4rem; font-weight: 700; line-height: 1.1; }}
.pc-conf {{ height: 6px; border-radius: 3px; background: {NEUTRE_PALE}; margin-top: .5rem;
  overflow: hidden; }}
.pc-conf div {{ height: 100%; }}

.pc-liste {{ list-style: none; margin: .2rem 0 .6rem !important; padding: 0 !important; }}
.pc-liste li {{ border-left: 5px solid; padding: .25rem .8rem !important;
  margin: 0 0 .45rem !important;
  font-size: 1.1rem; font-weight: 500; }}
.pc-liste li span {{ display: block; color: {TEXTE_DOUX}; font-size: .95rem; font-weight: 400; }}

.pc-tableau {{ border: 1px solid {BORDURE}; border-radius: 12px; overflow: auto;
  max-height: 34rem; box-shadow: {OMBRE}; margin-bottom: .6rem; }}
.pc-tableau table {{ width: 100%; border-collapse: collapse; font-size: 1.05rem; margin: 0; }}
.pc-tableau th {{ background: {CORAIL_PALE}; text-align: left; font-weight: 600;
  position: sticky; top: 0; white-space: nowrap; color: {TEXTE}; }}
.pc-tableau th, .pc-tableau td {{ padding: .6rem .9rem; border: 0;
  border-bottom: 1px solid {BORDURE}; vertical-align: top; }}
.pc-tableau tr:last-child td {{ border-bottom: 0; }}
.pc-tableau td.nb {{ text-align: right; font-variant-numeric: tabular-nums; }}
.pc-tableau td.serre {{ white-space: nowrap; }}
.pc-tableau td.long {{ min-width: 20rem; }}
</style>
"""


class Html(str):
    """Fragment déjà échappé, à insérer tel quel."""


def _e(valeur) -> str:
    # Pas de saut de ligne : une ligne vide ferait sortir Markdown du bloc HTML.
    return valeur if isinstance(valeur, Html) else escape(" ".join(str(valeur).split()))


def logo() -> str:
    return '<div class="pc-logo">Pharma<span>Check</span></div>'


def patient(titre: str, precision: str = "", badge: str = "") -> str:
    return f'<div class="pc-patient"><b>{_e(titre)}</b><i>{_e(precision)}</i>{badge}</div>'


def pastille(texte: str, ton: str) -> Html:
    fond, couleur, _, _ = TONS[ton]
    return Html(f'<span class="pc-pastille" style="background:{fond};color:{couleur}">'
                f"{_e(texte)}</span>")  # fmt: skip


def barre(valide: int, attendu: int | None) -> str:
    part = min(100, round(100 * valide / attendu)) if attendu else 0
    return f'<div class="pc-barre"><div style="width:{part}%"></div></div>'


def carte_medicament(nom, dosage, valide: int, attendu: int | None, en_attente: int) -> str:
    complet = attendu is not None and valide == attendu
    notes = pastille("Complet", "ok") if complet else ""
    if en_attente:
        notes += " " + pastille(f"{en_attente} à vérifier", "doute")
    return (
        f'<div class="pc-carte {"ok" if complet else ""}"><div class="pc-ligne">'
        f'<div><div class="pc-nom">{_e(nom)}</div><div class="pc-doux">{_e(dosage or "")}</div></div>'
        f'<div class="pc-compte">{valide}/{attendu or "?"}</div></div>'
        f"{barre(valide, attendu)}"
        + (f'<div style="margin-top:.5rem">{notes}</div>' if notes else "")
        + "</div>"
    )


def carte_bac(titre, badge: Html, valide: int, attendu: int, lignes: list[tuple]) -> str:
    """`lignes` : (médicament, « 1/2 »)."""
    details = "".join(
        f'<div class="pc-mini"><span>{_e(nom)}</span><b>{_e(compte)}</b></div>'
        for nom, compte in lignes
    )
    complet = attendu and valide == attendu and "Complet" in badge
    return (
        f'<div class="pc-carte {"ok" if complet else ""}"><div class="pc-ligne">'
        f'<div class="pc-nom">{_e(titre)}</div>{badge}</div>'
        f'<div class="pc-ligne" style="margin-top:.5rem"><span class="pc-doux">Unités validées</span>'
        f'<span class="pc-compte">{valide}/{attendu or "?"}</span></div>'
        f"{barre(valide, attendu)}{details}</div>"
    )


def bandeau(ton: str, statut: str, raison: str = "", aussi: str = "") -> str:
    fond, couleur, _, symbole = TONS[ton]
    return (
        f'<div class="pc-bandeau" style="background:{fond};color:{couleur}">'
        f'<div class="pc-symbole">{symbole}</div><div>'
        f'<div class="pc-statut">{_e(statut)}</div>'
        + (f'<div class="pc-raison">{_e(raison)}</div>' if raison else "")
        + (f'<div class="pc-aussi">{_e(aussi)}</div>' if aussi else "")
        + "</div></div>"
    )


def tuile(titre, valeur, confiance: float | None = None, seuil: float = 0.5,
          absent: str = "Non lu", grand: bool = False) -> str:  # fmt: skip
    classe = "v grand" if grand else "v" if valeur else "v absent"
    html = (f'<div class="pc-tuile"><small>{_e(titre)}</small>'
            f'<div class="{classe}">{_e(valeur if valeur not in (None, "") else absent)}</div>')  # fmt: skip
    if confiance is not None:
        couleur = VERT if confiance >= 0.8 else AMBRE if confiance >= seuil else ROUGE
        html += (f'<div class="pc-conf"><div style="width:{confiance:.0%};background:{couleur}">'
                 f"</div></div><small>Confiance {confiance:.0%}</small>")  # fmt: skip
    return html + "</div>"


def tuiles(*elements: str) -> str:
    return f'<div class="pc-tuiles">{"".join(elements)}</div>'


def liste_raisons(raisons: list[tuple[str, str, str]]) -> str:
    """`raisons` : (ton, phrase, précision)."""
    return '<ul class="pc-liste">' + "".join(
        f'<li style="border-color:{TONS[ton][0]}">{_e(phrase)}'
        + (f"<span>{_e(precision)}</span>" if precision else "")
        + "</li>"
        for ton, phrase, precision in raisons
    ) + "</ul>"  # fmt: skip


def tableau(entetes: list[str], lignes: list[list]) -> str:
    """Nombres à droite, dates et pastilles sur une ligne."""

    def cellule(v) -> str:
        classe = ("nb" if isinstance(v, (int, float)) else "serre" if isinstance(v, Html)
                  else "long" if len(str(v)) > 60 else "")  # fmt: skip
        return f'<td class="{classe}">{_e("—" if v in (None, "") else v)}</td>'

    tete = "".join(f"<th>{_e(e)}</th>" for e in entetes)
    corps = "".join(f"<tr>{''.join(map(cellule, l))}</tr>" for l in lignes)
    return (f'<div class="pc-tableau"><table><thead><tr>{tete}</tr></thead>'
            f"<tbody>{corps}</tbody></table></div>")  # fmt: skip


def serre(texte) -> Html:
    """Texte court à ne pas couper (date, lot)."""
    return Html(escape(str(texte)))


def pied(texte: str) -> str:
    return f'<div class="pc-pied">{_e(texte)}</div>'
