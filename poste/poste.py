"""Poste de contrôle : boucle carte -> caméras -> lecture -> décision -> carte.

Pour chaque objet :
1. attendre « OBJET » de la carte ;
2. prendre une image par caméra, rangée dans data/captures/<horodatage>/ ;
3. lire les images, vérifier contre la liste du patient, écrire la traçabilité ;
4. répondre « C » seulement si CONFORME, sinon « V » (NON_CONFORME, A_VERIFIER,
   erreur, délai dépassé, traçabilité impossible) ;
5. attendre « PRET » (plaque revenue à plat).

Exemples :
  python -m poste --patient ia_integration/donnees/patients/P003.json --port COM5 --cameras 0 1
  python -m poste --patient P003.json --simulation-carte --images data/photos
"""

import argparse
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as DelaiDepasse
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from ia_integration.referentiel import RACINE
from ia_integration.tracabilite import JOURNAL, enregistrer

from . import direct
from .cameras import Cameras, DossierImages, ErreurCamera
from .protocole import A_VERIFIER, CONFORME, CarteClavier, CarteSerie

CAPTURES = RACINE / "data" / "captures"


@dataclass
class Resultat:
    code: str  # « C » ou « V », la réponse envoyée à la carte
    statut: str  # CONFORME, NON_CONFORME, A_VERIFIER ou ERREUR
    detail: str
    dossier: Path


def _maintenant() -> datetime:
    return datetime.now().astimezone()


def decision_erreur(code: str, message: str, patient_id, images) -> dict:
    """Décision à journaliser quand le contrôle n'a pas pu aller au bout."""
    return {
        "statut": "A_VERIFIER",
        "raisons": [{"code": code, "gravite": "A_VERIFIER", "message": message}],
        "medicament": None,
        "patient_id": patient_id,
        "source": "poste",
        "horodatage": _maintenant().isoformat(timespec="seconds"),
        "lecture": {"images": [str(i) for i in images]},
    }


