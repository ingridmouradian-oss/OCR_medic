"""Extraction par règles du nom, du dosage, du lot et de la péremption.

Principe de sécurité : une valeur illisible, incohérente ou contradictoire donne
None. Le caractère « ? » marque un désaccord entre vues (voir multivues.py) ;
aucune valeur contenant ce caractère n'est acceptée.
"""

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field

from rapidfuzz import fuzz

CHAMPS = ("nom", "dosage", "lot", "peremption")

# Part minimale des votes qu'une valeur doit réunir pour être retenue.
MAJORITE = 0.6
# Décote appliquée quand la valeur est déduite sans étiquette explicite.
DECOTE_SANS_ETIQUETTE = 0.6


@dataclass
class Ligne:
    """Ligne de texte, avec une confiance (0 à 1) par caractère."""

    texte: str
    confiances: list[float]

    @classmethod
    def uniforme(cls, texte: str, confiance: float = 1.0) -> "Ligne":
        return cls(texte, [confiance] * len(texte))


@dataclass
class Champs:
    nom: str | None = None
    dosage: str | None = None
    lot: str | None = None
    peremption: str | None = None  # AAAA-MM, ou AAAA-MM-JJ si le jour est imprimé
    # Toutes les doses lisibles, et le texte brut des quantités illisibles :
    # utiles quand il y a plusieurs principes actifs (dosage vaut alors None).
    dosages: list[dict] = field(default_factory=list)
    dosages_illisibles: list[str] = field(default_factory=list)
    confiances: dict[str, float] = field(
        default_factory=lambda: dict.fromkeys(CHAMPS, 0.0)
    )


# --- Outils communs ---------------------------------------------------------


def sans_accents(texte: str) -> str:
    decompose = unicodedata.normalize("NFD", texte)
    return "".join(c for c in decompose if not unicodedata.combining(c))


def _voter(candidats: list[tuple[str, float]]) -> tuple[str | None, float]:
    """Choisit la valeur majoritaire (poids = confiance), ou None si conflit."""
    poids, meilleure = defaultdict(float), defaultdict(float)
    for valeur, confiance in candidats:
        poids[valeur] += confiance
        meilleure[valeur] = max(meilleure[valeur], confiance)
    total = sum(poids.values())
    if not total:
        return None, 0.0
    valeur = max(poids, key=poids.get)
    part = poids[valeur] / total
    if part < MAJORITE:
        return None, 0.0
    return valeur, meilleure[valeur] * part


# --- Péremption -------------------------------------------------------------

