"""IA de secours, avec un faux client : aucun appel réseau, rien de facturé."""

import json
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from ia_integration import llm_secours
from ia_integration.llm_secours import ErreurIA, combiner, completer, faut_il_relire


class FauxClient:
    def __init__(self, reponse: dict | None, stop_reason="end_turn"):
        self.requetes = []
        texte = json.dumps(reponse) if reponse is not None else None
        contenu = [SimpleNamespace(type="text", text=texte)] if texte else []
        message = SimpleNamespace(stop_reason=stop_reason, content=contenu)
        creer = lambda **kw: (self.requetes.append(kw), message)[1]  # noqa: E731
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=creer))


@pytest.fixture
def image(tmp_path):
    chemin = tmp_path / "vue.jpg"
    cv2.imwrite(str(chemin), np.full((3000, 1000, 3), 200, np.uint8))
    return str(chemin)


OCR_ACTISOUFRE = {
    "nom": "Actisoufre", "lot": "PA 170", "peremption": "2026-11-01",
    "dosages": [{"valeur": "10 ml", "confiance": 0.9}],
    "dosages_illisibles": ["4Oomg", "50.COmg"],
    "confiance": {"globale": 0.93}, "texte_brut": "ACTISOUFRE 4Oomg 50.COmg",
}  # fmt: skip
IA_ACTISOUFRE = {
    "nom": "ACTISOUFRE", "dosages": ["4,00 mg", "50,00 mg", "10,00 ml"],
    "lot": "PA 170", "peremption": "2026-11-01", "texte": "ACTISOUFRE...",
}  # fmt: skip


def test_requete_envoyee(image):
    client = FauxClient(IA_ACTISOUFRE)
    llm_secours.lire_avec_ia([image], "texte OCR", client)
    (requete,) = client.requetes
    assert requete["model"] == "claude-opus-5-5"
    assert requete["fallbacks"] == "default"
    assert requete["output_config"]["format"]["type"] == "json_schema"
    contenu = requete["messages"][0]["content"]
    assert contenu[0]["type"] == "image" and contenu[-1]["type"] == "text"
    # L'image est réduite avant l'envoi.
    donnees = __import__("base64").b64decode(contenu[0]["source"]["data"])
    hauteur = cv2.imdecode(np.frombuffer(donnees, np.uint8), cv2.IMREAD_COLOR).shape[0]
    assert hauteur <= llm_secours.COTE_MAX


def test_aucune_donnee_patient_envoyee(image):
    client = FauxClient(IA_ACTISOUFRE)
    completer(dict(OCR_ACTISOUFRE, patient_id="P001"), [image], client)
    assert "P001" not in json.dumps(client.requetes[0], default=str)


def test_refus_et_reponse_invalide(image):
    with pytest.raises(ErreurIA, match="refusé"):
        llm_secours.lire_avec_ia([image], "", FauxClient(IA_ACTISOUFRE, "refusal"))
    with pytest.raises(ErreurIA):
        llm_secours.lire_avec_ia([image], "", FauxClient(None, "max_tokens"))
    with pytest.raises(ErreurIA, match="Aucune image"):
        llm_secours.lire_avec_ia([], "", FauxClient(IA_ACTISOUFRE))


def test_confirmation_des_doses_illisibles():
    r = combiner(OCR_ACTISOUFRE, IA_ACTISOUFRE)
    sources = {d["valeur"]: d["source"] for d in r["dosages"]}
    # « 50.COmg » se lit 50 mg une fois corrigé : l'IA est confirmée.
    assert sources["50 mg"] == "ocr+ia"
    # « 4Oomg » donnerait 400 mg : l'IA n'est PAS confirmée.
    assert sources["4 mg"] == "ia"
    assert sources["10 ml"] == "ocr+ia"
    assert r["dosages_illisibles"] == ["4Oomg"]
    assert r["sources"] == {"nom": "ocr+ia", "lot": "ocr+ia", "peremption": "ocr+ia"}


def test_champs_manquants_et_desaccord():
    ocr = dict(OCR_ACTISOUFRE, lot=None, peremption="2026-11-01")
    ia = dict(IA_ACTISOUFRE, lot="PA 170", peremption="01/11/2027")
    r = combiner(ocr, ia)
    assert r["lot"] == "PA 170" and r["sources"]["lot"] == "ia"
    assert r["peremption"] == "2026-11-01"  # la valeur OCR est gardée
    assert r["sources"]["peremption"] == "desaccord"


def test_pas_de_relecture_si_ocr_complet(image):
    complet = dict(OCR_ACTISOUFRE, dosages_illisibles=[])
    assert not faut_il_relire(complet)
    client = FauxClient(IA_ACTISOUFRE)
    assert completer(complet, [image], client) is complet
    assert client.requetes == []
    assert faut_il_relire(OCR_ACTISOUFRE)
