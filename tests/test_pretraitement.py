import cv2
import numpy as np
import pytest

from vision_ocr.generer_exemples import plaquette
from vision_ocr.pretraitement import (
    agrandir,
    charger,
    pretraiter,
    recadrer,
    reduire_reflets,
)


@pytest.mark.parametrize("angle", [0, 17, -30, 80])
def test_recadrage_et_redressement(angle):
    image = plaquette("ZENTAROL", "500 mg", "LOT A1", "EXP 05/2027", angle=angle)
    h, l = recadrer(image).shape[:2]
    # L'objet dessiné mesure 760 x 330, plus la marge.
    assert l == pytest.approx(806, abs=25)
    assert h == pytest.approx(376, abs=25)


def test_recadrage_avec_ombre_et_eclairage_inegal():
    """Objet jaune sur fond clair en dégradé, avec une ombre portée à côté."""
    image = np.full((800, 600, 3), 200, np.float32)
    image -= np.linspace(0, 60, 800)[:, None, None]
    image[200:600, 180:250] -= 50  # ombre
    image[200:600, 250:350] = (90, 190, 200)
    h, l = recadrer(image.astype(np.uint8)).shape[:2]
    assert l == pytest.approx(424, abs=25)
    assert h == pytest.approx(124, abs=25)


def test_recadrage_ignore_un_objet_coupe_par_le_bord():
    """Plaquette entière au centre, un autre objet coupé par le bord droit."""
    image = np.full((800, 1000, 3), 200, np.uint8)
    image[300:500, 350:650] = (60, 60, 160)
    image[0:800, 880:1000] = (40, 120, 40)
    h, l = recadrer(image).shape[:2]
    assert l == pytest.approx(318, abs=25)
    assert h == pytest.approx(218, abs=25)


def test_image_unie_inchangee():
    image = np.full((200, 300, 3), 128, np.uint8)
    assert recadrer(image).shape == image.shape


def test_agrandir():
    assert agrandir(np.zeros((100, 800, 3), np.uint8)).shape == (200, 1600, 3)
    assert agrandir(np.zeros((10, 100, 3), np.uint8)).shape == (40, 400, 3)


def test_reflet_comble_mais_texte_blanc_garde():
    image = np.full((400, 600, 3), 90, np.uint8)
    cv2.circle(image, (450, 200), 30, (255, 255, 255), -1)
    cv2.putText(image, "LOT", (50, 200), cv2.FONT_HERSHEY_SIMPLEX, 2,
                (255, 255, 255), 3)  # fmt: skip
    resultat = reduire_reflets(image)
    assert resultat[200, 450].max() < 150
    assert np.array_equal(resultat[:, :300], image[:, :300])


@pytest.mark.parametrize("binarisation", [False, True])
def test_pretraiter(binarisation):
    image = plaquette("ZENTAROL", "500 mg", "LOT A1", "EXP 05/2027")
    resultat = pretraiter(image, binarisation)
    assert resultat.ndim == 3 and resultat.dtype == np.uint8
    if binarisation:
        assert set(np.unique(resultat)) <= {0, 255}


def test_contraste_optionnel():
    image = plaquette("ZENTAROL", "500 mg", "LOT A1", "EXP 05/2027")
    sans, avec = pretraiter(image), pretraiter(image, contraste=True)
    assert sans.shape == avec.shape and not np.array_equal(sans, avec)


def test_fichiers_invalides(tmp_path):
    with pytest.raises(FileNotFoundError):
        charger(tmp_path / "absent.jpg")
    faux = tmp_path / "faux.jpg"
    faux.write_text("pas une image")
    with pytest.raises(ValueError):
        charger(faux)
