"""Suivi d'une préparation : compteurs, unité en trop, bilan, reprise."""

import json
from datetime import date

import pytest

from ia_integration.preparation import (
    ErreurPreparation,
    Preparation,
    nouvelle_preparation,
    texte_bilan,
    texte_boites,
)
from tests.test_poste import carte, journal, poste

LISTE = {
    "patient_id": "P003",
    "medicaments": [
        {"nom": "Valium", "dosage": "10 mg/2 ml", "quantite": 1},
        {"nom": "Actisoufre", "dosage": "4 mg/50 mg par 10 ml", "quantite": 2},
    ],
}


def unite(ligne=0, statut="CONFORME", liste=LISTE):
    return {"statut": statut, "raisons": [], "patient_id": liste["patient_id"],
            "ligne_prescription": liste["medicaments"][ligne], "lecture": {"images": []},
            "horodatage": "2026-12-15T10:00:00+01:00"}  # fmt: skip


def codes(decision):
    return [r["code"] for r in decision["raisons"]]


def compteurs(preparation):
    return [(l["valide"], l["en_trop"]) for l in preparation.etat["lignes"]]


def test_une_unite_conforme_incremente_sa_ligne(tmp_path):
    p = Preparation(LISTE, tmp_path)
    d = p.compter(unite(1))
    assert d["statut"] == "CONFORME"
    assert d["compteur"] == {"nom": "Actisoufre", "valide": 1, "attendu": 2}
    assert compteurs(p) == [(0, 0), (1, 0)]


@pytest.mark.parametrize("statut", ["NON_CONFORME", "A_VERIFIER"])
def test_les_autres_statuts_ne_comptent_pas(tmp_path, statut):
    p = Preparation(LISTE, tmp_path)
    d = unite(0, statut)
    assert p.compter(d) is d
    assert compteurs(p) == [(0, 0), (0, 0)]


def test_unite_en_trop(tmp_path):
    p = Preparation(LISTE, tmp_path)
    p.compter(unite())
    origine = unite()
    d = p.compter(origine)
    assert d["statut"] == "A_VERIFIER" and codes(d) == ["UNITE_EN_TROP"]
    assert "nité en trop" in d["raisons"][0]["message"]
    assert origine["statut"] == "CONFORME"  # la décision reçue n'est pas modifiée
    assert compteurs(p) == [(1, 1), (0, 0)]


def test_bilan(tmp_path):
    p = Preparation(LISTE, tmp_path)
    for ligne in (0, 0, 1):
        p.compter(unite(ligne))
    b = p.bilan()
    assert not b["terminee"]
    assert [l["nom"] for l in b["completes"]] == ["Valium"]
    assert [(l["nom"], l["manquant"]) for l in b["incompletes"]] == [("Actisoufre", 1)]
    assert [(l["nom"], l["en_trop"]) for l in b["en_trop"]] == [("Valium", 1)]
    assert "INCOMPLÈTE" in texte_bilan(b) and "1/2" in texte_bilan(b)
    p.compter(unite(1))
    assert not p.bilan()["terminee"]  # l'unité en trop attend encore une décision
    p.ecarter(p.etat["en_attente"][0]["id"], "Ingrid", "en trop")
    assert p.bilan()["terminee"]


def test_reprise_apres_redemarrage(tmp_path):
    assert not Preparation(LISTE, tmp_path).reprise
    Preparation(LISTE, tmp_path).compter(unite())
    p = Preparation(LISTE, tmp_path)
    assert p.reprise and compteurs(p) == [(1, 0), (0, 0)]
    assert codes(p.compter(unite())) == ["UNITE_EN_TROP"]


def test_deux_ouvertures_partagent_le_compteur(tmp_path):
    interface, poste_ = Preparation(LISTE, tmp_path), Preparation(LISTE, tmp_path)
    interface.compter(unite())
    assert codes(poste_.compter(unite())) == ["UNITE_EN_TROP"]


def test_meme_medicament_sur_deux_lignes(tmp_path):
    liste = {"patient_id": "P003", "medicaments": [LISTE["medicaments"][0]] * 2}
    p = Preparation(liste, tmp_path)
    statuts = [p.compter(unite(0, liste=liste))["statut"] for _ in range(3)]
    assert statuts == ["CONFORME", "CONFORME", "A_VERIFIER"]


@pytest.mark.parametrize("quantite", [None, 0, -1, "2", 1.5, True])
def test_quantite_absente_ou_invalide(tmp_path, quantite):
    liste = {"patient_id": "P003", "medicaments": [{"nom": "Valium", "quantite": quantite}]}
    p = Preparation(liste, tmp_path)
    assert codes(p.compter(unite(0, liste=liste))) == ["QUANTITE_INCONNUE"]
    assert not p.bilan()["terminee"]


