"""Commande controle, script d'évaluation et interface Streamlit."""

import csv
import json
from pathlib import Path

from streamlit.testing.v1 import AppTest

from ia_integration import controle, evaluer

RACINE = Path(__file__).resolve().parent.parent
PATIENT = RACINE / "ia_integration" / "donnees" / "patients" / "P001.json"
LECTURE = {
    "version": "1.0", "images": [], "moteur": "test", "nom": None,
    "dosage": "5 mg/ml", "dosages": [{"valeur": "5 mg/ml", "confiance": 0.9}],
    "dosages_illisibles": [], "lot": "A1234", "peremption": "2099-01",
    "confiance": {"globale": 0.9, "lot": 0.9, "peremption": 0.9},
    "texte_brut": "VALIUM\n5 mg/mL\nLOT A1234\nEXP 01/2099",
}  # fmt: skip


def test_controle_en_ligne_de_commande(tmp_path, capsys):
    fichier = tmp_path / "lecture.json"
    fichier.write_text(json.dumps(LECTURE), encoding="utf-8")
    journal = tmp_path / "journal.csv"
    code = controle.main(["--patient", str(PATIENT), "--lecture", str(fichier),
                          "--journal", str(journal)])  # fmt: skip
    assert code == 0
    sortie = json.loads(capsys.readouterr().out)
    assert sortie["statut"] == "CONFORME"
    assert sortie["medicament"]["nom"] == "VALIUM"
    assert journal.exists()


def test_controle_patient_absent(capsys):
    assert controle.main(["--patient", "absent.json", "--lecture", "x.json"]) == 1
    assert "Erreur" in capsys.readouterr().err


def test_evaluer(tmp_path, capsys):
    (tmp_path / "l.json").write_text(json.dumps(LECTURE), encoding="utf-8")
    with open(tmp_path / "verite.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([
            ["lecture", "patient", "nom", "dosage", "lot", "peremption", "statut"],
            ["l.json", str(PATIENT), "VALIUM", "10 mg/2 ml", "A1234", "2099-01", "CONFORME"],
            ["l.json", str(PATIENT), "VALIUM", "10 mg/2 ml", "B999", "2099-01", "A_VERIFIER"],
        ])  # fmt: skip
    assert evaluer.main([str(tmp_path / "verite.csv"), "--date", "2026-12-15"]) == 0
    sortie = capsys.readouterr().out
    assert "lot faux" in sortie and "statut faux" in sortie
    assert "nom             100 %" in sortie


def test_interface_streamlit():
    app = AppTest.from_file(str(RACINE / "ia_integration" / "app.py"), default_timeout=60)
    app.run()
    assert not app.exception
    assert "P001" in app.sidebar.selectbox[0].options
    assert [t.label for t in app.tabs] == ["Contrôle", "Historique"]
