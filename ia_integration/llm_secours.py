"""IA de secours (optionnelle, désactivée par défaut) : relecture des photos par
un modèle multimodal via l'API Anthropic.

- Elle ne sert que si la lecture OCR est incomplète ou peu sûre.
- Seules les images et le texte OCR sont envoyés : jamais l'identifiant du
  patient ni sa liste de préparation.
- Identifiants : variable d'environnement ANTHROPIC_API_KEY (ou un profil créé
  par « ant auth login »), jamais dans le code.
- Son résultat ne remplace pas l'OCR : une valeur lue SEULEMENT par l'IA mène
  au mieux à A_VERIFIER (voir verification.py).
- Le système fonctionne entièrement sans cette brique.
"""

import base64
import json

import cv2

from vision_ocr.extraction import normaliser_date, normaliser_dosage
from vision_ocr.pretraitement import charger

from .correspondance import normaliser_nom

MODELE = "claude-opus-5-5"
SEUIL_DECLENCHEMENT = 0.6  # confiance globale OCR sous laquelle on relit
COTE_MAX = 1568  # pixels : au-delà, l'image est réduite avant l'envoi

CONSIGNE = """Tu lis l'étiquette d'un médicament unitaire (plaquette ou ampoule) \
sur une ou plusieurs photos du même objet, prises sous différents angles.

Règles :
- Recopie uniquement ce qui est réellement imprimé et lisible sur les photos.
- N'utilise JAMAIS ta connaissance des médicaments pour compléter ou corriger : \
si une valeur n'est pas lisible, renvoie null.
- dosages : chaque quantité imprimée telle quelle (ex. « 4,00 mg », « 10 mg/2 ml », \
« 10 ml »).
- peremption : la date de péremption (EXP, PER) au format AAAA-MM, ou AAAA-MM-JJ \
si le jour est imprimé. Les dates françaises sont au format jour/mois/année.
- lot : le numéro de lot exactement comme imprimé.
- texte : transcription de tout le texte lisible, une ligne par ligne imprimée.

Un texte OCR approximatif est fourni pour aider ; il peut contenir des erreurs. \
Les photos font foi."""

_CHAINE_OU_NULL = {"anyOf": [{"type": "string"}, {"type": "null"}]}
SCHEMA = {
    "type": "object",
    "properties": {
        "nom": _CHAINE_OU_NULL,
        "dosages": {"type": "array", "items": {"type": "string"}},
        "lot": _CHAINE_OU_NULL,
        "peremption": _CHAINE_OU_NULL,
        "texte": {"type": "string"},
    },
    "required": ["nom", "dosages", "lot", "peremption", "texte"],
    "additionalProperties": False,
}


class ErreurIA(RuntimeError):
    """L'IA de secours n'a pas pu répondre (clé absente, réseau, refus...)."""


def faut_il_relire(lecture: dict, seuil: float = SEUIL_DECLENCHEMENT) -> bool:
    if (lecture.get("confiance") or {}).get("globale", 0.0) < seuil:
        return True
    if not lecture.get("lot") or not lecture.get("peremption"):
        return True
    return bool(lecture.get("dosages_illisibles")) or not lecture.get("dosages")


def _image_base64(chemin: str) -> str:
    image = charger(chemin)
    facteur = COTE_MAX / max(image.shape[:2])
    if facteur < 1:
        image = cv2.resize(image, None, fx=facteur, fy=facteur, interpolation=cv2.INTER_AREA)
    ok, jpeg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        raise ErreurIA(f"Impossible d'encoder l'image {chemin}")
    return base64.standard_b64encode(jpeg.tobytes()).decode("ascii")


