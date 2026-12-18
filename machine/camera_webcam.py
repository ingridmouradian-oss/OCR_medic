"""Webcam, ou téléphone vu par le PC comme une webcam (DroidCam, Iriun, Camo…).

    python -m machine.camera_webcam --indices 1 2            # dessus et dessous
    python -m machine.camera_webcam --indices 1 --distance   # netteté en direct

Liste des indices : python -m poste.tester_camera --lister
"""

import argparse
import time

import cv2
import numpy as np

from poste.cameras import ouvrir_camera, regler

from .config import CHEMIN, VIDAGE_WEBCAM_S, ConfigInvalide, lire, verifier
from .image import DetecteurStabilite, chercher_distance, controler, enregistrer, mesurer
from .materiel import PhotoRatee

VIDAGE_S = VIDAGE_WEBCAM_S


class CameraWebcam:
    def __init__(self, indice: int, webcam: dict, reglages: dict):
        """`webcam` : section webcam ; `reglages` : section camera (immobilité, qualité)."""
        self.reglages = reglages
        self.capture = ouvrir_camera(indice)
        if not self.capture.isOpened():
            raise PhotoRatee(f"webcam {indice} introuvable")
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


class Webcams:
    """Une caméra par face. L'unité n'est photographiée que si TOUTES les photos sont
    bonnes : sinon un lot ou une date manquerait sans qu'on le sache."""

    def __init__(self, webcam: dict, reglages: dict):
        self.cameras: dict[int, CameraWebcam] = {}
        try:
            for indice in webcam["indices"]:
                self.cameras[indice] = CameraWebcam(indice, webcam, reglages)
        except Exception:
            self.fermer()
            raise

    def photographier(self) -> list[np.ndarray]:
        images = []
        for indice, camera in self.cameras.items():
            try:
                images.append(camera.photographier())
            except PhotoRatee as e:
                raise PhotoRatee(f"caméra {indice} : {e}") from e
        return images

    def fermer(self) -> None:
        for camera in self.cameras.values():
            camera.fermer()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m machine.camera_webcam",
                                description=__doc__.split("\n")[0])
    p.add_argument("--config", default=CHEMIN)
    p.add_argument("--indices", type=int, nargs="+", help="défaut : webcam.indices")
    p.add_argument("--distance", action="store_true", help="affiche la netteté en continu")
    args = p.parse_args(argv)
    try:
        config = lire(args.config)
        if args.indices:
            config["webcam"]["indices"] = args.indices
            verifier(config)
    except ConfigInvalide as e:
        print(f"Configuration : {e}")
        return 2
    if args.distance and len(config["webcam"]["indices"]) > 1:
        print("--distance : une seule caméra à la fois, par exemple --indices 1 --distance")
        return 2
    camera = None
    try:
        camera = Webcams(config["webcam"], config["camera"])
        if args.distance:
            chercher_distance(next(iter(camera.cameras.values())).lire)
        for indice, image in zip(camera.cameras, camera.photographier()):
            nettete, luminosite = mesurer(image)
            print(enregistrer(image, config["camera"]["dossier"], f"_cam{indice}"))
            print(f"  caméra {indice} : {image.shape[1]} x {image.shape[0]}, "
                  f"netteté {nettete:.0f}, luminosité {luminosite:.0f}")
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