class Poste:
    def __init__(
        self,
        carte,
        cameras,
        controler: Callable[[list[Path]], dict],
        patient_id: str,
        journal: Path = JOURNAL,
        dossier_captures: Path = CAPTURES,
        delai_analyse: float = 90.0,
        delai_pret: float = 30.0,
        afficher: Callable[[str], None] = print,
        preparation=None,
        dossier_direct: Path | None = None,
    ):
        self.carte = carte
        self.cameras = cameras
        self.controler = controler  # images -> décision (dict de verifier)
        self.patient_id = patient_id
        self.journal = Path(journal)
        self.dossier_captures = Path(dossier_captures)
        self.delai_analyse = delai_analyse
        self.delai_pret = delai_pret
        self.afficher = afficher
        self.dossier_direct = dossier_direct  # affichage en direct (None : aucun)
        self._derniere = None  # dernière décision, montrée par l'interface
        self.preparation = preparation  # compteur par ligne (None : pas de suivi)
        self._executeur = ThreadPoolExecutor(max_workers=1)
        self._en_retard = None  # analyse qui a dépassé son délai et tourne encore

    def _analyser(self, images: list[Path]) -> dict:
        # Une analyse en retard occupe encore le moteur OCR : on attend sa fin
        # (sans s'en servir) avant de lancer la suivante.
        if self._en_retard is not None and not self._en_retard.done():
            self.afficher("Analyse précédente encore en cours : attente de sa fin")
            try:
                self._en_retard.result()
            except Exception:
                pass
        self._en_retard = None
        futur = self._executeur.submit(self.controler, images)
        try:
            return futur.result(timeout=self.delai_analyse)
        except DelaiDepasse:
            self._en_retard = futur
            raise

    def traiter_objet(self) -> Resultat:
        dossier = self.dossier_captures / _maintenant().strftime("%Y-%m-%d_%H-%M-%S_%f")
        images: list[Path] = []
        self._montrer(direct.ANALYSE)
        try:
            images = self.cameras.capturer(dossier)
            decision = self._analyser(images)
            # Ici et non dans le fil d'analyse : une analyse hors délai ne doit
            # pas être comptée.
            decision = self._compter(decision)
            statut = decision.get("statut")
            detail = "; ".join(r["message"] for r in decision.get("raisons", []))
        except DelaiDepasse:
            statut, detail = "ERREUR", f"délai d'analyse dépassé ({self.delai_analyse:g} s)"
            decision = self._compter(
                decision_erreur("DELAI_DEPASSE", detail, self.patient_id, images)
            )
        except Exception as e:  # tout imprévu : le médicament part à vérifier
            statut, detail = "ERREUR", f"{type(e).__name__} : {e}"
            decision = self._compter(
                decision_erreur("ERREUR_POSTE", detail, self.patient_id, images)
            )

        code = CONFORME if statut == "CONFORME" else A_VERIFIER
        # La trace est écrite avant de répondre : un médicament accepté sans
        # trace n'est pas acceptable.
        try:
            enregistrer(decision, self.journal)
        except Exception as e:
            code, detail = A_VERIFIER, f"{detail} ; traçabilité impossible : {e}"
            if statut == "CONFORME":
                # L'unité part à vérifier : elle quitte le compteur pour la file.
                self._annuler_comptage(decision)
                raison = {"code": "TRACE_IMPOSSIBLE", "gravite": "A_VERIFIER", "message": detail}
                decision = decision | {"statut": "A_VERIFIER", "raisons": [raison]}
                decision.pop("compteur", None)
                self._compter(decision)
        try:
            self.carte.envoyer(code)
        except Exception:  # la carte n'a pas accepté l'unité : ne pas la compter
            if code == CONFORME:
                self._annuler_comptage(decision)
            raise
        self._derniere = decision
        self._montrer(direct.ATTENTE)
        compteur = decision.get("compteur")
        if code == CONFORME and compteur:
            detail = f"{compteur['nom']} {compteur['valide']}/{compteur['attendu']}"
        return Resultat(code, statut, detail, dossier)

    def _montrer(self, phase: str) -> None:
        if self.dossier_direct is None:
            return
        try:
            direct.ecrire(self.dossier_direct, self.patient_id, phase, self._derniere)
        except Exception as e:  # simple affichage : ne jamais gêner le contrôle
            self.afficher(f"Affichage en direct impossible : {e}")

    def _compter(self, decision: dict) -> dict:
        """Compte l'unité, ou la met en attente d'une décision humaine."""
        return decision if self.preparation is None else self.preparation.compter(decision)

    def _annuler_comptage(self, decision: dict) -> None:
        if not decision.get("compteur"):  # cet objet n'a pas été compté
            return
        try:
            self.preparation.annuler()
        except Exception as e:
            self.afficher(f"Attention : compteur à contrôler à la main ({e})")

    def tourner(self, cycles: int | None = None) -> int:
        """Boucle principale. Renvoie le nombre d'objets traités."""
        n = 0
        self._montrer(direct.ATTENTE)
        while cycles is None or n < cycles:
            if not self.carte.attendre_objet():
                break
            resultat = self.traiter_objet()
            n += 1
            self.afficher(f"[{n}] {resultat.statut} -> {resultat.code}"
                          + (f" ({resultat.detail})" if resultat.detail else ""))  # fmt: skip
            if not self.carte.attendre_pret(self.delai_pret):
                self.afficher(f"Attention : PRET non reçu après {self.delai_pret:g} s")
        return n

    def fermer(self) -> None:
        self._montrer(direct.ARRET)
        self._executeur.shutdown(wait=False, cancel_futures=True)
        self.cameras.fermer()
        self.carte.fermer()


def creer_controleur(prescription: dict, referentiel, moteur, seuils=None,
                     boites: Callable[[], list] | None = None) -> Callable:  # fmt: skip
    """`boites` donne les lots saisis d'après les boîtes (Preparation.boites)."""
    from ia_integration.verification import verifier
    from vision_ocr.pipeline import analyser

    verrou = threading.Lock()  # un seul calcul OCR à la fois

    def controler(images: list[Path]) -> dict:
        # Avant la lecture, qui est longue : si la boîte change entre-temps, cette unité
        # sort encore de l'ancienne.
        saisies = boites() if boites else []
        with verrou:
            lecture = analyser(images, moteur, details=True)
        debut = time.perf_counter()
        decision = verifier(lecture, prescription, referentiel, boites=saisies, **(seuils or {}))
        lecture["durees"]["verification"] = round(time.perf_counter() - debut, 2)
        return decision

    return controler


