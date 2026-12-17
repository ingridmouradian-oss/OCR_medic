"""Webcam, ou téléphone vu par le PC comme une webcam (DroidCam, Iriun, Camo…).

    python -m machine.camera_webcam --indice 1              # une photo
    python -m machine.camera_webcam --indice 1 --distance   # netteté en direct

Liste des indices : python -m poste.tester_camera --lister
"""

import argparse
import time

import cv2
import numpy as np

from poste.cameras import ouvrir_camera, regler

from .config import CHEMIN, ConfigInvalide, lire
from .image import DetecteurStabilite, chercher_distance, controler, enregistrer, mesurer
from .materiel import PhotoRatee

VIDAGE_S = 0.5


class CameraWebcam:
    def __init__(self, webcam: dict, reglages: dict):
        """`webcam` : section webcam ; `reglages` : section camera (immobilité, qualité)."""
        self.reglages = reglages
        self.capture = ouvrir_camera(webcam["indice"])
        if not self.capture.isOpened():
            raise PhotoRatee(f"webcam {webcam['indice']} introuvable")
        regler(self.capture, webcam["largeur"], webcam["hauteur"],
               exposition=webcam["exposition"])

    def lire(self) -> np.ndarray:
        ok, image = self.capture.read()
        if not ok or image is None:
            raise PhotoRatee("image non lue : webcam débranchée ?")
        return image

    def photographier(self) -> np.ndarray:
        r = self.reglages
        # Une webcam garde des images en mémoire : les jeter, elles montrent l'objet
        # précédent.
        fin = time.monotonic() + VIDAGE_S
        premiere, vivante = self.lire(), False
        while time.monotonic() < fin:
            vivante = not np.array_equal(self.lire(), premiere) or vivante
        detecteur = DetecteurStabilite(r["images_stables"], r["seuil_pixel"], r["part_mobile_max"])
        fin = time.monotonic() + r["attente_stable_s"]
        while time.monotonic() < fin:
            image = self.lire()
            vivante = vivante or not np.array_equal(image, premiere)
            if detecteur.ajouter(cv2.resize(image, (320, 240), interpolation=cv2.INTER_AREA)) and vivante:
                controler(image, r)
                return image
        if not vivante:
            # Une vraie caméra a toujours un peu de bruit. Des images toutes identiques
            # viennent d'une application bloquée : elles montreraient l'objet précédent.
            raise PhotoRatee("image figée : téléphone verrouillé ou application arrêtée ?")
        raise PhotoRatee("l'image bouge encore")

    def fermer(self) -> None:
        self.capture.release()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m machine.camera_webcam",
                                description=__doc__.split("\n")[0])
    p.add_argument("--config", default=CHEMIN)
    p.add_argument("--indice", type=int, help="défaut : webcam.indice")
    p.add_argument("--distance", action="store_true", help="affiche la netteté en continu")
    args = p.parse_args(argv)
    try:
        config = lire(args.config)
    except ConfigInvalide as e:
        print(f"Configuration : {e}")
        return 2
    if args.indice is not None:
        config["webcam"]["indice"] = args.indice
    camera = None
    try:
        camera = CameraWebcam(config["webcam"], config["camera"])
        if args.distance:
            chercher_distance(camera.lire)
        image = camera.photographier()
        nettete, luminosite = mesurer(image)
        print(enregistrer(image, config["camera"]["dossier"]))
        print(f"{image.shape[1]} x {image.shape[0]}, netteté {nettete:.0f}, "
              f"luminosité {luminosite:.0f}")
    except KeyboardInterrupt:
        pass
    except PhotoRatee as e:
        print(f"Photo ratée : {e}")
        return 1
    finally:
        if camera is not None:
            camera.fermer()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
