"""Test de robustesse aux angles sur le jeu ouvert Italian OTC medicines.

Chaque boîte est posée sur un fond gris en dégradé, tournée, puis lue ; on
vérifie que le nom est retrouvé quel que soit l'angle.

Données : https://huggingface.co/datasets/mennox/Italian-OTC-medicines
(licence Apache 2.0), dans data/ouvert/italian_otc/ : medicines.json, out/*.jpg et
echantillon.txt (une ligne « fichier<TAB>nom » par boîte téléchargée).

    python -m vision_ocr.tester_angles --boites 3 --angles 0 40 200
"""

import argparse
import json
import random
import re
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np

from .extraction import sans_accents
from .ocr import creer_moteur
from .pipeline import analyser


def normaliser(nom: str) -> str:
    return " ".join(re.findall(r"[A-Z0-9]+", sans_accents(nom).upper()))


def poser(image: np.ndarray, angle: float) -> np.ndarray:
    """Pose l'image sur un fond gris en dégradé et la tourne de `angle` degrés."""
    h, l = image.shape[:2]
    c = int(1.8 * max(h, l))
    fond = np.full((c, c, 3), 150, np.uint8)
    fond += np.linspace(0, 40, c, dtype=np.uint8)[None, :, None]
    y, x = (c - h) // 2, (c - l) // 2
    fond[y : y + h, x : x + l] = image
    matrice = cv2.getRotationMatrix2D((c / 2, c / 2), angle, 1.0)
    return cv2.warpAffine(fond, matrice, (c, c), borderMode=cv2.BORDER_REPLICATE)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m vision_ocr.tester_angles")
    p.add_argument("--dossier", type=Path, default=Path("data/ouvert/italian_otc"))
    p.add_argument("--boites", type=int, default=3)
    p.add_argument("--angles", type=float, nargs="+", default=[0, 40, 200])
    p.add_argument("--moteur", default="easyocr")
    p.add_argument("--graine", type=int, default=2)
    a = p.parse_args(argv)

    noms = sorted(
        {x["nome"].split("*")[0].strip()
         for x in json.loads((a.dossier / "medicines.json").read_text())}
    )  # fmt: skip
    lignes = (a.dossier / "echantillon.txt").read_text().splitlines()
    echantillon = [ligne.split("\t") for ligne in lignes]
    random.seed(a.graine)
    echantillon = random.sample(echantillon, min(a.boites, len(echantillon)))
    moteur = creer_moteur(a.moteur)

    reussites = {angle: 0 for angle in a.angles}
    with tempfile.TemporaryDirectory() as tmp:
        for fichier, nome in echantillon:
            attendu = normaliser(nome.split("*")[0])
            image = cv2.imread(str(a.dossier / "out" / fichier))
            resultats = []
            for angle in a.angles:
                chemin = Path(tmp) / f"{Path(fichier).stem}_{angle:g}.png"
                cv2.imwrite(str(chemin), poser(image, angle))
                debut = time.time()
                lu = analyser([chemin], moteur, noms)["nom"] or ""
                ok = normaliser(lu) == attendu
                reussites[angle] += ok
                etat = "ok" if ok else f"« {lu or '-'} »"
                resultats.append(f"{angle:g}° {etat} ({time.time() - debut:.0f} s)")
            print(f"{attendu} | " + " | ".join(resultats), flush=True)
    n = len(echantillon)
    print("Réussite par angle :", ", ".join(f"{k:g}° {v}/{n}" for k, v in reussites.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
