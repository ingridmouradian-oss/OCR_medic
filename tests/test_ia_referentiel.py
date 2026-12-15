import pytest

from ia_integration import referentiel as ref
from ia_integration.referentiel import (
    charger_bdpm,
    charger_csv,
    charger_referentiel,
    decouper_denomination,
)


@pytest.mark.parametrize(
    "denomination, nom, dosage",
    [
        ("VALIUM 10 mg/2 ml, solution injectable", "VALIUM", "10 mg/2 ml"),
        ("ACTISOUFRE 4 mg/50 mg par 10 ml, suspension buvable", "ACTISOUFRE",
         "4 mg/50 mg par 10 ml"),
        ("XANAX 0,25 mg, comprimé sécable", "XANAX", "0,25 mg"),  # virgule décimale
        ("CHLORURE DE SODIUM FRESENIUS 0,9 % , solution pour perfusion",
         "CHLORURE DE SODIUM FRESENIUS", "0,9 %"),
        ("SPASFON LYOC 80 mg, lyophilisat oral", "SPASFON LYOC", "80 mg"),
        ("VALIUM 1 POUR CENT, solution buvable en gouttes", "VALIUM", "1 POUR CENT"),
        ("SPASFON, solution injectable en ampoule", "SPASFON", None),
        ("LEVOTHYROX 50 microgrammes, comprimé sécable", "LEVOTHYROX", "50 microgrammes"),
    ],
)  # fmt: skip
def test_decouper_denomination(denomination, nom, dosage):
    assert decouper_denomination(denomination) == (nom, dosage)


def test_charger_bdpm(tmp_path):
    fichier = tmp_path / "CIS_bdpm.txt"
    fichier.write_bytes(
        "67959261\tVALIUM 10 mg/2 ml, solution injectable\tsolution injectable\t"
        "intramusculaire\tAutorisation active\r\n"
        "62998997\tSPASFON, solution injectable en ampoule\tsolution injectable\t"
        "intraveineuse\tAutorisation active\r\n".encode("latin-1")
    )
    valium, spasfon = charger_bdpm(fichier)
    assert (valium.cis, valium.nom, valium.dosage) == ("67959261", "VALIUM", "10 mg/2 ml")
    assert spasfon.dosage is None


def test_bdpm_mal_formee(tmp_path):
    fichier = tmp_path / "CIS_bdpm.txt"
    fichier.write_text("une seule colonne\n", encoding="latin-1")
    with pytest.raises(ValueError, match="ligne 1"):
        charger_bdpm(fichier)


def test_exemple_fourni():
    medicaments = charger_csv(ref.EXEMPLE)
    assert 30 <= len(medicaments) <= 50
    assert any(m.nom == "VALIUM" and m.dosage == "10 mg/2 ml" for m in medicaments)
    assert all(m.cis.isdigit() and len(m.cis) == 8 for m in medicaments)


def test_csv_sans_colonnes(tmp_path):
    fichier = tmp_path / "ref.csv"
    fichier.write_text("nom,dosage\nVALIUM,10 mg\n", encoding="utf-8")
    with pytest.raises(ValueError, match="colonnes absentes"):
        charger_csv(fichier)


def test_choix_de_la_source(tmp_path, monkeypatch):
    monkeypatch.setattr(ref, "BDPM", tmp_path / "absent.txt")
    assert len(charger_referentiel()) == len(charger_csv(ref.EXEMPLE))
    bdpm = tmp_path / "CIS_bdpm.txt"
    bdpm.write_bytes("1\tVALIUM 10 mg, comprimé\tcomprimé\n".encode("latin-1"))
    monkeypatch.setattr(ref, "BDPM", bdpm)
    assert [m.nom for m in charger_referentiel()] == ["VALIUM"]
    with pytest.raises(FileNotFoundError):
        charger_referentiel(tmp_path / "rien.csv")
