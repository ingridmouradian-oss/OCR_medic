"""Machine de tri : machine à états, protocole, configuration, choix de la photo."""

import re
import time
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from ia_integration.preparation import Preparation
from machine import camera_oak, camera_webcam, config as cfg
from machine.__main__ import main
from machine.camera_oak import CameraOak, DetecteurStabilite
from machine.etats import MESSAGES, Etat, Machine
from machine.controle import ControlePatient
from machine.materiel import (
    CameraEnFil, MaterielErreur, MaterielSerie, PhotoRatee, SuiviImpossible)
from machine.simulation import (
    SCENARIOS, ArduinoSimule, CameraSimulee, ControleSimule, Horloge, simuler)

INO = Path(__file__).parents[1] / "optique/convoyeur_mega/convoyeur_mega.ino"


@pytest.fixture
def config():
    return cfg.lire()


# --- Cycle ---------------------------------------------------------------------------


def test_cycle_normal_dans_l_ordre(config):
    machine, carte = simuler(config, "normal", objets=1)
    ordres = [o for o in carte.recus if o != "CONFIG"]
    assert ordres == [
        "REARMER", "PORTE_FERMER", "M1_RETOUR",       # mise en référence
        "PORTE_OUVRIR", "TAPIS_MARCHE",
        "TAPIS_ARRET", "PORTE_FERMER",                # objet détecté
        "M1_GAUCHE", "M1_RETOUR",                     # conforme
        "PORTE_OUVRIR", "TAPIS_MARCHE",
        "ARRET",
    ]
    assert (machine.detectes, len(machine.photos)) == (1, 1)


def test_reglages_envoyes_a_la_carte(config):
    _, carte = simuler(config, objets=1)
    assert carte.reglages == {c: str(v) for c, v in config["carte"].items()}


UN_DE_CHAQUE = {"CONFORME": 1, "A_VERIFIER": 1, "NON_CONFORME": 1}


@pytest.mark.parametrize("scenario, erreur, statuts, bacs", [
    ("normal", None, UN_DE_CHAQUE, (2, 1)),
    ("photo_ratee", None, UN_DE_CHAQUE, (2, 1)),
    ("photo_impossible", None, UN_DE_CHAQUE, (2, 1)),
    ("camera_muette", "PHOTO_IMPOSSIBLE", {}, (0, 0)),
    ("analyse_trop_longue", None, {"A_VERIFIER": 3}, (3, 0)),
    ("suivi_impossible", None, UN_DE_CHAQUE, (2, 1)),
    ("objet_coince", "OBJET_COINCE", {}, (0, 0)),
    ("m1_retour_lent", None, UN_DE_CHAQUE, (2, 1)),
    ("m1_bloque", None, UN_DE_CHAQUE, (2, 1)),
    ("porte_bloquee", "ACTION_ECHOUEE", {}, (0, 0)),
    ("capteur_mort", "CAPTEUR_SANS_OBJET", {}, (0, 0)),
    ("objet_au_depart", None, UN_DE_CHAQUE | {"CONFORME": 2}, (3, 1)),
    ("arret_urgence", None, UN_DE_CHAQUE, (2, 1)),
    ("carte_muette", "CARTE_MUETTE", {}, (0, 0)),
    ("carte_redemarre", None, UN_DE_CHAQUE, (2, 1)),
])
def test_scenarios(config, scenario, erreur, statuts, bacs):
    """Après une reprise, chaque objet est enregistré une fois et se trouve du bon côté."""
    machine, carte = simuler(config, scenario)
    assert machine.etat is Etat.ARRETE
    assert (machine.erreur, dict(machine.statuts)) == (erreur, statuts)
    assert (carte.bacs["gauche"], carte.bacs["droite"]) == bacs
    assert not carte.tapis


def test_tous_les_scenarios_sont_verifies():
    marque = test_scenarios.pytestmark[0]
    assert {cas[0] for cas in marque.args[1]} == set(SCENARIOS)


def jusqu_a(config, etat, duree_s=30):
    horloge = Horloge()
    carte = ArduinoSimule(horloge, config)
    machine = Machine(config, MaterielSerie(carte), CameraSimulee(horloge),
                      ControleSimule(horloge), horloge)
    while machine.etat is not etat and horloge.t < duree_s:
        machine.tick()
        horloge.t += 0.01
    assert machine.etat is etat
    return machine, carte, horloge


