"""Génère des images synthétiques de médicaments FICTIFS dans data/exemples/.

Ces images servent à vérifier que le code fonctionne, pas à mesurer ses
performances : de vraies photos sont bien plus difficiles à lire.

Usage : python -m vision_ocr.generer_exemples
"""

import csv
from pathlib import Path

import cv2
import numpy as np

DOSSIER = Path(__file__).resolve().parent.parent / "data" / "exemples"
FOND = (70, 50, 40)
POLICE = cv2.FONT_HERSHEY_SIMPLEX


def _texte(image, texte, x, y, echelle, couleur=(40, 30, 30), epaisseur=2):
    cv2.putText(image, texte, (x, y), POLICE, echelle, couleur, epaisseur, cv2.LINE_AA)


def _poser(objet, masque, angle, taille=(1000, 700)):
    """Pose l'objet, tourné, sur un fond uni."""
    h, l = objet.shape[:2]
    m = cv2.getRotationMatrix2D((l / 2, h / 2), angle, 1)
    m[0, 2] += taille[0] / 2 - l / 2
    m[1, 2] += taille[1] / 2 - h / 2
    fond = np.full((taille[1], taille[0], 3), FOND, np.uint8)
    alpha = cv2.warpAffine(masque, m, taille)[..., None] / 255
    return (cv2.warpAffine(objet, m, taille) * alpha + fond * (1 - alpha)).astype(
        np.uint8
    )


def _bruiter(image, graine, ecart=5):
    bruit = np.random.default_rng(graine).normal(0, ecart, image.shape)
    flou = cv2.GaussianBlur(image, (3, 3), 0)
    return np.clip(flou + bruit, 0, 255).astype(np.uint8)


def plaquette(nom, dosage, lot, exp, angle=0, reflet=False, graine=0):
    objet = np.full((330, 760, 3), (205, 200, 198), np.uint8)
    _texte(objet, nom, 40, 90, 1.9, epaisseur=4)
    _texte(objet, dosage, 40, 170, 1.5, epaisseur=3)
    _texte(objet, lot, 40, 250, 1.1)
    _texte(objet, exp, 40, 300, 1.1)
    if reflet:
        cv2.ellipse(objet, (620, 190), (45, 28), 20, 0, 360, (255, 255, 255), -1)
    masque = np.full(objet.shape[:2], 255, np.uint8)
    return _bruiter(_poser(objet, masque, angle), graine)


def ampoule(lignes, centre_deg, rayon=150, longueur=620, graine=0):
    """Vue d'un cylindre vertical dont le texte s'enroule autour de l'axe.

    L'étiquette est projetée sur le cylindre : x = R.sin(angle). Chaque vue ne
    montre donc qu'une partie du texte, comprimée sur les bords.
    """
    ech = 1.3  # pixels d'étiquette par pixel d'arc
    largeur = int(2 * np.pi * rayon * ech)
    etiquette = np.full((int(longueur * ech), largeur, 3), (225, 228, 225), np.uint8)
    for i, texte in enumerate(lignes):
        (lt, _), _ = cv2.getTextSize(texte, POLICE, 2.6, 6)
        _texte(etiquette, texte, (largeur - lt) // 2, 230 + 170 * i, 2.6, epaisseur=6)
    x = (np.arange(2 * rayon) - rayon + 0.5) / rayon
    angles = np.arcsin(x) + np.radians(centre_deg)
    cx = (largeur / 2 + angles * rayon * ech).astype(np.float32)
    cy = (np.arange(longueur) * ech).astype(np.float32)
    vue = cv2.remap(etiquette, *np.meshgrid(cx, cy), cv2.INTER_AREA)
    ombre = 0.55 + 0.45 * np.sqrt(1 - x**2)
    vue = (vue * ombre[None, :, None]).astype(np.uint8)
    masque = np.full(vue.shape[:2], 255, np.uint8)
    return _bruiter(_poser(vue, masque, 0, (800, 800)), graine, 3)


def main():
    DOSSIER.mkdir(parents=True, exist_ok=True)
    verite = []

    def ajouter(images, nom, dosage, lot, peremption):
        for fichier, image in images.items():
            cv2.imwrite(str(DOSSIER / fichier), image, [cv2.IMWRITE_JPEG_QUALITY, 88])
        verite.append([";".join(images), nom, dosage, lot, peremption])

    ajouter(
        {"plaquette_droite.jpg": plaquette(
            "ZENTAROL", "500 mg", "LOT A1234", "EXP 05/2027")},
        "Zentarol", "500 mg", "A1234", "05/2027",
    )  # fmt: skip
    ajouter(
        {"plaquette_inclinee.jpg": plaquette(
            "MIROVANE", "20 mg", "Lot: 23B456", "PER 11-28", angle=17, graine=1)},
        "Mirovane", "20 mg", "23B456", "11/2028",
    )  # fmt: skip
    ajouter(
        {"plaquette_reflet.jpg": plaquette(
            "DOLUXINE", "1 g", "LOT 88K21", "FAB 03/2025 EXP 03/2028",
            angle=-8, reflet=True, graine=2)},
        "Doluxine", "1 g", "88K21", "03/2028",
    )  # fmt: skip
    ajouter(
        {"plaquette_retournee.jpg": plaquette(
            "ZENTAROL", "250 mg", "LOT C7782", "EXP 09/2026", angle=180, graine=3)},
        "Zentarol", "250 mg", "C7782", "09/2026",
    )  # fmt: skip
    lignes = ["SERAVINE 10 mg/ml", "LOT 4F8921", "EXP 02/2028"]
    ajouter(
        {f"ampoule_vue{i}.jpg": ampoule(lignes, a, graine=10 + i)
         for i, a in enumerate((-60, 0, 60), 1)},
        "Seravine", "10 mg/ml", "4F8921", "02/2028",
    )  # fmt: skip

    with open(DOSSIER / "verite_terrain.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(
            [["image", "nom", "dosage", "lot", "peremption"], *verite]
        )
    (DOSSIER / "noms.txt").write_text(
        "Zentarol\nMirovane\nDoluxine\nSeravine\n", encoding="utf-8"
    )
    print(f"Exemples écrits dans {DOSSIER}")


if __name__ == "__main__":
    main()
