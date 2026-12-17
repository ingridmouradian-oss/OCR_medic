"""Pipeline complet : images du MÊME médicament -> JSON.

Usage : python -m vision_ocr.pipeline images/*.jpg
"""

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

from .extraction import CHAMPS, Ligne, extraire

# Version du format JSON échangé avec ia_integration (voir docs/format_json.md).
VERSION_FORMAT = "1.1"
from .multivues import fusionner, trouver_desaccords
from .ocr import (
    MOTEURS,
    Lecture,
    MoteurIndisponible,
    MoteurOCR,
    creer_moteur,
    qualite,
    regrouper_lignes,
)
from .pretraitement import agrandir, charger, pretraiter_avec_matrice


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


# Orientation cherchée sur une image réduite : 4 à 10 fois plus rapide, et la
# bonne orientation y reste nettement en tête (mesuré sur les vraies photos).
TAILLE_ORIENTATION = 800  # grand côté, en pixels
QUALITE_SURE = 30  # au-delà, inutile d'essayer les autres quarts de tour
QUALITE_MIN = 10  # en deçà, l'image réduite ne suffit pas : on lit en grand


def choisir_orientation(moteur: MoteurOCR, image: np.ndarray, premier: int = 0):
    """Quart de tour qui donne la lecture la plus nette, sur une image réduite.

    Renvoie None si aucune orientation n'est assez nette pour conclure.
    """
    petite = image
    if max(image.shape[:2]) > TAILLE_ORIENTATION:
        petite = agrandir(image, TAILLE_ORIENTATION)
    scores = {}
    for quart in [premier, *(q for q in (0, 2, 1, 3) if q != premier)]:
        scores[quart] = qualite(moteur.lire(np.ascontiguousarray(np.rot90(petite, quart))))
        if scores[quart] >= QUALITE_SURE:
            return quart
    meilleur = max(scores, key=scores.get)
    return meilleur if scores[meilleur] >= QUALITE_MIN else None


def lire_orientee(
    moteur: MoteurOCR, image: np.ndarray, premier: int = 0
) -> tuple[list[Ligne], int]:
    """Lit l'image dans la bonne orientation.

    L'orientation est choisie sur une image réduite, puis l'image est lue une
    seule fois en pleine taille. Si l'image réduite ne permet pas de conclure,
    les quarts de tour sont essayés en pleine taille (plus lent).
    """
    lectures, quart = _lire_orientee(moteur, image, premier)
    return en_lignes(lectures), quart


def _lire_orientee(
    moteur: MoteurOCR, image: np.ndarray, premier: int
) -> tuple[list[Lecture], int]:
    quart = choisir_orientation(moteur, image, premier)
    if quart is not None:
        lectures = moteur.lire(np.ascontiguousarray(np.rot90(image, quart)))
        return lectures, quart

    essais = []
    for quart in [premier, *(q for q in (0, 2, 1, 3) if q != premier)]:
        lectures = moteur.lire(np.ascontiguousarray(np.rot90(image, quart)))
        champs = extraire(en_lignes(lectures))
        if sum(x is not None for x in (champs.dosage, champs.lot, champs.peremption)) >= 2:
            return lectures, quart
        essais.append((qualite(lectures), quart, lectures))
    _, quart, lectures = max(essais, key=lambda e: e[0])
    return lectures, quart


def zones_sur_photo(
    lectures: list[Lecture], quart: int, taille: tuple[int, int], matrice: np.ndarray
) -> list[dict]:
    """Zones de texte en pixels de la photo d'origine : quatre coins par zone.

    `taille` (hauteur, largeur) est celle de l'image traitée, avant le quart de
    tour ; `matrice` envoie la photo sur cette image.
    """
    h, l = taille
    inverse = cv2.invertAffineTransform(matrice.astype(np.float64))
    zones = []
    for lecture in lectures:
        x, y, lo, ha = lecture.boite
        coins = []
        for a, b in ((x, y), (x + lo, y), (x + lo, y + ha), (x, y + ha)):
            # Annule np.rot90(image, quart).
            a, b = [(a, b), (l - b, a), (l - a, h - b), (b, h - a)][quart % 4]
            coins.append([int(v) for v in inverse @ (a, b, 1)])
        zones.append({"texte": lecture.texte, "confiance": round(lecture.confiance, 3),
                      "coins": coins})  # fmt: skip
    return zones


def analyser(
    chemins: list,
    moteur: MoteurOCR,
    noms_connus: list[str] | None = None,
    binarisation: bool = False,
    dossier_debug: Path | None = None,
    contraste: bool = False,
    details: bool = False,
    encre: bool | None = None,
) -> dict:
    """`details` ajoute, pour l'affichage seulement, les zones de texte de chaque
    photo (`zones`) et le temps passé par étape en secondes (`durees`)."""
    vues, quart = [], 0
    zones, durees = [], {"pretraitement": 0.0, "ocr": 0.0, "extraction": 0.0}
    for i, chemin in enumerate(chemins, 1):
        debut = time.perf_counter()
        image, matrice = pretraiter_avec_matrice(charger(chemin), binarisation, contraste, encre)
        milieu = time.perf_counter()
        # Les vues d'un même objet ont souvent la même orientation.
        lectures, quart = _lire_orientee(moteur, image, quart)
        durees["pretraitement"] += milieu - debut
        durees["ocr"] += time.perf_counter() - milieu
        vues.append(en_lignes(lectures))
        zones.append(zones_sur_photo(lectures, quart, image.shape[:2], matrice))
        if dossier_debug:
            dossier_debug.mkdir(parents=True, exist_ok=True)
            sortie = dossier_debug / f"{i:02d}_{Path(chemin).stem}.png"
            cv2.imwrite(str(sortie), np.rot90(image, quart))

    debut = time.perf_counter()
    lignes = fusionner(vues)
    champs = extraire(lignes, noms_connus)
    desaccords = trouver_desaccords(vues, champs)
    durees["extraction"] = time.perf_counter() - debut
    # Un champ absent compte pour 0 dans la confiance globale.
    globale = sum(champs.confiances.values()) / len(CHAMPS)
    resultat = {
        "version": VERSION_FORMAT,
        "images": [str(c) for c in chemins],
        "moteur": getattr(moteur, "nom", type(moteur).__name__),
        "nom": champs.nom,
        "dosage": champs.dosage,
        "dosages": champs.dosages,
        "dosages_illisibles": champs.dosages_illisibles,
        "lot": champs.lot,
        "peremption": champs.peremption,
        "desaccords": desaccords,
        "confiance": {"globale": round(globale, 3), **champs.confiances},
        "texte_brut": "\n".join(ligne.texte for ligne in lignes),
    }
    if details:
        resultat["zones"] = zones
        resultat["durees"] = {k: round(v, 2) for k, v in durees.items()}
    return resultat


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
