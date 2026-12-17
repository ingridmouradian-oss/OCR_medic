"""Extraction à partir de textes OCR bruités, dont des lectures réelles."""

from datetime import date

import pytest

from ia_integration.extraction import (
    Dose,
    meme_dosage,
    ajouter_mois,
    comparer_doses,
    correspond,
    extraire_texte,
    fin_de_validite,
    lire_doses,
)


def valeurs(resultat):
    return [d["valeur"] for d in resultat["dosages"]]


# (texte OCR, doses lues, lot, péremption ISO)
CAS_BRUITES = [
    # Lectures réelles d'EasyOCR et de Tesseract sur les photos du projet
    ("VALIUM\nDiazépam\n10mg 2 Neikor AiNnbk\n5 mg/mL\n2mlen amp ;ule\n"
     "solution inje table\nEXP\n02 2027 H",
     ["10 mg", "5 mg/ml"], None, "2027-02"),
    ("VALIUMS\n[Diaæépam\n10m9 2mL an4\n{rainumpoule\nsucon injcctable\nEXP\n02 2027 R",
     ["2 ml"], None, "2027-02"),
    ("ACTISOUFRE\nMonosulfure de sodium nonahydraté 4Oomg\n"
     "Saccharomyces cerevisiae (levure) 50.COmg\npour 10.00 mL\n"
     "Lot: PA 170 EXP: 01/11/26\nLab. GRIMBERG SA FRANCE",
     ["10 ml"], "PA 170", "2026-11-01"),
    ("Monosulfure de sodium nonahydraté®’4.00mg IDE =\n"
     "Saccharomyces cerevisiae (levure) 50.00 mi\n10.00 mL.\n"
     "Lot: PA 170 EXP: 01/11/26\nLEE IMBERG SA FRANCE",
     ["4 mg", "10 ml"], "PA 170", "2026-11-01"),
    # Textes bruités typiques
    ("DOLIPRANE 1000 mg\nL0T: 4F8921\nEXP. O5/2O27", ["1000 mg"], "4F8921", "2027-05"),
    ("MORPHINE 10 mg/mL\nLot 23B456\nPER 11-28", ["10 mg/ml"], "23B456", "2028-11"),
    ("LASILIX 20 mg/2 ml\nL. 88123\nEXP JUIL. 2027", ["20 mg/2 ml"], "88123", "2027-07"),
    ("CHLORURE DE SODIUM 0,9 %\nLOT N° K77821\nUTILISER AVANT 2027-09",
     ["0,9 %"], "K77821", "2027-09"),
    ("LOVENOX 4000 UI\nBATCH: X12-345\nEXP: 31/03/2027", ["4000 UI"], "X12-345", "2027-03-31"),
    ("XANAX 0,25 mg\nLOT EXP\nA1234 05/2027", ["0,25 mg"], "A1234", "2027-05"),
    ("FAB 03/2025 EXP 03/2028\nLOT 88K21\nDOLUXINE 1 g", ["1 g"], "88K21", "2028-03"),
    ("ZENTAROL 500mg\nLOT A1234\nLOT A1234\nLOT A1Z34\nEXP 052027",
     ["500 mg"], "A1234", "2027-05"),
    ("AUGMENTIN 1 g/125 mg\nlot: 7Q2211\nEXP MAI 2027", ["1 g/125 mg"], "7Q2211", "2027-05"),
    ("LEVOTHYROX 50 µg\nLot 56789\nEXP 05/27", ["50 µg"], "56789", "2027-05"),
    # Cas où il faut refuser plutôt que deviner
    ("ELIQUIS 5O0 mg\nLOT A1?34\nEXP 0?/2027", [], None, None),
    ("TAHOR l0 mg\nLOT EXP 05/2027", [], None, "2027-05"),
    ("SPASFON 80 mg\nEXP 05/2027\nEXP 08/2027", ["80 mg"], None, None),
    ("ATARAX 25 mg\nFAB 05/2024", ["25 mg"], None, None),
]


@pytest.mark.parametrize("texte, doses, lot, peremption", CAS_BRUITES)
def test_textes_bruites(texte, doses, lot, peremption):
    r = extraire_texte(texte)
    assert valeurs(r) == doses
    assert r["lot"] == lot
    assert r["peremption"] == peremption


