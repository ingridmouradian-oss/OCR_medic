"""PharmaCheck : interface de contrôle (Streamlit).

Lancement, depuis la racine du dépôt :  streamlit run ia_integration/app.py

Deux modes d'affichage, Pharmacien et Expert : ils ne changent que ce qui est
montré, jamais la décision. Les couleurs et le HTML sont dans theme.py.
"""

import csv
import hashlib
import io
import json
import sys
import time
from datetime import datetime
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
if str(RACINE) not in sys.path:  # streamlit ne lance pas l'app comme un module
    sys.path.insert(0, str(RACINE))

import streamlit as st  # noqa: E402

from ia_integration import config, llm_secours, preparation as suivi, theme  # noqa: E402
from ia_integration.preparation import (  # noqa: E402
    ACCEPTE_MAIN,
    ECARTE_MAIN,
    ErreurPreparation,
    Preparation,
    avancement,
    nouvelle_preparation,
)
from ia_integration.referentiel import charger_referentiel  # noqa: E402
from ia_integration.tracabilite import (  # noqa: E402
    COLONNES,
    champs_de_la_boite,
    enregistrer,
    lire_historique,
)
from ia_integration.verification import (  # noqa: E402
    A_VERIFIER,
    CONFORME,
    NON_CONFORME,
    SEUIL_CONFIANCE,
    SEUIL_NOM_PRESCRIPTION,
    charger_prescription,
    verifier,
)
from poste import direct  # noqa: E402

DOSSIERS_PATIENTS = [RACINE / "ia_integration" / "donnees" / "patients", RACINE / "data" / "patients"]
DOSSIER_PHOTOS = RACINE / "data" / "controles"
POSTE, FICHIERS, WEBCAM = "Poste de contrôle (en direct)", "Fichiers", "Webcam du navigateur"
SOURCES = [POSTE, FICHIERS, WEBCAM]
POSTE_MUET = 180  # s : au-delà, une analyse en cours n'est plus crédible
HAUTEUR_PHOTO = 330  # px à l'écran
LIGNES_HISTORIQUE = 200

# Statut -> titre affiché, ton (voir theme.TONS), consigne
STATUTS = {
    CONFORME: ("CONFORME", "ok", "Unité validée et comptée"),
    A_VERIFIER: ("À VÉRIFIER", "doute", "À contrôler par le pharmacien"),
    NON_CONFORME: ("NON CONFORME", "refus", "Ne pas utiliser"),
    ACCEPTE_MAIN: ("Validé manuellement", "ok", ""),
    ECARTE_MAIN: ("Rejeté", "neutre", ""),
}
ETATS_BAC = {
    "A_COMMENCER": ("À commencer", "neutre"),
    "EN_COURS": ("En cours", "neutre"),
    "A_VERIFIER": ("À vérifier", "doute"),
    "COMPLET": ("Complet", "ok"),
}
PHRASES = {
    "ABSENT_LISTE": "Ce médicament n'est pas sur la liste du patient",
    "MAUVAIS_DOSAGE": "Ce n'est pas le bon dosage",
    "PERIME": "Ce médicament est périmé",
    "NON_IDENTIFIE": "Le nom n'a pas pu être lu",
    "PRESENTATION_INDETERMINEE": "Plusieurs présentations possibles pour ce nom",
    "PRESENTATION_DIFFERENTE": "La présentation n'est pas celle de la liste",
    "DOSAGE_NON_CONFIRME": "Le dosage n'a pas pu être confirmé",
    "DOSAGE_AMBIGU": "Plusieurs doses sont lues",
    "DOSAGE_NON_VERIFIABLE": "Le dosage attendu n'est pas connu",
    "PEREMPTION_PROCHE": "La date de péremption est proche",
    "PEREMPTION_ILLISIBLE": "La date de péremption n'a pas pu être lue",
    "LOT_ILLISIBLE": "Le numéro de lot n'a pas pu être lu",
    "BOITE_DIFFERENTE": "L'unité ne correspond pas à la boîte saisie",
    "DESACCORD_VUES": "Les photos se contredisent",
    "CONFIANCE_FAIBLE": "Un champ est lu avec peu de certitude",
    "LECTURE_IA_SEULE": "Valeur lue seulement par l'IA de secours",
    "DESACCORD_OCR_IA": "L'OCR et l'IA de secours se contredisent",
    "UNITE_EN_TROP": "Unité en trop : la ligne est déjà complète",
    "DEJA_COMPTE": "Ces photos ont déjà servi",
    "QUANTITE_INCONNUE": "La quantité attendue n'est pas dans la liste",
    "PREPARATION_INDISPONIBLE": "Le compteur n'a pas pu être mis à jour",
    "DELAI_DEPASSE": "La lecture a pris trop de temps",
    "ERREUR_POSTE": "Erreur du poste de contrôle",
    "TRACE_IMPOSSIBLE": "La traçabilité n'a pas pu être écrite",
}
# Raisons dont le détail est clair sans connaître l'OCR (ni score, ni texte brut).
DETAILS_CLAIRS = {"ABSENT_LISTE", "MAUVAIS_DOSAGE", "PERIME", "PEREMPTION_PROCHE",
                  "DESACCORD_VUES", "BOITE_DIFFERENTE", "UNITE_EN_TROP", "QUANTITE_INCONNUE"}  # fmt: skip
