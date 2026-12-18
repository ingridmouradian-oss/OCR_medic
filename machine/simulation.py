"""Machine simulée : carte Arduino, convoyeur et caméra, avec pannes au choix.

`ArduinoSimule` se branche à la place du port série : il lit et écrit les mêmes
octets que la vraie carte, donc `MaterielSerie` et tout `etats.py` sont éprouvés
tels quels. Seul le programme Arduino lui-même ne l'est pas.
"""

import logging
from collections import Counter
from dataclasses import dataclass, field

from .etats import Etat, Machine
from .materiel import MaterielSerie, Photo, SuiviImpossible

PAS_S = 0.01


class Horloge:
    """Temps simulé : avance à la demande, donc aucune attente réelle."""

    def __init__(self):
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


@dataclass
class Pannes:
    photos_ratees: int = 0          # les n premières photos échouent
    camera_muette: bool = False
    retours_m1_rates: int = 0       # les n premiers retours de M1 après le démarrage
    porte_bloquee: bool = False     # la porte ne se ferme pas
    capteur_mort: bool = False      # ne voit jamais rien
    capteur_colle: bool = False     # l'objet ne quitte pas le capteur
    analyse_muette: bool = False
    suivi_impossible: bool = False  # au premier objet seulement
    objet_au_depart: bool = False   # devant le capteur au démarrage
    urgence_a: float | None = None  # bouton enfoncé à cet instant, relâché 2 s après
    silence_a: float | None = None  # la carte ne répond plus à partir de cet instant
    redemarre_a: float | None = None


