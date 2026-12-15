"""Fusion des lectures de plusieurs vues du même médicament.

Sur une ampoule, chaque vue ne montre qu'une partie du texte :
    vue 1 « LOT 4F8 », vue 2 « T 4F8921 »  ->  « LOT 4F8921 »

1. On cherche où deux fragments se recouvrent, à quelques erreurs près.
2. Dans la zone commune, chaque vue vote pour chaque caractère, avec un poids
   égal à sa confiance. Sans majorité nette, le caractère devient « ? », et
   extraction.py refusera la valeur.
3. Le vote peut faire disparaître une vraie contradiction (dessus « 1000 mg »,
   dessous « 500 mg »). `trouver_desaccords` relit donc chaque vue seule et
   signale les valeurs incompatibles.
"""

import re
from dataclasses import dataclass

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

from .extraction import MAJORITE, Champs, Ligne, extraire

RECOUVREMENT_MIN = 4  # caractères communs exigés pour relier deux fragments
SIMILARITE_MIN = 80  # sur 100
# Le premier et le dernier caractère d'un fragment sont souvent coupés par le
# bord de l'ampoule : leur vote compte moins.
POIDS_BORD = 0.25
# Confiance à partir de laquelle une valeur lue sur une seule vue peut en
# contredire une autre. Volontairement basse : dans le doute, on vérifie.
CONFIANCE_DESACCORD = 0.3


@dataclass
class _Vote:
    caractere: str  # "" signifie « pas de caractère ici »
    confiance: float
    poids: float


class _Consensus:
    """Ligne en construction : une colonne de votes par caractère."""

    def __init__(self, ligne: Ligne):
        self.colonnes = [[v] for v in _votes(ligne)]

    def _elire(self, colonne: list[_Vote]) -> tuple[str, float]:
        poids: dict[str, float] = {}
        for v in colonne:
            cle = v.caractere.upper()
            poids[cle] = poids.get(cle, 0) + v.poids
        cle = max(poids, key=poids.get)
        total = sum(poids.values())
        if total == 0:  # Tesseract renvoie parfois des mots de confiance nulle
            return "?", 0.0
        part = poids[cle] / total
        if part < MAJORITE:
            # Espace ou rien : sans conséquence, on garde l'espace.
            return (" ", 1.0) if set(poids) <= {"", " "} else ("?", 0.0)
        gagnants = [v for v in colonne if v.caractere.upper() == cle]
        meilleur = max(gagnants, key=lambda v: v.confiance)
        return meilleur.caractere, meilleur.confiance * part

    def ligne(self) -> Ligne:
        elus = [e for e in map(self._elire, self.colonnes) if e[0]]
        return Ligne("".join(c for c, _ in elus), [p for _, p in elus])

    def texte_aligne(self) -> str:
        """Un caractère par colonne, pour garder la correspondance des indices."""
        return "".join(self._elire(c)[0] or "\0" for c in self.colonnes)

    def ajouter(self, ligne: Ligne, zone: tuple[int, int, int, int]):
        a1, a2, b1, b2 = zone
        votes = _votes(ligne)
        ancien = self.texte_aligne()[a1:a2].upper()
        nouveau = ligne.texte[b1:b2].upper()
        milieu = []
        for op in Levenshtein.opcodes(ancien, nouveau):
            cols = self.colonnes[a1 + op.src_start : a1 + op.src_end]
            vs = votes[b1 + op.dest_start : b1 + op.dest_end]
            if op.tag in ("equal", "replace"):
                milieu += [[*c, v] for c, v in zip(cols, vs)]
            elif op.tag == "delete":  # vu avant, absent de la nouvelle vue
                p = _confiance(ligne)
                milieu += [[*c, _Vote("", p, p)] for c in cols]
            else:  # insertion : absent des vues précédentes
                for v in vs:
                    i = min(a1 + op.src_start, len(self.colonnes) - 1)
                    milieu.append(
                        [_Vote("", x.confiance, x.poids) for x in self.colonnes[i]]
                        + [v]
                    )
        self.colonnes = (
            self.colonnes[:a1]
            + [[v] for v in votes[:b1]]
            + milieu
            + self.colonnes[a2:]
            + [[v] for v in votes[b2:]]
        )


def _votes(ligne: Ligne) -> list[_Vote]:
    fin = len(ligne.texte) - 1
    return [
        _Vote(c, p, p * (POIDS_BORD if i in (0, fin) else 1))
        for i, (c, p) in enumerate(zip(ligne.texte, ligne.confiances))
    ]


