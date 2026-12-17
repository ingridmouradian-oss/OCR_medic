from datetime import date

import pytest

from ia_integration.referentiel import Medicament
from ia_integration.verification import (
    A_VERIFIER,
    CONFORME,
    NON_CONFORME,
    valider_prescription,
    verifier,
)

AUJOURDHUI = date(2026, 12, 15)
REFERENTIEL = [
    Medicament("1", "VALIUM", "10 mg/2 ml", "solution injectable"),
    Medicament("3", "DOLIPRANE", "1000 mg", "comprimé"),
    Medicament("4", "DOLIPRANE", "500 mg", "gélule"),
    Medicament("5", "ACTISOUFRE", "4 mg/50 mg par 10 ml", "suspension buvable"),
    Medicament("9", "SPASFON", None, "solution injectable"),
    Medicament("10", "LASILIX", "40 mg", "comprimé"),
]
PRESCRIPTION = {
    "patient_id": "P001",
    "medicaments": [
        {"nom": "Valium", "dosage": "10 mg/2 ml", "quantite": 1},
        {"nom": "Actisoufre", "dosage": "4 mg/50 mg par 10 ml", "quantite": 1},
        {"nom": "Doliprane", "dosage": "1000 mg", "quantite": 2},
        {"nom": "Spasfon", "dosage": "", "quantite": 1},
    ],
}


def lecture(texte, doses=(), lot="A1234", peremption="2028-05", confiance=0.9,
            illisibles=(), **autres):  # fmt: skip
    doses = [d if isinstance(d, dict) else {"valeur": d, "confiance": confiance}
             for d in doses]  # fmt: skip
    return {
        "texte_brut": texte, "nom": None, "dosages": doses,
        "dosages_illisibles": list(illisibles), "lot": lot, "peremption": peremption,
        "confiance": {"lot": confiance, "peremption": confiance}, **autres,
    }  # fmt: skip


def decision(lec, prescription=PRESCRIPTION):
    return verifier(lec, prescription, REFERENTIEL, AUJOURDHUI)


def codes(d):
    return [r["code"] for r in d["raisons"]]


def test_conforme():
    d = decision(lecture("VALIUM\n5 mg/mL", ["5 mg/ml"]))
    assert d["statut"] == CONFORME, d["raisons"]
    assert d["medicament"]["cis"] == "1"
    assert d["ligne_prescription"]["nom"] == "Valium"


def test_absent_de_la_liste():
    d = decision(lecture("LASILIX 40 mg", ["40 mg"]))
    assert d["statut"] == NON_CONFORME and codes(d) == ["ABSENT_LISTE"]


def test_mauvais_dosage_lu_clairement():
    d = decision(lecture("DOLIPRANE 500 mg", ["500 mg"]))
    assert d["statut"] == NON_CONFORME and "MAUVAIS_DOSAGE" in codes(d)


def test_dose_illisible_a_verifier():
    d = decision(lecture("ACTISOUFRE", ["10 ml"], illisibles=["4Oomg", "50.COmg"]))
    assert d["statut"] == A_VERIFIER and codes(d) == ["DOSAGE_NON_CONFIRME"]


def test_une_seule_des_deux_doses():
    d = decision(lecture("ACTISOUFRE", ["4 mg", "10 ml"], illisibles=["50.00 mi"]))
    assert d["statut"] == A_VERIFIER and codes(d) == ["DOSAGE_NON_CONFIRME"]


def test_deux_doses_lues():
    d = decision(lecture("ACTISOUFRE", ["4 mg", "50 mg", "10 ml"]))
    assert d["statut"] == CONFORME, d["raisons"]


def test_dose_en_trop():
    d = decision(lecture("VALIUM", ["10 mg", "50 mg"]))
    assert d["statut"] == A_VERIFIER and codes(d) == ["DOSAGE_AMBIGU"]


def test_dosage_non_imprime():
    d = decision(lecture("SPASFON solution injectable"))
    assert d["statut"] == A_VERIFIER and codes(d) == ["DOSAGE_NON_VERIFIABLE"]


