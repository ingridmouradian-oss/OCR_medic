"""Taux de bonne identification par champ, à partir d'une vérité terrain.

CSV (chemins relatifs au dossier du CSV) :
  image       vues du médicament séparées par « ; »   } l'une ou
  lecture     JSON déjà produit par vision_ocr         } l'autre
  patient     liste de préparation (JSON)
  nom         nom attendu dans le référentiel (vide : ne doit pas être identifié)
  dosage      dosage attendu, ex. « 10 mg/2 ml »
  lot, peremption
  statut      CONFORME, NON_CONFORME ou A_VERIFIER

Usage :
  python -m ia_integration.evaluer data/verite_ia.csv --date 2026-12-15
"""

import argparse
import csv
import json
import sys
import time
from datetime import date
from pathlib import Path

from vision_ocr.evaluer import comparer

from .correspondance import normaliser_nom
from .extraction import lire_doses
from .referentiel import charger_referentiel
from .verification import charger_prescription, verifier

CHAMPS = ("nom", "dosage", "lot", "peremption", "statut")


def _meme_doses(a: str | None, b: str | None) -> bool:
    return sorted(map(str, lire_doses(a))) == sorted(map(str, lire_doses(b)))


def juger(decision: dict, attendu: dict) -> dict[str, str]:
    """Pour chaque champ : « ok », « manquant » (rien trouvé) ou « faux »."""
    medicament = decision["medicament"] or {}
    lecture = decision["lecture"]
    resultat = {}

    nom, nom_attendu = medicament.get("nom"), attendu.get("nom", "")
    if normaliser_nom(nom or "") == normaliser_nom(nom_attendu):
        resultat["nom"] = "ok"
    else:
        resultat["nom"] = "faux" if nom else "manquant"

    dosage = medicament.get("dosage")
    if _meme_doses(dosage, attendu.get("dosage")):
        resultat["dosage"] = "ok"
    else:
        resultat["dosage"] = "faux" if dosage else "manquant"

    for champ in ("lot", "peremption"):
        resultat[champ] = comparer(champ, lecture.get(champ), attendu.get(champ))

    statut = decision["statut"]
    resultat["statut"] = "ok" if statut == attendu.get("statut", "").strip() else "faux"
    return resultat


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ia_integration.evaluer",
                                description=__doc__.split("\n")[0])  # fmt: skip
    p.add_argument("csv", type=Path)
    p.add_argument("--moteur", default="easyocr", help="si la colonne image est utilisée")
    p.add_argument("--referentiel", type=Path)
    p.add_argument("--date", type=date.fromisoformat, default=date.today(),
                   help="date du contrôle (AAAA-MM-JJ), pour des résultats reproductibles")  # fmt: skip
    p.add_argument("--encre", choices=["auto", "oui", "non"], default="auto",
                   help="isoler l'encre avant l'OCR (auto : aluminium gaufré seulement)")
    a = p.parse_args(argv)

    try:
        with open(a.csv, newline="", encoding="utf-8-sig") as f:
            cas = list(csv.DictReader(f))
        referentiel = charger_referentiel(a.referentiel)
    except (OSError, ValueError) as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 1
    if not cas:
        print("Erreur : vérité terrain vide", file=sys.stderr)
        return 1

    moteur = None
    durees = []  # temps de lecture OCR par médicament (colonne image)
    compte = {c: {"ok": 0, "manquant": 0, "faux": 0} for c in CHAMPS}
    for ligne in cas:
        base = a.csv.parent
        try:
            if ligne.get("lecture"):
                lecture = json.loads((base / ligne["lecture"]).read_text(encoding="utf-8"))
            else:
                from vision_ocr.ocr import creer_moteur
                from vision_ocr.pipeline import analyser

                moteur = moteur or creer_moteur(a.moteur)
                images = [base / i.strip() for i in ligne["image"].split(";")]
                debut = time.perf_counter()
                lecture = analyser(images, moteur, encre={"auto": None, "oui": True, "non": False}[a.encre])
                durees.append(time.perf_counter() - debut)
                print(f"{ligne['image']} : lu en {durees[-1]:.1f} s", flush=True)
            prescription = charger_prescription(base / ligne["patient"])
        except (OSError, ValueError, KeyError) as e:
            print(f"Erreur sur la ligne {ligne} : {e}", file=sys.stderr)
            return 1
        decision = verifier(lecture, prescription, referentiel, a.date)
        etiquette = ligne.get("lecture") or ligne.get("image")
        for champ, statut in juger(decision, ligne).items():
            compte[champ][statut] += 1
            if statut != "ok":
                obtenu = decision["statut"] if champ == "statut" else (
                    (decision["medicament"] or {}).get(champ)
                    if champ in ("nom", "dosage") else decision["lecture"].get(champ)
                )  # fmt: skip
                print(f"{etiquette} : {champ} {statut}, attendu {ligne.get(champ)!r}, "
                      f"obtenu {obtenu!r}")  # fmt: skip

    print(f"\nMédicaments évalués : {len(cas)} (date du contrôle : {a.date:%d/%m/%Y})")
    print(f"{'champ':<12}{'réussite':>9}{'manquant':>10}{'faux':>6}")
    for champ, s in compte.items():
        print(f"{champ:<12}{100 * s['ok'] / len(cas):>7.0f} %{s['manquant']:>10}{s['faux']:>6}")
    if durees:
        print(f"Temps de lecture OCR : {sum(durees) / len(durees):.1f} s par médicament "
              f"en moyenne (max {max(durees):.1f} s), chargement du moteur exclu")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
