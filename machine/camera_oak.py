"""Caméra OAK-D Lite (DepthAI v3) : photo nette d'un objet arrêté.

    python -m machine.camera_oak                  # une photo avec les réglages
    python -m machine.camera_oak --distance       # netteté en direct, pour régler la hauteur
    python -m machine.camera_oak --mise-au-point  # version autofocus seulement
    python -m machine.camera_oak --comparer       # plusieurs expositions, à comparer

Deux flux sortent du même capteur : un petit (320 x 240), lu en continu pour savoir
si l'image a cessé de bouger, et la pleine résolution, qui reste dans la caméra et
n'est envoyée au PC que pour une seule image, à la demande.
"""

import argparse
import time

import numpy as np

from .config import CHEMIN, ConfigInvalide, lire
from .image import DetecteurStabilite, chercher_distance, controler, enregistrer, mesurer
from .materiel import PhotoRatee

PETIT = (320, 240)

# Tourne dans la caméra. Lit toutes les images, pour n'en garder aucune en attente :
# une file pleine ressortirait plus tard une photo de l'objet précédent. (C'est le cas
# du nœud Gate, qui ne vide pas son entrée quand il est fermé.)
SCRIPT = """
while True:
    image = node.inputs["image"].get()
    if node.inputs["demande"].tryGet() is not None:
        node.io["photo"].send(node.inputs["image"].get())
"""


def regler(dai, controle, reglages: dict) -> None:
    """Inscrit tous les réglages manuels dans un message CameraControl."""
    controle.setManualExposure(reglages["exposition_us"], reglages["iso"])
    if reglages["mise_au_point"] is not None:
        controle.setAutoFocusMode(dai.CameraControl.AutoFocusMode.OFF)
        controle.setManualFocus(reglages["mise_au_point"])
    if reglages["balance_blancs_k"] is not None:
        controle.setManualWhiteBalance(reglages["balance_blancs_k"])
    controle.setSharpness(reglages["nettete"])
    controle.setLumaDenoise(reglages["debruitage"])
    controle.setChromaDenoise(reglages["debruitage"])


def construire(dai, pipeline, reglages: dict) -> dict:
    """Crée les nœuds et renvoie les files d'échange."""
    camera = pipeline.create(dai.node.Camera).build(
        dai.CameraBoardSocket.CAM_A, sensorFps=reglages["images_par_s"])
    regler(dai, camera.initialControl, reglages)
    nv12 = dai.ImgFrame.Type.NV12
    petit = camera.requestOutput(PETIT, nv12)
    grand = camera.requestOutput((reglages["largeur"], reglages["hauteur"]), nv12)
    script = pipeline.create(dai.node.Script)
    script.setScript(SCRIPT)
    grand.link(script.inputs["image"])
    script.inputs["image"].setBlocking(False)  # ne retient pas le petit flux
    script.inputs["image"].setMaxSize(1)
    return {
        "petit": petit.createOutputQueue(maxSize=1, blocking=False),
        "grand": script.outputs["photo"].createOutputQueue(maxSize=1, blocking=False),
        "demande": script.inputs["demande"].createInputQueue(),
        "controle": camera.inputControl.createInputQueue(),
    }