def test_illisibles_signales():
    r = extraire_texte(CAS_BRUITES[2][0])
    assert r["dosages_illisibles"] == ["4Oomg", "50.COmg"]
    assert r["dosage"] is None


# --- Doses ------------------------------------------------------------------


@pytest.mark.parametrize(
    "texte, attendu",
    [
        ("10 mg/2 ml", ["10 mg/2 ml"]),
        ("10 mg/mL", ["10 mg/1 ml"]),
        ("4 mg/50 mg par 10 ml", ["4 mg/10 ml", "50 mg/10 ml"]),
        ("1 g/125 mg", ["1000 mg", "125 mg"]),
        ("50 microgrammes", ["0,05 mg"]),
        ("4 000 UI (40 mg)/0,4 ml", ["4000 UI/0,4 ml"]),
        ("10 000 UI anti-Xa/0,5 ml", ["10000 UI/0,5 ml"]),
        ("100 unités internationales/ml", ["100 UI/1 ml"]),
        ("1 POUR CENT", ["1 %"]),
        ("pour 10.00 mL", ["10 ml"]),
        ("", []),
        (None, []),
    ],
)
def test_lire_doses(texte, attendu):
    assert [str(d) for d in lire_doses(texte)] == attendu


@pytest.mark.parametrize(
    "attendue, lue, resultat",
    [
        ("10 mg/2 ml", "5 mg/ml", True),  # même concentration
        ("10 mg/2 ml", "10 mg", True),  # même quantité
        ("10 mg/2 ml", "10 mg/2 ml", True),
        ("10 mg/2 ml", "5 mg", False),
        ("1 g", "1000 mg", True),
        ("500 mg", "50 mg", False),
        ("500 mg", "250 mg", False),
        ("50 µg", "0,05 mg", True),
        ("100 UI/1 ml", "100 mg/1 ml", False),  # unités différentes
    ],
)
def test_correspond_exactement(attendue, lue, resultat):
    assert correspond(lire_doses(attendue)[0], lire_doses(lue)[0]) is resultat


def test_comparer_doses_actisoufre():
    attendues = lire_doses("4 mg/50 mg par 10 ml")
    lues = [(lire_doses("4 mg")[0], 0.9), (lire_doses("10 ml")[0], 0.9)]
    c = comparer_doses(attendues, lues, ["50.00 mi"])
    assert [str(d) for d in c.trouvees] == ["4 mg/10 ml"]
    assert [str(d) for d in c.manquantes] == ["50 mg/10 ml"]
    assert c.inexpliquees == []  # le volume de 10 ml est attendu
    assert not c.confirmee


def test_comparer_doses_confirmee():
    attendues = lire_doses("10 mg/2 ml")
    c = comparer_doses(attendues, [(Dose(5, "mg", 1), 0.9), (Dose(2, "ml"), 0.8)])
    assert c.confirmee


@pytest.mark.parametrize(
    "a, b, resultat",
    [
        ("10 mg/2 ml", "5 mg/ml", True),
        ("10 mg/2 ml", "10 mg", False),  # injectable != comprimé
        ("4 mg/50 mg par 10 ml", "4 mg/10 ml + 50 mg/10 ml", True),
        ("1 g", "1000 mg", True),
        ("500 mg", "1000 mg", False),
        (None, None, False),
    ],
)
def test_meme_dosage(a, b, resultat):
    assert meme_dosage(a, b) is resultat


# --- Péremption -------------------------------------------------------------


@pytest.mark.parametrize(
    "iso, fin",
    [
        ("2027-02", date(2027, 2, 28)),  # valable jusqu'à la fin du mois
        ("2028-02", date(2028, 2, 29)),
        ("2026-11-01", date(2026, 11, 1)),
        ("2027-13", None),
        ("2027-02-30", None),
        (None, None),
        ("05/2027", None),  # le format attendu est ISO
    ],
)
def test_fin_de_validite(iso, fin):
    assert fin_de_validite(iso) == fin


def test_ajouter_mois():
    assert ajouter_mois(date(2026, 11, 30), 3) == date(2027, 2, 28)
    assert ajouter_mois(date(2026, 12, 15), 3) == date(2027, 3, 15)
