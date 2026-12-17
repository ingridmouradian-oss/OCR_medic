"""Décision : est-ce le bon médicament pour ce patient, non périmé, et tracé ?

Statut :
- NON_CONFORME s'il y a une raison CERTAINE de refuser : médicament absent de
  la liste, autre dosage lu clairement, médicament périmé ;
- sinon A_VERIFIER s'il reste un doute : médicament non identifié, dosage non
  confirmé, lot ou date illisible, péremption proche, confiance faible, valeur
  lue seulement par l'IA de secours ;
- sinon CONFORME.

Lot et péremption peuvent venir de la boîte, saisis par une personne avant de charger
la machine (voir `_completer_par_boite`). Le nom et le dosage, jamais.

Le dosage n'est jamais deviné : les doses attendues (liste du patient, à défaut
référentiel) doivent être retrouvées EXACTEMENT dans la lecture (voir
extraction.correspond).
"""

import json
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path

from rapidfuzz import fuzz

from .correspondance import SEUIL_DOSE_CLAIRE, groupes_de_mots, identifier, normaliser_nom
from .extraction import (
    ajouter_mois,
    comparer_doses,
    correspond,
    doses_lues,
    fin_de_validite,
    lire_doses,
    meme_dosage,
)
from .referentiel import Medicament

CONFORME, NON_CONFORME, A_VERIFIER = "CONFORME", "NON_CONFORME", "A_VERIFIER"
SEUIL_CONFIANCE = 0.5  # en dessous, un champ lu par l'OCR est jugé peu sûr
DELAI_PEREMPTION_MOIS = 3
SEUIL_NOM_PRESCRIPTION = 90  # ressemblance entre nom lu et nom prescrit (sur 100)


@dataclass
class Raison:
    code: str
    gravite: str  # NON_CONFORME ou A_VERIFIER
    message: str


# --- Liste de préparation ---------------------------------------------------


def charger_prescription(chemin: str | Path) -> dict:
    """{"patient_id": ..., "medicaments": [{"nom", "dosage", "quantite"}]}"""
    with open(chemin, encoding="utf-8") as f:
        prescription = json.load(f)
    valider_prescription(prescription)
    return prescription


def valider_prescription(prescription: dict) -> None:
    if not isinstance(prescription, dict) or "patient_id" not in prescription:
        raise ValueError("Liste de préparation : champ patient_id absent")
    lignes = prescription.get("medicaments")
    if not isinstance(lignes, list) or not lignes:
        raise ValueError("Liste de préparation : aucun médicament")
    for ligne in lignes:
        if not isinstance(ligne, dict) or not str(ligne.get("nom", "")).strip():
            raise ValueError(f"Liste de préparation : ligne sans nom {ligne!r}")


def _meme_nom(prescrit: str, nom: str) -> bool:
    """« Valium » = « VALIUM » ; « Paracétamol » = « PARACETAMOL AGUETTANT »."""
    a, b = normaliser_nom(prescrit), normaliser_nom(nom)
    if not a or not b:
        return False
    return fuzz.ratio(a, b) >= SEUIL_NOM_PRESCRIPTION or set(a.split()) <= set(b.split())


def lignes_correspondantes(prescription: dict, noms: list[str]) -> list[dict]:
    return [
        ligne
        for ligne in prescription["medicaments"]
        if any(_meme_nom(ligne["nom"], nom) for nom in noms)
    ]


# --- Contrôles --------------------------------------------------------------


def _controler_dosage(
    lecture: dict, attendues, raisons: list[Raison], seuil: float
) -> dict:
    """Ajoute les raisons liées au dosage ; renvoie le détail pour l'affichage."""
    illisibles = lecture.get("dosages_illisibles") or []
    toutes = doses_lues(lecture)
    ocr = doses_lues(
        {"dosages": [d for d in lecture.get("dosages") or [] if d.get("source") != "ia"]}
    )
    c = comparer_doses(attendues, toutes, illisibles)
    detail = {
        "attendues": [str(d) for d in c.attendues],
        "trouvees": [str(d) for d in c.trouvees],
        "manquantes": [str(d) for d in c.manquantes],
        "inexpliquees": [str(d) for d, _ in c.inexpliquees],
        "illisibles": c.illisibles,
    }
    attendu = " + ".join(detail["attendues"])
    if not attendues:
        raisons.append(Raison("DOSAGE_NON_VERIFIABLE", A_VERIFIER,
                              "Aucun dosage attendu connu : à vérifier à l'œil"))  # fmt: skip
        return detail
    # Seules les doses lues par l'OCR peuvent prouver un mauvais dosage :
    # une dose lue par la seule IA de secours ne suffit pas à conclure.
    c_ocr = comparer_doses(attendues, ocr, illisibles)
    claires = [d for d, conf in c_ocr.inexpliquees if conf >= SEUIL_DOSE_CLAIRE]
    if c.confirmee:
        if not c_ocr.confirmee:
            raisons.append(Raison("LECTURE_IA_SEULE", A_VERIFIER,
                                  "Dosage confirmé seulement par l'IA de secours"))  # fmt: skip
        # Confiance de la meilleure lecture qui confirme chaque dose attendue.
        confiance = min(
            max(conf for d, conf in toutes if correspond(a, d)) for a in attendues
        )
        if confiance < seuil:
            raisons.append(Raison("CONFIANCE_FAIBLE", A_VERIFIER,
                                  f"Dosage lu avec une confiance faible ({attendu})"))  # fmt: skip
    elif not c.manquantes:
        en_plus = detail["inexpliquees"] + c.illisibles
        raisons.append(Raison("DOSAGE_AMBIGU", A_VERIFIER,
                              f"{attendu} retrouvé, mais aussi : {', '.join(en_plus)}"))  # fmt: skip
    elif claires and not c.illisibles:
        lus = ", ".join(str(d) for d in claires)
        raisons.append(Raison("MAUVAIS_DOSAGE", NON_CONFORME,
                              f"Dosage attendu {attendu}, lu {lus}"))  # fmt: skip
    else:
        manque = " + ".join(detail["manquantes"])
        precision = f" ; illisible : {', '.join(c.illisibles)}" if c.illisibles else ""
        raisons.append(Raison("DOSAGE_NON_CONFIRME", A_VERIFIER,
                              f"Dose non retrouvée : {manque}{precision}"))  # fmt: skip
    return detail