def main(argv: list[str] | None = None) -> int:
    from ia_integration import config

    try:
        reglages = config.charger()
    except config.ErreurConfig as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 1
    p = argparse.ArgumentParser(prog="python -m poste", description=__doc__.split("\n")[0])
    p.add_argument("--patient", required=True, help="liste de préparation du patient (JSON)")
    p.add_argument("--port", default=reglages["port"],
                   help="port série de la carte (COM5, /dev/ttyACM0...)")  # fmt: skip
    p.add_argument("--vitesse", type=int, default=115200, help="débit série (défaut 115200)")
    p.add_argument("--cameras", type=int, nargs="+", default=reglages["cameras"],
                   help="indices OpenCV")
    p.add_argument("--largeur", type=int, default=1920)
    p.add_argument("--hauteur", type=int, default=1080)
    p.add_argument("--mise-au-point", type=float, help="0 à 255 (défaut : automatique)")
    p.add_argument("--exposition", type=float, help="ex. -6 (défaut : automatique)")
    p.add_argument("--stabilisation", type=float, default=0.5,
                   help="attente avant la prise de vue, en secondes")  # fmt: skip
    p.add_argument("--simulation-carte", action="store_true",
                   help="sans carte : la touche Entrée signale un objet")  # fmt: skip
    p.add_argument("--images", type=Path,
                   help="sans caméra : dossier d'images (un sous-dossier par objet)")  # fmt: skip
    p.add_argument("--moteur", default=reglages["moteur"])
    p.add_argument("--referentiel", type=Path)
    p.add_argument("--journal", type=Path, default=JOURNAL)
    p.add_argument("--captures", type=Path, default=CAPTURES)
    p.add_argument("--preparations", type=Path, help="dossier des préparations en cours")
    p.add_argument("--direct", type=Path, default=direct.DOSSIER,
                   help="dossier relu par l'interface pour l'affichage en direct")  # fmt: skip
    p.add_argument("--nouvelle-preparation", action="store_true",
                   help="repart de zéro au lieu de reprendre la préparation en cours")  # fmt: skip
    p.add_argument("--delai-analyse", type=float, default=90.0,
                   help="au-delà, réponse V (défaut 90 s)")  # fmt: skip
    p.add_argument("--delai-pret", type=float, default=30.0)
    p.add_argument("--cycles", type=int, help="nombre d'objets à traiter (défaut : sans fin)")
    a = p.parse_args(argv)
    if not a.simulation_carte and not a.port:
        p.error("donner --port, ou --simulation-carte")

    from ia_integration.preparation import Preparation, nouvelle_preparation, texte_bilan, texte_boites
    from ia_integration.referentiel import charger_referentiel
    from ia_integration.verification import charger_prescription
    from vision_ocr.ocr import MoteurIndisponible, creer_moteur

    carte = cameras = None
    try:
        prescription = charger_prescription(a.patient)
        ouvrir = nouvelle_preparation if a.nouvelle_preparation else Preparation
        preparation = ouvrir(prescription, a.preparations)
        referentiel = charger_referentiel(a.referentiel)
        print(f"Chargement du moteur OCR ({a.moteur})...")
        moteur = creer_moteur(a.moteur)  # une seule fois, avant le premier objet
        cameras = (DossierImages(a.images) if a.images
                   else Cameras(a.cameras, a.largeur, a.hauteur, a.stabilisation,
                                a.mise_au_point, a.exposition))  # fmt: skip
        carte = CarteClavier() if a.simulation_carte else CarteSerie.ouvrir(a.port, a.vitesse)
    except (OSError, ValueError, MoteurIndisponible, ErreurCamera) as e:
        print(f"Erreur : {e}", file=sys.stderr)
        for objet in (cameras, carte):
            if objet is not None:
                objet.fermer()
        return 1

    poste = Poste(
        carte, cameras,
        creer_controleur(prescription, referentiel, moteur, config.seuils(reglages),
                         preparation.boites),
        prescription["patient_id"], a.journal, a.captures, a.delai_analyse, a.delai_pret,
        preparation=preparation, dossier_direct=a.direct,
    )  # fmt: skip
    print(f"Poste prêt (patient {prescription['patient_id']}). Ctrl+C pour arrêter.")
    if preparation.reprise:
        print("Reprise de la préparation en cours.\n" + texte_bilan(preparation.bilan()))
    print(texte_boites(preparation))
    try:
        poste.tourner(a.cycles)
    except KeyboardInterrupt:
        print("\nArrêt demandé.")
    finally:
        poste.fermer()
        print(texte_bilan(preparation.bilan()))
    return 0