class CameraOak:
    def __init__(self, reglages: dict):
        import depthai as dai

        self.dai = dai
        self.reglages = reglages
        self._depuis = dai.Clock.now()  # une image plus ancienne est refusée
        self.pipeline = dai.Pipeline()  # échoue ici si aucune caméra n'est branchée
        try:
            self.files = construire(dai, self.pipeline, reglages)
            self.pipeline.start()
            self._lire("petit", 10)  # la première image confirme que le flux marche
        except Exception:
            self.fermer()
            raise

    def _lire(self, file: str, delai_s: float):
        fin = time.monotonic() + delai_s
        while time.monotonic() < fin:
            image = self.files[file].tryGet()
            if image is not None:
                return image
            if not self.pipeline.isRunning():
                raise PhotoRatee("caméra arrêtée ou débranchée")
            time.sleep(0.002)
        raise PhotoRatee(f"pas d'image reçue ({file} flux)")

    def attendre_stable(self) -> None:
        r = self.reglages
        detecteur = DetecteurStabilite(r["images_stables"], r["seuil_pixel"], r["part_mobile_max"])
        self._depuis = self.dai.Clock.now()
        self.files["petit"].tryGetAll()  # oublie les images d'avant l'arrêt
        fin = time.monotonic() + r["attente_stable_s"]
        while time.monotonic() < fin:
            if detecteur.ajouter(self._lire("petit", 1).getCvFrame()):
                return
        raise PhotoRatee("l'image bouge encore")

    def capturer(self):
        """Une image pleine résolution (ImgFrame), prise maintenant."""
        self.files["grand"].tryGetAll()
        self.files["demande"].send(self.dai.Buffer())
        image = self._lire("grand", 4)  # 13 Mpx en NV12 = 20 Mo : lent en USB 2
        if image.getTimestamp() < self._depuis:
            raise PhotoRatee("image plus ancienne que la demande")
        return image

    def photographier(self) -> np.ndarray:
        self.attendre_stable()
        image = self.capturer().getCvFrame()
        controler(image, self.reglages)
        return image

    def appliquer(self, **changements) -> None:
        controle = self.dai.CameraControl()
        regler(self.dai, controle, {**self.reglages, **changements})
        self.files["controle"].send(controle)
        time.sleep(5 / self.reglages["images_par_s"])  # le temps que le capteur suive

    def mise_au_point_auto(self, attente_s: float = 3) -> int:
        controle = self.dai.CameraControl()
        controle.setAutoFocusMode(self.dai.CameraControl.AutoFocusMode.AUTO)
        controle.setAutoFocusTrigger()
        self.files["controle"].send(controle)
        time.sleep(attente_s)
        self._depuis = self.dai.Clock.now()
        return self.capturer().getLensPosition()

    def fermer(self) -> None:
        self.pipeline.stop()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m machine.camera_oak", description=__doc__.split("\n")[0])
    p.add_argument("--config", default=CHEMIN)
    p.add_argument("--dossier", help="où enregistrer (défaut : camera.dossier)")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--mise-au-point", action="store_true",
                      help="autofocus une fois, affiche la position à recopier dans la configuration")
    mode.add_argument("--distance", action="store_true",
                      help="affiche la netteté en continu pendant qu'on déplace l'objet (Ctrl+C)")
    mode.add_argument("--comparer", action="store_true",
                      help="même objet à 10, 20 et 30 ms, luminosité à peu près égale")
    args = p.parse_args(argv)
    try:
        reglages = lire(args.config)["camera"]
    except ConfigInvalide as e:
        print(f"Configuration : {e}")
        return 2
    dossier = args.dossier or reglages["dossier"]
    try:
        camera = CameraOak(reglages)
    except ImportError:
        print("DepthAI absent : pip install -r requirements-machine.txt")
        return 1
    except Exception as e:  # DepthAI n'a pas d'exception commune pour « pas de caméra »
        print(f"Caméra non disponible : {e}")
        return 1
    try:
        if args.mise_au_point:
            position = camera.mise_au_point_auto()
            print(f"Position de lentille : {position} (à mettre dans camera.mise_au_point)")
        elif args.distance:
            chercher_distance(lambda: camera.capturer().getCvFrame())
        elif args.comparer:
            lumiere = reglages["exposition_us"] * reglages["iso"]
            for exposition in (10000, 20000, 30000):
                iso = min(1600, max(100, round(lumiere / exposition)))
                camera.appliquer(exposition_us=exposition, iso=iso)
                camera.attendre_stable()
                image = camera.capturer().getCvFrame()
                nettete, luminosite = mesurer(image)
                chemin = enregistrer(image, dossier, f"_{exposition // 1000}ms_iso{iso}")
                print(f"{exposition // 1000} ms, ISO {iso} : netteté {nettete:.0f}, "
                      f"luminosité {luminosite:.0f}, {chemin}")
        else:
            camera.attendre_stable()
            trame = camera.capturer()
            image = trame.getCvFrame()
            nettete, luminosite = mesurer(image)
            print(enregistrer(image, dossier))
            print(f"{image.shape[1]} x {image.shape[0]}, "
                  f"exposition {trame.getExposureTime().total_seconds() * 1000:.1f} ms, "
                  f"ISO {trame.getSensitivity()}, lentille {trame.getLensPosition()}, "
                  f"netteté {nettete:.0f}, luminosité {luminosite:.0f}")
            controler(image, reglages)
    except KeyboardInterrupt:
        return 0
    except PhotoRatee as e:
        print(f"Photo ratée : {e}")
        return 1
    finally:
        camera.fermer()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