@pytest.mark.parametrize("contenu", ["", "{", "[]", "{}", '{"version": "1.0", "lignes": [1]}'])
def test_etat_illisible_refuse(tmp_path, contenu):
    (tmp_path / "P003.json").write_text(contenu, encoding="utf-8")
    with pytest.raises(ErreurPreparation):
        Preparation(LISTE, tmp_path)


def test_etat_abime_ou_disparu_en_cours_de_route(tmp_path):
    p = Preparation(LISTE, tmp_path)
    p.compter(unite())
    p.chemin.write_text("{", encoding="utf-8")
    assert codes(p.compter(unite(1))) == ["PREPARATION_INDISPONIBLE"]
    p.chemin.unlink()  # surtout ne pas repartir de zéro en silence
    assert codes(p.compter(unite(1))) == ["PREPARATION_INDISPONIBLE"]


def test_ecriture_impossible_ne_compte_pas(tmp_path):
    (tmp_path / "fichier").write_text("x")
    p = Preparation(LISTE, tmp_path / "fichier")
    d = p.compter(unite())
    assert d["statut"] == "A_VERIFIER" and codes(d) == ["PREPARATION_INDISPONIBLE"]
    assert compteurs(p) == [(0, 0), (0, 0)]


def test_liste_modifiee_puis_nouvelle_preparation(tmp_path):
    Preparation(LISTE, tmp_path).compter(unite())
    autre = json.loads(json.dumps(LISTE))
    autre["medicaments"][0]["quantite"] = 5
    with pytest.raises(ErreurPreparation, match="a changé"):
        Preparation(autre, tmp_path)
    p = nouvelle_preparation(autre, tmp_path)
    assert compteurs(p) == [(0, 0), (0, 0)] and not p.reprise
    assert len(list((tmp_path / "archives").iterdir())) == 1


def test_autre_patient(tmp_path):
    p = Preparation(LISTE, tmp_path)
    assert codes(p.compter(unite() | {"patient_id": "P001"})) == ["PREPARATION_INDISPONIBLE"]
    Preparation(LISTE | {"patient_id": "P/3"}, tmp_path).compter(unite() | {"patient_id": "P/3"})
    with pytest.raises(ErreurPreparation, match="autre patient"):
        Preparation(LISTE | {"patient_id": "P_3"}, tmp_path)  # même nom de fichier


def test_memes_photos_comptees_une_seule_fois(tmp_path):
    p = Preparation(LISTE, tmp_path)
    assert p.compter(unite(1), "abc")["statut"] == "CONFORME"
    assert codes(p.compter(unite(1), "abc")) == ["DEJA_COMPTE"]
    assert compteurs(p) == [(0, 0), (1, 0)]


# --- File d'attente et décision humaine --------------------------------------


def douteuse(ligne=0, **champs):
    raison = {"code": "LOT_ILLISIBLE", "gravite": "A_VERIFIER", "message": "Lot non lu"}
    return unite(ligne, "A_VERIFIER") | {"raisons": [raison]} | champs


def test_une_unite_a_verifier_ne_bloque_pas_la_suite(tmp_path):
    p = Preparation(LISTE, tmp_path)
    p.compter(douteuse(0))
    assert p.compter(unite(1))["statut"] == "CONFORME"
    p = Preparation(LISTE, tmp_path)  # la file survit à un redémarrage
    assert [a["ligne"] for a in p.etat["en_attente"]] == [0]
    assert p.bilan()["en_attente"] == 1 and "1 unité(s) en attente" in texte_bilan(p.bilan())


def test_accepter_a_la_main(tmp_path):
    p = Preparation(LISTE, tmp_path)
    p.compter(douteuse())
    id_ = p.etat["en_attente"][0]["id"]
    d = p.accepter(id_, 0, "Ingrid", "lu à l'œil", "a1234", "05/2027", date(2026, 12, 15))
    assert d["statut"] == "ACCEPTE_A_LA_MAIN"
    assert (d["lecture"]["lot"], d["lecture"]["peremption"]) == ("A1234", "2027-05")
    assert codes(d) == ["DECISION_HUMAINE", "LOT_ILLISIBLE"]
    for texte in ("Ingrid", "lu à l'œil", "A1234", "A_VERIFIER"):
        assert texte in d["raisons"][0]["message"]
    assert compteurs(p) == [(1, 0), (0, 0)] and p.bilan()["completes"][0]["a_la_main"] == 1
    with pytest.raises(ErreurPreparation, match="déjà été traitée"):
        p.accepter(id_, 0, "Ingrid", "encore")


