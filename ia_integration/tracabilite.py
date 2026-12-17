"""Journal des contrôles : une ligne CSV par contrôle, jamais modifiée ensuite.

Le journal contient des identifiants de patients : il est rangé dans data/,
que git ignore. Ne pas le versionner ni le partager.
"""

import csv
import json
import re
from pathlib import Path

from .referentiel import RACINE

JOURNAL = RACINE / "data" / "tracabilite.csv"
COLONNES = [
    "horodatage", "patient_id", "statut", "raisons",
    "nom_lu", "dosages_lus", "lot", "peremption", "confiance_globale",
    "cis", "medicament", "score_identification",
    "ligne_prescription", "source", "moteur", "images",
]  # fmt: skip


def _cellule(valeur) -> str:
    texte = "" if valeur is None else str(valeur)
    # Un texte OCR commençant par = + - @ serait exécuté comme une formule par
    # un tableur : on le neutralise.
    if texte[:1] in ("=", "+", "-", "@"):
        texte = "'" + texte
    return texte


def _source(decision: dict) -> str | None:
    """« ocr », suivi de ce qui vient de la boîte : le lot n'a alors PAS été lu sur l'unité."""
    sources = (decision.get("lecture") or {}).get("sources") or {}
    champs = [c for c in ("lot", "peremption") if sources.get(c) == "boite"]
    boite = decision.get("boite")
    if not champs or not boite:
        return decision.get("source")
    return (f"{decision.get('source')} ; d'après la boîte : {', '.join(champs)} "
            f"(saisie par {boite['saisi_par']} le {boite['saisi_le']})")  # fmt: skip


def champs_de_la_boite(source: str | None) -> set[str]:
    """Champs d'une ligne du journal qui viennent de la boîte."""
    m = re.search(r"; d'après la boîte : ([a-z, ]+) \(", source or "")
    return set(m[1].split(", ")) if m else set()


def ligne_journal(decision: dict) -> dict:
    lecture = decision.get("lecture") or {}
    medicament = decision.get("medicament") or {}
    ligne = decision.get("ligne_prescription") or {}
    return {
        "horodatage": decision.get("horodatage"),
        "patient_id": decision.get("patient_id"),
        "statut": decision.get("statut"),
        "raisons": " | ".join(
            f"{r['code']}: {r['message']}" for r in decision.get("raisons", [])
        ),
        "nom_lu": lecture.get("nom"),
        "dosages_lus": ", ".join(d["valeur"] for d in lecture.get("dosages") or []),
        "lot": lecture.get("lot"),
        "peremption": lecture.get("peremption"),
        "confiance_globale": (lecture.get("confiance") or {}).get("globale"),
        "cis": medicament.get("cis"),
        "medicament": " ".join(
            x for x in (medicament.get("nom"), medicament.get("dosage")) if x
        ),
        "score_identification": medicament.get("score"),
        "ligne_prescription": json.dumps(ligne, ensure_ascii=False) if ligne else "",
        "source": _source(decision),
        "moteur": lecture.get("moteur"),
        "images": ";".join(lecture.get("images") or []),
    }


def enregistrer(decision: dict, chemin: Path = JOURNAL) -> Path:
    """Ajoute le contrôle à la fin du journal (créé au besoin)."""
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    nouveau = not chemin.exists() or chemin.stat().st_size == 0
    with open(chemin, "a", newline="", encoding="utf-8") as f:
        ecrivain = csv.DictWriter(f, fieldnames=COLONNES)
        if nouveau:
            ecrivain.writeheader()
        ecrivain.writerow({k: _cellule(v) for k, v in ligne_journal(decision).items()})
    return chemin


def lire_historique(chemin: Path = JOURNAL) -> list[dict]:
    chemin = Path(chemin)
    if not chemin.exists():
        return []
    with open(chemin, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))
