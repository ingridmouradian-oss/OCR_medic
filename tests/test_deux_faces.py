"""Dessus et dessous d'un même médicament : du texte lu jusqu'à la décision."""

from datetime import date

import pytest

from ia_integration.referentiel import Medicament
from ia_integration.verification import A_VERIFIER, CONFORME, verifier
from vision_ocr.extraction import Ligne, extraire
from vision_ocr.multivues import fusionner, trouver_desaccords

REFERENTIEL = [
    Medicament("1", "DOLIPRANE", "1000 mg", "comprimé"),
    Medicament("2", "DOLIPRANE", "500 mg", "comprimé"),
    Medicament("3", "LASILIX", "40 mg", "comprimé"),
]
LISTE = {"patient_id": "T",
         "medicaments": [{"nom": "Doliprane", "dosage": "1000 mg", "quantite": 1}]}  # fmt: skip
COMPLET = ["DOLIPRANE 1000 mg", "LOT A1234", "EXP 05/2028"]


def vue(textes, confiance=0.9):
    return [Ligne.uniforme(t, confiance) for t in textes]


def decider(*vues):
    champs = extraire(fusion := fusionner(list(vues)))
    return verifier(
        {
            "texte_brut": "\n".join(l.texte for l in fusion),
            "nom": champs.nom, "dosages": champs.dosages,
            "dosages_illisibles": champs.dosages_illisibles,
            "lot": champs.lot, "peremption": champs.peremption,
            "confiance": champs.confiances,
            "desaccords": trouver_desaccords(list(vues), champs),
        },
        LISTE, REFERENTIEL, date(2026, 12, 15),
    )  # fmt: skip


@pytest.mark.parametrize(
    "dessus, dessous",
    [(COMPLET[:1], COMPLET[1:]), (COMPLET, COMPLET), (COMPLET, []), (COMPLET, ["oe", "l:"])],
)
def test_faces_compatibles(dessus, dessous):
    assert decider(vue(dessus), vue(dessous))["statut"] == CONFORME
    assert decider(vue(dessous), vue(dessus))["statut"] == CONFORME


@pytest.mark.parametrize("confiance", [0.9, 0.55, 0.35])
@pytest.mark.parametrize(
    "dessous",
    ["500 mg", "DOLIPRANE 500 mg", "LOT B9876", "LOT A1284", "EXP 05/2026",
     "EXP 11/2025", "LASILIX 40 mg"],
)  # fmt: skip
def test_faces_qui_se_contredisent(dessous, confiance):
    a, b = vue(COMPLET), vue([dessous], confiance)
    assert decider(a, b)["statut"] == A_VERIFIER
    assert decider(b, a)["statut"] == A_VERIFIER


def test_texte_coupe_d_une_ampoule_n_est_pas_un_desaccord():
    vues = [vue(["LOT 4F8"]), vue(["LOT 4F8921"])]
    assert trouver_desaccords(vues, extraire(fusionner(vues))) == []


def test_plusieurs_principes_actifs_sur_deux_vues():
    vues = [vue(["4 mg", "LOT A1234"]), vue(["50 ug", "LOT A1234"])]
    assert trouver_desaccords(vues, extraire(fusionner(vues))) == []


def test_meme_concentration_ecrite_autrement_sur_l_autre_face():
    # Valium : « 10 mg/2 ml » et « 5 mg/ml » sont la même concentration.
    valium = Medicament("4", "VALIUM", "10 mg/2 ml", "solution injectable")
    vues = [vue(["VALIUM", "10 mg/2 ml", "LOT A1234", "EXP 05/2028"]), vue(["5 mg/ml"])]
    champs = extraire(fusion := fusionner(vues))
    desaccords = trouver_desaccords(vues, champs)
    assert desaccords == []
    decision = verifier(
        {
            "texte_brut": "\n".join(l.texte for l in fusion),
            "dosages": champs.dosages, "lot": champs.lot,
            "peremption": champs.peremption, "confiance": champs.confiances,
            "desaccords": desaccords,
        },
        {"patient_id": "T",
         "medicaments": [{"nom": "Valium", "dosage": "10 mg/2 ml", "quantite": 1}]},
        [valium], date(2026, 12, 15),
    )  # fmt: skip
    assert decision["statut"] == CONFORME
