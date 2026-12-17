"""Immobilité, qualité et enregistrement des photos, quelle que soit la caméra."""

from datetime import datetime
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from .materiel import PhotoRatee


class DetecteurStabilite:
    """Vrai après `images` images de suite sans mouvement (différence d'images)."""

    def __init__(self, images: int, seuil_pixel: float, part_max: float):
        self.images, self.seuil_pixel, self.part_max = images, seuil_pixel, part_max
        self._avant: np.ndarray | None = None
        self._suite = 0

    def ajouter(self, image: np.ndarray) -> bool:
        gris = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        gris = cv2.GaussianBlur(gris, (5, 5), 0)  # le bruit du capteur n'est pas un mouvement
        if self._avant is not None:
            mobiles = np.mean(cv2.absdiff(gris, self._avant) > self.seuil_pixel)
            self._suite = self._suite + 1 if mobiles <= self.part_max else 0
        self._avant = gris
        return self._suite >= self.images


def mesurer(image: np.ndarray) -> tuple[float, float]:
    """(netteté, luminosité) au centre de l'image, là où se trouve l'objet."""
    h, l = image.shape[:2]
    centre = image[h // 4:h - h // 4, l // 4:l - l // 4]
    gris = centre if centre.ndim == 2 else cv2.cvtColor(centre, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gris, cv2.CV_64F).var()), float(gris.mean())


def controler(image: np.ndarray, reglages: dict) -> None:
    nettete, luminosite = mesurer(image)
    if luminosite < reglages["luminosite_min"]:
        raise PhotoRatee(f"image trop sombre ({luminosite:.0f})")
    if luminosite > reglages["luminosite_max"]:
        raise PhotoRatee(f"image trop claire ({luminosite:.0f})")
    if nettete < reglages["nettete_min"]:
        raise PhotoRatee(f"image floue (netteté {nettete:.0f})")


def enregistrer(image: np.ndarray, dossier: str | Path, suffixe: str = "") -> str:
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / f"{datetime.now():%Y%m%d_%H%M%S_%f}{suffixe}.jpg"
    ok, octets = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 95])
    if not ok:
        raise PhotoRatee("image non enregistrable")
    chemin.write_bytes(octets.tobytes())  # cv2.imwrite échoue sur les accents sous Windows
    return str(chemin)


def chercher_distance(capturer: Callable[[], np.ndarray]) -> None:
    """Affiche la netteté jusqu'à Ctrl+C, pendant qu'on déplace l'objet."""
    print("Éloigner et rapprocher l'objet par petits pas. Garder la distance où la netteté "
          "est la plus haute. Ctrl+C pour finir.")
    meilleure = 0.0
    while True:
        nettete, luminosite = mesurer(capturer())
        meilleure = max(meilleure, nettete)
        print(f"netteté {nettete:7.0f}   meilleure {meilleure:7.0f}   luminosité {luminosite:3.0f}")
