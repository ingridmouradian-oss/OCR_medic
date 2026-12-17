"""Référentiel des médicaments connus.

Deux sources, dans cet ordre :
1. data/CIS_bdpm.txt, la base publique des médicaments, si elle est présente
   (https://base-donnees-publique.medicaments.gouv.fr, fichier CIS_bdpm.txt :
   latin-1, séparé par des tabulations, sans en-tête) ;
2. sinon ia_integration/donnees/referentiel_exemple.csv (50 médicaments tirés
   de cette même base).

La base publique n'a pas de colonne dosage : il est lu dans la dénomination,
par exemple « VALIUM 10 mg/2 ml, solution injectable ».
"""

import csv
import re
from dataclasses import dataclass
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
BDPM = RACINE / "data" / "CIS_bdpm.txt"
EXEMPLE = Path(__file__).resolve().parent / "donnees" / "referentiel_exemple.csv"
COLONNES = ("cis", "nom", "dosage", "forme")


@dataclass(frozen=True)
class Medicament:
    cis: str
    nom: str  # sans le dosage : « VALIUM », « SPASFON LYOC »
    dosage: str | None  # tel qu'écrit : « 10 mg/2 ml », None si absent
    forme: str

    def libelle(self) -> str:
        return " ".join(x for x in (self.nom, self.dosage, f"({self.forme})") if x)


# Début du dosage dans une dénomination : un nombre suivi d'une unité.
_DEBUT_DOSAGE = re.compile(
    r"\s(?=(?:\d{1,3}(?: \d{3})+|\d+(?:[.,]\d+)?)\s*"
    r"(?:mg|g|µg|microgrammes?|ml|UI|U\.I\.|unités?|%|POUR CENT|mmol)(?![^\W\d_]))",
    re.I,
)


def decouper_denomination(denomination: str) -> tuple[str, str | None]:
    """« VALIUM 10 mg/2 ml, solution injectable » -> (« VALIUM », « 10 mg/2 ml »)."""
    # La virgule d'un nombre décimal (« 0,25 mg ») ne coupe pas.
    avant_virgule = re.split(r",(?!\d)", denomination)[0].strip()
    m = _DEBUT_DOSAGE.search(avant_virgule)
    if not m:
        return avant_virgule, None
    return avant_virgule[: m.start()].strip(), avant_virgule[m.end() :].strip()


def charger_bdpm(chemin: Path) -> list[Medicament]:
    medicaments = []
    with open(chemin, encoding="latin-1", newline="") as f:
        for numero, ligne in enumerate(f, 1):
            colonnes = ligne.rstrip("\r\n").split("\t")
            if len(colonnes) < 3:
                raise ValueError(f"{chemin}, ligne {numero} : format inattendu")
            nom, dosage = decouper_denomination(colonnes[1])
            medicaments.append(
                Medicament(colonnes[0].strip(), nom, dosage, colonnes[2].strip())
            )
    return medicaments


def charger_csv(chemin: Path) -> list[Medicament]:
    with open(chemin, encoding="utf-8-sig", newline="") as f:
        lecteur = csv.DictReader(f)
        manquantes = set(COLONNES) - set(lecteur.fieldnames or [])
        if manquantes:
            raise ValueError(f"{chemin} : colonnes absentes {sorted(manquantes)}")
        return [
            Medicament(
                l["cis"].strip(),
                l["nom"].strip(),
                l["dosage"].strip() or None,
                l["forme"].strip(),
            )
            for l in lecteur
        ]


def charger_referentiel(chemin: Path | None = None) -> list[Medicament]:
    """Charge le fichier donné, sinon la base publique, sinon l'exemple."""
    if chemin is None:
        chemin = BDPM if BDPM.is_file() else EXEMPLE
    chemin = Path(chemin)
    if not chemin.is_file():
        raise FileNotFoundError(f"Référentiel introuvable : {chemin}")
    if chemin.suffix.lower() == ".txt":
        return charger_bdpm(chemin)
    return charger_csv(chemin)