@pytest.mark.parametrize(
    "peremption, statut, code",
    [
        ("2026-11-01", NON_CONFORME, "PERIME"),
        ("2026-11", NON_CONFORME, "PERIME"),
        ("2026-12", A_VERIFIER, "PEREMPTION_PROCHE"),  # valable jusqu'au 31/12
        ("2027-03-14", A_VERIFIER, "PEREMPTION_PROCHE"),
        ("2027-03-15", CONFORME, None),  # 3 mois pile
        (None, A_VERIFIER, "PEREMPTION_ILLISIBLE"),
    ],
)
def test_peremption(peremption, statut, code):
    d = decision(lecture("VALIUM", ["5 mg/ml"], peremption=peremption))
    assert d["statut"] == statut
    assert codes(d) == ([code] if code else [])


def test_lot_illisible():
    d = decision(lecture("VALIUM", ["5 mg/ml"], lot=None))
    assert d["statut"] == A_VERIFIER and codes(d) == ["LOT_ILLISIBLE"]


def test_confiance_faible():
    d = decision(lecture("VALIUM", ["5 mg/ml"], confiance=0.3))
    assert d["statut"] == A_VERIFIER
    assert set(codes(d)) == {"CONFIANCE_FAIBLE"}


def test_non_identifie():
    d = decision(lecture("xx yy", ["5 mg/ml"]))
    assert d["statut"] == A_VERIFIER and "NON_IDENTIFIE" in codes(d)
    assert "ABSENT_LISTE" not in codes(d)  # pas de certitude sans identification


def test_hors_referentiel_mais_sur_la_liste():
    prescription = {"patient_id": "P9",
                    "medicaments": [{"nom": "Zentarol", "dosage": "500 mg"}]}  # fmt: skip
    d = decision(lecture("ZENTAROL 500 mg", ["500 mg"]), prescription)
    assert codes(d) == ["NON_IDENTIFIE"]
    assert d["ligne_prescription"]["nom"] == "Zentarol"


def test_deux_lignes_meme_medicament():
    prescription = {"patient_id": "P3", "medicaments": [
        {"nom": "Doliprane", "dosage": "1000 mg"},
        {"nom": "Doliprane", "dosage": "500 mg"},
    ]}  # fmt: skip
    d = decision(lecture("DOLIPRANE 500 mg", ["500 mg"]), prescription)
    assert d["statut"] == CONFORME
    assert d["ligne_prescription"]["dosage"] == "500 mg"


def test_dose_lue_seulement_par_ia():
    doses = [{"valeur": "5 mg/ml", "confiance": 0.9, "source": "ia"}]
    d = decision(lecture("VALIUM", doses, sources={"lot": "ocr", "peremption": "ocr"}))
    assert d["statut"] == A_VERIFIER and codes(d) == ["LECTURE_IA_SEULE"]


def test_ia_seule_ne_prouve_pas_un_mauvais_dosage():
    doses = [{"valeur": "500 mg", "confiance": 0.9, "source": "ia"}]
    d = decision(lecture("DOLIPRANE", doses, sources={}))
    assert d["statut"] == A_VERIFIER and "MAUVAIS_DOSAGE" not in codes(d)


def test_lot_lu_par_ia_ou_en_desaccord():
    d = decision(lecture("VALIUM", ["5 mg/ml"], sources={"lot": "ia"}))
    assert codes(d) == ["LECTURE_IA_SEULE"]
    d = decision(lecture("VALIUM", ["5 mg/ml"], sources={"peremption": "desaccord"}))
    assert codes(d) == ["DESACCORD_OCR_IA"]


def test_comprime_au_lieu_de_l_injectable():
    """« 10 mg » lu confirme la quantité de 10 mg/2 ml, mais c'est un comprimé."""
    referentiel = REFERENTIEL + [Medicament("2", "VALIUM", "10 mg", "comprimé sécable")]
    lec = lecture("VALIUM 10 mg comprimé sécable", ["10 mg"])
    d = verifier(lec, PRESCRIPTION, referentiel, AUJOURDHUI)
    assert d["statut"] == A_VERIFIER
    assert {"PRESENTATION_DIFFERENTE", "PRESENTATION_INDETERMINEE"} & set(codes(d))


def test_presentation_indeterminee():
    referentiel = REFERENTIEL + [Medicament("11", "VALIUM", "1 POUR CENT", "gouttes")]
    d = verifier(lecture("VALIUMS"), PRESCRIPTION, referentiel, AUJOURDHUI)
    assert d["medicament"]["nom"] == "VALIUM" and d["medicament"]["cis"] is None
    assert "PRESENTATION_INDETERMINEE" in codes(d)


