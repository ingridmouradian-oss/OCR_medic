"""Contrôle des photos d'une unité contre la liste du patient, pour la machine de tri.

Même lecture, même vérification et même suivi que le poste (poste/poste.py). Une unité
A_VERIFIER part dans le bac du patient : il faut donc être sûr que le pharmacien la
verra. Si la décision ne peut pas être enregistrée, `SuiviImpossible` arrête la machine.
"""

from pathlib import Path
from typing import Callable

from ia_integration.preparation import Preparation
from ia_integration.tracabilite import JOURNAL, enregistrer
from poste import direct
from poste.poste import creer_controleur, decision_erreur

from .materiel import SuiviImpossible, TacheEnFil


class ControlePatient:
    def __init__(
        self,
        controler: Callable[[list[Path]], dict],
        preparation: Preparation,
        journal: Path = JOURNAL,
        dossier_direct: Path | None = None,
    ):
        self.preparation = preparation
        self.journal = journal
        self.dossier_direct = dossier_direct
        self._tache = TacheEnFil(controler)
        self._photos: list[Path] = []
        self._derniere: dict | None = None
        self._montrer(direct.ATTENTE)

    @classmethod
    def ouvrir(cls, patient: str, nouvelle: bool = False) -> "ControlePatient":
        from ia_integration import config
        from ia_integration.preparation import nouvelle_preparation
        from ia_integration.referentiel import charger_referentiel
        from ia_integration.verification import charger_prescription
        from vision_ocr.ocr import creer_moteur

        reglages = config.charger()
        prescription = charger_prescription(patient)
        preparation = (nouvelle_preparation if nouvelle else Preparation)(prescription)
        controler = creer_controleur(prescription, charger_referentiel(None),
                                     creer_moteur(reglages["moteur"]), config.seuils(reglages),
                                     preparation.boites)
        return cls(controler, preparation, dossier_direct=direct.DOSSIER)

    def demander(self, photos: list[str]) -> None:
        self._photos = [Path(p) for p in photos]
        self._montrer(direct.ANALYSE)
        self._tache.demander(self._photos)

    def resultat(self) -> str | None:
        fini = self._tache.resultat()
        if fini is None:
            return None
        decision, erreur = fini
        if erreur is not None:
            return self._erreur("ERREUR_POSTE", f"{type(erreur).__name__} : {erreur}")
        return self._enregistrer(decision)

    def abandonner(self, raison: str) -> str:
        """Analyse trop longue : son résultat, s'il arrive, sera jeté."""
        self._tache.abandonner()
        return self._erreur("DELAI_DEPASSE", raison)

    def _erreur(self, code: str, message: str) -> str:
        return self._enregistrer(
            decision_erreur(code, message, self.preparation.patient_id, self._photos))

    def _enregistrer(self, decision: dict) -> str:
        """Compteur ou file d'attente, puis traçabilité : les deux, ou rien."""
        decision = self.preparation.compter(decision)
        for raison in decision.get("raisons", []):
            if raison["code"] == "PREPARATION_INDISPONIBLE":
                raise SuiviImpossible(raison["message"])
        try:
            enregistrer(decision, self.journal)
        except Exception as e:
            try:
                self.preparation.annuler()
            except Exception as e2:
                raise SuiviImpossible(f"{e} ; compteur à contrôler à la main : {e2}") from e
            raise SuiviImpossible(f"traçabilité : {e}") from e
        self._derniere = decision
        self._montrer(direct.ATTENTE)
        return decision["statut"]

    def _montrer(self, phase: str) -> None:
        if self.dossier_direct is not None:
            try:
                direct.ecrire(self.dossier_direct, self.preparation.patient_id, phase, self._derniere)
            except Exception:  # simple affichage : ne jamais gêner le contrôle
                pass

    def fermer(self) -> None:
        self._montrer(direct.ARRET)
        self._tache.fermer()
