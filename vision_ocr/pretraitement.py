"""Prétraitement d'une photo avant l'OCR.

Ordre : recadrage et redressement, agrandissement, reflets, contraste (CLAHE, optionnel),
encre isolée sur les plaquettes en aluminium gaufré, puis binarisation si demandée. Les images sont au format BGR d'OpenCV.
"""

from pathlib import Path

import cv2
import numpy as np


def charger(chemin: str | Path) -> np.ndarray:
    # imdecode plutôt que imread : accepte les accents dans les chemins Windows.
    chemin = Path(chemin)
    if not chemin.is_file():
        raise FileNotFoundError(f"Image introuvable : {chemin}")
    image = cv2.imdecode(np.fromfile(chemin, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"Image illisible : {chemin}")
    return image


# Une ombre assombrit le fond sans trop changer sa teinte : la luminosité compte
# donc moins que la couleur pour distinguer l'objet.
POIDS_LUMINOSITE = 0.35


def _ecart_au_fond(lab: np.ndarray, b: int) -> np.ndarray:
    """Distance de chaque pixel au fond, estimé d'après le bord de l'image.

    Le fond est un dégradé (surface du 2e degré) et non une couleur unique, car
    l'éclairage est rarement uniforme.
    """
    h, l = lab.shape[:2]
    y, x = np.mgrid[0:h, 0:l].astype(np.float32)
    x, y = x / l - 0.5, y / h - 0.5
    base = np.stack([np.ones_like(x), x, y, x * y, x * x, y * y], axis=-1)
    bord = np.zeros((h, l), bool)
    bord[:b] = bord[-b:] = bord[:, :b] = bord[:, -b:] = True
    b_base, b_lab = base[bord], lab[bord]
    # L'objet peut toucher le bord : on part des pixels proches de la couleur
    # médiane, puis on réajuste en écartant ceux qui ne suivent pas le dégradé.
    residu = np.linalg.norm(b_lab - np.median(b_lab, axis=0), axis=1)
    for _ in range(3):
        garde = residu <= max(4.0, 3 * np.median(residu))
        coefficients, *_ = np.linalg.lstsq(b_base[garde], b_lab[garde], rcond=None)
        residu = np.linalg.norm(b_lab - b_base @ coefficients, axis=1)
    ecart = lab - base @ coefficients
    ecart[..., 0] *= POIDS_LUMINOSITE
    return np.linalg.norm(ecart, axis=2)


def recadrer(image: np.ndarray, marge: float = 0.03) -> np.ndarray:
    """Isole l'objet posé sur un fond uni et le redresse (grand côté horizontal).

    Renvoie l'image d'origine si aucun objet net n'est trouvé.
    """
    return _recadrer(image, marge)[0]


def _recadrer(image: np.ndarray, marge: float = 0.03) -> tuple[np.ndarray, np.ndarray]:
    """Image recadrée, et matrice 2x3 qui y envoie un point de la photo."""
    inchangee = image, np.eye(2, 3)
    h, l = image.shape[:2]
    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB).astype(np.float32)
    b = max(2, min(h, l) // 50)
    distance = _ecart_au_fond(lab, b)
    distance = cv2.GaussianBlur(np.clip(distance, 0, 255).astype(np.uint8), (5, 5), 0)
    seuil, masque = cv2.threshold(distance, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    if seuil < 4:  # pas de contraste entre l'objet et le fond
        return inchangee

    # Fermeture : relie les morceaux de l'objet (verre transparent, texte).
    t = max(3, min(h, l) // 25) | 1
    masque = cv2.morphologyEx(masque, cv2.MORPH_CLOSE, np.ones((t, t), np.uint8))
    contours, _ = cv2.findContours(masque, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return inchangee
    aire_max = max(cv2.contourArea(c) for c in contours)
    if aire_max < 0.02 * h * l:
        return inchangee
    # Un morceau qui touche le bord est un autre objet coupé par le cadre :
    # on l'écarte s'il reste un objet net entièrement visible.
    def touche_bord(c):
        x, y, w, hh = cv2.boundingRect(c)
        return x <= b or y <= b or x + w >= l - b or y + hh >= h - b

    entiers = [c for c in contours if not touche_bord(c)]
    if entiers and max(cv2.contourArea(c) for c in entiers) >= 0.02 * h * l:
        contours = entiers
        aire_max = max(cv2.contourArea(c) for c in contours)
    # Une étiquette de la couleur du fond peut couper l'objet en morceaux :
    # on garde tous ceux de taille notable.
    contour = np.vstack([c for c in contours if cv2.contourArea(c) > 0.05 * aire_max])

    (cx, cy), (lo, ha), angle = cv2.minAreaRect(contour)
    if lo < ha:
        lo, ha, angle = ha, lo, angle - 90
    # Ramène l'angle dans ]-90, 90] pour ne pas retourner l'objet sans raison.
    angle = (angle + 90) % 180 - 90

    m = 2 * marge * max(lo, ha)
    taille = (int(lo + m), int(ha + m))
    matrice = cv2.getRotationMatrix2D((cx, cy), angle, 1.0)
    matrice[0, 2] += taille[0] / 2 - cx
    matrice[1, 2] += taille[1] / 2 - cy
    fond = tuple(float(v) for v in np.median(image[:b].reshape(-1, 3), axis=0))
    return cv2.warpAffine(
        image, matrice, taille, flags=cv2.INTER_CUBIC, borderValue=fond
    ), matrice


def agrandir(
    image: np.ndarray, grand_cote: int = 1600, facteur_max: float = 4.0
) -> np.ndarray:
    """Amène le grand côté à `grand_cote` pixels (réduit aussi les très grandes)."""
    facteur = min(grand_cote / max(image.shape[:2]), facteur_max)
    interpolation = cv2.INTER_CUBIC if facteur > 1 else cv2.INTER_AREA
    return cv2.resize(image, None, fx=facteur, fy=facteur, interpolation=interpolation)


def reduire_reflets(image: np.ndarray) -> np.ndarray:
    """Comble les petites taches saturées (reflets).

    Seules les taches bien plus épaisses qu'un trait de lettre sont traitées,
    pour ne pas effacer un texte blanc. Le texte caché sous un reflet n'est pas
    retrouvé : il faut une autre vue ou un autre éclairage.
    """
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    sature = ((hsv[..., 2] > 245) & (hsv[..., 1] < 40)).astype(np.uint8)
    cote = max(5, min(image.shape[:2]) // 30)
    noyau = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (cote, cote))
    taches = cv2.morphologyEx(sature, cv2.MORPH_OPEN, noyau)
    part = taches.mean()
    # Au-delà de 10 %, c'est une surface blanche et non un reflet.
    if part == 0 or part > 0.10:
        return image
    taches = cv2.dilate(taches, np.ones((5, 5), np.uint8))
    return cv2.inpaint(image, taches, 5, cv2.INPAINT_TELEA)


def ameliorer_contraste(image: np.ndarray, limite: float = 2.0) -> np.ndarray:
    """CLAHE sur la luminosité seule, pour garder les couleurs."""
    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
    clahe = cv2.createCLAHE(clipLimit=limite, tileGridSize=(8, 8))
    lab[..., 0] = clahe.apply(lab[..., 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


def est_gaufree(image: np.ndarray) -> bool:
    """Plaquette en aluminium gaufré ? `image` : objet déjà recadré et agrandi.

    Peu allongée (une ampoule l'est), et du relief sur plus de la moitié de sa
    surface (du texte seul en couvre moins). Mesuré sur 10 photos : plaquettes,
    allongement 1,1 à 1,9 et relief 7 à 18 ; ampoules, 2,3 à 5 et 2 à 6.
    """
    h, l = image.shape[:2]
    if max(h, l) > 2.8 * min(h, l):
        return False
    centre = image[h // 6 : h - h // 6, l // 8 : l - l // 8]
    gris = cv2.cvtColor(centre, cv2.COLOR_BGR2GRAY).astype(np.float32)
    return float(np.median(np.abs(gris - cv2.GaussianBlur(gris, (0, 0), 6)))) > 4.5


def isoler_encre(image: np.ndarray, seuil: float = 0.6) -> np.ndarray:
    """Garde l'encre sombre et blanchit le reste, en niveaux de gris.

    Sur l'aluminium gaufré, les losanges assombrissent un peu le fond, l'encre
    beaucoup plus : tout ce qui dépasse `seuil` fois la clarté du fond voisin
    devient blanc. Le canal rouge rend aussi l'encre bleue presque noire et le
    bandeau rouge clair.
    """
    rouge = image[..., 2].astype(np.float32)
    h, l = rouge.shape
    petite = cv2.resize(rouge, (max(1, l // 4), max(1, h // 4)), interpolation=cv2.INTER_AREA)
    fond = cv2.morphologyEx(petite, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    fond = cv2.resize(cv2.blur(fond, (25, 25)), (l, h))
    part = rouge / np.maximum(fond, 1)
    encre = float(np.percentile(part, 1))
    if encre >= seuil:  # rien de nettement plus sombre que le fond
        return image
    part = np.clip((part - encre) / (seuil - encre), 0, 1) * 255
    return cv2.cvtColor(part.astype(np.uint8), cv2.COLOR_GRAY2BGR)


def binariser(image: np.ndarray) -> np.ndarray:
    """Noir et blanc par seuil local. À mesurer avant usage : peut dégrader l'OCR."""
    gris = cv2.medianBlur(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), 3)
    bloc = max(31, min(image.shape[:2]) // 12) | 1
    binaire = cv2.adaptiveThreshold(
        gris, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, bloc, 12
    )
    return cv2.cvtColor(binaire, cv2.COLOR_GRAY2BGR)


def pretraiter(
    image: np.ndarray, binarisation: bool = False, contraste: bool = False, encre: bool | None = None
) -> np.ndarray:
    """Recadre, agrandit, réduit les reflets ; CLAHE seulement si `contraste`.

    Le CLAHE est désactivé par défaut : il accentue aussi les textures, et rend
    illisible le texte imprimé sur l'aluminium gaufré des plaquettes.
    `encre` : isoler l'encre ; None = seulement sur l'aluminium gaufré.
    """
    return pretraiter_avec_matrice(image, binarisation, contraste, encre)[0]


def pretraiter_avec_matrice(
    image: np.ndarray, binarisation: bool = False, contraste: bool = False, encre: bool | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """Comme `pretraiter`, avec la matrice 2x3 photo -> image traitée. Elle sert à
    replacer sur la photo les zones de texte trouvées par l'OCR."""
    recadree, matrice = _recadrer(image)
    grande = agrandir(recadree)
    facteurs = np.array([[grande.shape[1] / recadree.shape[1]],
                         [grande.shape[0] / recadree.shape[0]]])  # fmt: skip
    image = reduire_reflets(grande)
    if contraste:
        image = ameliorer_contraste(image)
    if est_gaufree(image) if encre is None else encre:
        image = isoler_encre(image)
    return (binariser(image) if binarisation else image), matrice * facteurs
