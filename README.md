# OCR_medic

Vérification automatique d'un médicament unitaire (plaquette ou ampoule en verre)
à partir de photos prises sous plusieurs angles. Le système lit le nom, le dosage,
le numéro de lot et la date de péremption, pour vérifier que le médicament
correspond à la liste de préparation du patient.

Projet étudiant Imagine & Make 2026 (Centrale).

> **Prototype.** Il ne doit pas servir à valider seul un médicament destiné à un patient.

## État d'avancement

| Élément | État |
|---|---|
| Prétraitement des images | Fait, testé sur images synthétiques |
| OCR avec EasyOCR et Tesseract | Fait |
| OCR avec PaddleOCR (option) | Écrit, **pas encore validé** (modèles non téléchargés) |
| Fusion de plusieurs vues | Fait, testé sur images synthétiques |
| Extraction des champs | Fait |
| Pipeline et évaluation | Fait |
| Réglages et mesures sur de vraies photos | En cours (2 photos d'une même ampoule) |
| Comparaison avec la liste du patient | À faire |
| Pôles `ia_integration`, `optique`, `mecanique` | À faire |

## Installation

Il faut Python 3.10 ou plus récent. Sous Ubuntu ou WSL :

```bash
sudo apt install tesseract-ocr tesseract-ocr-fra
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Prévoir environ 1,5 Go. EasyOCR télécharge ses modèles à la première utilisation.
Sans Tesseract, EasyOCR fonctionne quand même.

Pour essayer PaddleOCR : `pip install -r requirements-paddle.txt`

## Utilisation

Lancer les commandes depuis la racine du dépôt, avec l'environnement activé.

### Lire un médicament

Toutes les images d'une commande doivent montrer **le même médicament**. Pour une
ampoule, les donner dans l'ordre de rotation.

```bash
python -m vision_ocr.pipeline data/exemples/ampoule_vue*.jpg --moteur tesseract
```

```json
{
  "nom": "SERAVINE",
  "dosage": "10 mg/ml",
  "lot": "4F8921",
  "peremption": "02/2028",
  "confiance": { "globale": 0.78, "nom": 0.56, "dosage": 0.9, "lot": 0.75, "peremption": 0.91 },
  "texte_brut": "SERAVINE 10 mg/ml\nLOT 4F8921\nEXP 02/2028"
}
```

(Confiances arrondies ici.)

| Option | Effet |
|---|---|
| `--moteur` | `easyocr` (par défaut), `tesseract` ou `paddleocr` |
| `--noms noms.txt` | Liste des noms possibles, un par ligne. **Conseillé** : sans elle, le nom est seulement déduit du texte |
| `--binariser` | Passe l'image en noir et blanc avant l'OCR |
| `--debug dossier/` | Enregistre les images prétraitées |

### Lire le résultat

- `null` signifie que la valeur est illisible, absente ou contradictoire. Il faut
  alors une vérification humaine.
- Dans `texte_brut`, `?` marque un caractère sur lequel les vues ne sont pas d'accord.
- La confiance vient du moteur OCR. **Une confiance élevée ne garantit pas une lecture juste.**

### Évaluer les moteurs

```bash
python -m vision_ocr.evaluer data/exemples/verite_terrain.csv --noms data/exemples/noms.txt
```

Format du CSV. Les vues d'un même médicament sont séparées par `;`, et les chemins
partent du dossier du CSV :

```csv
image,nom,dosage,lot,peremption
photo1.jpg,Zentarol,500 mg,A1234,05/2027
vue1.jpg;vue2.jpg;vue3.jpg,Seravine,10 mg/ml,4F8921,02/2028
```

Le tableau sépare les champs **manquants** (rien renvoyé) des champs **faux** (valeur
erronée). Les faux sont les plus dangereux : ce sont eux qu'il faut réduire en priorité.

### Lancer les tests

```bash
pytest
```

Ils durent quelques secondes et n'ont pas besoin des moteurs OCR.

## Résultats

Évaluation du 14/12/2026 sur 5 médicaments **fictifs, en images synthétiques**
(4 plaquettes et 1 ampoule en 3 vues), avec la liste de noms.

| Moteur | Nom | Dosage | Lot | Péremption | Champs faux |
|---|---|---|---|---|---|
| EasyOCR | 100 % | 80 % | 80 % | 100 % | 1 |
| Tesseract 4.1.1 | 100 % | 100 % | 100 % | 100 % | 0 |
| Tesseract 4.1.1, `--binariser` | 100 % | 60 % | 100 % | 80 % | 0 |

Ces images sont bien plus faciles que de vraies photos, et le code a été mis au point
avec elles. Ces chiffres montrent que la chaîne fonctionne. **Ils ne prédisent pas les
performances réelles** et ne suffisent pas pour choisir un moteur.

Le champ faux est un lot : EasyOCR a lu `238456` au lieu de `23B456`, avec une
confiance de 0,99.

### Premiers essais sur de vraies photos

Deux photos d'une même ampoule de Valium, lues séparément et sans liste de noms. C'est
trop peu pour calculer un taux de réussite.

| Champ (valeur réelle) | EasyOCR, photo 1 | EasyOCR, photo 2 | Tesseract, photos 1 et 2 |
|---|---|---|---|
| Nom (Valium, diazépam) | `VALIUMS` | `DIAZÉPAM` | faux (`SION`, `MLEN`) |
| Dosage (5 mg/ml) | `2 ml` (faux : c'est le volume) | `5 mg/ml` | `null` |
| Péremption (02/2027) | `02/2027` | `02/2027` | `02/2027` |
| Lot (coupé sur les photos) | `null` | `null` | `null` |

Sur ces photos, EasyOCR lit nettement mieux que Tesseract, à l'inverse des images
synthétiques.

## Fonctionnement

1. **`pretraitement.py`** : recadre l'objet, le redresse, l'agrandit, atténue les reflets
   et renforce le contraste.
2. **`ocr.py`** : lit le texte. Le pipeline essaie les quarts de tour si nécessaire.
3. **`multivues.py`** : recolle les fragments des différentes vues et fait voter les
   caractères selon leur confiance.
4. **`extraction.py`** : repère les champs par des règles.

## Limites connues

- Le recadrage suppose un fond uni, sans autre objet. Une ampoule incolore sur fond clair
  sera plus difficile à isoler.
- Un lot imprimé sans le mot « LOT » (par exemple juste après la date) n'est pas reconnu.
- Un texte caché par un reflet est perdu, sauf si une autre vue le montre.
- Les textes gravés ou en relief, fréquents pour le lot et la péremption, n'ont pas été testés.
- Si le début ou la fin d'un texte n'apparaît sur aucune vue, la valeur peut être
  tronquée (`250 mg` lu `50 mg`).
- Deux dosages différents sur un même médicament (deux principes actifs) donnent `null`,
  sauf s'ils sont écrits sous la forme `500 mg/30 mg`.
- EasyOCR est lent sans carte graphique : environ 3 à 8 s par orientation essayée.

## Structure des dossiers

```
vision_ocr/               Pôle vision : lecture du texte
  pretraitement.py        Préparation des images
  ocr.py                  Moteurs OCR interchangeables
  multivues.py            Fusion de plusieurs vues
  extraction.py           Nom, dosage, lot, péremption
  pipeline.py             Commande principale
  evaluer.py              Comparaison à la vérité terrain
  generer_exemples.py     Création des images synthétiques
ia_integration/           Pôle IA et intégration (à venir)
optique/                  Pôle optique (à venir)
mecanique/                Pôle mécanique (à venir)
data/                     Photos, ignorées par git sauf data/exemples/
docs/                     Documentation
tests/                    Tests automatiques
```