ETAPES = {"pretraitement": "Préparation des images", "ocr": "Lecture OCR",
          "extraction": "Extraction des champs", "verification": "Vérification"}  # fmt: skip


def html(texte: str) -> None:
    st.markdown(texte, unsafe_allow_html=True)


# --- Données ----------------------------------------------------------------


@st.cache_resource(show_spinner="Chargement du moteur OCR...")
def moteur_ocr(nom: str):
    from vision_ocr.ocr import creer_moteur

    return creer_moteur(nom)


@st.cache_resource(show_spinner="Chargement du référentiel...")
def referentiel():
    return charger_referentiel()


def charger_bacs() -> dict[str, dict]:
    """Un bac par patient : sa liste et l'état de sa préparation."""
    bacs = {}
    for dossier in DOSSIERS_PATIENTS:
        for chemin in sorted(dossier.glob("*.json")):
            bac = {"nom": chemin.stem, "prescription": None, "preparation": None, "erreur": ""}
            try:
                bac["prescription"] = charger_prescription(chemin)
                bac["nom"] = str(bac["prescription"]["patient_id"])
                bac["preparation"] = Preparation(bac["prescription"])
            except (OSError, ValueError) as e:
                bac["erreur"] = str(e)
            bacs[chemin.stem] = bac
    return bacs


def enregistrer_photos(photos) -> list[str]:
    """Copie les photos déposées dans data/controles/ (gardées pour la traçabilité)."""
    dossier = DOSSIER_PHOTOS / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    dossier.mkdir(parents=True, exist_ok=True)
    chemins = []
    for i, photo in enumerate(photos, 1):
        chemin = dossier / f"{i:02d}_{Path(photo.name).name}"
        chemin.write_bytes(photo.getvalue())
        chemins.append(str(chemin))
    return chemins


def empreinte(fichiers) -> str:
    """Identifie les fichiers déposés : un second clic ne compte pas deux fois."""
    return hashlib.sha256(
        b"".join(sorted(hashlib.sha256(f.getvalue()).digest() for f in fichiers))
    ).hexdigest()


def tracer(preparation: Preparation, decision: dict) -> None:
    """Écrit la trace ; sans trace, la préparation revient à l'état d'avant."""
    try:
        enregistrer(decision)
    except Exception:
        preparation.annuler()
        raise


def poste_muet(etat: dict | None) -> bool:
    if not etat or etat["phase"] != direct.ANALYSE:
        return False
    try:
        debut = datetime.fromisoformat(etat["horodatage"])
    except (KeyError, TypeError, ValueError):
        return True
    return (datetime.now().astimezone() - debut).total_seconds() > POSTE_MUET


# --- Mise en forme ----------------------------------------------------------


def libelle(ligne: dict) -> str:
    return " ".join(x for x in (ligne["nom"], ligne["dosage"]) if x)


def date_lisible(horodatage: str | None) -> str:
    try:
        return datetime.fromisoformat(horodatage).strftime("%d/%m/%Y à %H:%M")
    except (TypeError, ValueError):
        return "date inconnue"


def peremption_lisible(iso: str | None) -> str:
    """« 2027-05 » -> « 05/2027 »."""
    return "/".join(reversed(iso.split("-"))) if iso else ""


def badge_statut(statut: str) -> theme.Html:
    texte, ton, _ = STATUTS.get(statut, (statut, "neutre", ""))
    return theme.pastille(texte[:1] + texte[1:].lower(), ton)


def raisons_lisibles(decision: dict, expert: bool) -> list[tuple[str, str, str]]:
    """(ton, phrase, précision), la raison la plus grave en premier."""
    raisons = sorted(decision["raisons"], key=lambda r: r["gravite"] != NON_CONFORME)
    return [
        (STATUTS[r["gravite"]][1], PHRASES.get(r["code"], "Autre problème"),
         r["message"] if expert or r["code"] in DETAILS_CLAIRS else "")
        for r in raisons
    ]  # fmt: skip


def nom_affiche(decision: dict) -> str:
    m = decision.get("medicament")
    if m:
        return " ".join(x for x in (m["nom"], m["dosage"]) if x)
    return "Médicament non identifié"


@st.cache_data(max_entries=64, show_spinner=False)
def vignette(chemin: str, modifie: float, zones: list | None):
    """Photo réduite (RVB), avec les zones de texte encadrées si demandé."""
    import cv2
    import numpy as np

    from vision_ocr.pretraitement import charger

    image = cv2.cvtColor(charger(chemin), cv2.COLOR_BGR2RGB)
    facteur = min(1.0, 2 * HAUTEUR_PHOTO / image.shape[0])
    image = cv2.resize(image, None, fx=facteur, fy=facteur, interpolation=cv2.INTER_AREA)
    for zone in zones or []:
        coins = np.array(zone["coins"], np.float64) * facteur
        cv2.polylines(image, [coins.astype(np.int32)], True, theme.rvb(theme.CORAIL), 2, cv2.LINE_AA)
    return image


