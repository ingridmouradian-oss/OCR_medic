from ia_integration.correspondance import identifier
from ia_integration.referentiel import Medicament

REFERENTIEL = [
    Medicament("1", "VALIUM", "10 mg/2 ml", "solution injectable"),
    Medicament("2", "VALIUM", "10 mg", "comprimé sécable"),
    Medicament("3", "DOLIPRANE", "1000 mg", "comprimé"),
    Medicament("4", "DOLIPRANE", "500 mg", "gélule"),
    Medicament("5", "ACTISOUFRE", "4 mg/50 mg par 10 ml", "suspension buvable"),
    Medicament("6", "ZENTAROL", "500 mg", "comprimé"),
    Medicament("7", "ZENTAROX", "500 mg", "comprimé"),
    Medicament("8", "SPASFON LYOC", "80 mg", "lyophilisat"),
]


def lecture(texte, *doses, illisibles=()):
    return {
        "texte_brut": texte,
        "dosages": [{"valeur": d, "confiance": 0.9} for d in doses],
        "dosages_illisibles": list(illisibles),
    }


def test_valium_injectable_par_la_concentration():
    r = identifier(lecture("VALIUM\nDiazépam\n5 mg/mL", "5 mg/ml"), REFERENTIEL)
    assert r["identifie"] and r["candidat"]["cis"] == "1"
    assert len(r["meilleurs"]) == 2  # les deux Valium


def test_nom_bruite():
    r = identifier(lecture("VALIUMS\n[Diazépam"), REFERENTIEL)
    assert r["identifie"] and r["candidat"]["nom"] == "VALIUM"


def test_le_dosage_departage():
    r = identifier(lecture("DOLIPRANE 500 mg", "500 mg"), REFERENTIEL)
    assert r["candidat"]["cis"] == "4"
    r = identifier(lecture("DOLIPRANE 1000 mg", "1000 mg"), REFERENTIEL)
    assert r["candidat"]["cis"] == "3"


def test_nom_compose():
    r = identifier(lecture("SPASFON LYOC 80 mg", "80 mg"), REFERENTIEL)
    assert r["candidat"]["nom"] == "SPASFON LYOC"


def test_texte_illisible_non_identifie():
    r = identifier(lecture("oe\nlg\nee\nmg\n2mLen amp"), REFERENTIEL)
    assert not r["identifie"] and r["candidat"] is None
    assert r["raison"]


def test_deux_noms_trop_proches():
    r = identifier(lecture("ZENTARO 500 mg", "500 mg"), REFERENTIEL)
    assert not r["identifie"]
    assert "hésitation" in r["raison"]


def test_trois_meilleurs_au_plus():
    r = identifier(lecture("VALIUM DOLIPRANE ACTISOUFRE"), REFERENTIEL)
    assert len(r["meilleurs"]) == 3


def test_vide():
    assert not identifier(lecture(""), REFERENTIEL)["identifie"]
    assert not identifier(lecture("VALIUM"), [])["identifie"]


GENERIQUES = [
    Medicament("10", "ROSUVASTATINE SANDOZ", "5 mg", "comprimé pelliculé"),
    Medicament("11", "ROSUVASTATINE SANDOZ", "10 mg", "comprimé pelliculé"),
    Medicament("12", "ROSUVASTATINE EG", "5 mg", "comprimé pelliculé"),
    Medicament("13", "ROSUVASTATINE BGR", "5 mg", "comprimé pelliculé"),
]


def test_nom_coupe_sur_deux_lignes_et_laboratoire_bruite():
    # Lecture réelle d'une plaquette : le laboratoire est sur la 2e ligne.
    r = identifier(lecture("Rosuvastatine\nSandoreS 5 mg", "5 mg"), GENERIQUES)
    assert r["identifie"] and r["candidat"]["cis"] == "10"


def test_laboratoire_illisible_reste_une_hesitation():
    r = identifier(lecture("Rosuvastatine\nxx 5 mg", "5 mg"), GENERIQUES)
    assert not r["identifie"] and "hésitation" in r["raison"]
