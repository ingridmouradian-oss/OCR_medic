import pytest

from vision_ocr.extraction import Ligne, extraire


def champs(*textes, noms=None):
    return extraire([Ligne.uniforme(t) for t in textes], noms)


@pytest.mark.parametrize(
    "texte, attendu",
    [
        ("EXP 05/2027", "2027-05"),
        ("EXP: 05-27", "2027-05"),
        ("PER 05.2027", "2027-05"),
        ("PER. 5/27", "2027-05"),
        ("EXP 2027-05", "2027-05"),
        ("EXP MAI 2027", "2027-05"),
        ("EXP JUIL. 2027", "2027-07"),
        ("EXP 052027", "2027-05"),
        ("EXP 31/05/2027", "2027-05-31"),
        ("EXP: 01/11/26", "2026-11-01"),  # JJ/MM/AA
        ("EXP O5/2O27", "2027-05"),  # O lu à la place de 0
        ("EXP\n05 2027", "2027-05"),
        ("FAB 05/2024 EXP 05/2027", "2027-05"),
        ("EXP 05/2027 FAB 05/2024", "2027-05"),
        ("LOT EXP\nA1234 05/2027", "2027-05"),
        ("A1234 05/2027", "2027-05"),  # sans étiquette
        ("A1234 12 26", None),  # trop ambigu sans étiquette
        ("EXP 13/2027", None),
        ("EXP 05/202?", None),
        ("EXP 0?/2027", None),
        ("FAB 05/2024", None),
        ("EXP ??? FAB 05/2024", None),
        ("EXP 05/2027\nEXP 08/2027", None),  # contradiction
        # Étiquette EXP abîmée, date collée (plaquettes réelles)
        ("EX8.092025", "2025-09"),
        ("EX8 092025", "2025-09"),
        ("EXR: 09/2025", "2025-09"),
        ("ÈXP 092025", "2025-09"),
        ("EXP.092025", "2025-09"),
        ("EXP; 09 2025", "2025-09"),
        ("EXP 132025", None),
        ("EXP 0920255", None),
        ("EXP 09202?", None),
        ("EX8 ??? 05/2027", None),  # étiquette sans date lisible juste après
        ("EX8092025", None),  # 8 de l'étiquette ou de la date ?
        ("6XP810 2023", None),
        ("EXg 102823", None),
        ("102028", None),  # six chiffres sans étiquette : peut-être un code
        ("LOT 102028", None),
        ("FAB 092024", None),
    ],
)
def test_peremption(texte, attendu):
    assert champs(*texte.split("\n")).peremption == attendu


@pytest.mark.parametrize(
    "texte, attendu",
    [
        ("LOT A1234", "A1234"),
        ("Lot: 23B456", "23B456"),
        ("L. 88123", "88123"),
        ("L0T:A1234", "A1234"),
        ("LOT N° A1234", "A1234"),
        ("Lot: PA 170 EXP: 01/11/26", "PA 170"),
        ("LOT A 05/2027", None),
        ("LOT\nA1234", "A1234"),
        ("LOT A1234 EXP 05/2027", "A1234"),
        ("LOT EXP\nA1234 05/2027", "A1234"),
        ("LOT EXP 05/2027", None),
        ("LOT 500 mg", None),
        ("LOTION DOUCE", None),
        ("LOT A1?34", None),
        ("LOT A1234\nLOT B9999", None),
        ("LOT A1234\nLOT A1234\nLOT A1Z34", "A1234"),  # plaquette répétée
        # Étiquette LOT abîmée (plaquettes réelles)
        ('"OT; NM2573', "NM2573"),
        ("fOT: NM2573", "NM2573"),
        ("1OT NM2573", "NM2573"),
        ("L0T; NM2573", "NM2573"),
        ('"OT; NM2573\nEX8.092025', "NM2573"),
        ("LoT +86846\n6XP810 2023", None),  # « LU6846 » mal lu
        ("OT NM2573", None),  # « OT » sans ponctuation : fin d'un autre mot ?
        ("MOT: NM2573", None),
        ("OT; N25", None),  # trop court, sans doute tronqué
        ("OT; 092025", None),
        ("OT; NM25?3", None),
        ("LOT EX8 092025", None),  # EXP mal lu, pas un lot
        ("LOT EXP092025", None),
        ("LOT\n6XP810 2023", None),
        # Lot sans étiquette, juste après la date
        ("02 2027 F30123", "F30123"),
        ("EXP\n02 2027 F30123", "F30123"),
        ("EXP 02/2027 23B456", "23B456"),
        ("02 2027 R", None),  # Valium réel : lot tronqué
        ("02 2027 F30", None),
        ("02 2027 F30 123", None),
        ("02 2027 F30?23", None),
        ("02 2027 230123", None),  # que des chiffres : lot ou autre code ?
        ("02 2027\nF30123", None),  # pas sur la même ligne
        ("02 2027 F30123 BTE30", None),
        ("02 2027 CIS66047164", None),
        ("02 2027 EX8123", None),
        ("02 2027 10MG500", None),
        ("12 26 F30123", None),  # date elle-même ambiguë
        ("FAB 02/2024 F30123\nEXP 02/2027", None),
        ("LOT ???\n02 2027 F30123", None),  # étiquette LOT illisible ailleurs
        ("02 2027 F30123\n02 2027 F30128", None),
        ("LOT A1234\n02 2027 F30123", "A1234"),
    ],
)
def test_lot(texte, attendu):
    assert champs(*texte.split("\n")).lot == attendu