def afficher_photos(decision: dict, expert: bool, hauteur: int = HAUTEUR_PHOTO) -> None:
    lecture = decision.get("lecture") or {}
    chemins = lecture.get("images") or []
    zones = lecture.get("zones") or []
    vues = []
    for i, chemin in enumerate(chemins):
        # RACINE / chemin absolu = chemin absolu ; un chemin relatif part du dépôt.
        fichier = RACINE / chemin
        if not fichier.is_file():
            continue
        try:
            vues.append(vignette(str(fichier), fichier.stat().st_mtime,
                                 zones[i] if expert and i < len(zones) else None))  # fmt: skip
        except (OSError, ValueError):
            continue
    if not vues:
        st.caption("Aucune photo enregistrée")
        return
    with st.container(horizontal=True):
        for image in vues:
            st.image(image, width=round(image.shape[1] * hauteur / image.shape[0]))


# --- En-tête et mode d'affichage --------------------------------------------


def entete(bac: dict | None, reglages: dict) -> bool:
    """Une ligne : logo, patient, bouton, interrupteur. Renvoie vrai en mode Expert."""
    logo, titre, bouton, mode = st.columns([2, 5, 2, 1.1], vertical_alignment="center")
    with logo:
        html(theme.logo())
    with titre:
        if bac is None:
            html(theme.patient("Tous les bacs"))
        else:
            badge, precision = "", ""
            if bac["preparation"]:
                a = avancement(bac["preparation"])
                badge = theme.pastille(*ETATS_BAC[a["etat"]])
                precision = f"{a['valide']} / {a['attendu'] or '?'} unités"
            html(theme.patient(f"Patient {bac['nom']}", precision, badge))
    if bac is not None and bouton.button("Changer de patient", key="changer", width="stretch"):
        st.session_state["bac"] = None
        st.rerun()
    with mode.container(key="interrupteur"):
        voulu = st.toggle("Expert", key="expert_voulu")
    html('<div class="pc-trait"></div>')
    if not voulu:
        st.session_state["expert"] = False
        return False
    if not st.session_state.get("expert"):
        with st.form("code_expert", border=False):
            _, champ, valider = st.columns([6, 2, 1], vertical_alignment="bottom")
            code = champ.text_input("Code du mode Expert", type="password", key="code")
            if valider.form_submit_button("Valider", key="valider_code", width="stretch"):
                if code == reglages["code_expert"]:
                    st.session_state["expert"] = True
                    st.rerun()
                champ.error("Code incorrect")
    return bool(st.session_state.get("expert"))


# --- Vue d'ensemble des bacs ------------------------------------------------


def page_bacs(bacs: dict[str, dict]) -> None:
    resumes = {c: avancement(b["preparation"]) for c, b in bacs.items() if b["preparation"]}
    html(theme.tuiles(
        theme.tuile("Bacs complets",
                    f"{sum(r['etat'] == 'COMPLET' for r in resumes.values())} / {len(bacs)}", grand=True),
        theme.tuile("Unités validées", f"{sum(r['valide'] for r in resumes.values())} / "
                    f"{sum(r['attendu'] for r in resumes.values())}", grand=True),
        theme.tuile("Unités à vérifier", str(sum(r["en_attente"] for r in resumes.values())), grand=True),
        theme.tuile("Poste de contrôle", texte_poste(direct.lire())),
    ))  # fmt: skip
    colonnes = st.columns(3)
    for i, (cle, bac) in enumerate(bacs.items()):
        with colonnes[i % 3]:
            if cle in resumes:
                r = resumes[cle]
                texte, ton = ETATS_BAC[r["etat"]]
                if r["en_attente"]:
                    texte = f"{r['en_attente']} à vérifier"
                lignes = [(libelle(l), f"{l['valide']}/{l['attendu'] or '?'}")
                          for l in bac["preparation"].etat["lignes"]]  # fmt: skip
                html(theme.carte_bac(f"Patient {bac['nom']}", theme.pastille(texte, ton),
                                     r["valide"], r["attendu"], lignes))  # fmt: skip
            else:
                html(theme.carte_bac(f"Patient {bac['nom']}", theme.pastille("Erreur", "refus"),
                                     0, 0, [(bac["erreur"], "")]))  # fmt: skip
            if st.button("Ouvrir ce bac", key=f"ouvrir_{cle}", width="stretch",
                         disabled=bac["prescription"] is None):  # fmt: skip
                st.session_state["bac"] = cle
                st.rerun()


def texte_poste(etat: dict | None) -> str:
    if etat is None or etat["phase"] == direct.ARRET:
        return "Arrêté"
    if poste_muet(etat):
        return "Ne répond plus"
    phase = "Analyse" if etat["phase"] == direct.ANALYSE else "Prêt"
    return f"{phase}, patient {etat['patient_id']}"


# --- Page d'un bac ----------------------------------------------------------


def liste_preparation(bac: dict) -> None:
    st.markdown("### Liste de préparation")
    preparation = bac["preparation"]
    if preparation is None:
        st.error(bac["erreur"])
        return
    attente = preparation.etat["en_attente"]
    for i, l in enumerate(preparation.etat["lignes"]):
        html(theme.carte_medicament(l["nom"], l["dosage"], l["valide"], l["attendu"],
                                    sum(a["ligne"] == i for a in attente)))  # fmt: skip
    if autres := sum(a["ligne"] is None for a in attente):
        html(theme.pastille(f"{autres} à vérifier, hors liste ou non identifié", "doute"))


