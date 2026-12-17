# Format JSON échangé entre `vision_ocr` et `ia_integration` (version 1.1)

## Lecture (sortie de `python -m vision_ocr.pipeline`)

```json
{
  "version": "1.1",
  "images": ["data/actisoufre/4.jpg", "data/actisoufre/3.jpg"],
  "moteur": "easyocr",
  "nom": "Actisoufre",
  "dosage": null,
  "dosages": [{"valeur": "10 ml", "confiance": 0.91}],
  "dosages_illisibles": ["4Oomg", "50.COmg"],
  "lot": "PA 170",
  "peremption": "2026-11-01",
  "desaccords": [],
  "confiance": {"globale": 0.93, "nom": 0.98, "dosage": 0.0, "lot": 0.98, "peremption": 0.99},
  "texte_brut": "ACTISOUFRE\n..."
}
```

| Champ | Contenu |
|---|---|
| `version` | Version de ce format. À changer si un champ change de sens. |
| `images` | Chemins des photos, dans l'ordre de rotation. |
| `moteur` | Moteur OCR utilisé. |
| `nom` | Nom lu (ou celui de la liste `--noms` le plus proche), sinon `null`. |
| `dosage` | Dosage unique s'il est sûr, sinon `null`. Vaut `null` dès qu'il y a plusieurs principes actifs ou une quantité illisible. |
| `dosages` | **Toutes** les doses lisibles, sans doublon, avec leur confiance. |
| `dosages_illisibles` | Texte brut des quantités qui ressemblent à une dose mais ne se lisent pas. |
| `lot` | Numéro de lot, sinon `null`. |
| `peremption` | Format ISO : `AAAA-MM`, ou `AAAA-MM-JJ` quand le jour est imprimé. Une date `AAAA-MM` est valable jusqu'au dernier jour du mois. |
| `desaccords` | Valeurs incompatibles entre les photos, par exemple `[{"champ": "dosage", "valeurs": ["1000 mg", "500 mg"]}]`. Vide si tout concorde. Absent en version 1.0. |
| `confiance` | Confiance de 0 à 1 par champ. Un champ absent vaut 0. |
| `texte_brut` | Texte reconstitué, toutes vues fusionnées. `?` marque un désaccord entre vues. |

### Champs d'affichage (`analyser(..., details=True)`)

Ajoutés par le poste et l'interface, jamais utilisés pour décider :

| Champ | Contenu |
|---|---|
| `zones` | Une liste par photo : `{"texte", "confiance", "coins": [[x, y], ...]}`, en pixels de la photo d'origine. |
| `durees` | Secondes par étape : `pretraitement`, `ocr`, `extraction`, `verification`. |

### Champs ajoutés par l'IA de secours (`ia_integration/llm_secours.py`)

| Champ | Contenu |
|---|---|
| `sources` | Pour `nom`, `lot` et `peremption` : `ocr`, `ocr+ia` (confirmé), `ia` (IA seule) ou `desaccord`. |
| `dosages[].source` | Même chose pour chaque dose. |
| `texte_ia` | Transcription faite par l'IA. |

## Liste de préparation d'un patient

```json
{
  "patient_id": "P001",
  "medicaments": [
    {"nom": "Valium", "dosage": "10 mg/2 ml", "quantite": 1},
    {"nom": "Actisoufre", "dosage": "4 mg/50 mg par 10 ml", "quantite": 2}
  ]
}
```

Le dosage s'écrit comme dans la base publique des médicaments. Plusieurs principes
actifs : `4 mg/50 mg par 10 ml` ou `4 mg + 50 mg / 10 ml`.

## Décision (sortie de `python -m ia_integration.controle`)

```json
{
  "statut": "A_VERIFIER",
  "raisons": [{"code": "DOSAGE_NON_CONFIRME", "gravite": "A_VERIFIER", "message": "..."}],
  "medicament": {"cis": "66047164", "nom": "ACTISOUFRE", "dosage": "4 mg/50 mg par 10 ml",
                 "forme": "suspension buvable ou pour instillation", "score": 0.95},
  "candidats": ["... les 3 meilleurs, même format ..."],
  "ligne_prescription": {"nom": "Actisoufre", "dosage": "4 mg/50 mg par 10 ml", "quantite": 2},
  "controle_dosage": {"attendues": [], "trouvees": [], "manquantes": [], "inexpliquees": [], "illisibles": []},
  "patient_id": "P001",
  "lecture": "... la lecture ci-dessus ...",
  "boite": null,
  "source": "ocr",
  "date_controle": "2026-12-15",
  "horodatage": "2026-12-15T10:42:00+01:00"
}
```

`medicament` vaut `null` si le médicament n'est pas identifié. Si seul le nom est
sûr, `cis`, `dosage` et `forme` valent `null` (présentation indéterminée).