def test_m1_ne_tourne_qu_apres_la_decision(config):
    machine, carte, _ = jusqu_a(config, Etat.ANALYSE)
    assert "M1_GAUCHE" not in carte.recus and "M1_DROITE" not in carte.recus
    assert not carte.tapis and not carte.porte_ouverte


@pytest.mark.parametrize("etat", [
    Etat.CONFIGURATION, Etat.RUN, Etat.ARRET_CONVOYEUR, Etat.PHOTO, Etat.ANALYSE,
    Etat.M1_ROTATION, Etat.CHUTE, Etat.M1_RETOUR,
])
def test_arret_urgence_depuis_le_pc(config, etat):
    machine, carte, horloge = jusqu_a(config, etat)
    machine.arret_urgence()
    for _ in range(500):
        machine.tick()
        horloge.t += 0.01
    assert machine.etat is Etat.ARRET_URGENCE  # jamais de reprise toute seule
    assert carte.verrou and not carte.tapis and not carte.mouvements
    assert machine.reprendre()


def test_la_detection_seule_n_arrete_rien(config):
    """Le tapis continue tant que l'objet est devant le capteur : il n'est pas sur la plaque."""
    machine, carte, horloge = jusqu_a(config, Etat.RUN)
    while not machine.capteur:
        machine.tick()
        horloge.t += 0.01
    assert machine.etat is Etat.RUN and carte.tapis and not carte.plaque
    while machine.etat is Etat.RUN:
        machine.tick()
        horloge.t += 0.01
    assert machine.etat is Etat.ARRET_CONVOYEUR and carte.plaque


def test_objet_passe_pendant_la_reprise_du_tapis(config):
    """Deux objets rapprochés : le second ne doit pas être oublié."""
    machine, carte, _ = jusqu_a(config, Etat.REPRISE)
    carte._ecrire("OBJET_PASSE")
    machine.tick()
    assert machine.etat is Etat.REPRISE and machine.objet_passe


def test_objet_retire_pendant_un_arret_pas_compte(config):
    machine, carte, horloge = jusqu_a(config, Etat.RUN)
    while not machine.capteur:
        machine.tick()
        horloge.t += 0.01
    machine.arret_urgence()
    carte.retirer_du_capteur()
    machine.tick()
    assert not machine.capteur and not machine.objet_passe and machine.detectes == 0


def test_reprise_refusee_bouton_enfonce(config):
    machine, carte, horloge = jusqu_a(config, Etat.RUN)
    carte.pannes.urgence_a = horloge.t
    for _ in range(10):
        machine.tick()
        horloge.t += 0.01
    machine.reprendre()
    for _ in range(20):
        machine.tick()
        horloge.t += 0.01
    assert machine.etat is Etat.ARRET_URGENCE


def test_carte_absente(config):
    horloge = Horloge()
    port = SimpleNamespace(in_waiting=0, read=lambda n: b"", write=lambda o: None)
    machine = Machine(config, MaterielSerie(port), CameraSimulee(horloge),
                      ControleSimule(horloge), horloge)
    while machine.etat is Etat.CONNEXION:
        machine.tick()
        horloge.t += 0.1
    assert machine.erreur == "CARTE_ABSENTE"


def test_liaison_serie_perdue(config):
    machine, carte, _ = jusqu_a(config, Etat.RUN)

    def debranche(*_):
        raise OSError("périphérique retiré")

    machine.materiel.port = SimpleNamespace(in_waiting=0, read=debranche, write=debranche)
    machine.tick()
    assert (machine.etat, machine.erreur) == (Etat.ERREUR, "LIAISON_SERIE")
    machine.reprendre()  # toujours débranché
    assert machine.etat is Etat.ERREUR


def test_passage_interdit(config):
    machine, *_ = jusqu_a(config, Etat.RUN)
    with pytest.raises(RuntimeError):
        machine._aller(Etat.ANALYSE)


