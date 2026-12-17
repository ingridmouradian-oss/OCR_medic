"""Contrôle complet en ligne de commande : photos -> décision -> journal.

Exemples :
  python -m ia_integration.controle --patient ia_integration/donnees/patients/P001.json data/ampoule_2.jpeg
  python -m ia_integration.controle --patient P001.json --lecture data/lectures/valium2_easyocr.json
"""

import argparse
import json
import sys
from pathlib import Path

from vision_ocr.ocr import MoteurIndisponible

from .llm_secours import ErreurIA
from .referentiel import charger_referentiel
from .tracabilite import JOURNAL, enregistrer
from .verification import charger_prescription, verifier


def lire(images: list[str], moteur: str, ia: bool) -> dict:
    """Lecture OCR des images, complétée par l'IA de secours si demandé."""
    from vision_ocr.ocr import creer_moteur
    from vision_ocr.pipeline import analyser

    lecture = analyser(images, creer_moteur(moteur))
    if ia:
        from . import llm_secours

        lecture = llm_secours.completer(lecture, images)
    return lecture


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="python -m ia_integration.controle",
        description="Vérifie un médicament par rapport à la liste d'un patient.",
    )
    p.add_argument("images", nargs="*", help="vues du MÊME médicament")
    p.add_argument("--patient", required=True, help="liste de préparation (JSON)")
    p.add_argument("--lecture", help="JSON déjà produit par vision_ocr (sans OCR)")
    p.add_argument("--moteur", default="easyocr", help="moteur OCR (défaut : easyocr)")
    p.add_argument("--referentiel", type=Path, help="CSV ou CIS_bdpm.txt")
    p.add_argument("--ia", action="store_true",
                   help="IA de secours si la lecture est incomplète (API Anthropic)")  # fmt: skip
    p.add_argument("--journal", type=Path, default=JOURNAL)
    p.add_argument("--sans-journal", action="store_true", help="ne rien enregistrer")
    a = p.parse_args(argv)
    if not a.images and not a.lecture:
        p.error("donner des images ou --lecture")

    try:
        prescription = charger_prescription(a.patient)
        referentiel = charger_referentiel(a.referentiel)
        if a.lecture:
            lecture = json.loads(Path(a.lecture).read_text(encoding="utf-8"))
            if a.ia:
                from . import llm_secours

                lecture = llm_secours.completer(lecture, lecture.get("images") or [])
        else:
            lecture = lire(a.images, a.moteur, a.ia)
    except (OSError, ValueError, MoteurIndisponible, ErreurIA) as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 1

    decision = verifier(lecture, prescription, referentiel)
    if not a.sans_journal:
        enregistrer(decision, a.journal)
    sortie = {k: v for k, v in decision.items() if k != "lecture"}
    print(json.dumps(sortie, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
