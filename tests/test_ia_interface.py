"""Commande controle, script d'évaluation et interface Streamlit."""

import csv
import html
import json
import re
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from ia_integration import (
    config,
    controle,
    evaluer,
    preparation,
    referentiel,
    theme,
    tracabilite,
    verification,
)
from poste import direct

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
    app.button(key="ouvrir_P001").click().run()
    assert not app.exception
    assert [t.label for t in app.tabs] == ["Contrôle", "À vérifier", "Boîtes", "Bilan", "Historique"]


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(preparation, "DOSSIER", tmp_path)
    monkeypatch.setattr(tracabilite.enregistrer, "__defaults__", (tmp_path / "journal.csv",))
    app = AppTest.from_file(str(RACINE / "ia_integration" / "app.py"), default_timeout=60)
    app.run()
    app.button(key="ouvrir_P001").click().run()
    app.toggle(key="expert_voulu").set_value(True).run()
    app.text_input(key="code").set_value("1234")
    app.button(key="valider_code").click().run()
    app.radio(key="choix_source").set_value("Fichiers").run()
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
    assert etat(tmp_path)["lignes"][0]["valide"] == 1 and affiche(app, ">CONFORME<")
    controler(app, lot="A1234")  # mêmes fichiers
    assert affiche(app, "Ces photos ont déjà servi")
    assert etat(tmp_path)["en_attente"] == []
    controler(app, lot="B5678")  # une autre unité : la liste n'en prévoit qu'une
    ligne = etat(tmp_path)["lignes"][0]
    assert (ligne["valide"], ligne["en_trop"]) == (1, 1)
    assert affiche(app, "Unité en trop")
    assert affiche(app, '<small>Unités en trop</small><div class="v grand">1</div>')


def test_interface_acceptation_a_la_main(app, tmp_path):
    controler(app, lot=None)
    id_ = etat(tmp_path)["en_attente"][0]["id"]
    assert affiche(app, ">À VÉRIFIER<") and etat(tmp_path)["lignes"][0]["valide"] == 0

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
    assert "décision opérateur" in lignes[1]["raisons"]


def test_interface_non_conforme_seulement_ecartable(app, tmp_path):
    controler(app, peremption="2020-01")
    id_ = etat(tmp_path)["en_attente"][0]["id"]
    assert affiche(app, ">NON CONFORME<") and app.button(key=f"accepter_{id_}").disabled
    app.text_input(key="operateur").set_value("Ingrid")
    app.text_input(key=f"motif_{id_}").set_value("périmé")
    app.button(key=f"ecarter_{id_}").click().run()
    assert etat(tmp_path)["en_attente"] == [] and etat(tmp_path)["lignes"][0]["valide"] == 0


def test_interface_saisie_d_une_boite(app, tmp_path):
    def champ(debut):
        return next(t for t in app.text_input if t.key.startswith(debut))

    app.button(key="b_ok_0").click().run()
    assert any("obligatoire" in e.value for e in app.error)
    app.text_input(key="personne_boite").set_value("Ingrid")
    champ("b_lot_0").set_value("pa 170")
    champ("b_per_0").set_value("05/2035")
    app.button(key="b_ok_0").click().run()
    assert not app.exception and not app.error and affiche(app, "Boîte saisie")

    controler(app, lot=None, peremption=None)
    assert affiche(app, ">CONFORME<") and "Lot (d'après la boîte)" in html.unescape(ecrans(app))
    assert "saisis d'après la boîte par Ingrid" in ecrans(app)
    with open(tmp_path / "journal.csv", newline="", encoding="utf-8") as f:
        ligne = list(csv.DictReader(f))[-1]
    assert (ligne["lot"], ligne["peremption"]) == ("PA 170", "2035-05")
    assert "d'après la boîte : lot, peremption (saisie par Ingrid le" in ligne["source"]
    assert tracabilite.champs_de_la_boite(ligne["source"]) == {"lot", "peremption"}
    assert tracabilite.champs_de_la_boite("ocr") == set()

    app.button(key="b_non_0").click().run()
    assert etat(tmp_path)["boites"] == [] and champ("b_lot_0").value == ""


def test_chaque_raison_a_sa_phrase():
    source = (RACINE / "ia_integration" / "app.py").read_text(encoding="utf-8")
    doc = (RACINE / "docs" / "format_json.md").read_text(encoding="utf-8")
    codes = re.findall(r"^\| `([A-Z_]+)` \| (?:NON_CONFORME|A_VERIFIER)", doc, re.M)
    assert len(codes) > 15 and [c for c in codes if f'"{c}":' not in source] == []


# --- Présentation PharmaCheck -----------------------------------------------


def ecrans(app):
    return "\n".join(e.value for e in [*app.markdown, *app.caption, *app.code])


def ecrire_direct(phase, decision=None, patient="P001"):
    direct.ecrire(None, patient, phase, decision)


def decision_de(**champs):
    prescription = verification.charger_prescription(PATIENT)
    return verification.verifier(
        LECTURE | champs, prescription, referentiel.charger_referentiel()
    )


@pytest.fixture
def pharmacien(tmp_path, monkeypatch):
    """Application dans son état de départ : mode Pharmacien, source = poste."""
    monkeypatch.setattr(preparation, "DOSSIER", tmp_path)
    monkeypatch.setattr(tracabilite.lire_historique, "__defaults__", (tmp_path / "journal.csv",))
    return AppTest.from_file(str(RACINE / "ia_integration" / "app.py"), default_timeout=60)


