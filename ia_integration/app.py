"""Interface de contrôle (Streamlit).

Lancement, depuis la racine du dépôt :  streamlit run ia_integration/app.py
"""

import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
if str(RACINE) not in sys.path:  # streamlit ne lance pas l'app comme un module
    sys.path.insert(0, str(RACINE))

import streamlit as st  # noqa: E402

from ia_integration import llm_secours  # noqa: E402
from ia_integration.preparation import (  # noqa: E402
    ErreurPreparation,
    Preparation,
    nouvelle_preparation,
)
from ia_integration.referentiel import charger_referentiel  # noqa: E402
from ia_integration.tracabilite import enregistrer, lire_historique  # noqa: E402
from ia_integration.verification import (  # noqa: E402
    A_VERIFIER,
    CONFORME,
    charger_prescription,
    verifier,
)

DOSSIERS_PATIENTS = [RACINE / "ia_integration" / "donnees" / "patients", RACINE / "data" / "patients"]
DOSSIER_PHOTOS = RACINE / "data" / "controles"
COULEURS = {CONFORME: "green", A_VERIFIER: "orange"}


@st.cache_resource(show_spinner="Chargement du moteur OCR...")
def moteur_ocr(nom: str):
    from vision_ocr.ocr import creer_moteur

    return creer_moteur(nom)


@st.cache_resource(show_spinner="Chargement du référentiel...")
def referentiel():
    return charger_referentiel()


def fichiers_patients() -> dict[str, Path]:
    fichiers = {}
    for dossier in DOSSIERS_PATIENTS:
        for chemin in sorted(dossier.glob("*.json")):
            fichiers[chemin.stem] = chemin
    return fichiers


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


def afficher_decision(decision: dict) -> None:
    statut = decision["statut"]
    couleur = COULEURS.get(statut, "red")
    st.markdown(f"## :{couleur}-background[{statut.replace('_', ' ')}]")
    for raison in decision["raisons"]:
        icone = "⛔" if raison["gravite"] == "NON_CONFORME" else "⚠️"
        st.write(f"{icone} **{raison['code']}** : {raison['message']}")
    if not decision["raisons"]:
        st.write("✅ Toutes les vérifications sont passées.")

    lecture = decision["lecture"]
    confiances = lecture.get("confiance") or {}
    sources = lecture.get("sources") or {}
    gauche, droite = st.columns(2)
    with gauche:
        st.subheader("Champs lus")
        st.table([
            {"champ": c, "valeur": str(lecture.get(c) or "—"),
             "confiance": f"{confiances.get(c, 0):.2f}", "source": sources.get(c, "ocr")}
            for c in ("nom", "lot", "peremption")
        ] + [
            {"champ": "dose", "valeur": d["valeur"], "confiance": f"{d['confiance']:.2f}",
             "source": d.get("source", "ocr")}
            for d in lecture.get("dosages") or []
        ])  # fmt: skip
        if lecture.get("dosages_illisibles"):
            st.caption("Quantités illisibles : " + ", ".join(lecture["dosages_illisibles"]))
    with droite:
        st.subheader("Médicament retenu")
        m = decision["medicament"]
        if m:
            st.write(f"**{m['nom']}** {m['dosage'] or ''} ({m['forme']})")
            st.caption(f"CIS {m['cis'] or '—'} · score {m['score']:.2f}")
        else:
            st.write("Non identifié")
        if decision["candidats"]:
            st.table([{k: c[k] for k in ("nom", "dosage", "forme", "score")}
                      for c in decision["candidats"]])  # fmt: skip
        if decision.get("ligne_prescription"):
            st.caption("Ligne de la liste : " + json.dumps(
                decision["ligne_prescription"], ensure_ascii=False))  # fmt: skip
    if decision.get("controle_dosage"):
        with st.expander("Détail du contrôle du dosage"):
            st.json(decision["controle_dosage"])
    with st.expander("Texte lu"):
        st.text(lecture.get("texte_brut", ""))
    images = [i for i in lecture.get("images") or [] if Path(i).is_file()]
    if images:
        st.image(images, width=220)


def empreinte(fichiers) -> str:
    """Identifie les fichiers déposés : un second clic ne compte pas deux fois."""
    return hashlib.sha256(
        b"".join(sorted(hashlib.sha256(f.getvalue()).digest() for f in fichiers))
    ).hexdigest()


def afficher_compteurs(preparation: Preparation) -> None:
    st.table([
        {"médicament": l["nom"], "dosage": l["dosage"] or "—",
         "validées / attendues": f"{l['valide']} / {l['attendu'] or '?'}"}
        for l in preparation.etat["lignes"]
    ])  # fmt: skip


