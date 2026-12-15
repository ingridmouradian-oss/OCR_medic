"""Réglages communs à l'interface et au poste de contrôle.

Valeurs par défaut : config_defaut.json (versionné). Réglages de la machine :
data/config.json (non versionné), écrit par l'écran Réglages du mode Expert.

Les seuils ne peuvent être que DURCIS : une valeur plus permissive que celle
validée dans verification.py est ramenée à celle-ci.
"""

import json
import os
from pathlib import Path

from .verification import DELAI_PEREMPTION_MOIS, SEUIL_CONFIANCE

DEFAUT = Path(__file__).resolve().parent / "config_defaut.json"
CHEMIN = Path(__file__).resolve().parent.parent / "data" / "config.json"
MOTEURS = ("easyocr", "tesseract", "paddleocr")


class ErreurConfig(ValueError):
    """Réglages illisibles ou invalides."""


def charger() -> dict:
    reglages = json.loads(DEFAUT.read_text(encoding="utf-8"))
    if CHEMIN.exists():
        try:
            reglages |= json.loads(CHEMIN.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError) as e:
            raise ErreurConfig(f"Réglages illisibles ({CHEMIN}) : {e}") from e
    return _valider(reglages)


def enregistrer(**changements) -> dict:
    """Écrit les réglages de la machine et renvoie l'ensemble."""
    reglages = _valider(charger() | changements)
    CHEMIN.parent.mkdir(parents=True, exist_ok=True)
    provisoire = CHEMIN.with_suffix(".tmp")
    provisoire.write_text(json.dumps(reglages, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(provisoire, CHEMIN)
    return reglages


def seuils(reglages: dict) -> dict:
    """Arguments à donner à verification.verifier."""
    return {k: reglages[k] for k in ("seuil_confiance", "delai_peremption_mois")}


def _valider(r: dict) -> dict:
    try:
        valides = {
            "code_expert": str(r["code_expert"]),
            "moteur": r["moteur"],
            "seuil_confiance": min(1.0, max(SEUIL_CONFIANCE, float(r["seuil_confiance"]))),
            "delai_peremption_mois": max(DELAI_PEREMPTION_MOIS, int(r["delai_peremption_mois"])),
            "cameras": [int(c) for c in r["cameras"]],
            "port": str(r["port"]).strip() if r["port"] else None,
        }
    except (KeyError, TypeError, ValueError) as e:
        raise ErreurConfig(f"Réglage invalide : {e}") from e
    if valides["moteur"] not in MOTEURS:
        raise ErreurConfig(f"Moteur OCR inconnu : {valides['moteur']}")
    cameras = valides["cameras"]
    if not cameras or min(cameras) < 0 or len(set(cameras)) != len(cameras):
        raise ErreurConfig("Caméras : indices distincts, à partir de 0")
    if not valides["code_expert"].strip():
        raise ErreurConfig("Le code du mode Expert est vide")
    return valides