@pytest.mark.parametrize(
    "decision, options, message",
    [
        (unite(0, "NON_CONFORME"), {}, "NON CONFORME"),
        (douteuse(), {"operateur": " "}, "obligatoires"),
        (douteuse(), {"motif": ""}, "obligatoires"),
        (douteuse(), {"peremption": "bientôt"}, "non comprise"),
        (douteuse(), {"peremption": "11/2026"}, "Périmé"),
        (douteuse(lecture={"peremption": "2026-11"}), {}, "Périmé"),
        (douteuse(), {"ligne": 1}, "déjà complet"),
    ],
)
def test_acceptation_refusee(tmp_path, decision, options, message):
    p = Preparation(LISTE, tmp_path)
    p.compter(unite(1))
    p.compter(unite(1))
    p.compter(decision)
    arguments = {"ligne": 0, "operateur": "Ingrid", "motif": "ok",
                 "aujourdhui": date(2026, 12, 15)} | options  # fmt: skip
    with pytest.raises(ErreurPreparation, match=message):
        p.accepter(p.etat["en_attente"][0]["id"], **arguments)
    p = Preparation(LISTE, tmp_path)
    assert len(p.etat["en_attente"]) == 1 and compteurs(p) == [(0, 0), (2, 0)]


def test_accepter_distingue_ce_qui_est_saisi(tmp_path):
    p = Preparation(LISTE, tmp_path)
    p.compter(douteuse(lecture={"lot": "FAUX1", "peremption": "2027-05"}))
    d = p.accepter(p.etat["en_attente"][0]["id"], 0, "Ingrid", "ok", "", "2027-05")
    assert d["lecture"] == {"lot": None, "peremption": "2027-05", "sources": {"lot": "saisie"}}
    message = d["raisons"][0]["message"]
    assert "lot saisi : aucun" in message and "péremption saisie" not in message


def test_annuler_une_decision_humaine(tmp_path):
    p = Preparation(LISTE, tmp_path)
    p.compter(douteuse())
    p.accepter(p.etat["en_attente"][0]["id"], 0, "Ingrid", "ok")
    p.annuler()  # trace impossible
    p = Preparation(LISTE, tmp_path)
    assert len(p.etat["en_attente"]) == 1 and compteurs(p) == [(0, 0), (0, 0)]


def test_non_conforme_reste_non_conforme(tmp_path):
    p = Preparation(LISTE, tmp_path)
    p.compter(unite(0, "NON_CONFORME"), "abc")
    assert p.compter(unite(0, "NON_CONFORME"), "abc")["statut"] == "NON_CONFORME"
    assert len(p.etat["en_attente"]) == 1


def test_etat_d_avant_la_file_d_attente(tmp_path):
    p = Preparation(LISTE, tmp_path)
    p.compter(unite())
    etat = json.loads(p.chemin.read_text(encoding="utf-8"))
    del etat["en_attente"]
    for l in etat["lignes"]:
        del l["a_la_main"]
    p.chemin.write_text(json.dumps(etat), encoding="utf-8")
    assert compteurs(Preparation(LISTE, tmp_path)) == [(1, 0), (0, 0)]


# --- Branchement sur le poste -----------------------------------------------


def test_poste_unite_en_trop_donne_v(tmp_path):
    c, port, _ = carte(*[b"OBJET\n", b"PRET\n"] * 2)
    p = Preparation(LISTE, tmp_path / "prep")
    poste(tmp_path, c, lambda i: unite(), preparation=p).tourner(2)
    assert port.ecrit == [b"C\n", b"V\n"]
    lignes = journal(tmp_path)
    assert [l["statut"] for l in lignes] == ["CONFORME", "A_VERIFIER"]
    assert "UNITE_EN_TROP" in lignes[1]["raisons"]


def test_poste_sans_trace_ne_compte_pas(tmp_path):
    c, port, _ = carte()
    p = Preparation(LISTE, tmp_path / "prep")
    po = poste(tmp_path, c, lambda i: unite(), preparation=p)
    assert po.traiter_objet().detail == "Valium 1/1"
    po.controler = lambda i: unite(1)
    po.journal = tmp_path  # un dossier : écriture impossible
    po.traiter_objet()
    assert compteurs(Preparation(LISTE, tmp_path / "prep")) == [(1, 0), (0, 0)]

    def plante(images):
        raise RuntimeError

    attente = Preparation(LISTE, tmp_path / "prep").etat["en_attente"]
    assert [codes(a["decision"]) for a in attente] == [["TRACE_IMPOSSIBLE"]]
    po.controler = plante  # erreur ET pas de trace : l'unité précédente reste comptée
    po.traiter_objet()
    assert compteurs(Preparation(LISTE, tmp_path / "prep")) == [(1, 0), (0, 0)]
    assert port.ecrit == [b"C\n", b"V\n", b"V\n"]
    # L'objet en erreur est aussi dans le bac à vérifier : il est dans la file.
    assert len(Preparation(LISTE, tmp_path / "prep").etat["en_attente"]) == 2


