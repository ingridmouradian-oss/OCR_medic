"""Champs lus sur le médicament, sous une forme qu'on peut comparer.

Les règles de lecture (lot, péremption, dosage dans le texte OCR) sont celles de
vision_ocr/extraction.py : ce module les réutilise au lieu de les recopier, pour
qu'il n'y ait qu'une version à corriger. Il ajoute :

- la lecture d'un dosage en doses comparables (« 10 mg/2 ml » = 5 mg/ml) ;
- la comparaison exacte des doses lues avec les doses attendues ;
- la date de fin de validité d'une péremption ISO.

Les confusions O/0, I/1, S/5, B/8 ne sont corrigées que dans les dates et les
lots (vision_ocr), jamais dans un dosage : « 4.00mg » lu « 4Oomg » donnerait
400 mg.
"""

import calendar
import math
import re
from dataclasses import dataclass
from datetime import date

from vision_ocr.extraction import Ligne, extraire

# --- Lecture d'un texte brut ------------------------------------------------


def extraire_texte(texte_brut: str, noms_connus: list[str] | None = None) -> dict:
    """Champs d'un texte OCR brut, au format JSON de vision_ocr.

    Sans les confiances par caractère de l'OCR, chaque caractère compte pour 1.
    """
    lignes = [Ligne.uniforme(t) for t in texte_brut.splitlines() if t.strip()]
    champs = extraire(lignes, noms_connus)
    return {
        "nom": champs.nom,
        "dosage": champs.dosage,
        "dosages": champs.dosages,
        "dosages_illisibles": champs.dosages_illisibles,
        "lot": champs.lot,
        "peremption": champs.peremption,
        "confiance": champs.confiances,
        "texte_brut": texte_brut,
    }


# --- Doses ------------------------------------------------------------------


@dataclass(frozen=True)
class Dose:
    """Quantité de principe actif, éventuellement rapportée à un volume.

    quantite est dans l'unité canonique : mg (masses), UI, %, mmol, ml (volume
    seul, c'est-à-dire la contenance).
    """

    quantite: float
    unite: str
    volume_ml: float | None = None

    @property
    def concentration(self) -> float | None:
        return self.quantite / self.volume_ml if self.volume_ml else None

    def __str__(self) -> str:
        q = f"{self.quantite:g}".replace(".", ",")
        if self.volume_ml is None:
            return f"{q} {self.unite}"
        return f"{q} {self.unite}/{self.volume_ml:g} ml".replace(".", ",")


# Unité lue -> (unité canonique, facteur de conversion)
_UNITES = {
    "mg": ("mg", 1.0),
    "mq": ("mg", 1.0),
    "g": ("mg", 1000.0),
    "µg": ("mg", 0.001),
    "μg": ("mg", 0.001),
    "ug": ("mg", 0.001),
    "mcg": ("mg", 0.001),
    "microgramme": ("mg", 0.001),
    "microgrammes": ("mg", 0.001),
    "ui": ("UI", 1.0),
    "u.i.": ("UI", 1.0),
    "u.i": ("UI", 1.0),
    "unités internationales": ("UI", 1.0),
    "unité internationale": ("UI", 1.0),
    "unités": ("UI", 1.0),
    "unite": ("UI", 1.0),
    "unites": ("UI", 1.0),
    "%": ("%", 1.0),
    "pour cent": ("%", 1.0),
    "mmol": ("mmol", 1.0),
    "ml": ("ml", 1.0),
}
_MOTIF_UNITE = "|".join(
    re.escape(u) for u in sorted(_UNITES, key=len, reverse=True)
)
_QUANTITE = re.compile(
    rf"(?<![\w.,])(?P<nombre>\d{{1,3}}(?: \d{{3}})+|\d+(?:[.,]\d+)?)\s*"
    rf"(?P<unite>{_MOTIF_UNITE})(?![^\W\d_])",
    re.I,
)


def _nombre(texte: str) -> float:
    return float(texte.replace(" ", "").replace(",", "."))


def lire_doses(texte: str | None) -> list[Dose]:
    """« 4 mg/50 mg par 10 ml » -> [4 mg/10 ml, 50 mg/10 ml].

    - Un volume précédé de « / », « par » ou « pour » s'applique aux quantités
      qui le précèdent : « 10 mg/2 ml » est une concentration.
    - Deux masses séparées par « / » ou « + » sont deux principes actifs
      (« 1 g/125 mg »).
    - Le texte entre parenthèses est ignoré : « 4 000 UI (40 mg)/0,4 ml » est
      une équivalence, pas un second principe actif.
    - Un volume seul, sans autre quantité, est renvoyé comme dose en ml.
    """
    if not texte:
        return []
    texte = re.sub(r"\([^)]*\)", " ", texte)
    # « 10 mg/mL » : le volume sans nombre vaut 1 ml.
    texte = re.sub(r"(/|\bpar\b|\bpour\b)\s*(?=ml(?![^\W\d_]))", r"\1 1 ", texte, flags=re.I)
    actives: list[Dose] = []  # quantités en attente d'un volume éventuel
    resultat: list[Dose] = []
    volumes: list[Dose] = []
    position = 0
    for m in _QUANTITE.finditer(texte):
        entre = texte[position : m.start()].lower()
        position = m.end()
        unite, facteur = _UNITES[m["unite"].lower()]
        valeur = _nombre(m["nombre"]) * facteur
        if unite != "ml":
            actives.append(Dose(valeur, unite))
            continue
        if actives and re.search(r"(/|\bpar\b|\bpour\b)\s*$", entre):
            resultat += [Dose(a.quantite, a.unite, valeur) for a in actives]
            actives = []
        else:
            volumes.append(Dose(valeur, "ml"))
    resultat += actives
    return resultat or volumes


