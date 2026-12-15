"""Tests du pipeline avec un faux moteur OCR (rapides, sans modèle à charger)."""

import json

import cv2
import numpy as np

from vision_ocr import pipeline
from vision_ocr.evaluer import comparer
from vision_ocr.ocr import Lecture, regrouper_lignes


class FauxMoteur:
    """Renvoie à chaque appel la réponse suivante."""

    def __init__(self, *reponses):
        self.reponses = list(reponses)
        self.appels = 0

    def lire(self, image):
        self.appels += 1
        return self.reponses.pop(0)


def lectures(*textes):
    return [Lecture(t, 0.9, (0, 50 * i, 200, 30)) for i, t in enumerate(textes)]


def test_regrouper_lignes():
    mots = [
        Lecture("A1234", 0.9, (80, 12, 60, 20)),
        Lecture("LOT", 0.9, (10, 10, 50, 20)),
        Lecture("EXP", 0.9, (10, 60, 50, 20)),
    ]
    textes = [[r.texte for r in ligne] for ligne in regrouper_lignes(mots)]
    assert textes == [["LOT", "A1234"], ["EXP"]]


def test_orientation_choisie_sur_image_reduite_puis_lue_une_fois():
    image = np.zeros((1000, 2000, 3), np.uint8)
    # Image réduite : 0° illisible, 180° nette (arrêt), puis lecture en grand.
    net = lectures("ZENTAROL 500 mg", "LOT A1234", "EXP 05/2027", "Comprimé pelliculé")
    moteur = FauxMoteur(lectures("xx"), net, net)
    tailles = []
    lire = moteur.lire
    moteur.lire = lambda img: tailles.append(max(img.shape[:2])) or lire(img)
    lignes, quart = pipeline.lire_orientee(moteur, image)
    assert quart == 2 and moteur.appels == 3
    assert tailles == [800, 800, 2000]
    assert lignes[0].texte == "ZENTAROL 500 mg"


def test_orientation_la_plus_nette_si_aucune_n_est_sure():
    image = np.zeros((10, 20, 3), np.uint8)
    moteur = FauxMoteur(
        lectures("xx"), lectures("xx"), lectures("ZENTAROL 500 mg"), lectures("yy"),
        lectures("ZENTAROL 500 mg"),
    )  # fmt: skip
    lignes, quart = pipeline.lire_orientee(moteur, image)
    assert quart == 1 and moteur.appels == 5
    assert lignes[0].texte == "ZENTAROL 500 mg"


def test_repli_en_pleine_taille_si_image_reduite_illisible():
    moteur = FauxMoteur(
        *[lectures("xx")] * 4, lectures("xx"), lectures("LOT A1234", "EXP 05/2027")
    )
    lignes, quart = pipeline.lire_orientee(moteur, np.zeros((10, 20, 3), np.uint8))
    assert quart == 2 and moteur.appels == 6
    assert lignes[0].texte == "LOT A1234"


def test_commande_complete(tmp_path, monkeypatch, capsys):
    images = []
    for i in range(2):
        images.append(str(tmp_path / f"vue{i}.png"))
        cv2.imwrite(images[-1], np.full((50, 80, 3), 128, np.uint8))
    vue1 = lectures("ZENTAROL 500 mg", "LOT A12", "EXP 05/2027", "Comprimé pelliculé")
    vue2 = lectures("ZENTAROL 500 mg", "LOT A1234", "EXP 05/2027", "Comprimé pelliculé")
    # Par vue : orientation sur image réduite (nette du premier coup), puis lecture.
    moteur = FauxMoteur(vue1, vue1, vue2, vue2)
    monkeypatch.setattr(pipeline, "creer_moteur", lambda nom: moteur)
    assert pipeline.main(images) == 0
    r = json.loads(capsys.readouterr().out)
    assert list(r) == [
        "version", "images", "moteur", "nom", "dosage", "dosages",
        "dosages_illisibles", "lot", "peremption", "desaccords", "confiance", "texte_brut",
    ]  # fmt: skip
    assert (r["nom"], r["dosage"], r["lot"], r["peremption"]) == (
        "ZENTAROL", "500 mg", "A1234", "2027-05",
    )  # fmt: skip
    assert r["images"] == images and r["version"] == "1.1" and r["desaccords"] == []


def test_image_absente(monkeypatch, capsys):
    monkeypatch.setattr(pipeline, "creer_moteur", lambda nom: FauxMoteur())
    assert pipeline.main(["absente.jpg"]) == 1
    assert "introuvable" in capsys.readouterr().err


def test_comparer():
    assert comparer("dosage", "500 mg", "500mg") == "ok"
    assert comparer("peremption", "05/2027", "05-27") == "ok"
    assert comparer("nom", "ZENTAROL", "Zentarol") == "ok"
    assert comparer("lot", None, "") == "ok"
    assert comparer("lot", None, "A1") == "manquant"
    assert comparer("lot", "A2", "A1") == "faux"
    assert comparer("lot", "A2", "") == "faux"
