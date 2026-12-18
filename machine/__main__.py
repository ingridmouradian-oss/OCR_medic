"""Lancement de la machine de tri, réelle ou simulée.

    python -m machine --simulation                    # cycle normal, instantané
    python -m machine --simulation --scenario tous    # toutes les pannes
    python -m machine --port COM5 --patient P003.json # machine réelle
"""

import argparse
import logging
import queue
import sys
import threading
import time
from pathlib import Path

from .config import CHEMIN, ConfigInvalide, lire
from .etats import Etat, Machine
from .materiel import CameraEnFil, MaterielErreur, MaterielSerie
from .simulation import SCENARIOS, CameraSimulee, ControleSimule, Horloge, simuler

AIDE = "Touches (puis Entrée) : r = reprendre (plaque vidée), u = arrêt d'urgence, q = quitter. Ctrl+C = arrêt d'urgence."


def creer_journal(fichier: str | Path | None, detail: bool, horloge=None) -> logging.Logger:
    journal = logging.getLogger("machine")
    journal.handlers.clear()
    journal.propagate = False
    journal.setLevel(logging.DEBUG if detail else logging.INFO)

    class Format(logging.Formatter):
        def formatTime(self, record, datefmt=None):
            if horloge is not None:
                return f"{horloge():8.2f} s"
            return f"{super().formatTime(record, '%Y-%m-%d %H:%M:%S')}.{record.msecs:03.0f}"

    sorties = [logging.StreamHandler(sys.stdout)]
    if fichier:
        Path(fichier).parent.mkdir(parents=True, exist_ok=True)
        sorties.append(logging.FileHandler(fichier, encoding="utf-8"))
    for sortie in sorties:
        sortie.setFormatter(Format("%(asctime)s %(levelname)-7s %(message)s"))
        journal.addHandler(sortie)
    return journal


def lancer_simulation(args, config: dict) -> int:
    noms = list(SCENARIOS) if args.scenario == "tous" else [args.scenario]
    for nom in noms:
        horloge = Horloge()
        journal = creer_journal(args.journal, args.detail, horloge)
        journal.info("=== scénario %s : %s ===", nom, SCENARIOS[nom][0])
        simuler(config, nom, args.objets, journal, horloge,
                time.sleep if args.temps_reel else None)
    return 0


def lancer_machine(args, config: dict) -> int:
    journal = creer_journal(args.journal or config["journal"], args.detail)
    if args.camera != "simulee":
        from .image import enregistrer

        try:
            if args.camera == "oak":
                from .camera_oak import CameraOak

                appareil = CameraOak(config["camera"])
            else:
                from .camera_webcam import Webcams

                appareil = Webcams(config["webcam"], config["camera"])
        except Exception as e:  # DepthAI absent, caméra débranchée ou déjà prise
            journal.error("caméra non disponible : %s", e)
            return 1
        dossier = config["camera"]["dossier"]
        try:
            from ia_integration.preparation import texte_boites

            from .controle import ControlePatient

            journal.info("chargement du moteur OCR...")
            controle = ControlePatient.ouvrir(args.patient, args.nouvelle_preparation)
            journal.info("%s", texte_boites(controle.preparation))
        except Exception as e:  # liste illisible, EasyOCR absent, préparation incohérente
            journal.error("contrôle non disponible : %s", e)
            appareil.fermer()
            return 1
        # La photo n'est confirmée qu'une fois le fichier écrit.
        def photographier() -> list[str]:
            images = appareil.photographier()
            faces = images if isinstance(images, list) else [images]  # OAK : une seule
            return [enregistrer(image, dossier, f"_face{i}") for i, image in enumerate(faces, 1)]

        camera = CameraEnFil(photographier, appareil.fermer)
    else:
        camera, controle = CameraSimulee(time.monotonic), ControleSimule(time.monotonic)
    try:
        materiel = MaterielSerie.ouvrir(args.port, config["serie"]["vitesse"])
    except MaterielErreur as e:
        journal.error("port série : %s", e)
        camera.fermer()
        controle.fermer()
        return 1

    touches: queue.Queue = queue.Queue()
    threading.Thread(target=lambda: [touches.put(l.strip().lower()) for l in sys.stdin],
                     daemon=True).start()
    print(AIDE)
    machine = Machine(config, materiel, camera, controle, journal=journal)
    try:
        while machine.etat is not Etat.ARRETE:
            machine.tick()
            while not touches.empty():
                touche = touches.get()
                if touche == "r":
                    machine.reprendre()
                elif touche == "u":
                    machine.arret_urgence()
                elif touche == "q":
                    machine.terminer()
            time.sleep(0.005)
    except KeyboardInterrupt:
        machine.arret_urgence()
    except Exception:
        machine.arret_urgence()  # jamais de moteur en marche derrière un programme planté
        raise
    finally:
        materiel.fermer()
        camera.fermer()
        controle.fermer()
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m machine", description="Machine de tri")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--port", help="port de l'adaptateur USB-série (COM5, /dev/ttyUSB0)")
    source.add_argument("--simulation", action="store_true", help="sans matériel")
    p.add_argument("--config", default=CHEMIN, help="fichier de réglages, peut être partiel")
    p.add_argument("--journal", help="fichier où recopier le journal")
    p.add_argument("--detail", action="store_true", help="affiche aussi les PING")
    p.add_argument("--camera", choices=["oak", "webcam", "simulee"], default="oak",
                   help="simulee : essayer les moteurs, sans caméra ni OCR (avec --port)")
    p.add_argument("--patient", help="liste de préparation du patient (JSON)")
    p.add_argument("--nouvelle-preparation", action="store_true",
                   help="repart de zéro au lieu de reprendre la préparation en cours")
    p.add_argument("--scenario", choices=[*SCENARIOS, "tous"], default="normal")
    p.add_argument("--objets", type=int, default=3, help="nombre d'objets simulés")
    p.add_argument("--temps-reel", action="store_true", help="simulation à la vitesse réelle")
    args = p.parse_args(argv)
    if args.port and args.camera != "simulee" and not args.patient:
        p.error("donner --patient, ou --camera simulee pour essayer les moteurs seuls")
    try:
        config = lire(args.config)
    except ConfigInvalide as e:
        print(f"Configuration : {e}")
        return 2
    return lancer_simulation(args, config) if args.simulation else lancer_machine(args, config)


if __name__ == "__main__":
    raise SystemExit(main())
