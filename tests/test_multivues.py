from vision_ocr.extraction import Ligne, extraire
from vision_ocr.multivues import fusionner


def fusion(*vues):
    """Chaque vue est une liste de (texte, confiance)."""
    return [
        l.texte for l in fusionner([[Ligne.uniforme(t, c) for t, c in v] for v in vues])
    ]


def test_texte_coupe_entre_trois_vues():
    assert fusion(
        [("SERAVINE 1", 0.9)], [("AVINE 10 mg", 0.9)], [(" 10 mg/ml", 0.9)]
    ) == ["SERAVINE 10 mg/ml"]


def test_ordre_inverse():
    assert fusion([("T 4F8921", 0.9)], [("LOT 4F8", 0.9)]) == ["LOT 4F8921"]


def test_vote_par_confiance():
    assert fusion([("LOT A1234", 0.9)], [("LOT A1Z34", 0.4)]) == ["LOT A1234"]
    assert fusion([("LOT A1Z34", 0.4)], [("LOT A1234", 0.9)]) == ["LOT A1234"]


def test_majorite_contre_un():
    vues = [[("LOT 23B456", 0.8)], [("LOT 238456", 0.9)], [("LOT 23B456", 0.8)]]
    assert fusion(*vues) == ["LOT 23B456"]


def test_desaccord_sans_majorite_donne_un_refus():
    lignes = fusionner(
        [[Ligne.uniforme("LOT 23B456", 0.9)], [Ligne.uniforme("LOT 238456", 0.9)]]
    )
    assert lignes[0].texte == "LOT 23?456"
    assert extraire(lignes).lot is None


def test_bruit_au_bord():
    assert fusion([("SERAVINEI", 0.99)], [("RAVINE 10 mg", 0.96)]) == [
        "SERAVINE 10 mg"
    ]


def test_bruit_aux_deux_bords():
    assert fusion(
        [("SERAVINEI", 0.99)], [("RAVINE 10 mg", 0.96)], [("[10 mg/ml", 0.55)]
    ) == ["SERAVINE 10 mg/ml"]


def test_lignes_sans_rapport_restent_separees():
    assert fusion([("LOT A1234", 1), ("EXP 05/2027", 1)], [("ZENTAROL", 1)]) == [
        "LOT A1234",
        "EXP 05/2027",
        "ZENTAROL",
    ]


def test_caractere_manquant():
    vues = [[("LOT A1234", 0.9)], [("LOT A134", 0.9)], [("LOT A1234", 0.9)]]
    assert fusion(*vues) == ["LOT A1234"]


def test_vues_vides():
    assert fusion([], []) == []


def test_mot_de_confiance_nulle():
    lignes = fusionner([[Ligne.uniforme("LOT A1234", 0.0)]])
    assert extraire(lignes).lot is None
