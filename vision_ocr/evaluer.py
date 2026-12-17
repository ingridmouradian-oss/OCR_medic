"""Compare les résultats du pipeline à une vérité terrain, par moteur OCR.

Le CSV a les colonnes image, nom, dosage, lot, peremption. Plusieurs vues du
même médicament se séparent par « ; » dans la colonne image. Les chemins sont
relatifs au dossier du CSV. Une case vide signifie « absent du médicament ».

Usage : python -m vision_ocr.evaluer data/exemples/verite_terrain.csv
"""

import argparse
import csv
import sys
from pathlib import Path

from .extraction import CHAMPS, normaliser_date, normaliser_dosage, sans_accents
from .ocr import MOTEURS, MoteurIndisponible, creer_moteur
from .pipeline import analyser, lire_noms


def normaliser(champ: str, valeur: str | None) -> str:
    valeur = (valeur or "").strip()
    if champ == "peremption":
        return normaliser_date(valeur) or valeur
    if champ == "dosage":
        return normaliser_dosage(valeur) or valeur
    return "".join(sans_accents(valeur).upper().split())


def comparer(champ: str, obtenu: str | None, attendu: str | None) -> str:
    """« ok », « manquant » (rien renvoyé) ou « faux » (valeur erronée)."""
    if normaliser(champ, obtenu) == normaliser(champ, attendu):
        return "ok"
    return "faux" if obtenu else "manquant"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="python -m vision_ocr.evaluer",
        description="Taux de réussite par champ et par moteur OCR.",
    )
    p.add_argument("csv", type=Path)
    p.add_argument(
        "--moteurs", nargs="+", choices=MOTEURS, default=["easyocr", "tesseract"]
    )
    p.add_argument("--noms", help="fichier texte : un nom de médicament par ligne")
    p.add_argument("--binariser", action="store_true")
    a = p.parse_args(argv)

    try:
        with open(a.csv, newline="", encoding="utf-8-sig") as f:
            cas = list(csv.DictReader(f))
        noms = lire_noms(a.noms)
    except OSError as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 1
    if not cas or not {"image", *CHAMPS} <= set(cas[0]):
        print(f"Erreur : CSV vide ou colonnes absentes (image, {', '.join(CHAMPS)})",
              file=sys.stderr)  # fmt: skip
        return 1

    bilan = {}
    for nom in a.moteurs:
        try:
            moteur = creer_moteur(nom)
        except MoteurIndisponible as e:
            print(f"[{nom}] ignoré : {e}", file=sys.stderr)
            continue
        compte = {c: {"ok": 0, "manquant": 0, "faux": 0} for c in CHAMPS}
        for ligne in cas:
            chemins = [a.csv.parent / i.strip() for i in ligne["image"].split(";")]
            try:
                resultat = analyser(chemins, moteur, noms, a.binariser)
            except (OSError, ValueError) as e:
                print(f"Erreur : {e}", file=sys.stderr)
                return 1
            for c in CHAMPS:
                statut = comparer(c, resultat[c], ligne[c])
                compte[c][statut] += 1
                if statut != "ok":
                    print(f"[{nom}] {ligne['image']} : {c} {statut}, "
                          f"attendu {ligne[c]!r}, obtenu {resultat[c]!r}")  # fmt: skip
        bilan[nom] = compte

    if not bilan:
        print("Erreur : aucun moteur OCR disponible", file=sys.stderr)
        return 1
    print(f"\nMédicaments évalués : {len(cas)}")
    print(f"{'moteur':<11}{'champ':<12}{'réussite':>9}{'manquant':>10}{'faux':>6}")
    for nom, compte in bilan.items():
        for c in CHAMPS:
            s = compte[c]
            taux = f"{100 * s['ok'] / len(cas):.0f} %"
            print(f"{nom:<11}{c:<12}{taux:>9}{s['manquant']:>10}{s['faux']:>6}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