`boite` : la boîte saisie pour ce médicament (`nom`, `dosage`, `lot`, `peremption`,
`saisi_par`, `saisi_le`), ou `null`. Si le lot ou la péremption n'étaient pas lus sur l'unité, ils
sont repris de la boîte et `lecture.sources` vaut `boite` pour ces champs (`saisie` quand une
personne les a tapés dans l'onglet « À vérifier »). Dans le journal, la colonne `source` l'écrit :
« ocr ; d'après la boîte : lot, peremption (saisie par ... le ...) ».

### Codes de raison

| Code | Gravité | Signification |
|---|---|---|
| `ABSENT_LISTE` | NON_CONFORME | Médicament identifié, absent de la liste du patient. |
| `MAUVAIS_DOSAGE` | NON_CONFORME | Une autre dose est lue clairement par l'OCR. |
| `PERIME` | NON_CONFORME | Date de péremption dépassée. |
| `NON_IDENTIFIE` | A_VERIFIER | Nom absent du référentiel ou trop incertain. |
| `PRESENTATION_INDETERMINEE` | A_VERIFIER | Nom sûr, mais plusieurs présentations possibles. |
| `PRESENTATION_DIFFERENTE` | A_VERIFIER | Présentation identifiée différente de la ligne prescrite. |
| `DOSAGE_NON_CONFIRME` | A_VERIFIER | Une dose attendue n'est pas retrouvée. |
| `DOSAGE_AMBIGU` | A_VERIFIER | Doses attendues retrouvées, mais d'autres quantités sont lues. |
| `DOSAGE_NON_VERIFIABLE` | A_VERIFIER | Aucun dosage attendu connu. |
| `PEREMPTION_PROCHE` | A_VERIFIER | Péremption dans moins de 3 mois. |
| `PEREMPTION_ILLISIBLE` | A_VERIFIER | Date non lue. |
| `LOT_ILLISIBLE` | A_VERIFIER | Lot non lu : traçabilité impossible. |
| `BOITE_DIFFERENTE` | A_VERIFIER | Le lot ou la date lus sur l'unité ne sont pas ceux de la boîte saisie. |
| `DESACCORD_VUES` | A_VERIFIER | Deux photos du même médicament donnent un lot, une péremption ou une dose différents. |
| `CONFIANCE_FAIBLE` | A_VERIFIER | Champ lu avec une confiance inférieure à 0,5. |
| `UNITE_EN_TROP` | A_VERIFIER | Unité conforme, mais la ligne de la liste est déjà complète. |
| `DEJA_COMPTE` | A_VERIFIER | Les mêmes photos ont déjà servi dans cette préparation (interface). |
| `QUANTITE_INCONNUE` | A_VERIFIER | `quantite` absente de la liste, ou pas un entier d'au moins 1. |
| `PREPARATION_INDISPONIBLE` | A_VERIFIER | Compteur illisible ou impossible à enregistrer. |
| `TRACE_IMPOSSIBLE` | A_VERIFIER | Unité conforme, mais traçabilité non écrite (poste). |
| `LECTURE_IA_SEULE` | A_VERIFIER | Valeur lue seulement par l'IA de secours. |
| `DESACCORD_OCR_IA` | A_VERIFIER | L'OCR et l'IA de secours ne lisent pas la même chose. |

Une unité comptée (ou en trop) ajoute à la décision
`"compteur": {"nom": "Actisoufre", "valide": 1, "attendu": 2}`.

Après une décision humaine, le journal reçoit le statut `ACCEPTE_A_LA_MAIN` ou
`ECARTE_A_LA_MAIN`, et une première raison `DECISION_HUMAINE` (« décision opérateur », nom, motif, valeurs saisies,
statut d'origine).

## État d'une préparation (`data/preparations/<patient>.json`)

```json
{
  "version": "1.0",
  "patient_id": "P001",
  "debut": "2026-12-15T10:00:00+01:00",
  "maj": "2026-12-15T10:42:00+01:00",
  "lignes": [
    {"nom": "Actisoufre", "dosage": "4 mg/50 mg par 10 ml", "attendu": 2, "valide": 1, "a_la_main": 0, "en_trop": 0}
  ],
  "boites": [{"nom": "Actisoufre", "dosage": "4 mg/50 mg par 10 ml", "lot": "PA170",
              "peremption": "2027-05", "saisi_par": "Ingrid", "saisi_le": "2026-12-15T09:55:00+01:00"}],
  "empreintes": ["... empreintes SHA-256 des fichiers déjà utilisés (interface) ..."],
  "en_attente": [{"id": "3f2a...", "ligne": 0, "decision": "... la décision ci-dessus ..."}]
}
```

`attendu` vaut `null` si la quantité n'est pas connue. `en_attente[].ligne` est l'indice de
la ligne (à partir de 0), ou `null` si le médicament n'est pas rattaché à la liste. Ce fichier est géré par
`ia_integration/preparation.py` : ne pas le modifier à la main.

## Affichage en direct du poste (`data/poste/direct.json`)

```json
{"patient_id": "P001", "phase": "ATTENTE", "horodatage": "2026-12-15T10:42:00+01:00",
 "decision": "... dernière décision, ou null ..."}
```

`phase` vaut `ATTENTE`, `ANALYSE` ou `ARRET`. Ce fichier sert seulement à l'affichage : s'il
ne peut pas être écrit, la réponse du poste à la carte ne change pas.
