"""Ce que le poste de contrôle montre à l'interface : phase en cours et dernier contrôle.

Le poste écrit data/poste/direct.json, l'interface le relit. C'est un simple
affichage : une erreur d'écriture ne doit jamais changer la réponse à la carte.
"""

import json
import os
from datetime import datetime
from pathlib import Path

DOSSIER = Path(__file__).resolve().parent.parent / "data" / "poste"
ATTENTE, ANALYSE, ARRET = "ATTENTE", "ANALYSE", "ARRET"


def chemin(dossier: str | Path | None = None) -> Path:
    return Path(dossier or DOSSIER) / "direct.json"


def ecrire(dossier, patient_id, phase: str, decision: dict | None) -> None:
    cible = chemin(dossier)
    cible.parent.mkdir(parents=True, exist_ok=True)
    provisoire = cible.with_suffix(".tmp")
    contenu = {
        "patient_id": patient_id,
        "phase": phase,
        "horodatage": datetime.now().astimezone().isoformat(timespec="seconds"),
        "decision": decision,
    }
    provisoire.write_text(
        json.dumps(contenu, ensure_ascii=False, default=str), encoding="utf-8"
    )
    os.replace(provisoire, cible)


def lire(dossier=None) -> dict | None:
    """None si le poste n'a encore rien écrit, ou si le fichier est illisible."""
    try:
        contenu = json.loads(chemin(dossier).read_text(encoding="utf-8"))
        return contenu if {"patient_id", "phase", "decision"} <= set(contenu) else None
    except (OSError, ValueError, TypeError):
        return None
