"""Frontière entre la logique et le matériel.

- `Materiel` : moteurs et capteur, vus comme des ordres et des événements ;
- `Camera` : une photo demandée, puis son résultat, sans bloquer la machine.

Protocole texte avec la carte : docs/protocole_convoyeur.md.
"""

import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol


class MaterielErreur(Exception):
    """Liaison avec la carte perdue."""


class PhotoRatee(Exception):
    """Photo impossible ou de mauvaise qualité : un nouvel essai est permis."""


@dataclass
class Evenement:
    nom: str
    args: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        return " ".join([self.nom, *self.args])


@dataclass
class Photo:
    ok: bool
    chemins: list[str] = field(default_factory=list)  # une photo par face
    detail: str = ""       # raison de l'échec


class SuiviImpossible(Exception):
    """Décision impossible à enregistrer : l'unité ne doit pas être triée."""


class Materiel(Protocol):
    def commander(self, ordre: str, *args: Any) -> None: ...
    def evenements(self) -> list[Evenement]: ...
    def fermer(self) -> None: ...


class Camera(Protocol):
    def demander(self) -> None: ...
    def resultat(self) -> Photo | None: ...
    def fermer(self) -> None: ...


class Controle(Protocol):
    """Analyse des photos d'une unité. `resultat` enregistre la décision et renvoie le statut."""

    def demander(self, photos: list[str]) -> None: ...
    def resultat(self) -> str | None: ...
    def abandonner(self, raison: str) -> str: ...
    def fermer(self) -> None: ...


class MaterielSerie:
    """Carte Arduino. `port` : pyserial, ou tout objet avec `in_waiting`, `read`, `write`."""

    def __init__(self, port):
        self.port = port
        self._reste = b""

    @classmethod
    def ouvrir(cls, nom: str, vitesse: int) -> "MaterielSerie":
        import serial

        try:
            port = serial.Serial(nom, vitesse, timeout=0, write_timeout=0.5)
            port.reset_input_buffer()
        except (OSError, serial.SerialException) as e:
            raise MaterielErreur(str(e)) from e
        return cls(port)

    def commander(self, ordre: str, *args: Any) -> None:
        ligne = " ".join([ordre, *(str(a) for a in args)])
        try:
            self.port.write(ligne.encode("ascii") + b"\n")
        except OSError as e:  # SerialException en hérite
            raise MaterielErreur(str(e)) from e

    def evenements(self) -> list[Evenement]:
        try:
            self._reste += self.port.read(self.port.in_waiting or 1)
        except OSError as e:
            raise MaterielErreur(str(e)) from e
        *lignes, self._reste = self._reste.split(b"\n")
        mots = (ligne.decode("ascii", "replace").split() for ligne in lignes)
        return [Evenement(m[0].upper(), m[1:]) for m in mots if m]

    def fermer(self) -> None:
        time.sleep(0.1)  # laisse partir le dernier ordre (arrêt)
        self.port.close()


class TacheEnFil:
    """Exécute une fonction lente dans un fil, une demande à la fois.

    Le résultat d'une demande dépassée par une autre est jeté : il ne peut pas passer
    pour celui de l'objet suivant.
    """

    def __init__(self, fonction: Callable):
        self._fonction = fonction
        self._demandes: queue.Queue = queue.Queue()
        self._resultats: queue.Queue = queue.Queue()
        self._numero = 0
        self._fil = threading.Thread(target=self._boucle, daemon=True)
        self._fil.start()

    def _boucle(self) -> None:
        while (demande := self._demandes.get()) is not None:
            numero, args = demande
            if numero != self._numero:
                continue  # abandonnée avant même d'avoir commencé
            try:
                resultat = (self._fonction(*args), None)
            except Exception as e:  # panne USB, disque plein, OCR… : à l'appelant de juger
                resultat = (None, e)
            self._resultats.put((numero, resultat))

    def demander(self, *args) -> None:
        self._numero += 1
        self._demandes.put((self._numero, args))

    def abandonner(self) -> None:
        self._numero += 1

    def resultat(self) -> tuple[Any, Exception | None] | None:
        """(valeur, erreur), ou None tant que ce n'est pas fini."""
        while True:
            try:
                numero, resultat = self._resultats.get_nowait()
            except queue.Empty:
                return None
            if numero == self._numero:
                return resultat

    def fermer(self) -> None:
        self._demandes.put(None)
        self._fil.join(timeout=2)


class CameraEnFil:
    """Rend non bloquante une fonction `photographier() -> list[str]` (chemins des fichiers)."""

    def __init__(self, photographier: Callable[[], list[str]], fermer: Callable[[], None] = lambda: None):
        self._tache = TacheEnFil(photographier)
        self._fermer = fermer

    def demander(self) -> None:
        self._tache.demander()

    def resultat(self) -> Photo | None:
        fini = self._tache.resultat()
        if fini is None:
            return None
        chemins, erreur = fini
        if erreur is None:
            return Photo(True, chemins)
        return Photo(False, detail=str(erreur) or type(erreur).__name__)

    def fermer(self) -> None:
        self._tache.fermer()
        self._fermer()
