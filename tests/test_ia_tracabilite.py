import csv

from ia_integration.tracabilite import COLONNES, enregistrer, lire_historique


def decision(statut="CONFORME", nom_lu="VALIUM"):
    return {
        "horodatage": "2026-12-15T10:00:00+01:00", "patient_id": "P001",
        "statut": statut,
        "raisons": [{"code": "LOT_ILLISIBLE", "gravite": "A_VERIFIER", "message": "x"}],
        "medicament": {"cis": "67959261", "nom": "VALIUM", "dosage": "10 mg/2 ml",
                       "score": 0.95},
        "ligne_prescription": {"nom": "Valium", "dosage": "10 mg/2 ml", "quantite": 1},
        "source": "ocr",
        "lecture": {"nom": nom_lu, "dosages": [{"valeur": "5 mg/ml", "confiance": 0.9}],
                    "lot": None, "peremption": "2027-02", "confiance": {"globale": 0.5},
                    "moteur": "easyocr", "images": ["a.jpg", "b.jpg"]},
    }  # fmt: skip


def test_ajout_et_relecture(tmp_path):
    journal = tmp_path / "sous" / "journal.csv"
    enregistrer(decision(), journal)
    enregistrer(decision("A_VERIFIER"), journal)
    lignes = lire_historique(journal)
    assert [l["statut"] for l in lignes] == ["CONFORME", "A_VERIFIER"]
    assert list(lignes[0]) == COLONNES
    assert lignes[0]["images"] == "a.jpg;b.jpg"
    assert lignes[0]["cis"] == "67959261"
    assert lignes[0]["raisons"] == "LOT_ILLISIBLE: x"
    with open(journal, encoding="utf-8") as f:
        assert sum(1 for l in csv.reader(f) if l[0] == "horodatage") == 1


def test_formule_neutralisee(tmp_path):
    journal = tmp_path / "journal.csv"
    enregistrer(decision(nom_lu="=HYPERLINK(\"x\")"), journal)
    assert lire_historique(journal)[0]["nom_lu"].startswith("'=")


def test_decision_non_identifiee(tmp_path):
    d = decision()
    d["medicament"], d["ligne_prescription"] = None, None
    enregistrer(d, tmp_path / "j.csv")
    assert lire_historique(tmp_path / "j.csv")[0]["cis"] == ""


def test_journal_absent(tmp_path):
    assert lire_historique(tmp_path / "absent.csv") == []
