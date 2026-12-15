"""Suivi d'une préparation : un compteur par ligne de la liste du patient.

Chaque unité CONFORME ajoute 1 à sa ligne. Si la ligne est déjà complète, la
décision devient A_VERIFIER (« unité en trop »). L'état est écrit en JSON après
chaque unité, ce qui permet de reprendre après un redémarrage.

Au moindre doute sur le compteur (état illisible, écriture impossible, quantité
absente de la liste), l'unité n'est pas comptée et part à vérifier.
"""

import copy
import json
import os
import re
from datetime import datetime
from pathlib import Path

from .verification import A_VERIFIER, CONFORME

DOSSIER = Path(__file__).resolve().parent.parent / "data" / "preparations"
VERSION = "1.0"


class ErreurPreparation(ValueError):
    """État illisible, ou qui ne correspond pas à la liste du patient."""


def _maintenant() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _quantite(ligne: dict) -> int | None:
    """Nombre d'unités attendues ; None si la liste ne le dit pas clairement."""
    q = ligne.get("quantite")
    return q if type(q) is int and q >= 1 else None


def _identite(ligne: dict) -> tuple:
    return ligne.get("nom"), ligne.get("dosage")


def _entier_positif(valeur) -> bool:
    return type(valeur) is int and valeur >= 0


def _chemin(patient_id, dossier: str | Path | None) -> Path:
    return Path(dossier or DOSSIER) / (re.sub(r"[^A-Za-z0-9_-]", "_", str(patient_id)) + ".json")