def test_messages_coupes_par_le_port():
    morceaux = [b"OBJET_DE", b"TECTE\r\nPON", b"G\n"]
    port = SimpleNamespace(in_waiting=1, read=lambda n: morceaux.pop(0))
    materiel = MaterielSerie(port)
    assert [[str(e) for e in materiel.evenements()] for _ in range(3)] == [
        [], ["OBJET_DETECTE"], ["PONG"]]


# --- Les deux côtés du protocole --------------------------------------------------------


def test_programme_arduino_et_pc_parlent_la_meme_langue(config):
    ino = INO.read_text(encoding="utf-8")
    valeurs = dict(re.findall(r'\{"(\w+)", ([\d.]+)\}', ino))
    assert {c: float(v) for c, v in valeurs.items()} == config["carte"]
    ordres = set(re.findall(r'strcmp\(ordre, "(\w+)"\)', ino))
    etats = Path(Machine.__module__.replace(".", "/") + ".py")
    source = (INO.parents[2] / etats).read_text(encoding="utf-8")
    envoyes = set(re.findall(r'_envoyer\("(\w+)"', source))
    paires = dict(re.findall(r'"((?:PORTE|TAPIS|M1)_\w+|REARMER)": "(\w+)"', source))
    assert envoyes | set(paires) == ordres
    for reponse in paires.values():
        assert f'"{reponse}' in ino


def test_chaque_erreur_a_son_explication():
    source = (INO.parents[2] / "machine/etats.py").read_text(encoding="utf-8")
    assert set(re.findall(r'_echouer\("(\w+)"', source)) == set(MESSAGES)


# --- Configuration -------------------------------------------------------------------------


@pytest.mark.parametrize("texte", [
    "cycle: {essais_photo: 0}",
    "cycle: {essais_photo: deux}",
    "cycle: {stabilisation_s: -1}",
    "cycle: {inconnu: 1}",
    "autre: 1",
    "delais: {action_s: 2}",
    "carte: {chien_de_garde_ms: 500}",
    "carte: {m1_gauche_deg: 400}",
    "tri: {A_VERIFIER: milieu}",
    "tri: {NON_CONFORME: gauche}",
    "carte: {profil_vitesse: 0}",
    "camera: {exposition_us: 50000}",
    "camera: {iso: 50}",
    "camera: {images_par_s: 0}",
    "- liste",
])
def test_configuration_refusee(tmp_path, texte):
    chemin = tmp_path / "c.yaml"
    chemin.write_text(texte, encoding="utf-8")
    with pytest.raises(cfg.ConfigInvalide):
        cfg.lire(chemin)


def test_configuration_partielle(tmp_path, config):
    chemin = tmp_path / "c.yaml"
    chemin.write_text("cycle: {stabilisation_s: 1}\ncamera: {mise_au_point: null}", encoding="utf-8")
    lue = cfg.lire(chemin)
    assert lue["cycle"]["stabilisation_s"] == 1
    assert lue["camera"]["mise_au_point"] is None
    assert lue["carte"] == config["carte"]


# --- Caméra ------------------------------------------------------------------------------------


def attendre_resultat(camera):
    fin = time.monotonic() + 5
    while (photo := camera.resultat()) is None and time.monotonic() < fin:
        time.sleep(0.001)
    return photo


def test_camera_en_fil():
    reponses = iter([["a.jpg"], PhotoRatee("floue"), OSError("disque plein")])

    def photographier():
        r = next(reponses)
        if isinstance(r, Exception):
            raise r
        return r

    camera = CameraEnFil(photographier)
    resultats = []
    for _ in range(3):
        camera.demander()
        resultats.append(attendre_resultat(camera))
    camera.fermer()
    assert [(p.ok, p.chemins, p.detail) for p in resultats] == [
        (True, ["a.jpg"], ""), (False, [], "floue"), (False, [], "disque plein")]


def test_photo_en_retard_jetee():
    """Une photo abandonnée ne doit pas servir à l'objet suivant."""
    import threading

    libre = threading.Event()
    noms = iter([["ancienne.jpg"], ["nouvelle.jpg"]])

    def photographier():
        libre.wait(5)
        return next(noms)

    camera = CameraEnFil(photographier)
    camera.demander()
    while not camera._tache._demandes.empty():  # la première photo est commencée
        time.sleep(0.001)
    camera.demander()
    libre.set()
    assert attendre_resultat(camera).chemins == ["nouvelle.jpg"]
    camera.fermer()