def test_vue_d_ensemble_de_tous_les_bacs(pharmacien, tmp_path):
    prescription = verification.charger_prescription(PATIENT)
    p = preparation.Preparation(prescription)
    p.compter(decision_de())
    p.compter(decision_de(lot=None))
    pharmacien.run()
    texte = ecrans(pharmacien)
    assert all(f"Patient {b}" in texte for b in ("P001", "P002", "P003"))
    assert "1/6" in texte and "1 à vérifier" in texte and "À commencer" in texte
    pharmacien.button(key="ouvrir_P003").click().run()
    assert "Patient P003" in ecrans(pharmacien)
    pharmacien.button(key="changer").click().run()
    assert "Tous les bacs" in ecrans(pharmacien)


def test_direct_relit_le_dernier_controle_du_poste(pharmacien):
    pharmacien.run()
    pharmacien.button(key="ouvrir_P001").click().run()
    assert "n'a encore rien envoyé" in html.unescape(ecrans(pharmacien))
    ecrire_direct(direct.ATTENTE, decision_de())
    pharmacien.run()
    assert affiche(pharmacien, ">CONFORME<") and affiche(pharmacien, "A1234")
    # Pendant l'analyse suivante, l'ancien résultat ne doit plus être visible.
    ecrire_direct(direct.ANALYSE, decision_de())
    pharmacien.run()
    assert affiche(pharmacien, "Analyse en cours") and not affiche(pharmacien, ">CONFORME<")
    # Ni celui d'un autre patient.
    ecrire_direct(direct.ATTENTE, decision_de(), patient="P003")
    pharmacien.run()
    assert not affiche(pharmacien, ">CONFORME<")


def test_mode_pharmacien_sans_donnee_technique(pharmacien):
    prescription = verification.charger_prescription(PATIENT)
    d = decision_de(confiance={"globale": 0.4, "lot": 0.41, "peremption": 0.9})
    preparation.Preparation(prescription).compter(d)
    ecrire_direct(direct.ATTENTE, d)
    pharmacien.run()
    pharmacien.button(key="ouvrir_P001").click().run()
    texte = ecrans(pharmacien)
    assert "À VÉRIFIER" in texte
    for interdit in ("0.41", "41%", "Confiance", "Texte OCR brut", "score", "5 mg/mL"):
        assert interdit not in texte, interdit
    assert "Réglages" not in [t.label for t in pharmacien.tabs]
    assert not any(r.key == "choix_source" for r in pharmacien.radio)


def test_mode_expert_protege_et_sans_effet_sur_la_decision(pharmacien):
    d = decision_de(lot=None)
    ecrire_direct(direct.ATTENTE, d)
    pharmacien.run()
    pharmacien.button(key="ouvrir_P001").click().run()
    pharmacien.toggle(key="expert_voulu").set_value(True).run()
    pharmacien.text_input(key="code").set_value("0000")
    pharmacien.button(key="valider_code").click().run()
    assert "Texte OCR brut" not in ecrans(pharmacien)
    assert any("incorrect" in e.value for e in pharmacien.error)
    pharmacien.text_input(key="code").set_value("1234")
    pharmacien.button(key="valider_code").click().run()
    assert "Texte OCR brut" in ecrans(pharmacien) and "VALIUM" in ecrans(pharmacien)
    assert [t.label for t in pharmacien.tabs][-1] == "Réglages"
    assert affiche(pharmacien, ">À VÉRIFIER<")  # même statut dans les deux modes
    assert direct.lire()["decision"] == json.loads(json.dumps(d))
    # Revenir en Pharmacien, puis en Expert : le code est redemandé.
    pharmacien.toggle(key="expert_voulu").set_value(False).run()
    pharmacien.toggle(key="expert_voulu").set_value(True).run()
    assert "Texte OCR brut" not in ecrans(pharmacien)


def test_reglages_enregistres(app):
    app.text_input(key="r_port").set_value("COM5")
    app.text_input(key="r_cameras").set_value("0, 1")
    app.button(key="r_enregistrer").click().run()
    assert not app.exception and not app.error
    assert (config.charger()["port"], config.charger()["cameras"]) == ("COM5", [0, 1])


def test_texte_ocr_echappe():
    assert "<script>" not in theme.tuile("Lot", "<script>x</script>")
    assert "<img" not in theme.tableau(["a"], [["<img src=x>"]])
    assert "\n" not in theme.bandeau("ok", "a\n\nb")


def test_couleurs_seulement_dans_le_theme():
    couleur = re.compile(r"#[0-9A-Fa-f]{6}\b|rgba?\(")
    for fichier in (RACINE / "ia_integration").glob("*.py"):
        if fichier.name != "theme.py":
            assert not couleur.search(fichier.read_text(encoding="utf-8")), fichier.name
    toml = (RACINE / ".streamlit" / "config.toml").read_text(encoding="utf-8")
    for cle, valeur in {"primaryColor": theme.CORAIL, "backgroundColor": theme.BLANC,
                        "secondaryBackgroundColor": theme.CORAIL_PALE,
                        "textColor": theme.TEXTE}.items():  # fmt: skip
        assert f'\n{cle} = "{valeur}"' in toml
    assert theme.CORAIL not in {ton[0] for ton in theme.TONS.values()}