def page_controle(bac: dict, reglages: dict, expert: bool) -> None:
    if st.session_state["source"] == POSTE:
        page_direct(bac, reglages, expert)
    else:
        page_test(bac, reglages, expert)


def page_direct(bac: dict, reglages: dict, expert: bool) -> None:
    """Dernier contrôle écrit par le poste (la page se met à jour toute seule)."""
    etat = direct.lire()
    if etat is None:
        html(theme.bandeau("neutre", "En attente", "Le poste de contrôle n'a encore rien envoyé"))
        return
    if str(etat["patient_id"]) != bac["nom"]:
        html(theme.bandeau("neutre", "En attente",
                           f"Le poste travaille sur le patient {etat['patient_id']}"))  # fmt: skip
        return
    if poste_muet(etat):
        html(theme.bandeau("neutre", "Poste muet",
                           "L'analyse ne se termine pas : vérifier le poste de contrôle"))  # fmt: skip
        return
    if etat["phase"] == direct.ANALYSE:
        # L'ancien résultat n'est pas montré : il ne vaut pas pour cette unité.
        html(theme.bandeau("neutre", "Analyse en cours", "Lecture du médicament posé sur la plaque"))
        return
    if not etat["decision"]:
        html(theme.bandeau("neutre", "Prêt", "Poser un médicament sur le tapis"))
        return
    if etat["phase"] == direct.ARRET:
        st.caption("Le poste est arrêté. Dernier contrôle :")
    afficher_controle(etat["decision"], bac["preparation"], reglages, expert)


def page_test(bac: dict, reglages: dict, expert: bool) -> None:
    cle = st.session_state.setdefault("unite", 0)
    with st.container(key="zone_test"):
        st.caption(f"Mode de test : {st.session_state['source']}")
        photos = choisir_photos(cle)
        lecture_json = None
        if expert:
            with st.expander("Utiliser une lecture JSON déjà produite par vision_ocr"):
                lecture_json = st.file_uploader("Lecture JSON", type=["json"], key=f"json_{cle}")
        pret = bool(photos or lecture_json)
        if st.button("Lancer le contrôle", type="primary", disabled=not pret, key="lancer",
                     width="stretch"):  # fmt: skip
            try:
                controler(bac["prescription"], bac["preparation"], reglages, photos, lecture_json)
            except (OSError, ValueError) as e:
                st.session_state.pop("decision", None)
                st.error(f"Contrôle impossible : {e}")
            else:
                st.session_state["unite"] = cle + 1
                st.rerun()
    decision = st.session_state.get("decision")
    # Ne pas laisser croire que l'ancien résultat vaut pour l'unité en cours, ni
    # montrer la décision d'un autre patient.
    if not pret and decision and str(decision["patient_id"]) == bac["nom"]:
        afficher_controle(decision, bac["preparation"], reglages, expert)


def choisir_photos(cle: int) -> list:
    """Photos de l'unité. `cle` change à chaque unité, ce qui vide les champs."""
    if st.session_state["source"] == FICHIERS:
        return st.file_uploader(
            "Photos du médicament (plusieurs vues du MÊME médicament)",
            type=["jpg", "jpeg", "png"],
            accept_multiple_files=True,
            key=f"photos_{cle}",
        )
    gauche, droite = st.columns(2)
    dessus = gauche.camera_input("1. Photo du dessus", resolution="1080p", key=f"dessus_{cle}")
    if not dessus:
        return []
    # Proposée après la première : une seule webcam active à la fois.
    dessous = droite.camera_input("2. Photo du dessous du MÊME médicament (conseillée)",
                                  resolution="1080p", key=f"dessous_{cle}")  # fmt: skip
    return [p for p in (dessus, dessous) if p]


def controler(prescription, preparation, reglages, photos, lecture_json) -> None:
    boites = preparation.boites()  # avant la lecture, comme le poste
    if lecture_json:
        lecture = json.loads(lecture_json.getvalue())
        images = lecture.get("images") or []
    else:
        from vision_ocr.pipeline import analyser

        images = enregistrer_photos(photos)
        with st.spinner("Lecture en cours (20 à 60 secondes)..."):
            lecture = analyser(images, moteur_ocr(reglages["moteur"]), details=True)
    if st.session_state.get("ia"):
        try:
            with st.spinner("Relecture par l'IA de secours..."):
                lecture = llm_secours.completer(lecture, images)
        except llm_secours.ErreurIA as e:
            st.warning(f"IA de secours indisponible, contrôle sans elle : {e}")
    debut = time.perf_counter()
    decision = verifier(lecture, prescription, referentiel(), boites=boites, **config.seuils(reglages))
    lecture.setdefault("durees", {})["verification"] = round(time.perf_counter() - debut, 2)
    # Compter avant de tracer : la trace porte le statut final.
    decision = preparation.compter(
        decision, empreinte([lecture_json] if lecture_json else photos)
    )
    tracer(preparation, decision)
    st.session_state["decision"] = decision