class Preparation:
    def __init__(self, prescription: dict, dossier: str | Path | None = None):
        """Reprend la préparation enregistrée pour ce patient, ou en ouvre une."""
        self.patient_id = prescription["patient_id"]
        self.chemin = _chemin(self.patient_id, dossier)
        self._vierge = {
            "version": VERSION,
            "patient_id": self.patient_id,
            "debut": _maintenant(),
            "maj": None,
            "lignes": [
                {"nom": l["nom"], "dosage": l.get("dosage"), "attendu": _quantite(l),
                 "valide": 0, "en_trop": 0}
                for l in prescription["medicaments"]
            ],
            "empreintes": [],
        }  # fmt: skip
        self._enregistree = self.chemin.exists()
        self.reprise = self._enregistree
        self._avant = None  # état d'avant la dernière unité, pour annuler()
        self.etat = self._lire() if self._enregistree else copy.deepcopy(self._vierge)

    # --- Fichier ------------------------------------------------------------

    def _lire(self) -> dict:
        try:
            etat = json.loads(self.chemin.read_text(encoding="utf-8"))
            lignes = etat["lignes"]
            valide = (
                etat["version"] == VERSION
                and isinstance(etat["empreintes"], list)
                and all(_entier_positif(l["valide"]) and _entier_positif(l["en_trop"])
                        and l["valide"] <= (l["attendu"] or 0) for l in lignes)
            )  # fmt: skip
            attendues = [(*_identite(l), l["attendu"]) for l in lignes]
            patient = etat["patient_id"]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            raise ErreurPreparation(f"État de préparation illisible ({self.chemin}) : {e}") from e
        if not valide:
            raise ErreurPreparation(f"État de préparation incohérent ({self.chemin})")
        if patient != self.patient_id:
            raise ErreurPreparation(f"{self.chemin} appartient à un autre patient")
        if attendues != [(*_identite(l), l["attendu"]) for l in self._vierge["lignes"]]:
            raise ErreurPreparation(
                "La liste du patient a changé depuis le début de la préparation : "
                "commencer une nouvelle préparation"
            )
        return etat

    def _ecrire(self, etat: dict) -> None:
        """Écriture atomique : une coupure laisse l'ancien état ou le nouveau."""
        etat["maj"] = _maintenant()
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        provisoire = self.chemin.with_suffix(".tmp")
        with open(provisoire, "w", encoding="utf-8") as f:
            json.dump(etat, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(provisoire, self.chemin)
        self.etat, self._enregistree = etat, True

    # --- Compteur -----------------------------------------------------------

    def compter(self, decision: dict, empreinte: str | None = None) -> dict:
        """Compte l'unité si elle est CONFORME. Renvoie la décision finale.

        À appeler AVANT d'écrire la trace, pour qu'elle porte le statut final.
        `empreinte` identifie les photos : les mêmes ne comptent qu'une fois.
        """
        self._avant = None
        if decision.get("statut") != CONFORME:
            return decision
        try:
            return self._compter(decision, empreinte)
        except (OSError, ErreurPreparation) as e:
            return _a_verifier(decision, "PREPARATION_INDISPONIBLE",
                               f"Compteur de la préparation inutilisable : {e}")  # fmt: skip

    def _compter(self, decision: dict, empreinte: str | None) -> dict:
        if decision.get("patient_id") != self.patient_id:
            raise ErreurPreparation("la décision concerne un autre patient")
        # Relu à chaque fois : l'interface et le poste partagent ce fichier.
        # Un fichier disparu en cours de route est une erreur, pas un retour à zéro.
        if self._enregistree or self.chemin.exists():
            etat = self._lire()
        else:
            etat = copy.deepcopy(self.etat)
        avant = copy.deepcopy(etat)

        if empreinte and empreinte in etat["empreintes"]:
            return _a_verifier(decision, "DEJA_COMPTE",
                               "Ces photos ont déjà servi dans cette préparation")  # fmt: skip
        cible = _identite(decision.get("ligne_prescription") or {})
        lignes = [l for l in etat["lignes"] if _identite(l) == cible]
        if not lignes:
            raise ErreurPreparation("ligne de la liste introuvable")
        if any(l["attendu"] is None for l in lignes):
            return _a_verifier(decision, "QUANTITE_INCONNUE",
                               f"Quantité absente ou invalide dans la liste pour {cible[0]}")  # fmt: skip

        # Un même médicament peut occuper deux lignes : on remplit la première
        # qui n'est pas complète.
        ligne = next((l for l in lignes if l["valide"] < l["attendu"]), None)
        if ligne is None:
            ligne = lignes[-1]
            ligne["en_trop"] += 1
            decision = _a_verifier(
                decision, "UNITE_EN_TROP",
                f"Unité en trop : {ligne['nom']} est déjà complet "
                f"({ligne['valide']}/{ligne['attendu']})",
            )  # fmt: skip
        else:
            ligne["valide"] += 1
        if empreinte:
            etat["empreintes"].append(empreinte)
        self._ecrire(etat)
        self._avant = avant
        return decision | {"compteur": {k: ligne[k] for k in ("nom", "valide", "attendu")}}

    def annuler(self) -> None:
        """Retire la dernière unité comptée (trace ou réponse impossible)."""
        if self._avant is not None:
            avant, self._avant = self._avant, None
            self._ecrire(avant)

    # --- Bilan --------------------------------------------------------------

    def bilan(self) -> dict:
        """Lignes complètes, incomplètes (avec ce qui manque) et unités en trop."""
        completes, incompletes, en_trop = [], [], []
        for l in self.etat["lignes"]:
            resume = {k: l[k] for k in ("nom", "dosage", "attendu", "valide")}
            if l["attendu"] is not None and l["valide"] == l["attendu"]:
                completes.append(resume)
            else:
                manquant = None if l["attendu"] is None else l["attendu"] - l["valide"]
                incompletes.append(resume | {"manquant": manquant})
            if l["en_trop"]:
                en_trop.append(resume | {"en_trop": l["en_trop"]})
        return {
            "patient_id": self.patient_id,
            "terminee": not incompletes,
            "completes": completes,
            "incompletes": incompletes,
            "en_trop": en_trop,
        }


def nouvelle_preparation(prescription: dict, dossier: str | Path | None = None) -> Preparation:
    """Repart de zéro. L'ancien état est gardé dans le sous-dossier archives/."""
    chemin = _chemin(prescription["patient_id"], dossier)
    if chemin.exists():
        archives = chemin.parent / "archives"
        archives.mkdir(exist_ok=True)
        date = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        os.replace(chemin, archives / f"{chemin.stem}_{date}.json")
    return Preparation(prescription, dossier)


def _a_verifier(decision: dict, code: str, message: str) -> dict:
    raison = {"code": code, "gravite": A_VERIFIER, "message": message}
    return decision | {"statut": A_VERIFIER, "raisons": [*decision.get("raisons", []), raison]}


def texte_bilan(bilan: dict) -> str:
    """Bilan lisible dans un terminal."""

    def ligne(l: dict) -> str:
        return f"{l['nom']} {l['dosage'] or ''} : {l['valide']}/{l['attendu'] or '?'}"

    textes = [f"Préparation {'COMPLÈTE' if bilan['terminee'] else 'INCOMPLÈTE'}"
              f" (patient {bilan['patient_id']})"]  # fmt: skip
    textes += [f"  complet    {ligne(l)}" for l in bilan["completes"]]
    textes += [f"  incomplet  {ligne(l)}" for l in bilan["incompletes"]]
    textes += [f"  en trop    {l['nom']} {l['dosage'] or ''} : {l['en_trop']}"
               for l in bilan["en_trop"]]  # fmt: skip
    return "\n".join(textes)
