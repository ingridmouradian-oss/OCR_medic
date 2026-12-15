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
    NON_CONFORME,
    charger_prescription,
    verifier,
)

DOSSIERS_PATIENTS = [RACINE / "ia_integration" / "donnees" / "patients", RACINE / "data" / "patients"]
DOSSIER_PHOTOS = RACINE / "data" / "controles"
# Statut -> titre, consigne, couleur du bandeau
BANDEAUX = {
    CONFORME: ("✅ CONFORME", "Unité validée et comptée.", "#1b7f3b"),
    A_VERIFIER: ("⚠️ À VÉRIFIER", "Mettre de côté. Vous pouvez passer au suivant.", "#b45309"),
    NON_CONFORME: ("⛔ NON CONFORME", "Ne pas utiliser. Mettre de côté.", "#b91c1c"),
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
    "DESACCORD_VUES": "Les photos se contredisent",
    "CONFIANCE_FAIBLE": "La lecture est peu sûre",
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
COLONNES_BILAN = {
    "nom": "médicament", "dosage": "dosage", "attendu": "attendu", "valide": "validé",
    "a_la_main": "dont à la main", "manquant": "manquant", "en_trop": "en trop",
}  # fmt: skip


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


def afficher_statut(statut: str) -> None:
    # HTML fixe : aucun texte venant de l'OCR n'y est inséré.
    texte, consigne, fond = BANDEAUX[statut]
    st.markdown(
        f'<div style="background:{fond};color:white;border-radius:12px;padding:18px 24px">'
        f'<div style="font-size:2.4rem;font-weight:700;line-height:1.2">{texte}</div>'
        f'<div style="font-size:1.1rem">{consigne}</div></div>',
        unsafe_allow_html=True,
    )


def afficher_raisons(decision: dict) -> None:
    for raison in decision["raisons"]:
        icone = "⛔" if raison["gravite"] == NON_CONFORME else "⚠️"
        st.markdown(f"{icone} **{PHRASES.get(raison['code'], 'Autre problème')}**")
        st.caption(raison["message"])


def nom_affiche(decision: dict) -> str:
    m = decision.get("medicament")
    if m:
        return " ".join(x for x in (m["nom"], m["dosage"]) if x)
    return "Médicament non identifié"


def date_lisible(horodatage: str | None) -> str:
    try:
        return datetime.fromisoformat(horodatage).strftime("%d/%m/%Y à %H:%M")
    except (TypeError, ValueError):
        return "date inconnue"


def photos_de(decision: dict) -> list[str]:
    images = (decision.get("lecture") or {}).get("images") or []
    # RACINE / chemin absolu = chemin absolu ; un chemin relatif part du dépôt.
    return [str(RACINE / i) for i in images if (RACINE / i).is_file()]


def afficher_decision(decision: dict) -> None:
    afficher_statut(decision["statut"])
    lecture = decision.get("lecture") or {}
    st.subheader(nom_affiche(decision))
    doses = ", ".join(d["valeur"] for d in lecture.get("dosages") or [])
    st.table({
        "Dose lue": doses or "non lue",
        "Lot": lecture.get("lot") or "non lu",
        "Péremption": lecture.get("peremption") or "non lue",
    })  # fmt: skip
    afficher_raisons(decision)
    if images := photos_de(decision):
        st.image(images, width=220)
    with st.expander("Détails techniques"):
        details_techniques(decision)


def details_techniques(decision: dict) -> None:
    lecture = decision.get("lecture") or {}
    confiances, sources = lecture.get("confiance") or {}, lecture.get("sources") or {}
    st.table([
        {"champ": c, "valeur": str(lecture.get(c) or "—"),
         "confiance": f"{confiances.get(c, 0):.2f}", "source": sources.get(c, "ocr")}
        for c in ("nom", "lot", "peremption")
    ] + [
        {"champ": "dose", "valeur": d["valeur"], "confiance": f"{d['confiance']:.2f}",
         "source": d.get("source", "ocr")}
        for d in lecture.get("dosages") or []
    ])  # fmt: skip
    if decision["raisons"]:
        st.caption("Codes : " + ", ".join(r["code"] for r in decision["raisons"]))
    if lecture.get("dosages_illisibles"):
        st.caption("Quantités illisibles : " + ", ".join(lecture["dosages_illisibles"]))
    if m := decision.get("medicament"):
        st.caption(f"CIS {m['cis'] or '—'} · {m['forme']} · score {m['score']:.2f}")
    if decision.get("candidats"):
        st.table([{k: c[k] for k in ("nom", "dosage", "forme", "score")}
                  for c in decision["candidats"]])  # fmt: skip
    if decision.get("controle_dosage"):
        st.json(decision["controle_dosage"], expanded=False)
    st.text(lecture.get("texte_brut") or "Aucun texte lu")


def empreinte(fichiers) -> str:
    """Identifie les fichiers déposés : un second clic ne compte pas deux fois."""
    return hashlib.sha256(
        b"".join(sorted(hashlib.sha256(f.getvalue()).digest() for f in fichiers))
    ).hexdigest()


def libelle(ligne: dict) -> str:
    return " ".join(x for x in (ligne["nom"], ligne["dosage"]) if x)


def afficher_barres(preparation: Preparation) -> None:
    """Une barre par médicament de la liste, toujours visible en haut."""
    attente = preparation.etat["en_attente"]
    colonnes = st.columns(min(3, len(preparation.etat["lignes"])))
    for i, l in enumerate(preparation.etat["lignes"]):
        complet = l["valide"] == l["attendu"]
        texte = f"{'✅ ' if complet else ''}**{libelle(l)}** : {l['valide']} / {l['attendu'] or '?'}"
        if n := sum(a["ligne"] == i for a in attente):
            texte += f" · ⚠️ {n} en attente"
        colonnes[i % len(colonnes)].progress(l["valide"] / (l["attendu"] or 1), text=texte)
    if attente:
        st.warning(
            f"{len(attente)} unité(s) en attente dans l'onglet « À vérifier ». "
            "Vous pouvez continuer avec les médicaments suivants."
        )


def tracer(preparation: Preparation, decision: dict) -> None:
    """Écrit la trace ; sans trace, la préparation revient à l'état d'avant."""
    try:
        enregistrer(decision)
    except Exception:
        preparation.annuler()
        raise


def choisir_photos(cle: int) -> list:
    """Photos de l'unité, prises à la webcam ou déposées. `cle` change à chaque
    unité, ce qui vide les champs pour la suivante."""
    source = st.radio("Photos", ["Webcam", "Fichiers"], horizontal=True, key="source",
                      label_visibility="collapsed")  # fmt: skip
    if source == "Fichiers":
        return st.file_uploader(
            "Photos du médicament (plusieurs vues du MÊME médicament)",
            type=["jpg", "jpeg", "png"],
            accept_multiple_files=True,
            key=f"photos_{cle}",
        )
    dessus = st.camera_input("1. Photo du dessus", resolution="1080p", key=f"dessus_{cle}")
    if not dessus:
        return []
    # Proposée après la première : une seule webcam active à la fois.
    dessous = st.camera_input("2. Photo du dessous du MÊME médicament (conseillée)",
                              resolution="1080p", key=f"dessous_{cle}")  # fmt: skip
    return [p for p in (dessus, dessous) if p]


def page_controle(
    prescription: dict, preparation: Preparation, nom_moteur: str, ia: bool
) -> None:
    cle = st.session_state.setdefault("unite", 0)
    gauche, droite = st.columns(2, gap="large")
    with gauche:
        photos = choisir_photos(cle)
        with st.expander("Ou : utiliser une lecture JSON déjà produite par vision_ocr"):
            lecture_json = st.file_uploader("Lecture JSON", type=["json"], key=f"json_{cle}")
        pret = bool(photos or lecture_json)
        lancer = st.button("Lancer le contrôle", type="primary", disabled=not pret,
                           key="lancer", use_container_width=True)  # fmt: skip
        if lancer:
            try:
                controler(prescription, preparation, nom_moteur, ia, photos, lecture_json)
            except (OSError, ValueError) as e:
                st.session_state.pop("decision", None)
                st.error(f"Contrôle impossible : {e}")
            else:
                st.session_state["unite"] = cle + 1
                st.rerun()

    with droite:
        decision = st.session_state.get("decision")
        if pret:  # ne pas laisser croire que l'ancien résultat vaut pour cette unité
            st.info("Nouvelle unité : lancer le contrôle.")
        # Ne jamais afficher la décision d'un autre patient que celui sélectionné.
        elif decision and decision["patient_id"] == prescription["patient_id"]:
            st.caption("Dernière unité contrôlée")
            afficher_decision(decision)
        else:
            st.info("Le résultat s'affichera ici.")


def controler(prescription, preparation, nom_moteur, ia, photos, lecture_json) -> None:
    if lecture_json:
        lecture = json.loads(lecture_json.getvalue())
        images = lecture.get("images") or []
    else:
        from vision_ocr.pipeline import analyser

        images = enregistrer_photos(photos)
        with st.spinner("Lecture en cours (20 à 60 secondes)..."):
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
    tracer(preparation, decision)
    st.session_state["decision"] = decision


def page_a_verifier(preparation: Preparation) -> None:
    attente = preparation.etat["en_attente"]
    if not attente:
        st.success("Aucune unité en attente.")
        return
    st.write("Reprendre chaque unité mise de côté, la comparer à sa photo, puis décider.")
    operateur = st.text_input("Votre nom (écrit dans la traçabilité)", key="operateur")
    for a in attente:
        with st.container(border=True):
            examiner(preparation, a, operateur)


def examiner(preparation: Preparation, attente: dict, operateur: str) -> None:
    id_, decision = attente["id"], attente["decision"]
    lecture = decision.get("lecture") or {}
    gauche, droite = st.columns([1, 2], gap="large")
    with gauche:
        if images := photos_de(decision):
            st.image(images)
        else:
            st.caption("Pas de photo enregistrée")
    with droite:
        st.subheader(nom_affiche(decision))
        st.caption(f"Contrôle du {date_lisible(decision.get('horodatage'))}")
        afficher_raisons(decision)
        refusee = decision["statut"] == NON_CONFORME
        lignes = preparation.etat["lignes"]
        ouvertes = [i for i, l in enumerate(lignes) if l["valide"] < (l["attendu"] or 0)]
        with st.form(f"examen_{id_}", border=False):
            ligne, lot, peremption = None, "", ""
            if refusee:
                st.write("Unité NON CONFORME : elle ne peut pas être acceptée.")
            elif not ouvertes:
                st.write("Toutes les lignes sont complètes : l'unité est en trop.")
            else:
                ligne = st.selectbox(
                    "C'est bien ce médicament de la liste :", ouvertes,
                    index=ouvertes.index(attente["ligne"]) if attente["ligne"] in ouvertes else None,
                    format_func=lambda i: libelle(lignes[i]),
                    placeholder="Choisir après avoir lu l'emballage", key=f"ligne_{id_}",
                )  # fmt: skip
                c1, c2 = st.columns(2)
                lot = c1.text_input("Lot lu sur l'emballage", value=lecture.get("lot") or "",
                                    key=f"lot_{id_}")  # fmt: skip
                peremption = c2.text_input("Péremption (ex. 05/2027)", key=f"per_{id_}",
                                           value=lecture.get("peremption") or "")  # fmt: skip
            motif = st.text_input("Motif de la décision", key=f"motif_{id_}")
            c1, c2 = st.columns(2)
            accepter = c1.form_submit_button("✅ Accepter et compter", key=f"accepter_{id_}",
                                             disabled=refusee or not ouvertes)  # fmt: skip
            ecarter = c2.form_submit_button("🗑️ Écarter l'unité", key=f"ecarter_{id_}")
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
            st.session_state.pop("decision", None)  # l'onglet Contrôle la disait en attente
            st.rerun()


def page_bilan(prescription: dict, preparation: Preparation | None, erreur: str) -> None:
    if preparation is None:
        st.error(erreur)
    else:
        bilan = preparation.bilan()
        if bilan["terminee"]:
            st.success("Préparation complète.")
        else:
            st.warning("Préparation incomplète.")
        if bilan["en_attente"]:
            st.write(f"{bilan['en_attente']} unité(s) attendent une décision.")
        for titre, lignes in (("Lignes complètes", bilan["completes"]),
                              ("Lignes incomplètes", bilan["incompletes"]),
                              ("Unités en trop", bilan["en_trop"])):  # fmt: skip
            st.subheader(f"{titre} ({len(lignes)})")
            if lignes:
                st.table([{COLONNES_BILAN[k]: "?" if v is None else v for k, v in l.items()}
                          for l in lignes])  # fmt: skip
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
        with st.expander("Réglages"):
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

    if preparation is not None:
        afficher_barres(preparation)
    controle, attente, bilan, historique = st.tabs(
        ["Contrôle", "À vérifier", "Bilan", "Historique"]
    )
    for onglet, page in (
        (controle, lambda: page_controle(prescription, preparation, nom_moteur, ia)),
        (attente, lambda: page_a_verifier(preparation)),
    ):
        with onglet:
            if preparation is None:
                st.error("Préparation en cours inutilisable : voir l'onglet Bilan.")
            else:
                page()
    with bilan:
        page_bilan(prescription, preparation, erreur)
    with historique:
        page_historique(prescription["patient_id"])


main()