def _confiance(ligne: Ligne) -> float:
    return sum(ligne.confiances) / max(1, len(ligne.confiances))


def trouver_recouvrement(a: str, b: str):
    """Meilleure zone commune : (score, (début_a, fin_a, début_b, fin_b)) ou None."""
    a, b = a.upper(), b.upper()
    candidats = []

    def proposer(a1, a2, b1, b2):
        za, zb = a[a1:a2], b[b1:b2]
        longueur = min(len(za), len(zb))
        if longueur < RECOUVREMENT_MIN:
            return
        ressemblance = fuzz.ratio(za, zb)
        if ressemblance >= SIMILARITE_MIN:
            # Caractères justes moins caractères faux : entre deux zones, on
            # préfère la plus exacte à la plus longue.
            score = longueur * (2 * ressemblance / 100 - 1)
            candidats.append((score, (a1, a2, b1, b2)))

    proposer(0, len(a), 0, len(b))  # même texte
    for k in range(RECOUVREMENT_MIN, min(len(a), len(b)) + 1):
        proposer(len(a) - k, len(a), 0, k)  # a puis b
        proposer(0, k, len(b) - k, len(b))  # b puis a
    if len(a) >= len(b):  # l'un contient l'autre
        for i in range(len(a) - len(b) + 1):
            proposer(i, i + len(b), 0, len(b))
    else:
        for i in range(len(b) - len(a) + 1):
            proposer(0, len(a), i, i + len(a))
    return max(candidats) if candidats else None


def fusionner(vues: list[list[Ligne]]) -> list[Ligne]:
    """Fusionne les lignes de chaque vue. Les vues doivent être dans l'ordre.

    Deux lignes d'une même vue ne sont jamais fusionnées entre elles.
    """
    consensus: list[_Consensus] = []
    for vue in vues:
        textes = [c.texte_aligne() for c in consensus]
        paires = []
        for i, texte in enumerate(textes):
            for j, ligne in enumerate(vue):
                if trouve := trouver_recouvrement(texte, ligne.texte):
                    paires.append((trouve[0], i, j, trouve[1]))
        pris_i, pris_j = set(), set()
        for _, i, j, zone in sorted(paires, reverse=True):
            if i not in pris_i and j not in pris_j:
                consensus[i].ajouter(vue[j], zone)
                pris_i.add(i)
                pris_j.add(j)
        consensus += [_Consensus(l) for j, l in enumerate(vue) if j not in pris_j]
    return [c.ligne() for c in consensus]


def _compatibles(champ: str, a: str, b: str) -> bool:
    if champ == "lot":  # un lot coupé par le bord d'une ampoule reste compatible
        a, b = (re.sub(r"[^A-Z0-9]", "", x.upper()) for x in (a, b))
        return a in b or b in a
    # « 2026-11 » et « 2026-11-01 », « 10 mg » et « 10 mg/2 ml »
    return any(
        long == court or long.startswith((court + "-", court + "/"))
        for court, long in ((a, b), (b, a))
    )


def trouver_desaccords(vues: list[list[Ligne]], fusion: Champs) -> list[dict]:
    """Valeurs incompatibles entre les vues : [{"champ", "valeurs"}].

    Lot et péremption : deux vues donnent des valeurs différentes. Dosage : une
    dose lue sur une vue a disparu du résultat fusionné (deux doses différentes
    peuvent être normales : plusieurs principes actifs, concentration).
    """
    if len(vues) < 2:
        return []
    par_vue = [extraire(vue) for vue in vues]
    resultat = []
    for champ in ("lot", "peremption"):
        valeurs = []
        for c in par_vue:
            v = getattr(c, champ)
            if v and c.confiances[champ] >= CONFIANCE_DESACCORD and v not in valeurs:
                valeurs.append(v)
        if any(not _compatibles(champ, a, b) for a in valeurs for b in valeurs):
            resultat.append({"champ": champ, "valeurs": valeurs})
    gardees = [d["valeur"] for d in fusion.dosages]
    perdues = []
    for c in par_vue:
        for d in c.dosages:
            v = d["valeur"]
            if (
                d["confiance"] >= CONFIANCE_DESACCORD
                and v not in perdues
                and not any(_compatibles("dosage", v, g) for g in gardees)
            ):
                perdues.append(v)
    if perdues:
        resultat.append({"champ": "dosage", "valeurs": gardees + perdues})
    return resultat