def afficher_controle(decision: dict, preparation, reglages: dict, expert: bool) -> None:
    titre, ton, consigne = STATUTS[decision["statut"]]
    raisons = raisons_lisibles(decision, expert)
    if raisons:
        _, phrase, precision = raisons[0]
        aussi = " · ".join(p for _, p, _ in raisons[1:])
        html(theme.bandeau(ton, titre, phrase,
                           " · ".join(x for x in (precision, aussi) if x)))  # fmt: skip
    else:
        html(theme.bandeau(ton, titre, consigne))
    st.caption(f"Contrôle du {date_lisible(decision.get('horodatage'))}"
               + (" · Unité déjà traitée dans l'onglet « À vérifier »"
                  if deja_traitee(decision, preparation) else ""))  # fmt: skip
    afficher_photos(decision, expert)
    afficher_champs(decision, reglages, expert)
    if expert:
        details_expert(decision)


def deja_traitee(decision: dict, preparation) -> bool:
    codes = {r["code"] for r in decision["raisons"]}
    if decision["statut"] == CONFORME or codes & {"DEJA_COMPTE", "PREPARATION_INDISPONIBLE"}:
        return False
    return all(a["decision"].get("horodatage") != decision.get("horodatage")
               for a in preparation.etat["en_attente"])  # fmt: skip


def de_la_boite(lecture: dict, champ: str) -> bool:
    return (lecture.get("sources") or {}).get(champ) == "boite"


def titre_champ(lecture: dict, champ: str, titre: str, sinon: str = "") -> str:
    """Ne pas faire passer pour lu un lot ou une date saisis d'après la boîte."""
    return f"{titre} (d'après la boîte)" if de_la_boite(lecture, champ) else titre + sinon


def afficher_champs(decision: dict, reglages: dict, expert: bool) -> None:
    lecture = decision.get("lecture") or {}
    confiances = lecture.get("confiance") or {}
    medicament = decision.get("medicament") or {}
    doses = lecture.get("dosages") or []

    def confiance(champ: str) -> float | None:
        # Une valeur saisie d'après la boîte n'a pas de confiance de lecture.
        return None if de_la_boite(lecture, champ) else confiances.get(champ, 0.0)

    champs = [
        ("Nom", medicament.get("nom"), medicament.get("score", 0.0)),
        ("Dosage", ", ".join(d["valeur"] for d in doses),
         min((d["confiance"] for d in doses), default=0.0)),
        (titre_champ(lecture, "lot", "Lot"), lecture.get("lot"), confiance("lot")),
        (titre_champ(lecture, "peremption", "Péremption"),
         peremption_lisible(lecture.get("peremption")), confiance("peremption")),
    ]  # fmt: skip
    html(theme.tuiles(*(
        theme.tuile(titre, valeur, float(conf) if expert and valeur and conf is not None else None,
                    reglages["seuil_confiance"])
        for titre, valeur, conf in champs
    )))  # fmt: skip
    boite = decision.get("boite")
    saisis = [nom for champ, nom in (("lot", "Lot"), ("peremption", "Péremption"))
              if de_la_boite(lecture, champ)]  # fmt: skip
    if boite and saisis:
        st.caption(f"{' et '.join(saisis)} non lus sur l'unité : saisis d'après la boîte par "
                   f"{boite['saisi_par']}, le {date_lisible(boite['saisi_le'])}")  # fmt: skip


def details_expert(decision: dict) -> None:
    lecture = decision.get("lecture") or {}
    st.markdown("### Détails de l'analyse")
    raisons = raisons_lisibles(decision, True)
    if raisons:
        html(theme.liste_raisons(raisons))
    if decision.get("candidats"):
        st.markdown("**Meilleurs candidats du référentiel**")
        html(theme.tableau(
            ["Médicament", "Dosage", "Forme", "Score"],
            [[c["nom"], c["dosage"], c["forme"], theme.serre(f"{c['score']:.0%}")]
             for c in decision["candidats"][:3]],
        ))  # fmt: skip
    gauche, droite = st.columns(2)
    with gauche:
        st.markdown("**Texte OCR brut**")
        st.code(lecture.get("texte_brut") or "Aucun texte lu", language=None)
    with droite:
        st.markdown("**Temps de traitement**")
        durees = lecture.get("durees") or {}
        if durees:
            html(theme.tableau(
                ["Étape", "Durée"],
                [[nom, theme.serre(f"{durees[c]:.2f} s".replace(".", ","))]
                 for c, nom in ETAPES.items() if c in durees]
                + [["Total", theme.serre(f"{sum(durees.values()):.2f} s".replace(".", ","))]],
            ))  # fmt: skip
        else:
            st.caption("Non mesuré pour ce contrôle")
    if zones := [z for vue in lecture.get("zones") or [] for z in vue]:
        with st.expander(f"Zones détectées ({len(zones)})"):
            html(theme.tableau(["Texte", "Confiance"],
                               [[z["texte"], theme.serre(f"{z['confiance']:.0%}")] for z in zones]))  # fmt: skip
    if decision.get("controle_dosage"):
        with st.expander("Contrôle du dosage"):
            st.json(decision["controle_dosage"])


# --- À vérifier -------------------------------------------------------------


def page_a_verifier(preparation: Preparation, expert: bool) -> None:
    attente = preparation.etat["en_attente"]
    if not attente:
        st.markdown("Aucune unité à vérifier.")
        return
    st.markdown("Reprendre chaque unité mise de côté, la comparer à sa photo, puis décider.")
    operateur = st.text_input("Votre nom (écrit dans la traçabilité)", key="operateur")
    for a in attente:
        with st.container(key=f"unite_{a['id']}"):
            examiner(preparation, a, operateur, expert)