@dataclass
class ArduinoSimule:
    horloge: Horloge
    config: dict
    pannes: Pannes = field(default_factory=Pannes)
    objets: int = 3

    TRAJET_S = 1.5      # de la porte au capteur
    PASSAGE_S = 0.6     # devant le capteur, jusqu'à la plaque
    MOUVEMENT_S = {"PORTE_OUVRIR": 0.5, "PORTE_FERMER": 0.5, "M1_GAUCHE": 0.8,
                   "M1_DROITE": 0.8, "M1_RETOUR": 0.8}
    REPONSES = {"PORTE_OUVRIR": "PORTE_OUVERTE", "PORTE_FERMER": "PORTE_FERMEE",
                "M1_GAUCHE": "M1_GAUCHE_OK", "M1_DROITE": "M1_DROITE_OK", "M1_RETOUR": "M1_RETOUR_OK"}

    def __post_init__(self):
        self.sortie = b""
        self.recus: list[str] = []       # ordres reçus, pour les tests
        self.reglages: dict[str, str] = {}
        self.verrou = True
        self.tapis = self.porte_ouverte = False
        self.capteur = self.pannes.objet_au_depart
        self.plaque = False              # objet posé sur la plaque
        self.restants = self.objets
        self.bacs: Counter = Counter()   # objets tombés de chaque côté
        self.avance = 0.0                # temps de tapis écoulé pour l'objet en route
        self.mouvements: dict[str, tuple[float, str, str]] = {}  # moteur -> fin, ordre, réponse
        self.retours = 0
        self._avant = 0.0
        self._bouton = False
        self._ecrire("PRET")

    # --- Port série ---------------------------------------------------------------

    @property
    def in_waiting(self) -> int:
        self._vivre()
        return len(self.sortie)

    def read(self, n: int) -> bytes:
        lu, self.sortie = self.sortie[:n], self.sortie[n:]
        return lu

    def write(self, octets: bytes) -> None:
        self._vivre()
        if not self._muette():
            for ligne in octets.decode("ascii").splitlines():
                self._ordre(*ligne.split())

    def close(self) -> None:
        pass

    def _ecrire(self, message: str) -> None:
        self.sortie += message.encode("ascii") + b"\r\n"

    # --- Carte --------------------------------------------------------------------

    def _muette(self) -> bool:
        return self.pannes.silence_a is not None and self.horloge() >= self.pannes.silence_a

    def _ordre(self, nom: str, *args: str) -> None:
        if nom != "PING":
            self.recus.append(nom)
        if nom == "PING":
            self._ecrire("PONG")
        elif nom == "ARRET":
            self._tout_arreter()
        elif nom == "ARRET_URGENCE" or (nom == "REARMER" and self._bouton):
            self._tout_arreter()
            self._ecrire("ARRET_URGENCE")
        elif nom == "REARMER":
            self.verrou = False
            self._ecrire(f"REARME_OK {int(self.capteur)}")
        elif self.verrou:
            self._ecrire("ERREUR VERROUILLE")
        elif nom == "CONFIG":
            self.reglages[args[0]] = args[1]
            self._ecrire(f"CONFIG_OK {args[0]}")
        elif nom == "TAPIS_MARCHE":
            self.tapis = True
            self._ecrire("TAPIS_EN_MARCHE")
        elif nom == "TAPIS_ARRET":
            self.tapis = False
            self._ecrire("TAPIS_ARRETE")
        elif nom in self.MOUVEMENT_S:
            self._mouvement(nom)
        else:
            self._ecrire(f"ERREUR COMMANDE_INCONNUE {nom}")

    def _mouvement(self, nom: str) -> None:
        rate = nom == "PORTE_FERMER" and self.pannes.porte_bloquee
        if nom == "M1_RETOUR":
            self.retours += 1  # le premier est la mise en référence
            rate = 1 < self.retours <= 1 + self.pannes.retours_m1_rates
        duree = self.config["carte"]["mouvement_max_ms"] / 1000 if rate else self.MOUVEMENT_S[nom]
        self.mouvements[nom.split("_")[0]] = (
            self.horloge() + duree, nom, f"ECHEC {nom}" if rate else self.REPONSES[nom])

    def _tout_arreter(self) -> None:
        self.verrou = True
        self.tapis = False
        self.mouvements.clear()

    def vider_plaque(self) -> bool:
        """Vrai s'il y avait un objet."""
        present, self.plaque = self.plaque, False
        return present

    def retirer_du_capteur(self) -> None:
        """L'opérateur remet à l'entrée l'objet resté devant le capteur."""
        if self.capteur:
            self.capteur = False
            self.restants += 1
            self._ecrire("OBJET_RETIRE")

    def _vivre(self) -> None:
        """Fait avancer la mécanique jusqu'à l'heure courante."""
        t, ecoule = self.horloge(), self.horloge() - self._avant
        self._avant = t
        if self._muette():
            self.tapis = False  # chien de garde
            return
        if self.pannes.redemarre_a is not None and t >= self.pannes.redemarre_a:
            self.pannes.redemarre_a = None
            self._tout_arreter()
            self._ecrire("PRET")
        if self.pannes.urgence_a is not None:
            enfonce = self.pannes.urgence_a <= t < self.pannes.urgence_a + 2
            if enfonce and not self._bouton:
                self._tout_arreter()
                self._ecrire("ARRET_URGENCE")
            self._bouton = enfonce
        for moteur, (fin, nom, reponse) in list(self.mouvements.items()):
            if t >= fin:
                del self.mouvements[moteur]
                if moteur == "PORTE":
                    self.porte_ouverte = reponse == "PORTE_OUVERTE"
                self._ecrire(reponse)
                if reponse in ("M1_GAUCHE_OK", "M1_DROITE_OK") and self.vider_plaque():
                    self.bacs[nom.split("_")[1].lower()] += 1
        if not self.tapis:
            return
        self.avance += ecoule
        if self.capteur:
            if self.avance >= self.PASSAGE_S and not self.pannes.capteur_colle:
                self.capteur, self.plaque, self.avance = False, True, 0.0
                self.tapis = False  # réflexe local, sans attendre le PC
                self._ecrire("OBJET_PASSE")
        elif self.restants and self.avance >= self.TRAJET_S:
            self.restants -= 1
            self.avance = 0.0
            if not self.pannes.capteur_mort:
                self.capteur = True
                self._ecrire("OBJET_DETECTE")


class CameraSimulee:
    DUREE_S = 0.5

    def __init__(self, horloge, pannes: Pannes | None = None):
        self.horloge = horloge
        self.pannes = pannes or Pannes()
        self.demandes = 0
        self._fin: float | None = None

    def demander(self) -> None:
        self.demandes += 1
        self._fin = self.horloge() + self.DUREE_S

    def resultat(self) -> Photo | None:
        if self.pannes.camera_muette or self._fin is None or self.horloge() < self._fin:
            return None
        self._fin = None
        if self.demandes <= self.pannes.photos_ratees:
            return Photo(False, detail="image floue (simulée)")
        return Photo(True, [f"photo_simulee_{self.demandes:03d}.jpg"])

    def fermer(self) -> None:
        pass