def _controler_presentation(ident: dict, ligne: dict, raisons: list[Raison]):
    """Le médicament identifié doit être la présentation prescrite.

    Sans ce contrôle, un comprimé de VALIUM 10 mg dont on lit « 10 mg »
    confirmerait une ligne « VALIUM 10 mg/2 ml » (injectable).
    """
    candidat = ident["candidat"]
    if not candidat:
        return
    if not candidat["dosage"] and not candidat["forme"]:
        raisons.append(Raison("PRESENTATION_INDETERMINEE", A_VERIFIER,
                              f"{candidat['nom']} identifié, mais pas sa présentation "
                              f"({ident['raison']})"))  # fmt: skip
    elif ligne.get("dosage") and candidat["dosage"] and not meme_dosage(
        candidat["dosage"], ligne["dosage"]
    ):
        raisons.append(Raison("PRESENTATION_DIFFERENTE", A_VERIFIER,
                              f"Identifié : {candidat['nom']} {candidat['dosage']} "
                              f"({candidat['forme']}) ; prescrit : {ligne['dosage']}"))  # fmt: skip


def _controler_peremption(
    lecture: dict, aujourdhui: date, raisons: list[Raison], delai_mois: int
):
    fin = fin_de_validite(lecture.get("peremption"))
    if fin is None:
        raisons.append(Raison("PEREMPTION_ILLISIBLE", A_VERIFIER,
                              "Date de péremption non lue"))  # fmt: skip
    elif fin < aujourdhui:
        raisons.append(Raison("PERIME", NON_CONFORME,
                              f"Périmé depuis le {fin:%d/%m/%Y}"))  # fmt: skip
    elif fin < ajouter_mois(aujourdhui, delai_mois):
        raisons.append(Raison("PEREMPTION_PROCHE", A_VERIFIER,
                              f"Périme le {fin:%d/%m/%Y}, dans moins de "
                              f"{delai_mois} mois"))  # fmt: skip


def _controler_lecture(lecture: dict, raisons: list[Raison], seuil: float):
    if not lecture.get("lot"):
        raisons.append(Raison("LOT_ILLISIBLE", A_VERIFIER,
                              "Numéro de lot non lu : traçabilité impossible"))  # fmt: skip
    for d in lecture.get("desaccords") or []:
        raisons.append(Raison("DESACCORD_VUES", A_VERIFIER,
                              f"Les photos se contredisent ({d['champ']}) : "
                              f"{' / '.join(d['valeurs'])}"))  # fmt: skip
    sources = lecture.get("sources") or {}
    confiances = lecture.get("confiance") or {}
    for champ in ("lot", "peremption"):
        source = sources.get(champ, "ocr")
        if source == "ia":
            raisons.append(Raison("LECTURE_IA_SEULE", A_VERIFIER,
                                  f"{champ} lu seulement par l'IA de secours"))  # fmt: skip
        elif source == "desaccord":
            raisons.append(Raison("DESACCORD_OCR_IA", A_VERIFIER,
                                  f"{champ} : l'OCR et l'IA de secours ne lisent pas "
                                  "la même chose"))  # fmt: skip
        elif (
            source == "ocr"
            and lecture.get(champ)
            and confiances.get(champ, 0.0) < seuil
        ):
            raisons.append(Raison("CONFIANCE_FAIBLE", A_VERIFIER,
                                  f"{champ} lu avec une confiance faible "
                                  f"({confiances.get(champ, 0.0):.2f})"))  # fmt: skip
    if sources.get("nom") in ("ia", "desaccord"):
        raisons.append(Raison("LECTURE_IA_SEULE", A_VERIFIER,
                              "Nom lu seulement par l'IA de secours ou en désaccord"))  # fmt: skip