def examiner(preparation: Preparation, attente: dict, operateur: str, expert: bool) -> None:
    id_, decision = attente["id"], attente["decision"]
    lecture = decision.get("lecture") or {}
    refusee = decision["statut"] == NON_CONFORME
    html(theme.patient(nom_affiche(decision), date_lisible(decision.get("horodatage")),
                       badge_statut(decision["statut"])))  # fmt: skip
    gauche, droite = st.columns([1, 1], gap="medium")
    with gauche:
        html(theme.liste_raisons(raisons_lisibles(decision, expert)))
        afficher_photos(decision, expert, 190)
    with droite:
        lignes = preparation.etat["lignes"]
        ouvertes = [i for i, l in enumerate(lignes) if l["valide"] < (l["attendu"] or 0)]
        with st.form(f"examen_{id_}", border=False):
            ligne, lot, peremption = None, None, None
            if refusee:
                st.markdown("Cette unité ne peut pas être validée : elle est à retirer.")
            elif not ouvertes:
                st.markdown("Toutes les lignes sont complètes : l'unité est en trop.")
            else:
                if attente["ligne"] is not None and attente["ligne"] not in ouvertes:
                    st.warning(f"{libelle(lignes[attente['ligne']])} est déjà complet : rejeter "
                               "l'unité, sauf si l'emballage montre un autre médicament.")  # fmt: skip
                ligne = st.selectbox(
                    "C'est bien ce médicament de la liste :", ouvertes,
                    index=ouvertes.index(attente["ligne"]) if attente["ligne"] in ouvertes else None,
                    format_func=lambda i: libelle(lignes[i]),
                    placeholder="Choisir après avoir lu l'emballage", key=f"ligne_{id_}",
                )  # fmt: skip
                c1, c2 = st.columns(2)
                lot = c1.text_input(titre_champ(lecture, "lot", "Lot", " lu sur l'emballage"), value=lecture.get("lot") or "",
                                    key=f"lot_{id_}")  # fmt: skip
                avant = peremption_lisible(lecture.get("peremption"))
                peremption = c2.text_input(titre_champ(lecture, "peremption", "Péremption",
                                                       " (ex. 05/2027)"), value=avant,
                                           key=f"per_{id_}")  # fmt: skip
                if peremption == avant:
                    peremption = None  # inchangée : garder la valeur de l'OCR
            motif = st.text_input("Motif de la décision", key=f"motif_{id_}")
            c1, c2 = st.columns(2)
            accepter = c1.form_submit_button(
                "Valider manuellement", type="primary", key=f"accepter_{id_}",
                disabled=refusee or not ouvertes, width="stretch",
            )  # fmt: skip
            ecarter = c2.form_submit_button("Rejeter", key=f"ecarter_{id_}", width="stretch")
        if not (accepter or ecarter):
            return
        try:
            if ecarter:
                tracee = preparation.ecarter(id_, operateur, motif)
            elif ligne is None:
                raise ErreurPreparation("Choisir le médicament de la liste")
            else:
                tracee = preparation.accepter(id_, ligne, operateur, motif, lot, peremption)
            tracer(preparation, tracee)
        except (OSError, ValueError) as e:
            st.error(str(e))
        else:
            st.rerun()


# --- Boîtes -----------------------------------------------------------------


def page_boites(preparation: Preparation) -> None:
    st.markdown(
        "Avant de charger la machine, recopier le lot et la péremption de chaque boîte. Ils "
        "servent quand ils ne sont pas imprimés sur l'unité découpée."
    )
    st.markdown("**Une seule boîte à la fois par médicament.** Pour changer de boîte, attendre "
                "que toutes les unités de l'ancienne soient contrôlées.")  # fmt: skip
    personne = st.text_input("Votre nom (écrit dans la traçabilité)", key="personne_boite")
    boites = {(b["nom"], b["dosage"]): b for b in preparation.etat["boites"]}
    vues = set()
    for i, l in enumerate(preparation.etat["lignes"]):
        identite = (l["nom"], l["dosage"])
        if identite in vues:  # même médicament sur deux lignes : même boîte
            continue
        vues.add(identite)
        with st.container(key=f"unite_boite_{i}"):
            saisir_boite(preparation, i, l, boites.get(identite), personne)


def saisir_boite(preparation: Preparation, i: int, ligne: dict, boite: dict | None,
                 personne: str) -> None:  # fmt: skip
    if boite:
        html(theme.patient(libelle(ligne), f"Saisie par {boite['saisi_par']}, le "
                           f"{date_lisible(boite['saisi_le'])}", theme.pastille("Boîte saisie", "ok")))  # fmt: skip
    else:
        html(theme.patient(libelle(ligne), "", theme.pastille("Non saisie", "neutre")))
    # La clé suit la boîte : après « Effacer », l'ancien lot ne reste pas affiché.
    cle = f"{i}_{boite['saisi_le'] if boite else ''}"
    with st.form(f"boite_{i}", border=False):
        c1, c2, c3, c4 = st.columns([3, 3, 2, 2], vertical_alignment="bottom")
        lot = c1.text_input("Lot de la boîte", value=boite["lot"] if boite else "", key=f"b_lot_{cle}")
        peremption = c2.text_input(
            "Péremption (ex. 05/2027)", key=f"b_per_{cle}",
            value=peremption_lisible(boite["peremption"]) if boite else "",
        )  # fmt: skip
        enregistrer_ = c3.form_submit_button("Enregistrer", type="primary", width="stretch",
                                             key=f"b_ok_{i}")  # fmt: skip
        effacer = c4.form_submit_button("Effacer", width="stretch", disabled=boite is None,
                                        key=f"b_non_{i}")  # fmt: skip
    if not (enregistrer_ or effacer):
        return
    try:
        if effacer:
            preparation.effacer_boite(i)
        else:
            preparation.saisir_boite(i, lot, peremption, personne)
    except (OSError, ValueError) as e:
        st.error(str(e))
    else:
        st.rerun()