@pytest.mark.parametrize(
    "prescription",
    [{}, {"patient_id": "P"}, {"patient_id": "P", "medicaments": []},
     {"patient_id": "P", "medicaments": [{"dosage": "1 mg"}]}],
)  # fmt: skip
def test_prescription_invalide(prescription):
    with pytest.raises(ValueError):
        valider_prescription(prescription)


# --- Lot et péremption saisis d'après la boîte -------------------------------

BOITE = {"nom": "Valium", "dosage": "10 mg/2 ml", "lot": "PA 170", "peremption": "2028-05",
         "saisi_par": "Ingrid", "saisi_le": "2026-12-15T09:00:00+01:00"}  # fmt: skip


def avec_boite(lec, **champs):
    return verifier(lec, PRESCRIPTION, REFERENTIEL, AUJOURDHUI, boites=[BOITE | champs])


def test_unite_sans_lot_ni_date_conforme_avec_la_boite():
    lue = lecture("VALIUM\n5 mg/mL", ["5 mg/ml"], lot=None, peremption=None)
    assert decision(lue)["statut"] == A_VERIFIER
    d = avec_boite(lue)
    assert d["statut"] == CONFORME, d["raisons"]
    assert (d["lecture"]["lot"], d["lecture"]["peremption"]) == ("PA 170", "2028-05")
    assert d["lecture"]["sources"] == {"lot": "boite", "peremption": "boite"}
    assert d["boite"]["saisi_par"] == "Ingrid" and d["source"] == "ocr"
    assert lue["lot"] is None and "sources" not in lue  # la lecture d'origine est intacte


def test_valeur_lue_prioritaire_et_identique():
    d = avec_boite(lecture("VALIUM\n5 mg/mL", ["5 mg/ml"], lot="PA170", peremption=None))
    assert d["statut"] == CONFORME
    assert d["lecture"]["lot"] == "PA170" and d["lecture"]["sources"] == {"peremption": "boite"}


@pytest.mark.parametrize("lus", [{"lot": "B999", "peremption": None},
                                 {"lot": None, "peremption": "2029-01"}])  # fmt: skip
def test_unite_d_une_autre_boite(lus):
    d = avec_boite(lecture("VALIUM\n5 mg/mL", ["5 mg/ml"], **lus))
    assert d["statut"] == A_VERIFIER and "BOITE_DIFFERENTE" in codes(d)
    assert {c: d["lecture"][c] for c in lus} == lus  # rien n'est repris de la boîte


def test_dates_de_la_boite_controlees():
    lue = lecture("VALIUM\n5 mg/mL", ["5 mg/ml"], lot=None, peremption=None)
    d = avec_boite(lue, peremption="2026-11")
    assert d["statut"] == NON_CONFORME and codes(d) == ["PERIME"]
    assert codes(avec_boite(lue, peremption="2027-01")) == ["PEREMPTION_PROCHE"]


@pytest.mark.parametrize("texte, doses", [
    ("VALIUM", []),  # dosage non lu
    ("VALIUM\n50 mg", ["50 mg"]),  # autre dosage
    ("LASILIX\n40 mg", ["40 mg"]),  # absent de la liste
    ("DOLIPRANE\n1000 mg", ["1000 mg"]),  # autre ligne, sans boîte
    ("QWXZ\n5 mg/mL", ["5 mg/ml"]),  # non identifié
])  # fmt: skip
def test_boite_inutilisee_si_l_unite_n_est_pas_sure(texte, doses):
    d = avec_boite(lecture(texte, doses, lot=None, peremption=None))
    assert d["statut"] != CONFORME and d["boite"] is None
    assert d["lecture"]["lot"] is None and "LOT_ILLISIBLE" in codes(d)


def test_photos_en_desaccord_jamais_tranchees_par_la_boite():
    d = avec_boite(lecture("VALIUM\n5 mg/mL", ["5 mg/ml"], lot=None,
                           desaccords=[{"champ": "lot", "valeurs": ["A1", "B2"]}]))  # fmt: skip
    assert d["lecture"]["lot"] is None
    assert {"DESACCORD_VUES", "LOT_ILLISIBLE"} <= set(codes(d))
