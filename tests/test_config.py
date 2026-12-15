"""Réglages : valeurs par défaut, enregistrement, seuils jamais assouplis."""

import pytest

from ia_integration import config
from ia_integration.verification import DELAI_PEREMPTION_MOIS, SEUIL_CONFIANCE


def test_defauts_identiques_a_la_verification():
    assert config.seuils(config.charger()) == {
        "seuil_confiance": SEUIL_CONFIANCE,
        "delai_peremption_mois": DELAI_PEREMPTION_MOIS,
    }


def test_enregistrer_puis_relire():
    config.enregistrer(port=" COM5 ", cameras=[0, 1], seuil_confiance=0.7)
    r = config.charger()
    assert (r["port"], r["cameras"], r["seuil_confiance"]) == ("COM5", [0, 1], 0.7)
    assert config.enregistrer(port="")["port"] is None


def test_un_seuil_ne_peut_pas_etre_assoupli():
    r = config.enregistrer(seuil_confiance=0.1, delai_peremption_mois=0)
    assert (r["seuil_confiance"], r["delai_peremption_mois"]) == (0.5, 3)


@pytest.mark.parametrize(
    "faux", [{"moteur": "x"}, {"cameras": []}, {"cameras": [0, 0]}, {"cameras": [-1]},
             {"code_expert": " "}, {"seuil_confiance": "haut"}],
)  # fmt: skip
def test_reglage_invalide(faux):
    with pytest.raises(config.ErreurConfig):
        config.enregistrer(**faux)


def test_fichier_illisible():
    config.CHEMIN.parent.mkdir(parents=True)
    config.CHEMIN.write_text("{", encoding="utf-8")
    with pytest.raises(config.ErreurConfig):
        config.charger()
