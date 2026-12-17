"""Les tests ne lisent ni n'écrivent les réglages et l'état réels de la machine."""

import pytest

from ia_integration import config
from poste import direct


@pytest.fixture(autouse=True)
def machine_isolee(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CHEMIN", tmp_path / "machine" / "config.json")
    monkeypatch.setattr(direct, "DOSSIER", tmp_path / "machine" / "poste")