class ControleSimule:
    """Décisions tour à tour : conforme, à vérifier, non conforme."""

    DUREE_S = 3.0
    STATUTS = ("CONFORME", "A_VERIFIER", "NON_CONFORME")

    def __init__(self, horloge, pannes: Pannes | None = None):
        self.horloge = horloge
        self.pannes = pannes or Pannes()
        self.rendus = 0
        self._fin: float | None = None

    def demander(self, photos: list[str]) -> None:
        self._fin = self.horloge() + self.DUREE_S

    def resultat(self) -> str | None:
        if self.pannes.analyse_muette or self._fin is None or self.horloge() < self._fin:
            return None
        self._fin = None
        if self.pannes.suivi_impossible:
            self.pannes.suivi_impossible = False
            raise SuiviImpossible("disque plein (simulé)")
        self.rendus += 1
        return self.STATUTS[(self.rendus - 1) % 3]

    def abandonner(self, raison: str) -> str:
        self._fin = None
        return "A_VERIFIER"

    def fermer(self) -> None:
        pass


# Nom -> (description, pannes, faut-il reprendre après l'arrêt)
SCENARIOS = {
    "normal": ("conforme, à vérifier, non conforme, sans panne", {}, False),
    "photo_ratee": ("deux photos ratées, la troisième est bonne", {"photos_ratees": 2}, False),
    "photo_impossible": ("trois photos ratées : erreur, puis reprise", {"photos_ratees": 3}, True),
    "camera_muette": ("la caméra ne répond jamais", {"camera_muette": True}, False),
    "analyse_trop_longue": ("l'analyse ne finit pas : à vérifier", {"analyse_muette": True}, False),
    "suivi_impossible": ("décision impossible à enregistrer, puis reprise",
                         {"suivi_impossible": True}, True),
    "objet_coince": ("l'objet reste coincé devant le capteur", {"capteur_colle": True}, False),
    "m1_retour_lent": ("M1 ne revient qu'au second essai", {"retours_m1_rates": 1}, False),
    "m1_bloque": ("M1 ne revient pas : erreur, puis reprise", {"retours_m1_rates": 2}, True),
    "porte_bloquee": ("la porte ne se ferme pas", {"porte_bloquee": True}, False),
    "capteur_mort": ("le capteur ne voit jamais rien", {"capteur_mort": True}, False),
    "objet_au_depart": ("un objet attend devant le capteur au démarrage", {"objet_au_depart": True}, False),
    "arret_urgence": ("bouton enfoncé pendant l'analyse, puis reprise", {"urgence_a": 5.6}, True),
    "carte_muette": ("la carte cesse de répondre", {"silence_a": 5.0}, False),
    "carte_redemarre": ("la carte redémarre pendant le basculement, puis reprise",
                        {"redemarre_a": 7.9}, True),
}


def intervenir(machine: Machine, carte: ArduinoSimule) -> None:
    """L'opérateur suit la consigne affichée : il vide la plaque."""
    statut = machine.statut
    carte.retirer_du_capteur()
    if carte.vider_plaque():
        if statut is None:
            carte.restants += 1  # remis à l'entrée
        else:
            carte.bacs[machine.config["tri"][statut]] += 1  # déposé à la main
    machine.tick()


def simuler(
    config: dict,
    scenario: str = "normal",
    objets: int = 3,
    journal: logging.Logger | None = None,
    horloge: Horloge | None = None,
    attendre=None,
    duree_max_s: float = 300,
) -> tuple[Machine, ArduinoSimule]:
    """Déroule un scénario jusqu'à ce que tous les objets soient passés ou qu'un
    arrêt reste sans reprise. `attendre(secondes)` sert à ralentir au temps réel."""
    _, pannes, reprise = SCENARIOS[scenario]
    horloge = horloge or Horloge()
    pannes = Pannes(**pannes)
    carte = ArduinoSimule(horloge, config, pannes, objets)
    machine = Machine(config, MaterielSerie(carte), CameraSimulee(horloge, pannes),
                      ControleSimule(horloge, pannes), horloge, journal)
    arret_vu = None
    while horloge.t < duree_max_s:
        machine.tick()
        if machine.etat in (Etat.ERREUR, Etat.ARRET_URGENCE):
            if not reprise:
                break
            arret_vu = horloge.t if arret_vu is None else arret_vu
            if horloge.t - arret_vu > 3:  # le temps d'intervenir
                intervenir(machine, carte)
                machine.reprendre()
                reprise, arret_vu = False, None
        elif (machine.etat is Etat.RUN and not carte.restants and not carte.capteur
              and not pannes.capteur_mort):
            break
        horloge.t += PAS_S
        if attendre:
            attendre(PAS_S)
    machine.terminer()
    return machine, carte