def scene(x=100):
    image = np.full((240, 320), 120, np.uint8)
    image[80:160, x:x + 60] = 30
    return image


def test_stabilite():
    detecteur = DetecteurStabilite(images=3, seuil_pixel=12, part_max=0.002)
    for x in (60, 70, 80, 90):
        assert not detecteur.ajouter(scene(x))
    bruit = np.random.default_rng(0)
    resultats = [detecteur.ajouter((scene(90) + bruit.normal(0, 3, (240, 320))).astype(np.uint8))
                 for _ in range(3)]
    assert resultats == [False, False, True]


def test_controle_de_la_photo(config):
    r = config["camera"]
    nette = np.random.default_rng(0).integers(60, 200, (400, 400, 3), np.uint8)
    camera_oak.controler(nette, r)
    for image, raison in ((np.full_like(nette, 5), "sombre"), (np.full_like(nette, 250), "claire"),
                          (np.full_like(nette, 120), "floue")):
        with pytest.raises(PhotoRatee, match=raison):
            camera_oak.controler(image, r)


class FausseFile:
    def __init__(self, images=()):
        self.images, self.envois = list(images), 0

    def tryGet(self):
        return self.images.pop(0) if self.images else None

    def tryGetAll(self):
        pass

    def send(self, _):
        self.envois += 1


@pytest.mark.parametrize("age_s, acceptee", [(-1, True), (5, False)])
def test_photo_de_l_objet_precedent_refusee(config, age_s, acceptee):
    """age_s : ancienneté de la photo par rapport à la demande."""
    nette = np.random.default_rng(0).integers(60, 200, (400, 400, 3), np.uint8)
    maintenant = timedelta(seconds=100)
    petites = [SimpleNamespace(getCvFrame=scene) for _ in range(6)]
    grande = SimpleNamespace(getCvFrame=lambda: nette,
                             getTimestamp=lambda: maintenant - timedelta(seconds=age_s))
    camera = object.__new__(CameraOak)
    camera.dai = SimpleNamespace(Clock=SimpleNamespace(now=lambda: maintenant), Buffer=object)
    camera.reglages = config["camera"]
    camera.pipeline = SimpleNamespace(isRunning=lambda: True)
    camera.files = {"petit": FausseFile(petites), "grand": FausseFile([grande]), "demande": FausseFile()}
    if acceptee:
        assert camera.photographier() is nette
        assert camera.files["demande"].envois == 1
    else:
        with pytest.raises(PhotoRatee, match="ancienne"):
            camera.photographier()


class FausseCapture:
    """Webcam : `retard` images de l'objet précédent attendent dans sa mémoire."""

    def __init__(self, images, retard=0, vieille=None, figee=False):
        self.images, self.retard, self.vieille = images, retard, vieille
        self.lues = 0
        self.figee = figee

    def isOpened(self):
        return True

    def read(self):
        time.sleep(0.005)
        self.lues += 1
        image = self.vieille if self.lues <= self.retard else self.images(self.lues)
        if image is not None and not self.figee:
            image = image.copy()
            image[0, 0] = self.lues % 250  # bruit du capteur
        return image is not None, image

    def release(self):
        self.fermee = True


def webcam(config, monkeypatch, capture):
    monkeypatch.setattr(camera_webcam, "ouvrir_camera", lambda indice: capture)
    monkeypatch.setattr(camera_webcam, "regler", lambda *a, **k: None)
    monkeypatch.setattr(camera_webcam, "VIDAGE_S", 0.1)
    config["camera"]["attente_stable_s"] = 0.3
    return camera_webcam.CameraWebcam(0, config["webcam"], config["camera"])


def test_webcam_jette_les_images_en_memoire(config, monkeypatch):
    tirage = np.random.default_rng(0)
    vieille, nouvelle = (tirage.integers(60, 200, (480, 640, 3), np.uint8) for _ in range(2))
    camera = webcam(config, monkeypatch, FausseCapture(lambda n: nouvelle, 5, vieille))
    assert np.array_equal(camera.photographier()[1:], nouvelle[1:])


