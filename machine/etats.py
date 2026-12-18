"""Machine à états du convoyeur.

`tick()` est appelé en boucle, ne bloque jamais, et lit l'heure sur une horloge
fournie : la simulation déroule un cycle de plusieurs secondes instantanément.
"""

import logging
import time
from collections import Counter
from enum import Enum
from typing import Callable

from .materiel import Camera, Controle, Evenement, Materiel, MaterielErreur, SuiviImpossible


class Etat(Enum):
    CONNEXION = "CONNEXION"              # la carte répond-elle ?
    REARMEMENT = "REARMEMENT"            # la carte lève son verrou, moteurs prêts
    CONFIGURATION = "CONFIGURATION"      # envoi des réglages, un par un
    REFERENCE = "REFERENCE"              # porte fermée, M1 à l'origine
    RUN = "RUN"                          # 1. porte ouverte, tapis en marche, un objet passe
    ARRET_CONVOYEUR = "ARRET_CONVOYEUR"  # 2. porte fermée, tapis arrêté
    STABILISATION = "STABILISATION"      # 3. l'objet finit de bouger
    PHOTO = "PHOTO"                      # 3. photo, avec nouveaux essais
    ANALYSE = "ANALYSE"                  # 4. lecture et décision
    M1_ROTATION = "M1_ROTATION"          # 5. la plaque s'incline du côté décidé
    CHUTE = "CHUTE"                      # 5. l'objet glisse dans son bac
    M1_RETOUR = "M1_RETOUR"              # 5. retour à plat, confirmé
    REPRISE = "REPRISE"                  # 6. porte ouverte, tapis relancé
    ERREUR = "ERREUR"                    # tout est arrêté, attend « reprendre »
    ARRET_URGENCE = "ARRET_URGENCE"      # moteurs sans couple, attend « reprendre »
    ARRETE = "ARRETE"                    # fin du programme


E = Etat
# Passages permis en marche normale. ERREUR, ARRET_URGENCE et ARRETE sont permis
# depuis tout état (sauf depuis ARRETE, définitif).
TRANSITIONS = {
    E.CONNEXION: {E.REARMEMENT},
    E.REARMEMENT: {E.CONFIGURATION},
    E.CONFIGURATION: {E.REFERENCE},
    E.REFERENCE: {E.REPRISE},
    E.RUN: {E.ARRET_CONVOYEUR},
    E.ARRET_CONVOYEUR: {E.STABILISATION},
    E.STABILISATION: {E.PHOTO},
    E.PHOTO: {E.ANALYSE},
    E.ANALYSE: {E.M1_ROTATION},
    E.M1_ROTATION: {E.CHUTE},
    E.CHUTE: {E.M1_RETOUR},
    E.M1_RETOUR: {E.REPRISE},
    E.REPRISE: {E.RUN},
    E.ERREUR: {E.CONNEXION},
    E.ARRET_URGENCE: {E.CONNEXION},
    E.ARRETE: set(),
}
ARRETS = {E.ERREUR, E.ARRET_URGENCE, E.ARRETE}

MESSAGES = {
    "CARTE_ABSENTE": "la carte ne répond pas : port, câble, commutateur du shield ?",
    "CARTE_MUETTE": "la carte ne répond plus",
    "CARTE_REDEMARREE": "la carte a redémarré pendant le cycle (alimentation ?)",
    "LIAISON_SERIE": "liaison série perdue : rebrancher l'adaptateur et relancer le programme",
    "DELAI_ACTION": "la carte n'a pas confirmé l'action à temps",
    "ACTION_ECHOUEE": "mouvement non terminé : moteur bloqué ou débranché ?",
    "M1_PAS_REVENU": "M1 n'est pas revenu à sa position de référence : plaque coincée ?",
    "CAPTEUR_SANS_OBJET": "aucun objet vu depuis longtemps : fin du bac, bourrage ou capteur en panne",
    "OBJET_COINCE": "le capteur reste occupé, tapis en marche : objet coincé, ou capteur réglé "
                    "trop loin qui voit le tapis",
    "SUIVI_IMPOSSIBLE": "décision impossible à enregistrer, le pharmacien ne la verrait pas",
    "PHOTO_IMPOSSIBLE": "photo ratée à chaque essai : caméra, éclairage, mise au point ?",
    "CARTE": "erreur signalée par la carte",
}