def _egal(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-6)


def correspond(attendue: Dose, lue: Dose) -> bool:
    """Égalité EXACTE (après conversion d'unités), jamais approchée.

    Une dose lue correspond si elle donne la même quantité, ou la même
    concentration quand les deux sont rapportées à un volume :
    10 mg/2 ml attendue <- « 10 mg » ou « 5 mg/ml » ou « 10 mg/2 ml ».
    """
    if attendue.unite != lue.unite:
        return False
    if lue.volume_ml is None or attendue.volume_ml is None:
        return _egal(attendue.quantite, lue.quantite)
    return _egal(attendue.concentration, lue.concentration) or (
        _egal(attendue.quantite, lue.quantite)
        and _egal(attendue.volume_ml, lue.volume_ml)
    )


def meme_dosage(a: str | None, b: str | None) -> bool:
    """Deux dosages écrits décrivent-ils la même présentation ?

    « 10 mg/2 ml » = « 5 mg/ml », mais « 10 mg » (comprimé) != « 10 mg/2 ml ».
    """
    da, db = lire_doses(a), lire_doses(b)

    def egales(x: Dose, y: Dose) -> bool:
        if x.unite != y.unite or (x.volume_ml is None) != (y.volume_ml is None):
            return False
        if x.volume_ml is None:
            return _egal(x.quantite, y.quantite)
        return _egal(x.concentration, y.concentration)

    return bool(da) and len(da) == len(db) and all(
        any(egales(x, y) for y in db) for x in da
    )


@dataclass
class ComparaisonDoses:
    attendues: list[Dose]
    trouvees: list[Dose]  # attendues retrouvées dans la lecture
    manquantes: list[Dose]  # attendues non retrouvées
    inexpliquees: list[tuple[Dose, float]]  # lues, ne correspondant à rien
    illisibles: list[str]  # quantités que l'OCR n'a pas su lire

    @property
    def confirmee(self) -> bool:
        return bool(self.attendues) and not (
            self.manquantes or self.inexpliquees or self.illisibles
        )


def comparer_doses(
    attendues: list[Dose],
    lues: list[tuple[Dose, float]],
    illisibles: list[str] | None = None,
) -> ComparaisonDoses:
    """lues : (dose, confiance). Un volume lu égal au volume attendu est normal."""
    trouvees = [a for a in attendues if any(correspond(a, d) for d, _ in lues)]
    volumes = {a.volume_ml for a in attendues if a.volume_ml}
    inexpliquees = [
        (d, c)
        for d, c in lues
        if not any(correspond(a, d) for a in attendues)
        and not (d.unite == "ml" and any(_egal(d.quantite, v) for v in volumes))
    ]
    return ComparaisonDoses(
        attendues=attendues,
        trouvees=trouvees,
        manquantes=[a for a in attendues if a not in trouvees],
        inexpliquees=inexpliquees,
        illisibles=list(illisibles or []),
    )


def doses_lues(lecture: dict) -> list[tuple[Dose, float]]:
    """Doses de la lecture vision_ocr, avec leur confiance."""
    resultat = []
    for entree in lecture.get("dosages") or []:
        for dose in lire_doses(entree["valeur"]):
            resultat.append((dose, float(entree.get("confiance", 0.0))))
    return resultat


# --- Péremption -------------------------------------------------------------

_ISO = re.compile(r"(?P<a>\d{4})-(?P<m>\d{2})(?:-(?P<j>\d{2}))?")


def fin_de_validite(peremption: str | None) -> date | None:
    """« 2027-05 » -> 31/05/2027 (valable jusqu'à la fin du mois) ;
    « 2026-11-01 » -> 01/11/2026."""
    m = _ISO.fullmatch(peremption or "")
    if not m:
        return None
    annee, mois = int(m["a"]), int(m["m"])
    if not 1 <= mois <= 12:
        return None
    jour = int(m["j"]) if m["j"] else calendar.monthrange(annee, mois)[1]
    try:
        return date(annee, mois, jour)
    except ValueError:
        return None


def ajouter_mois(jour: date, mois: int) -> date:
    total = jour.month - 1 + mois
    annee, mois_final = jour.year + total // 12, total % 12 + 1
    dernier = calendar.monthrange(annee, mois_final)[1]
    return date(annee, mois_final, min(jour.day, dernier))
