"""Commande controle, script d'évaluation et interface Streamlit."""

import csv
import json
import re
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from ia_integration import controle, evaluer, preparation, tracabilite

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


def test_interface_streamlit(tmp_path, monkeypatch):
    monkeypatch.setattr(preparation, "DOSSIER", tmp_path)
    app = AppTest.from_file(str(RACINE / "ia_integration" / "app.py"), default_timeout=60)
    app.run()
    assert not app.exception
    assert "P001" in app.sidebar.selectbox[0].options
    assert [t.label for t in app.tabs] == ["Contrôle", "À vérifier", "Bilan", "Historique"]


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(preparation, "DOSSIER", tmp_path)
    monkeypatch.setattr(tracabilite.enregistrer, "__defaults__", (tmp_path / "journal.csv",))
    app = AppTest.from_file(str(RACINE / "ia_integration" / "app.py"), default_timeout=60)
    app.run()
    app.sidebar.selectbox[0].select("P001")
    app.radio(key="source").set_value("Fichiers").run()
    return app


def controler(app, **champs):
    contenu = json.dumps(LECTURE | champs).encode()
    depot = next(f for f in app.file_uploader if f.label == "Lecture JSON")
    depot.upload("lecture.json", contenu, "application/json").run()
    app.button(key="lancer").click().run()
    assert not app.exception


def etat(tmp_path):
    return json.loads((tmp_path / "P001.json").read_text(encoding="utf-8"))


def affiche(app, texte):
    return any(texte in m.value for m in app.markdown)


def test_interface_compte_une_seule_fois_les_memes_photos(app, tmp_path):
    controler(app, lot="A1234")
    assert etat(tmp_path)["lignes"][0]["valide"] == 1 and affiche(app, "✅ CONFORME")
    controler(app, lot="A1234")  # mêmes fichiers
    assert affiche(app, "Ces photos ont déjà servi")
    assert etat(tmp_path)["en_attente"] == []
    controler(app, lot="B5678")  # une autre unité : la liste n'en prévoit qu'une
    ligne = etat(tmp_path)["lignes"][0]
    assert (ligne["valide"], ligne["en_trop"]) == (1, 1)
    assert affiche(app, "Unité en trop")
    assert any(s.value == "Unités en trop (1)" for s in app.subheader)


def test_interface_acceptation_a_la_main(app, tmp_path):
    controler(app, lot=None)
    id_ = etat(tmp_path)["en_attente"][0]["id"]
    assert affiche(app, "⚠️ À VÉRIFIER") and etat(tmp_path)["lignes"][0]["valide"] == 0

    app.button(key=f"accepter_{id_}").click().run()  # sans nom ni motif
    assert any("obligatoires" in e.value for e in app.error)

    app.text_input(key="operateur").set_value("Ingrid")
    app.text_input(key=f"lot_{id_}").set_value("A1234")
    app.text_input(key=f"motif_{id_}").set_value("lot lu à l'oeil")
    app.button(key=f"accepter_{id_}").click().run()
    assert not app.exception and not app.error
    assert etat(tmp_path)["en_attente"] == [] and etat(tmp_path)["lignes"][0]["valide"] == 1
    with open(tmp_path / "journal.csv", newline="", encoding="utf-8") as f:
        lignes = list(csv.DictReader(f))
    assert [l["statut"] for l in lignes] == ["A_VERIFIER", "ACCEPTE_A_LA_MAIN"]
    assert lignes[1]["lot"] == "A1234" and "Ingrid" in lignes[1]["raisons"]


def test_interface_non_conforme_seulement_ecartable(app, tmp_path):
    controler(app, peremption="2020-01")
    id_ = etat(tmp_path)["en_attente"][0]["id"]
    assert affiche(app, "⛔ NON CONFORME") and app.button(key=f"accepter_{id_}").disabled
    app.text_input(key="operateur").set_value("Ingrid")
    app.text_input(key=f"motif_{id_}").set_value("périmé")
    app.button(key=f"ecarter_{id_}").click().run()
    assert etat(tmp_path)["en_attente"] == [] and etat(tmp_path)["lignes"][0]["valide"] == 0


def test_chaque_raison_a_sa_phrase():
    source = (RACINE / "ia_integration" / "app.py").read_text(encoding="utf-8")
    doc = (RACINE / "docs" / "format_json.md").read_text(encoding="utf-8")
    codes = re.findall(r"^\| `([A-Z_]+)` \| (?:NON_CONFORME|A_VERIFIER)", doc, re.M)
    assert len(codes) > 15 and [c for c in codes if f'"{c}":' not in source] == []