def page_controle(
    prescription: dict, preparation: Preparation | None, nom_moteur: str, ia: bool
) -> None:
    if preparation is None:
        st.error("Préparation en cours inutilisable : voir l'onglet Bilan.")
        return
    compteurs = st.container()  # rempli à la fin, après un éventuel contrôle
    photos = st.file_uploader(
        "Photos du médicament (plusieurs vues du MÊME médicament)",
        type=["jpg", "jpeg", "png"],
        accept_multiple_files=True,
    )
    with st.expander("Ou : utiliser une lecture JSON déjà produite par vision_ocr"):
        lecture_json = st.file_uploader("Lecture JSON", type=["json"])

    if st.button("Lancer le contrôle", type="primary", disabled=not (photos or lecture_json)):
        try:
            if lecture_json:
                lecture = json.loads(lecture_json.getvalue())
                images = lecture.get("images") or []
            else:
                from vision_ocr.pipeline import analyser

                images = enregistrer_photos(photos)
                with st.spinner("Lecture OCR en cours (quelques secondes par photo)..."):
                    lecture = analyser(images, moteur_ocr(nom_moteur))
            if ia:
                try:
                    with st.spinner("Relecture par l'IA de secours..."):
                        lecture = llm_secours.completer(lecture, images)
                except llm_secours.ErreurIA as e:
                    st.warning(f"IA de secours indisponible, contrôle sans elle : {e}")
            decision = verifier(lecture, prescription, referentiel())
            # Compter avant de tracer : la trace porte le statut final.
            decision = preparation.compter(
                decision, empreinte([lecture_json] if lecture_json else photos)
            )
            try:
                enregistrer(decision)
            except Exception:
                preparation.annuler()  # pas de trace, pas d'unité comptée
                raise
            st.session_state["decision"] = decision
        except (OSError, ValueError) as e:
            st.session_state.pop("decision", None)  # ne pas laisser l'ancienne à l'écran
            st.error(f"Contrôle impossible : {e}")

    with compteurs:
        st.subheader("Préparation en cours")
        afficher_compteurs(preparation)

    decision = st.session_state.get("decision")
    # Ne jamais afficher la décision d'un autre patient que celui sélectionné.
    if decision and decision["patient_id"] == prescription["patient_id"]:
        afficher_decision(decision)


def page_bilan(prescription: dict, preparation: Preparation | None, erreur: str) -> None:
    if preparation is None:
        st.error(erreur)
    else:
        bilan = preparation.bilan()
        if bilan["terminee"]:
            st.success("Préparation complète.")
        else:
            st.warning("Préparation incomplète.")
        for titre, lignes in (("Lignes complètes", bilan["completes"]),
                              ("Lignes incomplètes", bilan["incompletes"]),
                              ("Unités en trop", bilan["en_trop"])):  # fmt: skip
            st.subheader(f"{titre} ({len(lignes)})")
            if lignes:
                st.table(lignes)
    st.divider()
    sur = st.checkbox("Je veux remettre les compteurs à zéro (l'ancien état est archivé)")
    if st.button("Nouvelle préparation", disabled=not sur):
        try:
            nouvelle_preparation(prescription)
        except OSError as e:
            st.error(f"Remise à zéro impossible : {e}")
            return
        st.session_state.pop("decision", None)
        st.rerun()


def page_historique(patient_id: str) -> None:
    lignes = lire_historique()
    if st.checkbox("Seulement ce patient", value=True):
        lignes = [l for l in lignes if l["patient_id"] == patient_id]
    if not lignes:
        st.info("Aucun contrôle enregistré.")
        return
    st.dataframe(list(reversed(lignes)), use_container_width=True, hide_index=True)


def main() -> None:
    st.set_page_config(page_title="OCR_medic : contrôle", page_icon="💊", layout="wide")
    st.title("Contrôle d'un médicament unitaire")
    st.caption("Prototype étudiant : ne remplace pas la vérification d'un professionnel.")

    patients = fichiers_patients()
    with st.sidebar:
        if not patients:
            st.error("Aucune liste de préparation trouvée.")
            st.stop()
        choix = st.selectbox("Patient", list(patients))
        try:
            prescription = charger_prescription(patients[choix])
        except (OSError, ValueError) as e:
            st.error(f"Liste de préparation invalide : {e}")
            st.stop()
        st.table(prescription["medicaments"])
        nom_moteur = st.selectbox("Moteur OCR", ["easyocr", "tesseract", "paddleocr"])
        ia = st.checkbox(
            "IA de secours (API Anthropic)",
            value=False,
            help="Relit les photos si l'OCR est incomplet. Envoie seulement les "
            "images et le texte lu, jamais le patient. Nécessite ANTHROPIC_API_KEY.",
        )

    preparation, erreur = None, ""
    try:
        preparation = Preparation(prescription)
    except ErreurPreparation as e:
        erreur = str(e)

    controle, bilan, historique = st.tabs(["Contrôle", "Bilan", "Historique"])
    with controle:
        page_controle(prescription, preparation, nom_moteur, ia)
    with bilan:
        page_bilan(prescription, preparation, erreur)
    with historique:
        page_historique(prescription["patient_id"])


main()
