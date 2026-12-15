"""Dialogue avec la carte OpenRB-150 sur le port série (voir docs/protocole_serie.md).

Messages : une ligne de texte ASCII terminée par « \\n » (« \\r\\n » accepté).
  carte -> PC : OBJET (objet arrêté sur la plaque), PRET (plaque revenue à plat),
                ERREUR <texte> (information, journalisée)
  PC -> carte : C (conforme, bascule à gauche) ou V (à vérifier, bascule à droite)
"""

import time
from typing import Callable

OBJET, PRET = "OBJET", "PRET"
CONFORME, A_VERIFIER = "C", "V"


class CarteSerie:
    """Carte reliée par un port série (pyserial) ou tout objet qui a
    `readline()` (renvoie b"" après son délai) et `write()`."""

    def __init__(
        self,
        port,
        afficher: Callable[[str], None] = print,
        horloge: Callable[[], float] = time.monotonic,
    ):
        self.port = port
        self.afficher = afficher
        self.horloge = horloge

    @classmethod
    def ouvrir(cls, nom: str, vitesse: int = 115200, **options) -> "CarteSerie":
        import serial  # pyserial

        # Délai de lecture court : on reprend la main régulièrement pour
        # surveiller les délais d'attente.
        port = serial.Serial(nom, vitesse, timeout=0.5)
        port.reset_input_buffer()
        return cls(port, **options)

    def _attendre(self, attendu: str, delai: float | None) -> bool:
        fin = None if delai is None else self.horloge() + delai
        while True:
            brut = self.port.readline()
            if brut:
                message = brut.decode("ascii", "replace").strip()
                if message.upper() == attendu:
                    return True
                if message.upper().startswith("ERREUR"):
                    self.afficher(f"Carte : {message}")
                elif message and message.upper() not in (OBJET, PRET):
                    self.afficher(f"Message inconnu ignoré : {message!r}")
            if fin is not None and self.horloge() >= fin:
                return False

    def attendre_objet(self, delai: float | None = None) -> bool:
        """Attend « OBJET ». Faux seulement si le délai (facultatif) est dépassé."""
        return self._attendre(OBJET, delai)

    def envoyer(self, code: str) -> None:
        if code not in (CONFORME, A_VERIFIER):
            raise ValueError(f"Réponse invalide : {code!r}")
        self.port.write(f"{code}\n".encode("ascii"))
        if hasattr(self.port, "flush"):
            self.port.flush()

    def attendre_pret(self, delai: float | None = None) -> bool:
        return self._attendre(PRET, delai)

    def fermer(self) -> None:
        if hasattr(self.port, "close"):
            self.port.close()


class CarteClavier:
    """Simulation sans carte : la touche Entrée signale un objet."""

    def __init__(
        self,
        lire: Callable[[str], str] = input,
        afficher: Callable[[str], None] = print,
    ):
        self.lire = lire
        self.afficher = afficher

    def attendre_objet(self, delai: float | None = None) -> bool:
        try:
            self.lire("[simulation] Entrée = objet sur la plaque, Ctrl+D pour arrêter ")
        except EOFError:
            return False
        return True

    def envoyer(self, code: str) -> None:
        if code not in (CONFORME, A_VERIFIER):
            raise ValueError(f"Réponse invalide : {code!r}")
        cote = "gauche (conforme)" if code == CONFORME else "droite (à vérifier)"
        self.afficher(f"[simulation] -> carte : {code}, bascule à {cote}")

    def attendre_pret(self, delai: float | None = None) -> bool:
        return True

    def fermer(self) -> None:
        pass
