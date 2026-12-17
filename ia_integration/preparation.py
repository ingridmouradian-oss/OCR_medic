"""Suivi d'une préparation : un compteur par ligne de la liste du patient.

Chaque unité CONFORME ajoute 1 à sa ligne. Si la ligne est déjà complète, la
décision devient A_VERIFIER (« unité en trop »).

Les unités A_VERIFIER et NON_CONFORME vont dans une file d'attente, sans bloquer
la suite : une personne les accepte (A_VERIFIER seulement) ou les écarte plus
tard, avec son nom et un motif. L'état est écrit en JSON après
chaque unité, ce qui permet de reprendre après un redémarrage.

Le lot et la péremption de chaque boîte peuvent être saisis avant de commencer : ils
servent pour les unités découpées, où ils ne sont pas imprimés.

Au moindre doute sur le compteur (état illisible, écriture impossible, quantité
absente de la liste), l'unité n'est pas comptée et part à vérifier.
"""

import copy
import json
import os
import re
import uuid
from datetime import date, datetime
from pathlib import Path

from vision_ocr.extraction import normaliser_date

from .extraction import fin_de_validite
from .verification import A_VERIFIER, CONFORME, NON_CONFORME

DOSSIER = Path(__file__).resolve().parent.parent / "data" / "preparations"
VERSION = "1.0"
# Statuts écrits dans la traçabilité après une décision humaine.
ACCEPTE_MAIN, ECARTE_MAIN = "ACCEPTE_A_LA_MAIN", "ECARTE_A_LA_MAIN"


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
                 "valide": 0, "a_la_main": 0, "en_trop": 0}
                for l in prescription["medicaments"]
            ],
            "empreintes": [],
            "boites": [],  # {"nom", "dosage", "lot", "peremption", "saisi_par", "saisi_le"}
            "en_attente": [],  # {"id", "ligne" (indice ou None), "decision"}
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
            etat.setdefault("en_attente", [])  # états d'avant la file d'attente
            etat.setdefault("boites", [])
            for l in lignes:
                l.setdefault("a_la_main", 0)
            valide = (
                etat["version"] == VERSION
                and isinstance(etat["empreintes"], list)
                and all(_identite(b) in [_identite(l) for l in lignes]
                        and b["lot"].strip() and b["saisi_par"] and b["saisi_le"]
                        and fin_de_validite(b["peremption"]) for b in etat["boites"])
                and all(a["id"] and a["decision"]["statut"] for a in etat["en_attente"])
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
            json.dump(etat, f, ensure_ascii=False, indent=2, default=str)
            f.flush()
            os.fsync(f.fileno())
        os.replace(provisoire, self.chemin)
        self.etat, self._enregistree = etat, True

    # --- Boîtes -------------------------------------------------------------

    def boites(self) -> list[dict]:
        """Boîtes en cours, relues dans le fichier : la saisie se fait dans l'interface
        pendant que le poste ou la machine tourne."""
        return self._relire()["boites"]

    def saisir_boite(self, ligne: int, lot: str, peremption: str, personne: str,
                     aujourdhui: date | None = None) -> dict:  # fmt: skip
        """Enregistre la boîte d'où sortent les unités d'une ligne (remplace l'ancienne)."""
        lot, personne = lot.strip().upper(), personne.strip()
        if not personne:
            raise ErreurPreparation("Le nom de la personne est obligatoire")
        if not any(c.isalnum() for c in lot):
            raise ErreurPreparation("Le numéro de lot est obligatoire")
        lue = normaliser_date(peremption)
        fin = fin_de_validite(lue)
        if fin is None:
            raise ErreurPreparation(f"Date de péremption non comprise : {peremption!r}")
        if fin < (aujourdhui or date.today()):
            raise ErreurPreparation(f"Boîte périmée depuis le {fin:%d/%m/%Y} : ne pas l'utiliser")
        etat = self._relire()
        nom, dosage = _identite(etat["lignes"][ligne])
        boite = {"nom": nom, "dosage": dosage, "lot": lot, "peremption": lue,
                 "saisi_par": personne, "saisi_le": _maintenant()}  # fmt: skip
        self._remplacer_boite(etat, boite, [boite])
        return boite

    def effacer_boite(self, ligne: int) -> None:
        etat = self._relire()
        self._remplacer_boite(etat, etat["lignes"][ligne], [])

    def _remplacer_boite(self, etat: dict, cible: dict, nouvelles: list[dict]) -> None:
        self._avant = None
        etat["boites"] = [b for b in etat["boites"] if _identite(b) != _identite(cible)] + nouvelles
        self._ecrire(etat)

    # --- Compteur -----------------------------------------------------------

    def _relire(self) -> dict:
        # Relu à chaque fois : l'interface et le poste partagent ce fichier.
        # Un fichier disparu en cours de route est une erreur, pas un retour à zéro.
        if self._enregistree or self.chemin.exists():
            return self._lire()
        return copy.deepcopy(self.etat)

    def compter(self, decision: dict, empreinte: str | None = None) -> dict:
        """Compte l'unité si elle est CONFORME, sinon la met en attente.
        Renvoie la décision finale.

        À appeler AVANT d'écrire la trace, pour qu'elle porte le statut final.
        `empreinte` identifie les photos : les mêmes ne servent qu'une fois.
        """
        self._avant = None
        try:
            if decision.get("patient_id") != self.patient_id:
                raise ErreurPreparation("la décision concerne un autre patient")
            etat = self._relire()
            avant = copy.deepcopy(etat)
            if empreinte:
                if empreinte in etat["empreintes"]:
                    return _a_verifier(decision, "DEJA_COMPTE",
                                       "Ces photos ont déjà servi dans cette préparation")  # fmt: skip
                etat["empreintes"].append(empreinte)
            if decision.get("statut") == CONFORME:
                decision = self._compter_unite(etat, decision)
            if decision.get("statut") != CONFORME:
                cible = _identite(decision.get("ligne_prescription") or {})
                ligne = next((i for i, l in enumerate(etat["lignes"]) if _identite(l) == cible), None)
                etat["en_attente"].append(
                    {"id": uuid.uuid4().hex, "ligne": ligne, "decision": decision}
                )
            self._ecrire(etat)
        except Exception as e:  # tout imprévu : ne pas compter, faire vérifier
            return _a_verifier(decision, "PREPARATION_INDISPONIBLE",
                               f"Compteur de la préparation inutilisable : {e}")  # fmt: skip
        self._avant = avant
        return decision

    @staticmethod
    def _compter_unite(etat: dict, decision: dict) -> dict:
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
        return decision | {"compteur": {k: ligne[k] for k in ("nom", "valide", "attendu")}}

    # --- Décision humaine ---------------------------------------------------

    def accepter(self, id_: str, ligne: int, operateur: str, motif: str,
                 lot: str | None = None, peremption: str | None = None,
                 aujourdhui: date | None = None) -> dict:  # fmt: skip
        """Compte une unité A_VERIFIER examinée par une personne.

        Renvoie la décision à écrire dans la traçabilité (appeler `annuler` si
        c'est impossible). Lève ErreurPreparation si l'unité ne peut pas être
        acceptée. `lot` et `peremption` : ce que la personne lit sur l'emballage ;
        None garde la valeur de l'OCR, une chaîne vide l'efface.
        """
        etat, attente = self._sortir(id_, operateur, motif)
        decision = attente["decision"]
        if decision["statut"] == NON_CONFORME:
            raise ErreurPreparation("Une unité NON CONFORME ne peut pas être acceptée")
        cible = etat["lignes"][ligne]
        if cible["attendu"] is None:
            raise ErreurPreparation(f"Quantité inconnue dans la liste pour {cible['nom']}")
        if cible["valide"] >= cible["attendu"]:
            raise ErreurPreparation(f"{cible['nom']} est déjà complet : unité en trop")

        lecture = dict(decision.get("lecture") or {})
        saisie, sources = [], dict(lecture.get("sources") or {})
        if lot is not None and lot.strip() != (lecture.get("lot") or ""):
            lecture["lot"] = lot.strip().upper() or None
            sources["lot"] = "saisie"
            saisie.append(f"lot saisi : {lecture['lot'] or 'aucun'}")
        if peremption is not None and peremption.strip() != (lecture.get("peremption") or ""):
            lue = normaliser_date(peremption)
            if peremption.strip() and fin_de_validite(lue) is None:
                raise ErreurPreparation(f"Date de péremption non comprise : {peremption!r}")
            lecture["peremption"] = lue
            sources["peremption"] = "saisie"
            saisie.append(f"péremption saisie : {lue or 'aucune'}")
        if saisie:
            lecture["sources"] = sources
        fin = fin_de_validite(lecture.get("peremption"))
        if fin and fin < (aujourdhui or date.today()):
            raise ErreurPreparation(f"Périmé depuis le {fin:%d/%m/%Y} : unité à écarter")

        cible["valide"] += 1
        cible["a_la_main"] += 1
        self._ecrire_decision(etat)
        return _decision_humaine(
            decision, ACCEPTE_MAIN, operateur, motif, saisie,
            lecture=lecture,
            ligne_prescription={"nom": cible["nom"], "dosage": cible["dosage"],
                                "quantite": cible["attendu"]},
        )  # fmt: skip

    def ecarter(self, id_: str, operateur: str, motif: str) -> dict:
        """Retire une unité de la file sans la compter."""
        etat, attente = self._sortir(id_, operateur, motif)
        self._ecrire_decision(etat)
        return _decision_humaine(attente["decision"], ECARTE_MAIN, operateur, motif, [])

    def _sortir(self, id_: str, operateur: str, motif: str) -> tuple[dict, dict]:
        self._avant = None
        if not operateur.strip() or not motif.strip():
            raise ErreurPreparation("Le nom de la personne et le motif sont obligatoires")
        etat = self._relire()
        attente = next((a for a in etat["en_attente"] if a["id"] == id_), None)
        if attente is None:
            raise ErreurPreparation("Cette unité a déjà été traitée")
        etat["en_attente"].remove(attente)
        return etat, attente

    def _ecrire_decision(self, etat: dict) -> None:
        avant = self._relire()
        self._ecrire(etat)
        self._avant = avant

    def annuler(self) -> None:
        """Revient à l'état d'avant la dernière unité (trace ou réponse impossible)."""
        if self._avant is not None:
            avant, self._avant = self._avant, None
            self._ecrire(avant)

    # --- Bilan --------------------------------------------------------------

    def bilan(self) -> dict:
        """Lignes complètes, incomplètes (avec ce qui manque) et unités en trop."""
        completes, incompletes, en_trop = [], [], []
        for l in self.etat["lignes"]:
            resume = {k: l[k] for k in ("nom", "dosage", "attendu", "valide", "a_la_main")}
            if l["attendu"] is not None and l["valide"] == l["attendu"]:
                completes.append(resume)
            else:
                manquant = None if l["attendu"] is None else l["attendu"] - l["valide"]
                incompletes.append(resume | {"manquant": manquant})
            if l["en_trop"]:
                en_trop.append(resume | {"en_trop": l["en_trop"]})
        return {
            "patient_id": self.patient_id,
            # Une unité encore à examiner empêche de clore la préparation.
            "terminee": not incompletes and not self.etat["en_attente"],
            "en_attente": len(self.etat["en_attente"]),
            "completes": completes,
            "incompletes": incompletes,
            "en_trop": en_trop,
        }


def avancement(preparation: Preparation) -> dict:
    """Résumé d'un bac pour la vue d'ensemble."""
    lignes = preparation.etat["lignes"]
    attente = len(preparation.etat["en_attente"])
    valide = sum(l["valide"] for l in lignes)
    if attente:
        etat = "A_VERIFIER"
    elif preparation.bilan()["terminee"]:
        etat = "COMPLET"
    else:
        etat = "EN_COURS" if valide else "A_COMMENCER"
    return {
        "etat": etat,
        "valide": valide,
        "attendu": sum(l["attendu"] or 0 for l in lignes),
        "en_attente": attente,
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
    """Ajoute un doute. Une unité déjà NON_CONFORME le reste."""
    raison = {"code": code, "gravite": A_VERIFIER, "message": message}
    statut = NON_CONFORME if decision.get("statut") == NON_CONFORME else A_VERIFIER
    return decision | {"statut": statut, "raisons": [*decision.get("raisons", []), raison]}


def _decision_humaine(decision, statut, operateur, motif, saisie, **champs) -> dict:
    message = f"décision opérateur, par {operateur.strip()}, motif : {motif.strip()}"
    message += "".join(f", {s}" for s in saisie)
    message += f" (contrôle du {decision.get('horodatage')} : {decision['statut']})"
    raison = {"code": "DECISION_HUMAINE", "gravite": A_VERIFIER, "message": message}
    return decision | champs | {
        "statut": statut,
        "raisons": [raison, *decision.get("raisons", [])],
        "horodatage": _maintenant(),
    }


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
    if bilan["en_attente"]:
        textes.append(f"  à vérifier {bilan['en_attente']} unité(s) en attente d'une décision")
    return "\n".join(textes)


def texte_boites(preparation: Preparation) -> str:
    """Rappel au démarrage : médicaments dont la boîte n'a pas été saisie."""
    saisies = {_identite(b) for b in preparation.etat["boites"]}
    absentes = dict.fromkeys(f"{l['nom']} {l['dosage'] or ''}".strip()
                             for l in preparation.etat["lignes"] if _identite(l) not in saisies)  # fmt: skip
    if not absentes:
        return "Boîtes : lot et péremption saisis pour toute la liste"
    return (f"Boîtes non saisies (PharmaCheck, onglet « Boîtes ») : {', '.join(absentes)}. "
            "Une unité sans lot ni date imprimés sera à vérifier.")  # fmt: skip
