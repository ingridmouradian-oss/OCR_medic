"""Suivi d'une préparation : compteurs, unité en trop, bilan, reprise."""

import json

import pytest

from ia_integration.preparation import (
    ErreurPreparation,
    Preparation,
    nouvelle_preparation,
    texte_bilan,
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

    po.controler = plante  # erreur ET pas de trace : l'unité précédente reste comptée
    po.traiter_objet()
    assert compteurs(Preparation(LISTE, tmp_path / "prep")) == [(1, 0), (0, 0)]
    assert port.ecrit == [b"C\n", b"V\n", b"V\n"]


def test_poste_reponse_impossible_ne_compte_pas(tmp_path):
    c, port, _ = carte()

    def debranchee(donnees):
        raise OSError("carte débranchée")

    port.write = debranchee
    p = Preparation(LISTE, tmp_path / "prep")
    with pytest.raises(OSError):
        poste(tmp_path, c, lambda i: unite(), preparation=p).traiter_objet()
    assert compteurs(Preparation(LISTE, tmp_path / "prep")) == [(0, 0), (0, 0)]