def test_webcam_image_figee_refusee(config, monkeypatch):
    nette = np.random.default_rng(0).integers(60, 200, (480, 640, 3), np.uint8)
    with pytest.raises(PhotoRatee, match="figée"):
        webcam(config, monkeypatch, FausseCapture(lambda n: nette, figee=True)).photographier()


def test_webcam_image_qui_bouge_ou_absente(config, monkeypatch):
    def defile(n):
        image = np.full((480, 640, 3), 120, np.uint8)
        image[:, n * 40 % 600:n * 40 % 600 + 40] = 0
        return image

    with pytest.raises(PhotoRatee, match="bouge"):
        webcam(config, monkeypatch, FausseCapture(defile)).photographier()
    with pytest.raises(PhotoRatee, match="non lue"):
        webcam(config, monkeypatch, FausseCapture(lambda n: None)).photographier()


def test_une_photo_par_face(config, monkeypatch):
    tirage = np.random.default_rng(0)
    faces = {1: tirage.integers(60, 200, (480, 640, 3), np.uint8),
             2: tirage.integers(60, 200, (480, 640, 3), np.uint8)}
    captures = {i: FausseCapture(lambda n, i=i: faces[i]) for i in faces}
    webcam(config, monkeypatch, captures[1])  # remplace le réglage et le vidage
    monkeypatch.setattr(camera_webcam, "ouvrir_camera", captures.__getitem__)
    config["webcam"]["indices"] = [1, 2]
    camera = camera_webcam.Webcams(config["webcam"], config["camera"])
    photos = camera.photographier()
    assert all(np.array_equal(p[1:], faces[i][1:]) for i, p in zip((1, 2), photos))
    # Une seule face ratée suffit à refuser l'ensemble.
    faces[2] = np.zeros((480, 640, 3), np.uint8)
    with pytest.raises(PhotoRatee, match="caméra 2 .*sombre"):
        camera.photographier()


@pytest.mark.parametrize("indices", [[], [1, 1], 1, [-1], ["1"], [1, 2, 3]])
def test_indices_de_webcam_refuses(config, indices):
    config["webcam"]["indices"] = indices  # trois caméras : delais.photo_s trop court
    with pytest.raises(cfg.ConfigInvalide):
        cfg.verifier(config)


def test_toutes_les_faces_vont_a_l_analyse(tmp_path):
    recues = []
    c = controle(tmp_path, lambda images: recues.extend(images) or decision("CONFORME"))
    c.demander(["dessus.jpg", "dessous.jpg"])
    attendre_resultat(c)
    assert [p.name for p in recues] == ["dessus.jpg", "dessous.jpg"]
    c.fermer()


def test_script_embarque_valide():
    compile(camera_oak.SCRIPT, "script", "exec")


# --- Contrôle du patient ------------------------------------------------------------------------

PRESCRIPTION = {"patient_id": "T1", "medicaments": [
    {"nom": "DOLIPRANE", "dosage": "500 mg", "quantite": 2}]}


def decision(statut):
    return {"statut": statut, "raisons": [], "patient_id": "T1", "lecture": {}, "medicament": None,
            "horodatage": "2026-12-17T10:00:00+01:00", "source": "regles",
            "ligne_prescription": PRESCRIPTION["medicaments"][0]}


def controle(tmp_path, controler, **options):
    return ControlePatient(controler, Preparation(PRESCRIPTION, tmp_path / "prep"),
                           tmp_path / "journal.csv", **options)


@pytest.mark.parametrize("statut, valides, en_attente", [
    ("CONFORME", 1, 0), ("A_VERIFIER", 0, 1), ("NON_CONFORME", 0, 1)])
def test_controle_compte_ou_met_en_attente(tmp_path, statut, valides, en_attente):
    c = controle(tmp_path, lambda images: decision(statut))
    c.demander(["photo.jpg"])
    assert attendre_resultat(c) == statut
    etat = c.preparation.etat
    assert (etat["lignes"][0]["valide"], len(etat["en_attente"])) == (valides, en_attente)
    assert statut in (tmp_path / "journal.csv").read_text(encoding="utf-8-sig")
    c.fermer()


