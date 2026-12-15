"""Règle et vérifie une webcam avant de lancer le poste.

  python -m poste.tester_camera --lister
  python -m poste.tester_camera --camera 1
  python -m poste.tester_camera --camera 1 --balayer mise-au-point
  python -m poste.tester_camera --camera 1 --mise-au-point 40 --balayer exposition

Chaque capture est notée au centre de l'image (là où se pose l'objet) :
- netteté : plus elle est grande, plus l'image est nette. À comparer seulement
  entre images du même objet, sous le même éclairage ;
- luminosité moyenne, et part de pixels brûlés (reflets, surexposition).
"""

import argparse
import time
from pathlib import Path

from .cameras import ouvrir_camera, regler
from .poste import CAPTURES

VALEURS = {
    "mise-au-point": list(range(0, 256, 15)),
    "exposition": [-3, -4, -5, -6, -7, -8, -9],
}


def mesurer(image) -> dict:
    """Netteté, luminosité et part de pixels brûlés dans la moitié centrale."""
    import cv2

    h, l = image.shape[:2]
    centre = image[h // 4 : 3 * h // 4, l // 4 : 3 * l // 4]
    gris = cv2.cvtColor(centre, cv2.COLOR_BGR2GRAY)
    return {
        "nettete": float(cv2.Laplacian(gris, cv2.CV_64F).var()),
        "luminosite": float(gris.mean()),
        "brules": float((gris >= 250).mean()),
    }


def lire_stable(capture, attente: float):
    """Lit en continu pendant `attente` s (la webcam s'adapte), garde la dernière."""
    fin, image = time.monotonic() + attente, None
    while True:
        ok, lue = capture.read()
        image = lue if ok else image
        if time.monotonic() >= fin:
            return image


def decrire(m: dict) -> str:
    return (f"netteté {m['nettete']:7.0f} | luminosité {m['luminosite']:3.0f}/255 | "
            f"brûlés {100 * m['brules']:4.1f} %")  # fmt: skip


def lister(maximum: int) -> int:
    trouvees = 0
    for indice in range(maximum):
        capture = ouvrir_camera(indice)
        if capture.isOpened():
            regler(capture, 1920, 1080)
            image = lire_stable(capture, 0.5)
            taille = "aucune image" if image is None else f"{image.shape[1]}x{image.shape[0]}"
            print(f"Caméra {indice} : {taille} (demandé 1920x1080)")
            trouvees += 1
        capture.release()
    if not trouvees:
        print("Aucune caméra détectée.")
    return 0 if trouvees else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m poste.tester_camera",
                                description=__doc__.split("\n")[0])  # fmt: skip
    p.add_argument("--lister", action="store_true", help="caméras détectées et résolution")
    p.add_argument("--maximum", type=int, default=5, help="indices essayés par --lister")
    p.add_argument("--camera", type=int, default=0)
    p.add_argument("--largeur", type=int, default=1920)
    p.add_argument("--hauteur", type=int, default=1080)
    p.add_argument("--mise-au-point", type=float, help="défaut : automatique")
    p.add_argument("--exposition", type=float, help="défaut : automatique")
    p.add_argument("--attente", type=float, default=2.0, help="adaptation, en secondes")
    p.add_argument("--balayer", choices=VALEURS, help="essaie plusieurs valeurs")
    p.add_argument("--sortie", type=Path, default=CAPTURES / "test_camera")
    a = p.parse_args(argv)
    if a.lister:
        return lister(a.maximum)

    import cv2

    capture = ouvrir_camera(a.camera)
    if not capture.isOpened():
        print(f"Caméra {a.camera} introuvable (essayer --lister).")
        return 1
    reglage = {"mise-au-point": cv2.CAP_PROP_FOCUS, "exposition": cv2.CAP_PROP_EXPOSURE}
    demandes = {"mise-au-point": a.mise_au_point, "exposition": a.exposition}
    for nom, propriete in reglage.items():
        if a.balayer == nom or demandes[nom] is not None:
            essai = VALEURS[nom][0] if demandes[nom] is None else demandes[nom]
            if not capture.set(propriete, essai):
                print(f"Cette webcam ne permet pas de régler : {nom}.")
                capture.release()
                return 1
    a.sortie.mkdir(parents=True, exist_ok=True)
    try:
        essais = [None] if a.balayer is None else VALEURS[a.balayer]
        resultats = []
        for valeur in essais:
            point, expo = a.mise_au_point, a.exposition
            if a.balayer == "mise-au-point":
                point = valeur
            elif a.balayer == "exposition":
                expo = valeur
            regler(capture, a.largeur, a.hauteur, point, expo)
            image = lire_stable(capture, a.attente if valeur is None else 1.0)
            if image is None:
                print(f"Caméra {a.camera} : aucune image lue.")
                return 1
            m = mesurer(image)
            nom = "capture" if valeur is None else f"{a.balayer}_{valeur}"
            chemin = a.sortie / f"camera{a.camera}_{nom}.png"
            cv2.imwrite(str(chemin), image)
            resultats.append((m["nettete"], valeur))
            titre = f"{image.shape[1]}x{image.shape[0]}" if valeur is None else f"{valeur:>4}"
            print(f"{titre} : {decrire(m)} -> {chemin.name}", flush=True)
        if a.balayer:
            print(f"Plus nette : --{a.balayer} {max(resultats)[1]}")
        print(f"Images dans {a.sortie}")
    finally:
        capture.release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