_MOIS = {
    "JAN": 1, "FEV": 2, "FEB": 2, "MAR": 3, "AVR": 4, "APR": 4, "MAI": 5,
    "MAY": 5, "JUIN": 6, "JUN": 6, "JUIL": 7, "JUL": 7, "AOU": 8, "AUG": 8,
    "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}  # fmt: skip

# Chiffre, ou lettre que l'OCR confond souvent avec un chiffre.
_C = r"[0-9OQIl|SB]"
_CORRECTION = str.maketrans("OQIl|SB", "0011158")
_SEP = r"\s*[/.\-\s]\s*"
_DEBUT, _FIN = r"(?<![A-Za-z0-9?/.\-])", r"(?![A-Za-z0-9?]|[/.\-][0-9?])"

_DATE = re.compile(
    _DEBUT
    + "(?:"
    + rf"(?P<j>{_C}{{2}}){_SEP}(?P<jm>{_C}{{2}}){_SEP}(?P<ja>(?:20)?{_C}{{2}})"
    + rf"|(?P<ia>20{_C}{{2}}){_SEP}(?P<im>{_C}{{2}})(?:{_SEP}(?P<ij>{_C}{{2}}))?"
    + rf"|(?P<m>{_C}{{1,2}}){_SEP}(?P<a>2[0O]{_C}{{2}}|{_C}{{2}})"
    + r"|(?P<lm>[A-Za-z]{3,9})\.?[\s/.\-]*(?P<la>20[0-9]{2}|[0-9]{2})"
    + rf"|(?P<cm>[0O1I]{_C})(?P<ca>20{_C}{{2}})"
    + ")"
    + _FIN
)
# « EXP » est souvent lu « EX8 », « EXR » ou « ÈXP ».
_ETIQUETTE_EXP = re.compile(
    r"(?<![A-Za-z])(?:EXP(?:IRY|IRE|\.?\s*DATE)?|[EÉÈÊ]X[PR8]|P[EÉ]R(?:EMPTION)?|"
    r"UT(?:ILISER)?\.?\s*AV(?:ANT)?|USE\s*BY)(?![A-Za-z])[\s.:;]*",
    re.I,
)
_ETIQUETTE_FAB = re.compile(r"(?<![A-Za-z])(?:FAB|MFG|MFD|MAN)[A-Z]*[\s.:]*$", re.I)


def _lire_date(m: re.Match) -> str | None:
    def entier(groupe: str) -> int:
        return int(m[groupe].translate(_CORRECTION))

    jour = None
    if m["j"]:
        jour, mois, annee = entier("j"), entier("jm"), entier("ja")
    elif m["ia"]:
        mois, annee = entier("im"), entier("ia")
        jour = entier("ij") if m["ij"] else None
    elif m["m"]:
        # Au moins un vrai chiffre : évite de lire une date dans un mot.
        if not re.search(r"\d", m["m"] + m["a"]):
            return None
        mois, annee = entier("m"), entier("a")
    elif m["lm"]:
        lettres = sans_accents(m["lm"]).upper()
        mois = _MOIS.get(lettres[:4]) or _MOIS.get(lettres[:3])
        annee = int(m["la"])
    else:
        mois, annee = entier("cm"), entier("ca")

    if annee < 100:
        annee += 2000
    if not mois or not 1 <= mois <= 12 or not 2015 <= annee <= 2045:
        return None
    if jour is None:
        return f"{annee}-{mois:02d}"
    return f"{annee}-{mois:02d}-{jour:02d}" if 1 <= jour <= 31 else None


def normaliser_date(texte: str) -> str | None:
    """« 5-27 », « 05/2027 », « MAI 2027 » -> « 2027-05 » (format ISO)."""
    m = _DATE.fullmatch(texte.strip())
    return _lire_date(m) if m else None


def _dates(texte: str):
    """Dates valides du texte. Après un faux départ (« EXP 02 » lu comme un mois
    en lettres), la recherche reprend au caractère suivant."""
    position = 0
    while m := _DATE.search(texte, position):
        valeur = _lire_date(m)
        position = m.end() if valeur else m.start() + 1
        if valeur:
            yield m, valeur


def extraire_peremption(texte: str, confiances: list[float]):
    etiquetees, autres = [], []
    # « EXP.092025 » : la ponctuation de l'étiquette ne fait pas partie de la
    # date. Même longueur, pour garder les confiances alignées.
    texte = _ETIQUETTE_EXP.sub(lambda m: re.sub(r"[.:;]", " ", m[0]), texte)
    for m, valeur in _dates(texte):
        avant = texte[: m.start()]
        if _ETIQUETTE_FAB.search(avant):
            continue
        confiance = min(confiances[m.start() : m.end()])
        derniere = None
        for derniere in _ETIQUETTE_EXP.finditer(avant):
            pass
        # L'étiquette précède la date, au plus séparée par le numéro de lot
        # (présentation « LOT EXP » puis « A1234 05/2027 »).
        entre = avant[derniere.end() :] if derniere else None
        if entre is not None and (
            not entre.strip() or re.fullmatch(r"[A-Z0-9\-]{3,15}\s+", entre)
        ):
            etiquetees.append((valeur, confiance))
        # Sans étiquette, « 12 26 » et « 102028 » (un code ?) sont trop ambigus.
        elif not m["cm"] and not re.fullmatch(r"\S{1,2}\s+\S{2}", m[0]):
            autres.append((valeur, confiance * DECOTE_SANS_ETIQUETTE))
    if etiquetees:
        return _voter(etiquetees)
    # Une étiquette EXP sans date lisible : ne pas prendre une autre date.
    if _ETIQUETTE_EXP.search(texte):
        return None, 0.0
    return _voter(autres)


# --- Lot --------------------------------------------------------------------

_VALEUR_LOT = (
    r"(?P<lot>[A-Z]{1,3} [0-9]{2,10}|[A-Z0-9][A-Z0-9\-/]{2,14})(?![A-Z0-9?]|[/.\-][0-9])"
)
_LOT = re.compile(
    r"(?<![A-Za-z0-9])(?:L[O0?]T|BATCH|L(?=\s*[.:]))"
    r"\s*(?:N\s*[°ºo]\.?)?[\s.:;\-]*"
    r"(?:(?:EXP|PER)\b[\s.:/]*)?" + _VALEUR_LOT,
    re.I,
)
# « LOT » dont le L est mal lu (« 1OT ») ou perdu (« OT; »). Dans ce second cas,
# la ponctuation est exigée : « OT » seul peut être la fin d'un autre mot.
_ETIQUETTE_LOT_ABIMEE = r"(?<![A-Za-z0-9])(?:[1I|]OT(?![A-Za-z])|[F\[]?OT(?=[ \t]*[:;]))"
_LOT_ABIME = re.compile(_ETIQUETTE_LOT_ABIMEE + r"[ \t.:;\-]*" + _VALEUR_LOT, re.I)
_ETIQUETTE_LOT = re.compile(
    r"(?<![A-Za-z0-9])(?:(?:L[O0?]T|BATCH)(?![A-Za-z])|L(?=\s*[.:]))|" + _ETIQUETTE_LOT_ABIMEE,
    re.I,
)
# Étiquette EXP bien ou mal lue au début d'une valeur : « LOT EX8 092025 ».
_DEBUT_EXP = re.compile(r"[E6]X[PR8]")

# Lot imprimé sans étiquette, seul après la date : « 02 2027 F30123 ». Forme
# stricte (lettres et chiffres, au moins 5 caractères, en capitales) : une lettre
# isolée (« 02 2027 R ») est un lot tronqué.
_LOT_APRES_DATE = re.compile(
    r"[ \t]+(?!CI[PS]|EAN|REF|AMM|FAB|MF[GD]|MAN)"
    r"(?P<lot>[A-Z]{1,3}[0-9]{4,10}|[0-9]{1,3}(?!M?G|ML|U[GI])[A-Z]{1,2}[0-9]{3,8})[ \t]*(?=\n|$)"
)


def _lot_plausible(texte: str, m: re.Match) -> bool:
    valeur = m["lot"].upper()
    return bool(
        re.search(r"\d", valeur)
        and not _DEBUT_EXP.match(valeur)
        and not _DATE.match(texte, m.start("lot"))
        and not _DOSAGE.match(texte[m.start("lot") :])
    )


def _lots_apres_date(texte: str, confiances: list[float]) -> list[tuple[str, float]]:
    """Lots sans étiquette, juste après la date retenue comme péremption."""
    peremption, _ = extraire_peremption(texte, confiances)
    candidats = []
    for d, valeur in _dates(texte):
        if valeur != peremption or _ETIQUETTE_FAB.search(texte[: d.start()]):
            continue
        m = _LOT_APRES_DATE.match(texte, d.end())
        if m and _lot_plausible(texte, m):
            confiance = min(confiances[d.start() : m.end("lot")])
            candidats.append((m["lot"], confiance * DECOTE_SANS_ETIQUETTE))
    return candidats


def extraire_lot(texte: str, confiances: list[float]):
    candidats = []
    for motif in (_LOT, _LOT_ABIME):
        for m in motif.finditer(texte):
            valeur = m["lot"].upper().rstrip("-/")
            # Étiquette abîmée : la valeur doit clairement ressembler à un lot.
            if motif is _LOT_ABIME and (len(valeur) < 5 or len(re.findall(r"\d", valeur)) < 3):
                continue
            if _lot_plausible(texte, m):
                candidats.append((valeur, min(confiances[m.start("lot") : m.end("lot")])))
    # Une étiquette LOT sans valeur lisible : ne pas prendre un autre code.
    if not candidats and not _ETIQUETTE_LOT.search(texte):
        candidats = _lots_apres_date(texte, confiances)
    return _voter(candidats)


# --- Dosage -----------------------------------------------------------------

# Pas de correction O -> 0 ici : « 4.00mg » lu « 4Oomg » donnerait 400 mg.
_NOMBRE = r"(?:\d{1,3} 000|\d+(?:[.,]\d+)?)"
_UNITE = r"(?:m[gq8]|[µμu]g|mcg|g|ml|U\.?I\.?|mmol|%)"
_DOSAGE = re.compile(
    rf"(?<![A-Za-z0-9?.,/])(?<![0-9][.,])(?P<n1>{_NOMBRE})\s?(?P<u1>{_UNITE})"
    rf"(?:\s?/\s?(?P<n2>{_NOMBRE})?\s?(?P<u2>{_UNITE}))?(?![A-Za-z0-9?])",
    re.I,
)
_UNITES = {
    "mq": "mg", "m8": "mg",  # g mal lu
    "ug": "µg", "μg": "µg", "mcg": "µg", "ui": "UI", "u.i.": "UI",
}  # fmt: skip


def _nombre(texte: str) -> str | None:
    texte = texte.replace(" ", "").replace(".", ",")
    # « 05 mg » est sans doute « 0,5 mg » dont la virgule est perdue : on refuse.
    if re.match(r"0\d", texte) or not float(texte.replace(",", ".")):
        return None
    if "," in texte:  # « 4,00 » -> « 4 », « 0,50 » -> « 0,5 »
        texte = texte.rstrip("0").rstrip(",")
    return texte


def _lire_dosage(m: re.Match) -> str | None:
    def unite(brute: str) -> str:
        return _UNITES.get(brute.lower(), brute.lower())

    n1 = _nombre(m["n1"])
    if n1 is None:
        return None
    resultat = f"{n1} {unite(m['u1'])}"
    if m["u2"]:
        n2 = _nombre(m["n2"]) if m["n2"] else ""
        if n2 is None:
            return None
        resultat += "/" + f"{n2} {unite(m['u2'])}".strip()
    return resultat


def normaliser_dosage(texte: str) -> str | None:
    m = _DOSAGE.fullmatch(texte.strip())
    return _lire_dosage(m) if m else None


# Nombre suivi d'une unité commençant par m (mg, ml, mmol...), même mal lue.
_QUANTITE_DOUTEUSE = re.compile(r"(?<![A-Za-z])\d[\dOoCQ.,]*\s?[mM][A-Za-z]?(?![A-Za-z])")


def _illisibles(texte: str) -> list[str]:
    lisibles = {m.span() for m in _DOSAGE.finditer(texte) if _lire_dosage(m)}
    return [
        m[0]
        for m in _QUANTITE_DOUTEUSE.finditer(texte)
        if not any(a <= m.start() and m.end() <= b for a, b in lisibles)
    ]


def lister_dosages(texte: str, confiances: list[float]):
    """Doses lisibles [{valeur, confiance}] (sans doublon) et quantités illisibles."""
    meilleures: dict[str, float] = {}
    for m in _DOSAGE.finditer(texte):
        if valeur := _lire_dosage(m):
            confiance = min(confiances[m.start() : m.end()])
            meilleures[valeur] = max(confiance, meilleures.get(valeur, 0.0))
    doses = [{"valeur": v, "confiance": round(c, 3)} for v, c in meilleures.items()]
    return doses, _illisibles(texte)


def extraire_dosage(texte: str, confiances: list[float]):
    # Une quantité illisible (« 4Oomg », « 50.00 mi ») peut être un autre
    # principe actif : renvoyer le reste donnerait un dosage incomplet.
    if _illisibles(texte):
        return None, 0.0
    # Priorité : concentration ou association (mg/ml), puis masse ou %,
    # puis volume seul (souvent la contenance de l'ampoule).
    groupes: tuple[list, list, list] = ([], [], [])
    for m in _DOSAGE.finditer(texte):
        valeur = _lire_dosage(m)
        if valeur is None:
            continue
        rang = 0 if m["u2"] else (2 if m["u1"].lower() == "ml" else 1)
        groupes[rang].append((valeur, min(confiances[m.start() : m.end()])))
    for groupe in groupes:
        if groupe:
            return _voter(groupe)
    return None, 0.0


# --- Nom --------------------------------------------------------------------

_MOTS_EXCLUS = set(
    "LOT EXP PER FAB MFG BATCH COMPRIME COMPRIMES GELULE GELULES SOLUTION "
    "INJECTABLE AMPOULE VOIE ORALE PELLICULE SECABLE LABORATOIRE LABORATOIRES "
    "POUR PERFUSION BUVABLE IV IM SC DATE".split()
)
SCORE_NOM = 85
ECART_NOM = 8


def _mots(texte: str) -> list[str]:
    return re.findall(r"[A-Z0-9]+", sans_accents(texte).upper())


def _mot_lu(attendu: str, lu: str) -> bool:
    # Un mot court (« C », « LP ») doit être lu exactement, sinon « ASPIRINA 500 »
    # deviendrait « ASPIRINA C ».
    if len(attendu) < 4:
        return attendu == lu
    return fuzz.ratio(attendu, lu) >= SCORE_NOM


def _prolonger(nom: str, noms_connus: list[str], lignes: list[Ligne]) -> str:
    """Préfère un nom plus long de la liste (« ASPIRINA » -> « ASPIRINA C »)
    si tous ses mots sont lus à la suite dans une même ligne."""
    debut = _mots(nom)
    plus_longs = [
        n for n in noms_connus
        if len(m := _mots(n)) > len(debut) and m[: len(debut)] == debut
    ]  # fmt: skip
    for long in sorted(plus_longs, key=lambda n: len(_mots(n)), reverse=True):
        cible = _mots(long)
        for ligne in lignes:
            lus = _mots(ligne.texte)
            for i in range(len(lus) - len(cible) + 1):
                if all(_mot_lu(a, b) for a, b in zip(cible, lus[i:])):
                    return long
    return nom


def extraire_nom(lignes: list[Ligne], noms_connus: list[str] | None = None):
    """Avec une liste : nom le plus proche, s'il est net. Sans : heuristique."""
    candidats = []
    for ligne in lignes:
        for m in re.finditer(r"[^\W\d_]{4,}(?:[ \-][^\W\d_]{4,})*", ligne.texte):
            mots = re.split(r"[ \-]", sans_accents(m[0]).upper())
            if any(mot in _MOTS_EXCLUS for mot in mots):
                continue
            confiances = ligne.confiances[m.start() : m.end()]
            candidats.append((m[0].upper(), sum(confiances) / len(confiances)))
    if not candidats:
        return None, 0.0

    if noms_connus:
        scores = []
        for nom in noms_connus:
            cible = sans_accents(nom).upper()
            scores.append(
                max(
                    (fuzz.ratio(sans_accents(t), cible) / 100 * c,
                     fuzz.ratio(sans_accents(t), cible), nom)
                    for t, c in candidats
                )
            )  # fmt: skip
        scores.sort(key=lambda s: s[1], reverse=True)
        confiance, score, nom = scores[0]
        # Deux noms connus trop proches : ne pas trancher.
        if score < SCORE_NOM or (
            len(scores) > 1 and score - scores[1][1] < ECART_NOM
        ):
            return None, 0.0
        return _prolonger(nom, noms_connus, lignes), confiance

    nom, confiance = max(candidats, key=lambda c: len(c[0]) * c[1])
    return nom, confiance * DECOTE_SANS_ETIQUETTE


# --- Entrée principale ------------------------------------------------------


def extraire(lignes: list[Ligne], noms_connus: list[str] | None = None) -> Champs:
    texte = "\n".join(ligne.texte for ligne in lignes)
    confiances: list[float] = []
    for ligne in lignes:
        confiances += [*ligne.confiances, 1.0]  # 1.0 pour le saut de ligne

    resultat = Champs()
    for champ, (valeur, confiance) in {
        "nom": extraire_nom(lignes, noms_connus),
        "dosage": extraire_dosage(texte, confiances),
        "lot": extraire_lot(texte, confiances),
        "peremption": extraire_peremption(texte, confiances),
    }.items():
        setattr(resultat, champ, valeur)
        resultat.confiances[champ] = round(confiance, 3)
    resultat.dosages, resultat.dosages_illisibles = lister_dosages(texte, confiances)
    return resultat
