"""Tests du poste de contrôle avec un faux port série (sans carte, caméra ni OCR)."""

import csv
import threading

import numpy as np
import pytest

from poste import direct
from poste.cameras import Cameras, DossierImages, ErreurCamera
from poste.poste import Poste, main
from poste.protocole import CarteClavier, CarteSerie


class FauxPort:
    """Port série simulé : rend les lignes prévues, puis b"" (délai de lecture)."""

    def __init__(self, *lignes: bytes, horloge=None):
        self.a_lire = list(lignes)
        self.ecrit: list[bytes] = []
        self.horloge = horloge

    def readline(self) -> bytes:
        if self.a_lire:
            return self.a_lire.pop(0)
        if self.horloge:
            self.horloge.t += 0.5  # un readline vide dure le délai du port
        return b""

    def write(self, donnees: bytes):
        self.ecrit.append(donnees)

    def flush(self):
        pass


class Horloge:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class FaussesCameras:
    def __init__(self, erreur=None):
        self.erreur = erreur
        self.fermees = False

    def capturer(self, dossier):
        if self.erreur:
            raise self.erreur
        dossier.mkdir(parents=True)
        chemin = dossier / "camera0.png"
        chemin.write_bytes(b"image")
        return [chemin]

    def fermer(self):
        self.fermees = True


def carte(*lignes):
    horloge = Horloge()
    port = FauxPort(*lignes, horloge=horloge)
    messages = []
    return CarteSerie(port, afficher=messages.append, horloge=horloge), port, messages


def decision(statut):
    return {"statut": statut, "raisons": [], "patient_id": "P003",
            "horodatage": "2026-12-15T10:00:00+01:00", "lecture": {"images": []}}  # fmt: skip


def poste(tmp_path, carte_, controler, cameras=None, **options):
    return Poste(
        carte_, cameras or FaussesCameras(), controler, "P003",
        journal=tmp_path / "trace.csv", dossier_captures=tmp_path / "captures",
        afficher=lambda m: None, **options,
    )  # fmt: skip