class Machine:
    def __init__(
        self,
        config: dict,
        materiel: Materiel,
        camera: Camera,
        controle: Controle,
        horloge: Callable[[], float] = time.monotonic,
        journal: logging.Logger | None = None,
    ):
        self.config = config
        self.materiel = materiel
        self.camera = camera
        self.controle = controle
        self.horloge = horloge
        self.journal = journal or logging.getLogger("machine")

        self.etat = E.CONNEXION
        self.erreur: str | None = None
        self.detectes = 0
        self.photos: list[list[str]] = []  # par unité : une photo par face
        self.statuts: Counter = Counter()  # unités enregistrées, par décision

        self.capteur = False             # un objet est devant le capteur
        self._capteur_depuis = horloge()
        self.objet_passe = False         # un objet vient d'arriver sur la plaque
        self.unite_en_cours = False      # un objet est sur la plaque
        self.statut: str | None = None   # sa décision, une fois enregistrée
        self._attendus: set[str] = {"PONG"}
        self._entree = self._dernier_ping = self._dernier_signe = horloge()
        self._essai = 0
        self._pause_jusqua: float | None = None
        self._reglages: list[tuple[str, object]] = []
        self.journal.info("état %s", self.etat.value)
        self._envoyer("PING")

    # --- Commandes de l'opérateur --------------------------------------------------

    def reprendre(self) -> bool:
        """Repart après une erreur ou un arrêt d'urgence : cause corrigée, plaque vidée.

        La machine ne devine pas où est l'objet en cours : `_consigne` dit à
        l'opérateur quoi en faire.
        """
        if self.etat not in (E.ERREUR, E.ARRET_URGENCE):
            return False
        self.journal.info("reprise demandée par l'opérateur")
        self.erreur = None
        self.unite_en_cours, self.statut = False, None
        self.objet_passe = False
        self._aller(E.CONNEXION)
        return True

    def arret_urgence(self) -> None:
        if self.etat is not E.ARRETE:
            self._envoyer("ARRET_URGENCE")
            self._urgence("demandé sur le PC")

    def terminer(self) -> None:
        """Arrêt normal du programme : tout est immobilisé."""
        if self.etat is not E.ARRETE:
            self._envoyer("ARRET")
            self._aller(E.ARRETE)
            detail = ", ".join(f"{n} {s}" for s, n in sorted(self.statuts.items()))
            self.journal.info("bilan : %d objet(s) détecté(s), %d photographié(s)%s",
                              self.detectes, len(self.photos), f" ; {detail}" if detail else "")

    # --- Boucle --------------------------------------------------------------------

    def tick(self) -> None:
        if self.etat is E.ARRETE:
            return
        maintenant = self.horloge()
        try:
            evenements = self.materiel.evenements()
        except MaterielErreur as e:
            evenements = []
            if self.etat not in ARRETS:
                self._echouer("LIAISON_SERIE", str(e))
        for evenement in evenements:
            self._dernier_signe = maintenant
            self._recevoir(evenement)
        if maintenant - self._dernier_ping >= self.config["serie"]["ping_s"]:
            self._dernier_ping = maintenant
            self._envoyer("PING")
        if self.etat in ARRETS:
            return
        if (self.etat is not E.CONNEXION
                and maintenant - self._dernier_signe > self.config["delais"]["carte_muette_s"]
                and self.etat is not E.REARMEMENT):
            self._echouer("CARTE_MUETTE")
            return
        self._avancer(maintenant)

    def _recevoir(self, ev: Evenement) -> None:
        """Ce qui vaut dans tous les états, puis les confirmations attendues."""
        niveau = logging.DEBUG if ev.nom == "PONG" else logging.INFO
        self.journal.log(niveau, "  carte -> %s", ev)
        nom = ev.nom
        if nom == "ARRET_URGENCE":
            self._urgence("signalé par la carte")
        elif nom == "PRET":
            if self.etat not in ARRETS | {E.CONNEXION, E.REARMEMENT}:
                self._echouer("CARTE_REDEMARREE")
        elif nom == "ERREUR":
            if self.etat not in ARRETS:
                self._echouer("CARTE", " ".join(ev.args))
        elif nom == "OBJET_DETECTE":
            self.capteur, self._capteur_depuis = True, self.horloge()
        elif nom == "OBJET_PASSE":
            # Peut arriver pendant REPRISE (objets rapprochés) : RUN le traitera.
            self.capteur, self.objet_passe = False, self.etat not in ARRETS
        elif nom == "OBJET_RETIRE":
            self.capteur = False
        elif nom == "REARME_OK" and self.etat is E.REARMEMENT:
            self.capteur = ev.args[:1] == ["1"]
            self._attendus.discard(nom)
        elif nom == "ECHEC":
            self._echec_action(" ".join(ev.args))
        elif nom == "CONFIG_OK":
            self._attendus.discard(str(ev))
        elif nom in self._attendus:
            self._attendus.discard(nom)
        elif nom != "PONG":
            self.journal.warning("  message inattendu ignoré : %s", ev)

    def _echec_action(self, action: str) -> None:
        if self.etat in ARRETS:
            return
        if action == "M1_RETOUR" and self.etat in (E.M1_RETOUR, E.REFERENCE):
            self._essai += 1
            if self._essai < self.config["cycle"]["essais_retour_m1"]:
                self.journal.warning("M1 pas revenu, nouvel essai")
                self._envoyer("M1_RETOUR")
                self._entree = self.horloge()  # le délai repart
            else:
                self._echouer("M1_PAS_REVENU")
        else:
            self._echouer("ACTION_ECHOUEE", action)

    def _avancer(self, maintenant: float) -> None:
        delais = self.config["delais"]
        duree = maintenant - self._entree
        fini = not self._attendus
        etat = self.etat

        if etat is E.CONNEXION:
            if fini:
                self._aller(E.REARMEMENT)
            elif duree > delais["connexion_s"]:
                self._echouer("CARTE_ABSENTE")

        elif etat is E.REARMEMENT:
            if fini:
                self._aller(E.CONFIGURATION)
            elif duree > delais["rearmement_s"]:
                self._echouer("DELAI_ACTION", "REARME_OK")

        elif etat is E.CONFIGURATION:
            if fini and self._reglages:
                # Un par un : la mémoire de réception de la carte ne fait que 64 octets.
                cle, valeur = self._reglages.pop(0)
                self._attendus = {f"CONFIG_OK {cle}"}
                self._entree = maintenant
                self._envoyer("CONFIG", cle, valeur)
            elif fini:
                self._aller(E.REFERENCE)
            elif duree > delais["action_s"]:
                self._echouer("DELAI_ACTION", ", ".join(self._attendus))

        elif etat is E.RUN:
            if self.objet_passe:
                self.objet_passe = False
                self.detectes += 1
                self.unite_en_cours = True
                self.journal.info("objet n° %d sur la plaque", self.detectes)
                self._aller(E.ARRET_CONVOYEUR)
            elif self.capteur:
                if maintenant - max(self._entree, self._capteur_depuis) > delais["passage_objet_s"]:
                    self._echouer("OBJET_COINCE")
            elif delais["sans_objet_s"] and duree > delais["sans_objet_s"]:
                self._echouer("CAPTEUR_SANS_OBJET")

        elif etat is E.STABILISATION:
            if duree >= self.config["cycle"]["stabilisation_s"]:
                self._aller(E.PHOTO)

        elif etat is E.PHOTO:
            self._avancer_photo(maintenant)

        elif etat is E.ANALYSE:
            self._avancer_analyse(duree)

        elif etat is E.CHUTE:
            if duree >= self.config["cycle"]["chute_s"]:
                self._aller(E.M1_RETOUR)

        else:  # REFERENCE, ARRET_CONVOYEUR, M1_ROTATION, M1_RETOUR, REPRISE
            if fini:
                self._aller(self._apres_actions())
            elif duree > delais["action_s"]:
                if "M1_RETOUR_OK" in self._attendus:
                    self._echouer("M1_PAS_REVENU", "aucune réponse de la carte")
                else:
                    self._echouer("DELAI_ACTION", ", ".join(sorted(self._attendus)))

    def _apres_actions(self) -> Etat:
        if self.etat is E.M1_RETOUR:
            self.unite_en_cours, self.statut = False, None
        return {
            E.REFERENCE: E.REPRISE,
            E.ARRET_CONVOYEUR: E.STABILISATION,
            E.M1_ROTATION: E.CHUTE,
            E.M1_RETOUR: E.REPRISE,
            E.REPRISE: E.RUN,
        }[self.etat]

    def _avancer_analyse(self, duree: float) -> None:
        try:
            statut = self.controle.resultat()
            if statut is None:
                if duree <= self.config["delais"]["analyse_s"]:
                    return
                statut = self.controle.abandonner(
                    f"délai d'analyse dépassé ({self.config['delais']['analyse_s']:g} s)")
        except SuiviImpossible as e:
            self._echouer("SUIVI_IMPOSSIBLE", str(e))
            return
        self.statut = statut
        self.statuts[statut] += 1
        self.journal.info("décision : %s, côté %s", statut, self.config["tri"][statut])
        self._aller(E.M1_ROTATION)

    def _avancer_photo(self, maintenant: float) -> None:
        if self._pause_jusqua is not None:
            if maintenant < self._pause_jusqua:
                return
            self._pause_jusqua = None
            self._demander_photo(maintenant)
            return
        photo = self.camera.resultat()
        if photo is None:
            if maintenant - self._entree <= self.config["delais"]["photo_s"]:
                return
            raison = "la caméra ne répond pas"
        elif photo.ok:
            self.photos.append(photo.chemins)
            self.journal.info("PHOTO_OK %s", ", ".join(photo.chemins))
            self._aller(E.ANALYSE)
            return
        else:
            raison = photo.detail
        maxi = self.config["cycle"]["essais_photo"]
        self.journal.warning("photo ratée (%d/%d) : %s", self._essai, maxi, raison)
        if self._essai >= maxi:
            self._echouer("PHOTO_IMPOSSIBLE", raison)
        else:
            self._pause_jusqua = maintenant + self.config["cycle"]["pause_entre_photos_s"]

    def _demander_photo(self, maintenant: float) -> None:
        self._essai += 1
        self._entree = maintenant
        self.camera.demander()

    # --- Changements d'état ----------------------------------------------------------

    def _aller(self, suivant: Etat) -> None:
        if self.etat is suivant:
            return
        if suivant not in ARRETS and suivant not in TRANSITIONS[self.etat]:
            raise RuntimeError(f"passage interdit : {self.etat.value} -> {suivant.value}")
        self.journal.info("état %s -> %s", self.etat.value, suivant.value)
        self.etat = suivant
        self._entree = self.horloge()
        self._essai = 0
        self._pause_jusqua = None
        self._attendus = set()

        if suivant is E.CONNEXION:
            self._attendus = {"PONG"}
            self._envoyer("PING")
        elif suivant is E.REARMEMENT:
            self._ordonner({"REARMER": "REARME_OK"})
        elif suivant is E.CONFIGURATION:
            self._reglages = list(self.config["carte"].items())
        elif suivant is E.REFERENCE:
            self._ordonner({"PORTE_FERMER": "PORTE_FERMEE", "M1_RETOUR": "M1_RETOUR_OK"})
        elif suivant is E.ARRET_CONVOYEUR:
            # La carte a déjà coupé le tapis d'elle-même ; l'ordre sert de confirmation.
            self._ordonner({"TAPIS_ARRET": "TAPIS_ARRETE", "PORTE_FERMER": "PORTE_FERMEE"})
        elif suivant is E.PHOTO:
            self._demander_photo(self._entree)
        elif suivant is E.ANALYSE:
            self.controle.demander(self.photos[-1])
        elif suivant is E.M1_ROTATION:
            if self.config["tri"][self.statut] == "gauche":
                self._ordonner({"M1_GAUCHE": "M1_GAUCHE_OK"})
            else:
                self._ordonner({"M1_DROITE": "M1_DROITE_OK"})
        elif suivant is E.M1_RETOUR:
            self._ordonner({"M1_RETOUR": "M1_RETOUR_OK"})
        elif suivant is E.REPRISE:
            self._ordonner({"PORTE_OUVRIR": "PORTE_OUVERTE", "TAPIS_MARCHE": "TAPIS_EN_MARCHE"})

    def _ordonner(self, ordres: dict[str, str]) -> None:
        self._attendus = set(ordres.values())
        for ordre in ordres:
            self._envoyer(ordre)

    def _envoyer(self, ordre: str, *args) -> None:
        niveau = logging.DEBUG if ordre == "PING" else logging.INFO
        self.journal.log(niveau, "  PC -> %s", " ".join([ordre, *map(str, args)]))
        try:
            self.materiel.commander(ordre, *args)
        except MaterielErreur as e:
            # Sans liaison, c'est le chien de garde de la carte qui arrête les moteurs.
            if self.etat not in ARRETS:
                self._echouer("LIAISON_SERIE", str(e))

    def _echouer(self, code: str, detail: str = "") -> None:
        depuis = self.etat.value
        self._aller(E.ERREUR)  # d'abord : un envoi raté ne doit pas boucler ici
        self.erreur = code
        self.journal.error("%s pendant %s : %s%s", code, depuis, MESSAGES[code],
                           f" ({detail})" if detail else "")
        self._consigne()
        self._envoyer("ARRET")

    def _urgence(self, origine: str) -> None:
        if self.etat is not E.ARRET_URGENCE:
            self.journal.error("ARRÊT D'URGENCE %s", origine)
            if self.etat is not E.ERREUR:  # sinon, déjà dit
                self._consigne()
        self.erreur = "ARRET_URGENCE"
        self._aller(E.ARRET_URGENCE)

    def _consigne(self) -> None:
        """Que faire de l'objet en cours, avant de reprendre."""
        if not self.unite_en_cours:
            self.journal.warning("avant de reprendre, vérifier que la plaque est vide ; un objet "
                                 "trouvé dessus se remet à l'entrée")
        elif self.statut is None:
            self.journal.warning("objet en cours pas encore contrôlé : vider la plaque "
                                 "et le remettre à l'entrée")
        else:
            self.journal.warning("objet en cours déjà enregistré %s : s'il est encore sur la "
                                 "plaque, le déposer à la main côté %s, sans le repasser",
                                 self.statut, self.config["tri"][self.statut])