def test_poste_reponse_impossible_ne_compte_pas(tmp_path):
    c, port, _ = carte()

    def debranchee(donnees):
        raise OSError("carte débranchée")

    port.write = debranchee
    p = Preparation(LISTE, tmp_path / "prep")
    with pytest.raises(OSError):
        poste(tmp_path, c, lambda i: unite(), preparation=p).traiter_objet()
    assert compteurs(Preparation(LISTE, tmp_path / "prep")) == [(0, 0), (0, 0)]


# --- Boîtes ------------------------------------------------------------------

JOUR = date(2026, 12, 17)


def test_saisir_modifier_effacer_une_boite(tmp_path):
    p, autre = Preparation(LISTE, tmp_path), Preparation(LISTE, tmp_path)
    assert p.boites() == [] and "Valium" in texte_boites(p)
    b = p.saisir_boite(0, " pa 170 ", "05/2027", " Ingrid ", JOUR)
    assert (b["nom"], b["lot"], b["peremption"], b["saisi_par"]) == ("Valium", "PA 170", "2027-05", "Ingrid")
    assert autre.boites() == [b]  # le poste voit la saisie sans redémarrer
    p.saisir_boite(0, "B2", "06/2028", "Ingrid", JOUR)
    p.saisir_boite(1, "C3", "06/2028", "Ingrid", JOUR)
    assert sorted(b["lot"] for b in p.boites()) == ["B2", "C3"]
    assert "toute la liste" in texte_boites(p)
    p.effacer_boite(0)
    assert [b["lot"] for b in autre.boites()] == ["C3"]
    assert nouvelle_preparation(LISTE, tmp_path).boites() == []


@pytest.mark.parametrize("lot, peremption, personne, message", [
    ("", "05/2027", "Ingrid", "lot"), (" - ", "05/2027", "Ingrid", "lot"),
    ("A1", "", "Ingrid", "non comprise"), ("A1", "13/2027", "Ingrid", "non comprise"),
    ("A1", "11/2026", "Ingrid", "périmée"), ("A1", "05/2027", " ", "nom de la personne"),
])  # fmt: skip
def test_saisie_de_boite_refusee(tmp_path, lot, peremption, personne, message):
    p = Preparation(LISTE, tmp_path)
    with pytest.raises(ErreurPreparation, match=message):
        p.saisir_boite(0, lot, peremption, personne, JOUR)
    assert p.boites() == []


def test_boites_absentes_des_anciens_etats_et_abimees(tmp_path):
    p = Preparation(LISTE, tmp_path)
    p.saisir_boite(0, "A1", "05/2027", "Ingrid", JOUR)
    etat = json.loads(p.chemin.read_text(encoding="utf-8"))
    etat["boites"][0]["peremption"] = "bientôt"
    p.chemin.write_text(json.dumps(etat), encoding="utf-8")
    with pytest.raises(ErreurPreparation):
        p.boites()
    del etat["boites"]
    p.chemin.write_text(json.dumps(etat), encoding="utf-8")
    assert p.boites() == []


def test_compter_et_annuler_gardent_les_boites(tmp_path):
    p = Preparation(LISTE, tmp_path)
    p.saisir_boite(0, "A1", "05/2027", "Ingrid", JOUR)
    p.compter(unite())
    p.annuler()
    assert compteurs(p) == [(0, 0), (0, 0)] and [b["lot"] for b in p.boites()] == ["A1"]


def test_lot_corrige_a_la_main_ne_vient_plus_de_la_boite(tmp_path):
    p = Preparation(LISTE, tmp_path)
    d = unite(0, "A_VERIFIER")
    d["lecture"] = {"lot": "A1", "peremption": "2099-01", "sources": {"lot": "boite", "peremption": "boite"}}
    p.compter(d)
    tracee = p.accepter(p.etat["en_attente"][0]["id"], 0, "Ingrid", "lu à l'oeil", lot="B2")
    assert tracee["lecture"]["sources"] == {"lot": "saisie", "peremption": "boite"}