def lire_avec_ia(images: list[str], texte_ocr: str = "", client=None) -> dict:
    """Envoie les photos au modèle et renvoie sa lecture brute (dict SCHEMA)."""
    import anthropic

    if not images:
        raise ErreurIA("Aucune image à envoyer à l'IA de secours")
    contenu = [
        {"type": "image",
         "source": {"type": "base64", "media_type": "image/jpeg",
                    "data": _image_base64(chemin)}}
        for chemin in images
    ]  # fmt: skip
    contenu.append({"type": "text",
                    "text": f"Texte OCR approximatif :\n{texte_ocr or '(aucun)'}"})  # fmt: skip
    try:
        client = client or anthropic.Anthropic()
        reponse = client.beta.messages.create(
            model=MODELE,
            max_tokens=16000,
            system=CONSIGNE,
            messages=[{"role": "user", "content": contenu}],
            output_config={
                "effort": "medium",
                "format": {"type": "json_schema", "schema": SCHEMA},
            },
            # En cas de refus par les filtres de sécurité, l'API relance la
            # requête sur un autre modèle au lieu d'échouer.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError as e:
        raise ErreurIA(
            "Identifiants Anthropic absents ou invalides : définir ANTHROPIC_API_KEY "
            "ou lancer « ant auth login »"
        ) from e
    except anthropic.RateLimitError as e:
        raise ErreurIA("Limite de requêtes Anthropic atteinte, réessayer plus tard") from e
    except anthropic.APIConnectionError as e:
        raise ErreurIA("API Anthropic injoignable (réseau)") from e
    except anthropic.APIStatusError as e:
        raise ErreurIA(f"Erreur de l'API Anthropic ({e.status_code}) : {e.message}") from e

    if reponse.stop_reason == "refusal":
        raise ErreurIA("L'IA de secours a refusé de répondre")
    texte = next((b.text for b in reponse.content if b.type == "text"), None)
    if texte is None:
        raise ErreurIA(f"Réponse de l'IA sans texte ({reponse.stop_reason})")
    try:
        return json.loads(texte)
    except json.JSONDecodeError as e:
        raise ErreurIA("Réponse de l'IA illisible (JSON invalide)") from e


def _normaliser_lot(lot: str | None) -> str:
    return "".join((lot or "").upper().split())


def _corriger_illisible(brut: str) -> str | None:
    """« 50.COmg » -> « 50 mg » : sert seulement à CONFIRMER une lecture de l'IA,
    jamais à produire une dose à elle seule."""
    return normaliser_dosage(brut.translate(str.maketrans("OoCQ", "0000")))


def combiner(ocr: dict, ia: dict) -> dict:
    """Fusionne la lecture OCR et celle de l'IA, en notant la source de chaque champ.

    sources[champ] : « ocr », « ocr+ia » (confirmé), « ia » (IA seule) ou
    « desaccord ». En cas de désaccord, la valeur OCR est gardée.
    """
    resultat = dict(ocr)
    sources = {}
    valeurs_ia = {
        "nom": ia.get("nom"),
        "lot": ia.get("lot"),
        "peremption": normaliser_date(ia["peremption"]) if ia.get("peremption") else None,
    }
    comparer = {"nom": normaliser_nom, "lot": _normaliser_lot, "peremption": str}
    for champ, v_ia in valeurs_ia.items():
        v_ocr = ocr.get(champ)
        if not v_ia:
            sources[champ] = "ocr"
        elif not v_ocr:
            resultat[champ], sources[champ] = v_ia, "ia"
        elif comparer[champ](v_ocr) == comparer[champ](v_ia):
            sources[champ] = "ocr+ia"
        else:
            sources[champ] = "desaccord"

    dosages = [dict(d, source=d.get("source", "ocr")) for d in ocr.get("dosages") or []]
    illisibles = list(ocr.get("dosages_illisibles") or [])
    for brut in ia.get("dosages") or []:
        valeur = normaliser_dosage(brut)
        if valeur is None:
            continue
        deja = next((d for d in dosages if d["valeur"] == valeur), None)
        if deja:
            deja["source"] = "ocr+ia"
            continue
        confirme = next((b for b in illisibles if _corriger_illisible(b) == valeur), None)
        if confirme:
            illisibles.remove(confirme)
            dosages.append({"valeur": valeur, "confiance": 0.9, "source": "ocr+ia"})
        else:
            dosages.append({"valeur": valeur, "confiance": 0.9, "source": "ia"})
    resultat["dosages"] = dosages
    resultat["dosages_illisibles"] = illisibles
    resultat["sources"] = sources
    resultat["texte_ia"] = ia.get("texte", "")
    return resultat


def completer(lecture: dict, images: list[str], client=None, forcer: bool = False) -> dict:
    """Relit avec l'IA si nécessaire ; sinon renvoie la lecture inchangée."""
    if not forcer and not faut_il_relire(lecture):
        return lecture
    ia = lire_avec_ia(images, lecture.get("texte_brut", ""), client)
    return combiner(lecture, ia)