# --- Bilan ------------------------------------------------------------------


def page_bilan(bac: dict) -> None:
    preparation = bac["preparation"]
    if preparation is None:
        st.error(bac["erreur"])
    else:
        bilan = preparation.bilan()
        if bilan["terminee"]:
            html(theme.bandeau("ok", "Bac complet", "Toutes les unités sont validées"))
        html(theme.tuiles(
            theme.tuile("Lignes complètes", str(len(bilan["completes"])), grand=True),
            theme.tuile("Lignes incomplètes", str(len(bilan["incompletes"])), grand=True),
            theme.tuile("Unités en trop", str(sum(l["en_trop"] for l in bilan["en_trop"])), grand=True),
            theme.tuile("Unités à vérifier", str(bilan["en_attente"]), grand=True),
        ))  # fmt: skip
        lignes = []
        for l in preparation.etat["lignes"]:
            complet = l["valide"] == l["attendu"]
            manquant = "?" if l["attendu"] is None else l["attendu"] - l["valide"]
            etat = theme.pastille("Complet", "ok") if complet else theme.pastille("Incomplet", "neutre")
            lignes.append([l["nom"], l["dosage"], "?" if l["attendu"] is None else l["attendu"],
                           l["valide"], l["a_la_main"], manquant, l["en_trop"], etat])  # fmt: skip
        html(theme.tableau(["Médicament", "Dosage", "Attendu", "Validé", "Dont manuel",
                            "Manquant", "En trop", "État"], lignes))  # fmt: skip
    with st.expander("Recommencer ce bac"):
        sur = st.checkbox("Je veux remettre les compteurs à zéro (l'ancien état est archivé)")
        if st.button("Nouvelle préparation", key="nouvelle", disabled=not sur):
            try:
                nouvelle_preparation(bac["prescription"])
            except OSError as e:
                st.error(f"Remise à zéro impossible : {e}")
                return
            st.session_state.pop("decision", None)
            st.rerun()


# --- Historique -------------------------------------------------------------


def raison_historique(l: dict, expert: bool) -> str:
    """Journal « CODE: message | CODE: message » -> phrases."""
    phrases = []
    for morceau in (l["raisons"] or "").split(" | "):
        code, _, message = morceau.partition(": ")
        if code == "DECISION_HUMAINE":
            phrases.append("D" + message.split(" (contrôle du ")[0][1:])
        elif code in PHRASES:
            phrases.append(f"{PHRASES[code]} ({message})" if expert else PHRASES[code])
    return " · ".join(phrases)


def page_historique(bac: dict, expert: bool) -> None:
    lignes = lire_historique()
    if not expert or not st.checkbox("Tous les patients", key="tous_patients"):
        lignes = [l for l in lignes if l["patient_id"] == bac["nom"]]
    if not lignes:
        st.markdown("Aucun contrôle enregistré.")
        return
    entetes = ["Date", "Médicament", "Lot", "Péremption", "Décision", "Raison"]
    if expert:
        entetes = ["Patient", *entetes[:-1], "Dose lue", "Confiance", "Moteur", "Raison"]
    corps = []
    for l in reversed(lignes[-LIGNES_HISTORIQUE:]):
        boite = champs_de_la_boite(l["source"])
        ligne = [theme.serre(date_lisible(l["horodatage"])), l["medicament"] or "Non identifié",
                 l["lot"] + (" (boîte)" if "lot" in boite else ""),
                 theme.serre((peremption_lisible(l["peremption"]) or "—")
                             + (" (boîte)" if "peremption" in boite else "")),
                 badge_statut(l["statut"]), raison_historique(l, expert)]  # fmt: skip
        if expert:
            confiance = f"{float(l['confiance_globale'] or 0):.0%}"
            ligne = [l["patient_id"], *ligne[:-1], l["dosages_lus"], confiance, l["moteur"], ligne[-1]]
        corps.append(ligne)
    html(theme.tableau(entetes, corps))
    if len(lignes) > LIGNES_HISTORIQUE:
        st.caption(f"{LIGNES_HISTORIQUE} derniers contrôles sur {len(lignes)}")
    if expert:
        sortie = io.StringIO()
        ecrivain = csv.DictWriter(sortie, fieldnames=COLONNES, extrasaction="ignore")
        ecrivain.writeheader()
        ecrivain.writerows(lignes)
        # utf-8-sig : accents corrects dans un tableur.
        st.download_button("Exporter en CSV", sortie.getvalue().encode("utf-8-sig"),
                           "pharmacheck_historique.csv", "text/csv", key="export")  # fmt: skip