def journal(tmp_path):
    with open(tmp_path / "trace.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# --- Protocole --------------------------------------------------------------


def test_attendre_objet_ignore_le_reste_et_accepte_crlf():
    c, _, messages = carte(b"PRET\n", b"bonjour\n", b"ERREUR OBJET_BLOQUE\n", b"objet\r\n")
    assert c.attendre_objet()
    assert messages == ["Message inconnu ignoré : 'bonjour'", "Carte : ERREUR OBJET_BLOQUE"]


def test_attendre_pret_avec_delai():
    c, _, _ = carte()
    assert not c.attendre_pret(2.0)
    c, _, _ = carte(b"PRET\n")
    assert c.attendre_pret(2.0)


def test_envoyer_seulement_c_ou_v():
    c, port, _ = carte()
    c.envoyer("C")
    c.envoyer("V")
    assert port.ecrit == [b"C\n", b"V\n"]
    with pytest.raises(ValueError):
        c.envoyer("X")


# --- Décision envoyée à la carte ---------------------------------------------


@pytest.mark.parametrize(
    "statut, code",
    [("CONFORME", "C"), ("NON_CONFORME", "V"), ("A_VERIFIER", "V"), (None, "V")],
)
def test_c_seulement_si_conforme(tmp_path, statut, code):
    c, port, _ = carte(b"OBJET\n", b"PRET\n")
    assert poste(tmp_path, c, lambda images: decision(statut)).tourner(1) == 1
    assert port.ecrit == [f"{code}\n".encode()]
    assert journal(tmp_path)[0]["patient_id"] == "P003"


def test_erreur_d_analyse_donne_v_et_une_trace(tmp_path):
    def plante(images):
        raise RuntimeError("moteur OCR en panne")

    c, port, _ = carte(b"OBJET\n", b"PRET\n")
    poste(tmp_path, c, plante).tourner(1)
    assert port.ecrit == [b"V\n"]
    ligne = journal(tmp_path)[0]
    assert ligne["statut"] == "A_VERIFIER" and "ERREUR_POSTE" in ligne["raisons"]
    assert ligne["images"].endswith("camera0.png")


def test_erreur_camera_donne_v(tmp_path):
    c, port, _ = carte(b"OBJET\n", b"PRET\n")
    cameras = FaussesCameras(erreur=ErreurCamera("Caméra 1 : image non lue"))
    poste(tmp_path, c, lambda i: decision("CONFORME"), cameras).tourner(1)
    assert port.ecrit == [b"V\n"]


def test_delai_d_analyse_depasse_donne_v(tmp_path):
    fin = threading.Event()

    def trop_long(images):
        fin.wait(5)
        return decision("CONFORME")

    c, port, _ = carte(b"OBJET\n", b"PRET\n")
    p = poste(tmp_path, c, trop_long, delai_analyse=0.05)
    p.tourner(1)
    fin.set()
    assert port.ecrit == [b"V\n"]
    assert "DELAI_DEPASSE" in journal(tmp_path)[0]["raisons"]
    p.fermer()


def test_conforme_sans_trace_possible_donne_v(tmp_path):
    c, port, _ = carte(b"OBJET\n", b"PRET\n")
    p = poste(tmp_path, c, lambda i: decision("CONFORME"))
    p.journal = tmp_path  # un dossier : écriture impossible
    resultat = p.traiter_objet()
    assert port.ecrit == [b"V\n"] and "traçabilité impossible" in resultat.detail


def test_enchainement_de_plusieurs_objets(tmp_path):
    statuts = iter(["CONFORME", "NON_CONFORME", "CONFORME"])
    c, port, _ = carte(b"OBJET\n", b"PRET\n", b"OBJET\n", b"PRET\n", b"OBJET\n", b"PRET\n")
    n = poste(tmp_path, c, lambda i: decision(next(statuts))).tourner(3)
    assert n == 3 and port.ecrit == [b"C\n", b"V\n", b"C\n"]
    assert len(journal(tmp_path)) == 3
    assert len(list((tmp_path / "captures").iterdir())) == 3


def test_pret_manquant_signale_puis_la_boucle_continue(tmp_path):
    messages = []
    c, port, _ = carte(b"OBJET\n")
    p = poste(tmp_path, c, lambda i: decision("CONFORME"), delai_pret=1.0)
    p.afficher = messages.append
    p.tourner(1)
    assert port.ecrit == [b"C\n"]
    assert any("PRET non reçu" in m for m in messages)


# --- Simulations -------------------------------------------------------------


def test_simulation_clavier():
    reponses = iter(["", ""])

    def lire(invite):
        try:
            return next(reponses)
        except StopIteration:
            raise EOFError

    affiche = []
    c = CarteClavier(lire, affiche.append)
    assert c.attendre_objet() and c.attendre_objet() and not c.attendre_objet()
    c.envoyer("C")
    assert "gauche" in affiche[0] and c.attendre_pret()


def test_dossier_images_un_sous_dossier_par_objet(tmp_path):
    for objet, vues in (("a", 2), ("b", 1)):
        (tmp_path / "src" / objet).mkdir(parents=True)
        for i in range(vues):
            (tmp_path / "src" / objet / f"{i}.jpg").write_bytes(b"x")
    cameras = DossierImages(tmp_path / "src")
    assert len(cameras.capturer(tmp_path / "c1")) == 2
    assert len(cameras.capturer(tmp_path / "c2")) == 1
    assert len(cameras.capturer(tmp_path / "c3")) == 2  # on recommence


def test_dossier_images_sans_sous_dossier(tmp_path):
    for nom in ("a.png", "b.JPG", "notes.txt"):
        (tmp_path / nom).write_bytes(b"x")
    assert len(DossierImages(tmp_path).objets) == 2
    with pytest.raises(ErreurCamera):
        DossierImages(tmp_path / "absent")


class FauxCv2:
    CAP_PROP_FRAME_WIDTH, CAP_PROP_FRAME_HEIGHT = 3, 4
    CAP_PROP_FOURCC, CAP_PROP_AUTOFOCUS, CAP_PROP_FOCUS = 6, 39, 28
    CAP_PROP_AUTO_EXPOSURE, CAP_PROP_EXPOSURE = 21, 15

    @staticmethod
    def VideoWriter_fourcc(*lettres):
        return "".join(lettres)

    def __init__(self, ouvertes=(0, 1), lecture_ok=True):
        self.ouvertes, self.lecture_ok, self.ecrites = ouvertes, lecture_ok, []
        cv2 = self

        class VideoCapture:
            def __init__(self, indice, *api):
                self.indice, self.reglages = indice, {}

            def isOpened(self):
                return self.indice in cv2.ouvertes

            def set(self, prop, valeur):
                self.reglages[prop] = valeur

            def grab(self):
                return True

            def read(self):
                ok = cv2.lecture_ok
                return ok, np.zeros((2, 2, 3), np.uint8) if ok else None

            def release(self):
                pass

        self.VideoCapture = VideoCapture

    def imwrite(self, chemin, image):
        self.ecrites.append(chemin)
        return True


def test_cameras_une_image_par_camera(tmp_path):
    cv2 = FauxCv2()
    cameras = Cameras([0, 1], 1920, 1080, stabilisation=0, cv2=cv2)
    chemins = cameras.capturer(tmp_path / "objet")
    assert [c.name for c in chemins] == ["camera0.png", "camera1.png"]
    reglages = cameras.captures[0][1].reglages
    assert (reglages[3], reglages[4], reglages[6]) == (1920, 1080, "MJPG")
    assert reglages[39] == 1 and 28 not in reglages and 15 not in reglages  # auto


def test_cameras_reglages_manuels():
    cameras = Cameras([0], mise_au_point=40, exposition=-6, stabilisation=0, cv2=FauxCv2())
    reglages = cameras.captures[0][1].reglages
    assert (reglages[39], reglages[28], reglages[15]) == (0, 40, -6)


def test_camera_absente_ou_illisible(tmp_path):
    with pytest.raises(ErreurCamera, match="Caméra 2"):
        Cameras([0, 2], stabilisation=0, cv2=FauxCv2())
    cameras = Cameras([0], stabilisation=0, cv2=FauxCv2(lecture_ok=False))
    with pytest.raises(ErreurCamera, match="non lue"):
        cameras.capturer(tmp_path)


def test_commande_exige_un_port_ou_la_simulation(capsys):
    with pytest.raises(SystemExit):
        main(["--patient", "P003.json"])
    assert "--simulation-carte" in capsys.readouterr().err


# --- Affichage en direct ----------------------------------------------------


def test_direct_montre_la_phase_puis_la_decision(tmp_path):
    vues = []

    def controler(images):
        vues.append(direct.lire(tmp_path / "direct"))
        return decision("CONFORME")

    c, port, _ = carte(b"OBJET\n", b"PRET\n")
    p = poste(tmp_path, c, controler, dossier_direct=tmp_path / "direct")
    p.tourner(1)
    assert vues[0]["phase"] == direct.ANALYSE and vues[0]["decision"] is None
    etat = direct.lire(tmp_path / "direct")
    assert (etat["phase"], etat["patient_id"]) == (direct.ATTENTE, "P003")
    assert etat["decision"]["statut"] == "CONFORME"
    p.fermer()
    assert direct.lire(tmp_path / "direct")["phase"] == direct.ARRET


def test_direct_montre_a_verifier_si_la_trace_echoue(tmp_path):
    c, port, _ = carte()
    p = poste(tmp_path, c, lambda i: decision("CONFORME"), dossier_direct=tmp_path / "direct")
    p.journal = tmp_path  # un dossier : écriture impossible
    p.traiter_objet()
    assert port.ecrit == [b"V\n"]
    assert direct.lire(tmp_path / "direct")["decision"]["statut"] == "A_VERIFIER"


def test_direct_impossible_ne_change_pas_la_reponse(tmp_path):
    (tmp_path / "fichier").write_text("x")
    c, port, _ = carte()
    poste(tmp_path, c, lambda i: decision("CONFORME"),
          dossier_direct=tmp_path / "fichier").traiter_objet()  # fmt: skip
    assert port.ecrit == [b"C\n"]


def test_direct_absent_ou_illisible(tmp_path):
    assert direct.lire(tmp_path) is None
    direct.chemin(tmp_path).write_text("[]")
    assert direct.lire(tmp_path) is None