@pytest.mark.parametrize(
    "texte, attendu",
    [
        ("500 mg", "500 mg"),
        ("500mg", "500 mg"),
        ("0.9 %", "0,9 %"),
        ("1 000 mg", "1000 mg"),
        ("10 mg/ml", "10 mg/ml"),
        ("10 mg / 2 ml", "10 mg/2 ml"),
        ("1 g/125 mg", "1 g/125 mg"),
        ("500 mq", "500 mg"),
        ("500 m8", "500 mg"),
        ("4.00mg", "4 mg"),
        ("0,50 ml", "0,5 ml"),
        ("4Oomg", None),  # « 4.00 » mal lu : surtout pas 400 mg
        ("5O0 mg", None),
        ("10 mg\n2 ml", "10 mg"),
        ("l0 mg", None),  # « 10 » mal lu : ne pas lire « 0 » ni « 10 »
        ("05 mg", None),  # virgule sans doute perdue
        ("5? mg", None),
        ("?0 mg", None),
        ("250 mg\n50 mg", None),
        # Deux principes actifs, dont un mal lu : ne pas renvoyer l'autre seul
        ("sodium 4.00mg\nlevure 50.00 mi\npour 10.00 mL", None),
        ("sodium 4Oomg\nlevure 50.COmg\npour 10.00 mL", None),
        ("500 mg\n5 ml", "500 mg"),
    ],
)
def test_dosage(texte, attendu):
    assert champs(*texte.split("\n")).dosage == attendu


def test_nom_avec_liste():
    noms = ["Zentarol", "Mirovane"]
    assert champs("ZENTAR0L 500 mg", noms=noms).nom == "Zentarol"
    assert champs("ZENTAROI 500 mg", noms=noms).nom == "Zentarol"
    assert champs("AUTRECHOSE", noms=noms).nom is None


def test_nom_trop_proche_de_deux_medicaments():
    assert champs("ZENTAROI", noms=["Zentarol", "Zentarox"]).nom is None


def test_nom_plus_long_prefere_s_il_est_lu():
    noms = ["Aspirina", "Aspirina C", "Zentarol"]
    assert champs("ASPIRINA C", "20 compresse", noms=noms).nom == "Aspirina C"
    assert champs("ASPIRINA 500 mg", noms=noms).nom == "Aspirina"
    # « C » lu ailleurs, pas juste après le nom : on garde le nom court.
    assert champs("ASPIRINA", "VITAMINA C", noms=noms).nom == "Aspirina"


def test_nom_sans_liste():
    r = champs("COMPRIME", "ZENTAROL 500 mg", "LOT A1234")
    assert r.nom == "ZENTAROL"
    assert r.confiances["nom"] < 1


def test_dosages_multiples():
    r = champs("Monosulfure de sodium 4.00mg", "levure 50.00mg", "pour 10.00 ml")
    assert r.dosage is None  # deux principes actifs : pas de dosage unique
    assert [d["valeur"] for d in r.dosages] == ["4 mg", "50 mg", "10 ml"]
    assert r.dosages_illisibles == []


def test_dosages_illisibles_signales():
    r = champs("sodium 4Oomg", "levure 50.COmg", "pour 10.00 mL", "LOT A1")
    assert [d["valeur"] for d in r.dosages] == ["10 ml"]
    assert r.dosages_illisibles == ["4Oomg", "50.COmg"]


def test_dosages_sans_doublon():
    r = extraire([Ligne.uniforme("500 mg", 0.6), Ligne.uniforme("500 mg", 0.9)])
    assert r.dosages == [{"valeur": "500 mg", "confiance": 0.9}]


def test_vide():
    r = extraire([])
    assert (r.nom, r.dosage, r.lot, r.peremption) == (None,) * 4


def test_lot_sans_etiquette_est_moins_sur():
    c = champs("02 2027 F30123")
    assert c.peremption == "2027-02" and c.confiances["lot"] == 0.6
    assert champs("LOT F30123").confiances["lot"] == 1.0


def test_plaquette_reelle():
    c = champs("ordonnance", "respecteke", '"OT; NM2573', "EX8.092025")
    assert (c.lot, c.peremption) == ("NM2573", "2025-09")
