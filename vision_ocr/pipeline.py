"""Pipeline complet : images du MÊME médicament -> JSON.

Usage : python -m vision_ocr.pipeline images/*.jpg
"""

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

from .extraction import CHAMPS, Ligne, extraire

# Version du format JSON échangé avec ia_integration (voir docs/format_json.md).
VERSION_FORMAT = "1.0"
from .multivues import fusionner
from .ocr import (
    MOTEURS,
    Lecture,
    MoteurIndisponible,
    MoteurOCR,
    creer_moteur,
    qualite,
    regrouper_lignes,
)
from .pretraitement import charger, pretraiter


def en_lignes(lectures: list[Lecture]) -> list[Ligne]:
    lignes = []
    for groupe in regrouper_lignes(lectures):
        texte, confiances = "", []
        for r in groupe:
            if texte:
                texte += " "
                confiances.append(min(confiances[-1], r.confiance))
            texte += r.texte
            confiances += [r.confiance] * len(r.texte)
        lignes.append(Ligne(texte, confiances))
    return lignes


def lire_orientee(
    moteur: MoteurOCR, image: np.ndarray, premier: int = 0
) -> tuple[list[Ligne], int]:
    """Lit l'image dans la bonne orientation (quarts de tour essayés au besoin).

    S'arrête dès qu'une orientation donne deux champs : l'OCR est lent sur CPU.
    """
    essais = []
    for quart in [premier, *(q for q in (0, 2, 1, 3) if q != premier)]:
        lectures = moteur.lire(np.ascontiguousarray(np.rot90(image, quart)))
        lignes = en_lignes(lectures)
        champs = extraire(lignes)
        if sum(x is not None for x in (champs.dosage, champs.lot, champs.peremption)) >= 2:
            return lignes, quart
        essais.append((qualite(lectures), quart, lignes))
    _, quart, lignes = max(essais, key=lambda e: e[0])
    return lignes, quart


def analyser(
    chemins: list,
    moteur: MoteurOCR,
    noms_connus: list[str] | None = None,
    binarisation: bool = False,
    dossier_debug: Path | None = None,
    contraste: bool = False,
) -> dict:
    vues, quart = [], 0
    for i, chemin in enumerate(chemins, 1):
        image = pretraiter(charger(chemin), binarisation, contraste)
        # Les vues d'un même objet ont souvent la même orientation.
        lignes, quart = lire_orientee(moteur, image, quart)
        vues.append(lignes)
        if dossier_debug:
            dossier_debug.mkdir(parents=True, exist_ok=True)
            sortie = dossier_debug / f"{i:02d}_{Path(chemin).stem}.png"
            cv2.imwrite(str(sortie), np.rot90(image, quart))

    lignes = fusionner(vues)
    champs = extraire(lignes, noms_connus)
    # Un champ absent compte pour 0 dans la confiance globale.
    globale = sum(champs.confiances.values()) / len(CHAMPS)
    return {
        "version": VERSION_FORMAT,
        "images": [str(c) for c in chemins],
        "moteur": getattr(moteur, "nom", type(moteur).__name__),
        "nom": champs.nom,
        "dosage": champs.dosage,
        "dosages": champs.dosages,
        "dosages_illisibles": champs.dosages_illisibles,
        "lot": champs.lot,
        "peremption": champs.peremption,
        "confiance": {"globale": round(globale, 3), **champs.confiances},
        "texte_brut": "\n".join(ligne.texte for ligne in lignes),
    }


def lire_noms(chemin: str | None) -> list[str] | None:
    if not chemin:
        return None
    texte = Path(chemin).read_text(encoding="utf-8-sig")
    return [n.strip() for n in texte.splitlines() if n.strip()]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="python -m vision_ocr.pipeline",
        description="Lit un médicament à partir d'une ou plusieurs photos.",
    )
    p.add_argument("images", nargs="+", help="vues du MÊME médicament, dans l'ordre")
    p.add_argument("--moteur", choices=MOTEURS, default="easyocr")
    p.add_argument("--noms", help="fichier texte : un nom de médicament par ligne")
    p.add_argument("--binariser", action="store_true", help="passer en noir et blanc")
    p.add_argument("--contraste", action="store_true",
                   help="renforcer le contraste (CLAHE) ; déconseillé sur plaquettes")
    p.add_argument("--debug", type=Path, help="dossier où écrire les images traitées")
    a = p.parse_args(argv)
    try:
        resultat = analyser(
            a.images, creer_moteur(a.moteur), lire_noms(a.noms), a.binariser, a.debug,
            a.contraste
        )
    except (MoteurIndisponible, OSError, ValueError) as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 1
    print(json.dumps(resultat, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
