"""Retrouve dans le référentiel le médicament lu sur les photos.

Score d'un médicament du référentiel =
0,75 x score du nom + 0,2 x score du dosage + 0,05 x score de la forme.

- Nom : meilleure ressemblance (rapidfuzz) entre son nom et les groupes de mots
  du texte OCR (et le nom proposé par vision_ocr).
- Dosage : 1 si toutes ses doses sont lues et rien d'autre, moins s'il reste
  des doses lues inexpliquées, 0,5 si on ne peut pas savoir, 0 si une autre dose
  est lue clairement.
- Forme : 1 si la forme (« solution injectable »...) est lue dans le texte. Ce
  petit poids sert surtout à départager les présentations d'un même nom.

Quand le nom n'est pas assez ressemblant, ou que deux noms différents sont trop
proches, la réponse est « non identifié » : on ne devine pas.
"""

import re
from dataclasses import asdict, dataclass

import numpy as np
from rapidfuzz import fuzz, process

from vision_ocr.extraction import sans_accents

from .extraction import comparer_doses, doses_lues, lire_doses
from .referentiel import Medicament

SEUIL_NOM = 0.85  # ressemblance minimale du nom (0 à 1)
ECART_NOMS = 0.05  # écart minimal entre deux noms différents
SEUIL_DOSE_CLAIRE = 0.5  # confiance OCR au-dessus de laquelle une dose compte
POIDS_NOM, POIDS_DOSAGE, POIDS_FORME = 0.75, 0.2, 0.05
SEUIL_FORME = 90  # ressemblance minimale (sur 100) de la forme lue
NOMBRE_CANDIDATS = 3


def normaliser_nom(texte: str) -> str:
    texte = sans_accents(texte).upper()
    return " ".join(re.findall(r"[A-Z0-9]+", texte))


def groupes_de_mots(lecture: dict, taille_max: int = 4) -> list[str]:
    """Suites de 1 à taille_max mots consécutifs de chaque ligne OCR."""
    groupes = set()
    lignes = (lecture.get("texte_brut") or "").splitlines()
    if lecture.get("nom"):
        lignes.append(lecture["nom"])
    for ligne in lignes:
        mots = normaliser_nom(ligne).split()
        for i in range(len(mots)):
            for n in range(1, taille_max + 1):
                if i + n <= len(mots):
                    groupes.add(" ".join(mots[i : i + n]))
    return [g for g in groupes if len(g) >= 3]


def score_dosage(medicament: Medicament, lecture: dict) -> float:
    attendues = lire_doses(medicament.dosage)
    if not attendues:
        return 0.5
    lues = doses_lues(lecture)
    c = comparer_doses(attendues, lues, lecture.get("dosages_illisibles"))
    claires = [d for d, conf in c.inexpliquees if conf >= SEUIL_DOSE_CLAIRE]
    if c.manquantes and claires and not c.illisibles:
        return 0.0  # une autre dose est lue clairement
    if c.manquantes:
        return 0.5
    return 1.0 - 0.25 * bool(c.inexpliquees)


def score_forme(medicament: Medicament, texte: str) -> float:
    forme = normaliser_nom(medicament.forme or "")
    if len(forme) < 5:
        return 0.0
    return float(fuzz.partial_ratio(forme, texte) >= SEUIL_FORME)


@dataclass
class Candidat:
    cis: str
    nom: str
    dosage: str | None
    forme: str
    score_nom: float
    score_dosage: float
    score_forme: float
    score: float


def identifier(lecture: dict, referentiel: list[Medicament]) -> dict:
    """Renvoie {identifie, candidat, score, meilleurs, raison}."""
    groupes = groupes_de_mots(lecture)
    noms = sorted({normaliser_nom(m.nom) for m in referentiel if m.nom})
    if not groupes or not noms:
        return _non_identifie([], "aucun texte lisible pour le nom")

    # Ressemblance de chaque nom du référentiel avec le meilleur groupe de mots.
    scores = process.cdist(groupes, noms, scorer=fuzz.ratio, workers=-1)
    score_par_nom = {n: float(s) / 100 for n, s in zip(noms, np.max(scores, axis=0))}

    texte = normaliser_nom(lecture.get("texte_brut") or "")
    meilleurs_noms = sorted(score_par_nom.values(), reverse=True)
    seuil_bas = max(meilleurs_noms[0] - 0.15, 0.5)
    candidats = []
    for m in referentiel:
        s_nom = score_par_nom.get(normaliser_nom(m.nom), 0.0)
        if s_nom < seuil_bas:
            continue
        s_dos = score_dosage(m, lecture)
        s_forme = score_forme(m, texte)
        score = POIDS_NOM * s_nom + POIDS_DOSAGE * s_dos + POIDS_FORME * s_forme
        candidats.append(
            Candidat(m.cis, m.nom, m.dosage, m.forme, round(s_nom, 3),
                     s_dos, s_forme, round(score, 3))
        )  # fmt: skip
    candidats.sort(key=lambda c: c.score, reverse=True)
    meilleurs = candidats[:NOMBRE_CANDIDATS]
    if not meilleurs:
        return _non_identifie([], "aucun nom ressemblant")

    premier = meilleurs[0]
    if premier.score_nom < SEUIL_NOM:
        return _non_identifie(meilleurs, "nom trop éloigné du référentiel")
    for autre in candidats[1:]:
        if (
            normaliser_nom(autre.nom) != normaliser_nom(premier.nom)
            and premier.score_nom - autre.score_nom < ECART_NOMS
        ):
            return _non_identifie(
                meilleurs, f"hésitation entre {premier.nom} et {autre.nom}"
            )
    # Plusieurs présentations du même nom à égalité (comprimé, injectable,
    # gouttes...) : le nom est sûr, la présentation ne l'est pas. On ne choisit
    # pas au hasard : cis, dosage et forme restent vides.
    ex_aequo = {
        (c.dosage, c.forme)
        for c in candidats
        if normaliser_nom(c.nom) == normaliser_nom(premier.nom) and c.score == premier.score
    }
    candidat, raison = asdict(premier), None
    if len(ex_aequo) > 1:
        candidat.update(cis=None, dosage=None, forme=None)
        raison = f"présentation indéterminée ({len(ex_aequo)} possibles)"
    return {
        "identifie": True,
        "candidat": candidat,
        "score": premier.score,
        "meilleurs": [asdict(c) for c in meilleurs],
        "raison": raison,
    }


def _non_identifie(meilleurs: list[Candidat], raison: str) -> dict:
    return {
        "identifie": False,
        "candidat": None,
        "score": meilleurs[0].score if meilleurs else 0.0,
        "meilleurs": [asdict(c) for c in meilleurs],
        "raison": raison,
    }
