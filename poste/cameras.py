"""Capture d'une image par caméra, ou simulation à partir d'un dossier d'images."""

import shutil
import sys
import time
from pathlib import Path

EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp"}


class ErreurCamera(RuntimeError):
    pass


def ouvrir_camera(indice: int, cv2=None):
    if cv2 is None:
        import cv2
    # Sous Windows, DirectShow ouvre les webcams bien plus vite que le pilote
    # par défaut, et donne accès à la mise au point et à l'exposition.
    if sys.platform == "win32" and hasattr(cv2, "CAP_DSHOW"):
        return cv2.VideoCapture(indice, cv2.CAP_DSHOW)
    return cv2.VideoCapture(indice)


def regler(
    capture, largeur: int, hauteur: int,
    mise_au_point: float | None = None, exposition: float | None = None, cv2=None,
) -> None:
    """Applique les réglages. None : automatique (réglé par la webcam).

    Mise au point : 0 (loin) à 255 (près) en général. Exposition sous Windows :
    puissance de 2 en secondes (-6 = 1/64 s) ; plus petit = plus sombre.
    Une webcam ignore sans erreur les réglages qu'elle ne connaît pas.
    """
    if cv2 is None:
        import cv2
    # En 1080p, beaucoup de webcams USB 2 ne sont fluides qu'en MJPG.
    capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    capture.set(cv2.CAP_PROP_FRAME_WIDTH, largeur)
    capture.set(cv2.CAP_PROP_FRAME_HEIGHT, hauteur)
    capture.set(cv2.CAP_PROP_AUTOFOCUS, 1 if mise_au_point is None else 0)
    if mise_au_point is not None:
        capture.set(cv2.CAP_PROP_FOCUS, mise_au_point)
    # Codes « auto » et « manuel » différents sous Windows et sous Linux (V4L2).
    auto, manuel = (1, 0) if sys.platform == "win32" else (3, 1)
    capture.set(cv2.CAP_PROP_AUTO_EXPOSURE, auto if exposition is None else manuel)
    if exposition is not None:
        capture.set(cv2.CAP_PROP_EXPOSURE, exposition)


class Cameras:
    """Webcams USB lues avec OpenCV (une image par caméra et par objet)."""

    def __init__(
        self,
        indices: list[int],
        largeur: int = 1920,
        hauteur: int = 1080,
        stabilisation: float = 0.5,
        mise_au_point: float | None = None,
        exposition: float | None = None,
        images_videes: int = 5,
        cv2=None,
    ):
        if cv2 is None:
            import cv2
        self.cv2 = cv2
        self.stabilisation = stabilisation
        # Les webcams gardent quelques images en mémoire : on les jette pour
        # avoir une image prise après l'arrêt de l'objet.
        self.images_videes = images_videes
        self.captures = []
        for indice in indices:
            capture = ouvrir_camera(indice, cv2)
            if not capture.isOpened():
                self.fermer()
                raise ErreurCamera(f"Caméra {indice} introuvable")
            regler(capture, largeur, hauteur, mise_au_point, exposition, cv2)
            self.captures.append((indice, capture))

    def capturer(self, dossier: Path) -> list[Path]:
        dossier.mkdir(parents=True, exist_ok=True)
        time.sleep(self.stabilisation)  # l'objet et la plaque cessent de bouger
        chemins = []
        for indice, capture in self.captures:
            for _ in range(self.images_videes):
                capture.grab()
            ok, image = capture.read()
            if not ok or image is None:
                raise ErreurCamera(f"Caméra {indice} : image non lue")
            chemin = dossier / f"camera{indice}.png"
            if not self.cv2.imwrite(str(chemin), image):
                raise ErreurCamera(f"Impossible d'écrire {chemin}")
            chemins.append(chemin)
        return chemins

    def fermer(self) -> None:
        for _, capture in self.captures:
            capture.release()
        self.captures = []


class DossierImages:
    """Simulation sans caméra : chaque sous-dossier est un objet (toutes ses
    images sont des vues du même objet) ; sans sous-dossier, chaque image est
    un objet. Les objets sont pris dans l'ordre, puis on recommence."""

    def __init__(self, dossier: Path):
        dossier = Path(dossier)
        if not dossier.is_dir():
            raise ErreurCamera(f"Dossier d'images introuvable : {dossier}")

        def images(d: Path) -> list[Path]:
            return sorted(p for p in d.iterdir() if p.suffix.lower() in EXTENSIONS)

        sous_dossiers = sorted(d for d in dossier.iterdir() if d.is_dir())
        self.objets = [images(d) for d in sous_dossiers if images(d)]
        if not self.objets:
            self.objets = [[p] for p in images(dossier)]
        if not self.objets:
            raise ErreurCamera(f"Aucune image dans {dossier}")
        self.suivant = 0

    def capturer(self, dossier: Path) -> list[Path]:
        dossier.mkdir(parents=True, exist_ok=True)
        vues = self.objets[self.suivant % len(self.objets)]
        self.suivant += 1
        chemins = []
        for i, vue in enumerate(vues):
            chemin = dossier / f"vue{i}{vue.suffix.lower()}"
            shutil.copyfile(vue, chemin)
            chemins.append(chemin)
        return chemins

    def fermer(self) -> None:
        pass