# Avec ces raisons, rien ne prouve que l'unité sort de la boîte saisie.
PAS_LA_BOITE = {"MAUVAIS_DOSAGE", "DOSAGE_NON_CONFIRME", "DOSAGE_AMBIGU",
                "DOSAGE_NON_VERIFIABLE", "PRESENTATION_DIFFERENTE"}  # fmt: skip


def _completer_par_boite(lecture: dict, boite: dict, raisons: list[Raison]) -> dict:
    """Remplit le lot et la péremption NON LUS avec ceux saisis d'après la boîte.

    Une valeur lue garde la priorité. Si elle contredit la boîte, l'unité vient sans
    doute d'une autre boîte : rien n'est rempli et l'unité part à vérifier.
    """
    ecarts = []
    if lecture.get("lot") and _lot_brut(lecture["lot"]) != _lot_brut(boite["lot"]):
        ecarts.append(f"lot lu {lecture['lot']}, boîte {boite['lot']}")
    lue = fin_de_validite(lecture.get("peremption"))
    if lue and lue != fin_de_validite(boite["peremption"]):
        ecarts.append(f"péremption lue {lecture['peremption']}, boîte {boite['peremption']}")
    if ecarts:
        raisons.append(Raison("BOITE_DIFFERENTE", A_VERIFIER, " ; ".join(ecarts)))
        return lecture
    contredits = {d["champ"] for d in lecture.get("desaccords") or []}
    remplis = {c: boite[c] for c in ("lot", "peremption")
               if not lecture.get(c) and c not in contredits}  # fmt: skip
    if not remplis:
        return lecture
    sources = (lecture.get("sources") or {}) | dict.fromkeys(remplis, "boite")
    return lecture | remplis | {"sources": sources}


def _lot_brut(lot: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", lot.upper())


# --- Entrée principale ------------------------------------------------------


def verifier(
    lecture: dict,
    prescription: dict,
    referentiel: list[Medicament],
    aujourdhui: date | None = None,
    seuil_confiance: float = SEUIL_CONFIANCE,
    delai_peremption_mois: int = DELAI_PEREMPTION_MOIS,
    boites: list[dict] | None = None,
) -> dict:
    """Décision complète pour une lecture (JSON de vision_ocr).

    Les seuils viennent des réglages (config.py), qui ne peuvent que les durcir.
    `boites` : lots et péremptions saisis par ligne de la liste (Preparation.boites).
    """
    valider_prescription(prescription)
    aujourdhui = aujourdhui or date.today()
    raisons: list[Raison] = []
    source = "ocr+ia" if lecture.get("sources") else "ocr"
    boite = None

    ident = identifier(lecture, referentiel)
    candidat = ident["candidat"]
    if candidat:
        noms = [candidat["nom"]]
    else:
        raisons.append(Raison("NON_IDENTIFIE", A_VERIFIER,
                              f"Médicament non identifié : {ident['raison']}"))  # fmt: skip
        # Le référentiel peut être incomplet : on compare quand même le texte
        # lu à la liste du patient.
        noms = groupes_de_mots(lecture)

    lignes = lignes_correspondantes(prescription, noms)
    ligne, detail_dosage = None, None
    if not lignes:
        if candidat:
            raisons.append(Raison("ABSENT_LISTE", NON_CONFORME,
                                  f"{candidat['nom']} n'est pas sur la liste du "
                                  f"patient {prescription['patient_id']}"))  # fmt: skip
    else:
        # Plusieurs lignes possibles (même médicament, deux dosages) : on garde
        # celle dont le dosage est confirmé, s'il y en a une.
        essais = []
        for possible in lignes:
            attendues = lire_doses(possible.get("dosage")) or (
                lire_doses(candidat["dosage"]) if candidat else []
            )
            r: list[Raison] = []
            detail = _controler_dosage(lecture, attendues, r, seuil_confiance)
            _controler_presentation(ident, possible, r)
            essais.append((possible, detail, r))
        ligne, detail_dosage, raisons_dosage = min(
            essais, key=lambda e: (len(e[2]), [x.gravite == NON_CONFORME for x in e[2]])
        )
        raisons += raisons_dosage
        if candidat and not PAS_LA_BOITE & {r.code for r in raisons_dosage}:
            boite = next((b for b in boites or [] if (b["nom"], b["dosage"])
                          == (ligne["nom"], ligne.get("dosage"))), None)  # fmt: skip
        if boite:
            lecture = _completer_par_boite(lecture, boite, raisons)

    _controler_peremption(lecture, aujourdhui, raisons, delai_peremption_mois)
    _controler_lecture(lecture, raisons, seuil_confiance)

    gravites = {r.gravite for r in raisons}
    statut = (
        NON_CONFORME if NON_CONFORME in gravites
        else A_VERIFIER if A_VERIFIER in gravites
        else CONFORME
    )  # fmt: skip
    return {
        "statut": statut,
        "raisons": [asdict(r) for r in raisons],
        "medicament": candidat,
        "candidats": ident["meilleurs"],
        "ligne_prescription": ligne,
        "controle_dosage": detail_dosage,
        "patient_id": prescription["patient_id"],
        "lecture": lecture,
        "boite": boite,
        "source": source,
        "date_controle": aujourdhui.isoformat(),
        "horodatage": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