def test_ocr_en_panne_donne_a_verifier_en_attente(tmp_path):
    def plante(images):
        raise RuntimeError("OCR")

    c = controle(tmp_path, plante)
    c.demander(["photo.jpg"])
    assert attendre_resultat(c) == "A_VERIFIER"
    en_attente = c.preparation.etat["en_attente"]
    assert en_attente[0]["decision"]["lecture"]["images"] == ["photo.jpg"]


def test_analyse_abandonnee_jamais_comptee(tmp_path):
    import threading

    libre = threading.Event()

    def lente(images):
        libre.wait(5)
        return decision("CONFORME")

    c = controle(tmp_path, lente)
    c.demander(["photo.jpg"])
    assert c.abandonner("trop long") == "A_VERIFIER"
    libre.set()
    c.fermer()
    assert c.resultat() is None
    assert c.preparation.etat["lignes"][0]["valide"] == 0
    assert len(c.preparation.etat["en_attente"]) == 1


@pytest.mark.parametrize("statut", ["CONFORME", "A_VERIFIER"])
def test_sans_trace_pas_de_tri(tmp_path, statut):
    (tmp_path / "journal.csv").mkdir()  # écriture impossible
    c = controle(tmp_path, lambda images: decision(statut))
    c.demander(["photo.jpg"])
    with pytest.raises(SuiviImpossible):
        attendre_resultat(c)
    etat = c.preparation.etat
    assert etat["lignes"][0]["valide"] == 0 and not etat["en_attente"]


def test_sans_liste_d_attente_pas_de_tri(tmp_path):
    """Sinon l'unité à vérifier serait dans le bac sans que personne le sache."""
    (tmp_path / "prep").write_text("pas un dossier")
    c = controle(tmp_path, lambda images: decision("A_VERIFIER"))
    c.demander(["photo.jpg"])
    with pytest.raises(SuiviImpossible):
        attendre_resultat(c)


# --- Ligne de commande ------------------------------------------------------------------------


def test_simulation_en_ligne_de_commande(capsys, tmp_path):
    journal = tmp_path / "j" / "journal.log"
    assert main(["--simulation", "--objets", "1", "--journal", str(journal)]) == 0
    assert "PHOTO_OK" in capsys.readouterr().out
    assert "RUN -> ARRET_CONVOYEUR" in journal.read_text(encoding="utf-8")


def test_port_introuvable(tmp_path):
    pytest.importorskip("serial")
    with pytest.raises(MaterielErreur):
        MaterielSerie.ouvrir(str(tmp_path / "absent"), 115200)
    assert main(["--port", str(tmp_path / "absent"), "--camera", "simulee",
                 "--journal", str(tmp_path / "j.log")]) == 1


def test_machine_reelle_exige_un_patient():
    with pytest.raises(SystemExit):
        main(["--port", "COM5"])


def test_boite_prise_en_compte_par_la_machine(tmp_path, monkeypatch):
    """Vraie chaîne sauf l'OCR : boîte saisie dans l'interface, unité sans lot ni date."""
    from ia_integration.referentiel import Medicament
    from poste.poste import creer_controleur
    from vision_ocr import pipeline

    def lire(images, moteur, details):
        # Boîte changée pendant l'analyse : l'unité photographiée sort de l'ancienne.
        interface.saisir_boite(0, "NOUVELLE", "01/2035", "Ingrid")
        return {"texte_brut": "DOLIPRANE\n500 mg", "nom": None, "lot": None, "peremption": None,
                "dosages": [{"valeur": "500 mg", "confiance": 0.9}], "confiance": {},
                "images": ["photo.jpg"], "durees": {}}

    monkeypatch.setattr(pipeline, "analyser", lire)
    interface, preparation = (Preparation(PRESCRIPTION, tmp_path / "prep") for _ in range(2))
    interface.saisir_boite(0, "A1234", "05/2035", "Ingrid")
    c = ControlePatient(
        creer_controleur(PRESCRIPTION, [Medicament("1", "DOLIPRANE", "500 mg", "gélule")], None,
                         boites=preparation.boites),
        preparation, tmp_path / "journal.csv")
    c.demander(["photo.jpg"])
    assert attendre_resultat(c) == "CONFORME"
    c.fermer()
    journal = (tmp_path / "journal.csv").read_text(encoding="utf-8")
    assert "A1234" in journal and "d'après la boîte" in journal and "NOUVELLE" not in journal
