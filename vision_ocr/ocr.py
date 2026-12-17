"""Interface commune aux moteurs OCR.

Chaque moteur reçoit une image BGR et renvoie une liste de `Lecture`.
Pour ajouter un moteur : hériter de `MoteurOCR` et l'ajouter à `MOTEURS`.
Les bibliothèques sont importées à la création du moteur, pour ne charger que
celle qui sert.
"""

import shutil
from abc import ABC, abstractmethod
from dataclasses import dataclass

import cv2
import numpy as np


class MoteurIndisponible(RuntimeError):
    """Le moteur ou son programme système n'est pas installé."""


@dataclass
class Lecture:
    texte: str
    confiance: float  # 0 à 1
    boite: tuple[int, int, int, int]  # x, y, largeur, hauteur


class MoteurOCR(ABC):
    nom: str

    @abstractmethod
    def lire(self, image: np.ndarray) -> list[Lecture]: ...


def _boite(points) -> tuple[int, int, int, int]:
    return tuple(int(v) for v in cv2.boundingRect(np.array(points, np.float32)))


class MoteurEasyOCR(MoteurOCR):
    nom = "easyocr"

    def __init__(self):
        try:
            import easyocr
            import torch
        except ImportError as e:
            raise MoteurIndisponible("EasyOCR absent : pip install easyocr") from e
        self._lecteur = easyocr.Reader(
            ["fr", "en"], gpu=torch.cuda.is_available(), verbose=False
        )

    def lire(self, image):
        return [
            Lecture(texte.strip(), float(confiance), _boite(points))
            for points, texte, confiance in self._lecteur.readtext(image)
            if texte.strip()
        ]


class MoteurTesseract(MoteurOCR):
    nom = "tesseract"

    def __init__(self, psm: int = 11):
        # psm 11 : texte épars, sans mise en page supposée.
        try:
            import pytesseract
        except ImportError as e:
            raise MoteurIndisponible(
                "pytesseract absent : pip install pytesseract"
            ) from e
        if not shutil.which("tesseract"):
            raise MoteurIndisponible(
                "Programme tesseract absent : "
                "sudo apt install tesseract-ocr tesseract-ocr-fra"
            )
        langues = set(pytesseract.get_languages()) & {"fra", "eng"}
        if not langues:
            raise MoteurIndisponible(
                "Aucune langue Tesseract : sudo apt install tesseract-ocr-fra"
            )
        self._tess = pytesseract
        self._langues = "+".join(sorted(langues, reverse=True))
        self._config = f"--psm {psm}"

    def lire(self, image):
        d = self._tess.image_to_data(
            cv2.cvtColor(image, cv2.COLOR_BGR2RGB),
            lang=self._langues,
            config=self._config,
            output_type=self._tess.Output.DICT,
        )
        return [
            Lecture(
                d["text"][i].strip(),
                float(d["conf"][i]) / 100,
                (d["left"][i], d["top"][i], d["width"][i], d["height"][i]),
            )
            for i in range(len(d["text"]))
            if d["text"][i].strip() and float(d["conf"][i]) >= 0
        ]


class MoteurPaddleOCR(MoteurOCR):
    """Optionnel (API PaddleOCR 3.x) : voir requirements-paddle.txt."""

    nom = "paddleocr"

    def __init__(self):
        try:
            from paddleocr import PaddleOCR
        except ImportError as e:
            raise MoteurIndisponible(
                "PaddleOCR absent : pip install -r requirements-paddle.txt"
            ) from e
        # Le redressement est déjà fait par pretraitement.py.
        try:
            self._lecteur = PaddleOCR(
                lang="fr",
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
            )
        except Exception as e:  # PaddleX lève Exception si le téléchargement échoue
            raise MoteurIndisponible(f"PaddleOCR ne démarre pas : {e}") from e

    def lire(self, image):
        lectures = []
        for page in self._lecteur.predict(image):
            for texte, confiance, points in zip(
                page["rec_texts"], page["rec_scores"], page["rec_polys"]
            ):
                if texte.strip():
                    lectures.append(
                        Lecture(texte.strip(), float(confiance), _boite(points))
                    )
        return lectures


MOTEURS = {m.nom: m for m in (MoteurEasyOCR, MoteurTesseract, MoteurPaddleOCR)}


_MOTEURS_CHARGES: dict[str, MoteurOCR] = {}


def creer_moteur(nom: str) -> MoteurOCR:
    """Renvoie le moteur demandé, chargé une seule fois par processus
    (EasyOCR met plusieurs secondes à charger ses modèles)."""
    if nom not in MOTEURS:
        raise ValueError(f"Moteur inconnu : {nom}. Choix : {', '.join(MOTEURS)}")
    if nom not in _MOTEURS_CHARGES:
        _MOTEURS_CHARGES[nom] = MOTEURS[nom]()
    return _MOTEURS_CHARGES[nom]


def regrouper_lignes(lectures: list[Lecture]) -> list[list[Lecture]]:
    """Réunit les lectures alignées horizontalement, de haut en bas.

    Les moteurs découpent différemment (mot, groupe de mots) : cette étape rend
    leurs sorties comparables.
    """
    lignes: list[list[Lecture]] = []
    for lecture in sorted(lectures, key=lambda r: r.boite[1] + r.boite[3] / 2):
        y, h = lecture.boite[1], lecture.boite[3]
        for ligne in reversed(lignes):
            y2, h2 = ligne[-1].boite[1], ligne[-1].boite[3]
            commun = min(y + h, y2 + h2) - max(y, y2)
            if commun > 0.5 * min(h, h2) and max(h, h2) < 2.5 * min(h, h2):
                ligne.append(lecture)
                break
        else:
            lignes.append([lecture])
    return [sorted(ligne, key=lambda r: r.boite[0]) for ligne in lignes]


def qualite(lectures: list[Lecture]) -> float:
    """Quantité de texte lu avec assurance ; sert à comparer des orientations."""
    return sum(
        r.confiance * sum(c.isalnum() for c in r.texte)
        for r in lectures
        if r.confiance > 0.4
    )