# --- Réglages (mode Expert) -------------------------------------------------


def page_reglages(reglages: dict) -> None:
    st.markdown("### Source des images")
    source = st.radio("Source des images", SOURCES, key="choix_source",
                      index=SOURCES.index(st.session_state["source"]),
                      label_visibility="collapsed")  # fmt: skip
    if source != st.session_state["source"]:
        st.session_state["source"] = source
        st.rerun()
    st.caption("« Fichiers » et « Webcam du navigateur » servent aux essais, sans le poste.")

    st.markdown("### Lecture et matériel")
    with st.form("reglages", border=False):
        c1, c2, c3 = st.columns(3)
        moteur = c1.selectbox("Moteur OCR", config.MOTEURS, key="r_moteur",
                              index=config.MOTEURS.index(reglages["moteur"]))  # fmt: skip
        seuil = c2.number_input("Confiance minimale d'un champ", SEUIL_CONFIANCE, 1.0,
                                reglages["seuil_confiance"], 0.05, key="r_seuil")  # fmt: skip
        delai = c3.number_input("Péremption proche (mois)", config.DELAI_PEREMPTION_MOIS, 24,
                                reglages["delai_peremption_mois"], key="r_delai")  # fmt: skip
        c1, c2, _ = st.columns(3)
        cameras = c1.text_input("Caméras du poste (indices)", key="r_cameras",
                                value=", ".join(map(str, reglages["cameras"])))  # fmt: skip
        port = c2.text_input("Port série de la carte", value=reglages["port"] or "",
                             placeholder="COM5", key="r_port")  # fmt: skip
        if st.form_submit_button("Enregistrer les réglages", type="primary", key="r_enregistrer"):
            try:
                config.enregistrer(
                    moteur=moteur, seuil_confiance=seuil, delai_peremption_mois=delai,
                    cameras=[int(c) for c in cameras.replace(",", " ").split()], port=port,
                )  # fmt: skip
            except (OSError, ValueError) as e:
                st.error(f"Réglages non enregistrés : {e}")
            else:
                st.success("Réglages enregistrés.")
    st.caption(
        "Les seuils ne peuvent être que durcis. Ils valent dans les deux modes. Le poste de "
        "contrôle prend ces réglages en compte à son prochain démarrage. Seuil fixe : "
        f"ressemblance du nom avec la liste, {SEUIL_NOM_PRESCRIPTION} %."
    )
    st.session_state["ia"] = st.checkbox(
        "IA de secours (API Anthropic), en mode de test seulement",
        value=st.session_state.get("ia", False), key="r_ia",
        help="Relit les photos si l'OCR est incomplet. Envoie seulement les images et le "
        "texte lu, jamais le patient. Nécessite ANTHROPIC_API_KEY.",
    )  # fmt: skip


# --- Mise à jour automatique ------------------------------------------------


def signature() -> tuple:
    """Change dès que le poste avance ou qu'un bac est modifié."""
    fichiers = [direct.chemin(), *sorted(Path(suivi.DOSSIER).glob("*.json"))]
    dates = []
    for f in fichiers:
        try:
            dates.append((f.name, f.stat().st_mtime_ns))
        except OSError:
            dates.append((f.name, None))
    return (*dates, poste_muet(direct.lire()))


@st.fragment(run_every="2s")
def surveiller() -> None:
    if signature() != st.session_state.get("signature"):
        st.rerun(scope="app")


def main() -> None:
    st.set_page_config(page_title="PharmaCheck", page_icon=":material/medication:", layout="wide")
    html(theme.CSS.replace("\n\n", "\n"))
    st.session_state.setdefault("source", POSTE)
    st.session_state["signature"] = signature()
    try:
        reglages = config.charger()
    except config.ErreurConfig as e:
        st.error(str(e))
        st.stop()

    bacs = charger_bacs()
    bac = bacs.get(st.session_state.get("bac"))
    expert = entete(bac, reglages)
    if not bacs:
        st.error("Aucune liste de préparation trouvée.")
    elif bac is None:
        page_bacs(bacs)
    else:
        page_bac(bac, reglages, expert)
    html(theme.pied("Prototype étudiant : ne remplace pas la vérification d'un professionnel."))
    # Les modes de test n'ont rien à surveiller, et leur lecture est longue.
    if bac is None or st.session_state["source"] == POSTE:
        surveiller()


def page_bac(bac: dict, reglages: dict, expert: bool) -> None:
    gauche, droite = st.columns([1, 2], gap="large")
    with gauche:
        liste_preparation(bac)
    with droite:
        onglets = st.tabs(["Contrôle", "À vérifier", "Boîtes", "Bilan", "Historique"]
                          + (["Réglages"] if expert else []))  # fmt: skip
        with onglets[0]:
            if bac["preparation"] is None:
                st.error("Préparation inutilisable : voir l'onglet Bilan.")
            else:
                page_controle(bac, reglages, expert)
        with onglets[1]:
            if bac["preparation"] is not None:
                page_a_verifier(bac["preparation"], expert)
        with onglets[2]:
            if bac["preparation"] is not None:
                page_boites(bac["preparation"])
        with onglets[3]:
            page_bilan(bac)
        with onglets[4]:
            page_historique(bac, expert)
        if expert:
            with onglets[5]:
                page_reglages(reglages)


main()
