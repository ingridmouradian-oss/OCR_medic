# OCR_medic

Vérification automatique d'un médicament unitaire (plaquette ou ampoule en verre)
à partir de photos prises sous plusieurs angles. Le système lit le nom, le dosage,
le numéro de lot et la date de péremption, puis décide si le médicament correspond
à la liste de préparation du patient : **CONFORME**, **NON_CONFORME** ou **A_VERIFIER**.

Projet étudiant Imagine & Make 2026 (Centrale).

> **Prototype.** Il ne doit pas servir à valider seul un médicament destiné à un patient.

## État d'avancement

| Élément | État |
|---|---|
| `vision_ocr` : prétraitement, OCR (EasyOCR, Tesseract), fusion des vues, extraction | Fait |
| `vision_ocr` : OCR avec PaddleOCR (option) | Écrit, **pas encore validé** (modèles non téléchargés) |
| `ia_integration` : référentiel, identification, vérification, traçabilité | Fait |
| `ia_integration` : interface PharmaCheck (Streamlit), modes Pharmacien et Expert | Fait |
| Vue d'ensemble des bacs (un bac = un patient) | Fait |
| Affichage en direct du poste dans l'interface | Fait, testé avec le poste en simulation |
| `ia_integration` : IA de secours (API Anthropic) | **Non retenue pour le projet** ; code présent, désactivé par défaut |
| Réglages et mesures sur de vraies photos | En cours (6 médicaments, 10 photos) |
| Test de robustesse aux angles sur données ouvertes | Fait en petit (3 boîtes × 3 angles) ; à refaire sur de vraies photos |
| Suivi d'une préparation : compteur par ligne, unité en trop, bilan, reprise | Fait |
| Décision humaine sur les unités à vérifier (accepter, écarter), tracée | Fait |
| Lot et péremption saisis d'après la boîte, pour les unités découpées | Fait, testé sans OCR réel ; **pas encore essayé sur la machine** |
| Photos prises à la webcam depuis l'interface | Fait, testé avec une caméra simulée ; **pas encore avec la vraie webcam** |
| Poste de contrôle (`poste`) : carte série, caméras, boucle de tri | Fait, testé en simulation ; **pas encore essayé avec la carte et les caméras** |
| Programme d'exemple pour Arduino Mega + DYNAMIXEL Shield (`optique/poste_mega`) | Écrit et compilé, **pas essayé sur la carte** |
| Machine de tri (`machine`) : machine à états, erreurs, simulation | Fait, testé en simulation ; **pas encore avec les moteurs** |
| Programme Arduino du convoyeur (`optique/convoyeur_mega`) | Écrit et compilé, **pas essayé sur la carte** |
| Caméra OAK-D Lite (`machine/camera_oak.py`) | Écrit, **jamais essayé avec la caméra** |
| Deux faces sur la machine (`webcam.indices`) : un téléphone au-dessus, un sous le plexi | Écrit, testé avec de fausses caméras ; **pas encore avec deux téléphones** |
| Choix de la caméra de la machine | iPhone avec Iriun, en USB : image nette, nom et dosage lus sur une première plaquette ; **machine complète pas encore essayée** ([détails](docs/camera_oak.md)) |
| Réglage de la webcam (résolution, mise au point, exposition) | En cours : exposition trouvée, **netteté insuffisante pour lire** |
| Pôles `optique`, `mecanique` (montage) | À faire |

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

**Base publique des médicaments (conseillé).** Télécharger `CIS_bdpm.txt` depuis
[la base de données publique des médicaments](https://base-donnees-publique.medicaments.gouv.fr/telechargement)
et le placer dans `data/`. Sinon, le système utilise
`ia_integration/donnees/referentiel_exemple.csv` : 50 médicaments courants extraits
de cette base le 15/12/2026.

**IA de secours (optionnel).** Elle utilise l'API Anthropic, qui est payante. Il faut
un compte et l'une de ces deux connexions :
- `ant auth login` ;
- ou une clé dans la variable `ANTHROPIC_API_KEY`.

Ne jamais écrire la clé dans le code.

Pour essayer PaddleOCR : `pip install -r requirements-paddle.txt`

### Matériel : faire tourner le poste sous Windows

WSL ne voit pas directement les webcams ni les ports USB. Deux solutions :
- **usbipd-win** : il « prête » un périphérique USB à WSL. Cela marche bien pour la
  carte (port série `/dev/ttyACM0`). En revanche, le noyau WSL fourni par Microsoft n'a
  pas les pilotes des webcams : il faudrait recompiler le noyau.
- **Python directement sous Windows (choisi, le plus simple)** : Windows voit les
  webcams (OpenCV, via DirectShow) et le port série (`COM5`...) sans rien configurer.

Le code est le même sous Windows et sous WSL. On développe et on teste en simulation
sous WSL, et on lance le poste réel sous Windows. Dans PowerShell, avec Python 3.10 ou
plus récent installé depuis python.org :

```powershell
git clone <adresse du dépôt> C:\OCR_medic
cd C:\OCR_medic
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Copier aussi `data\CIS_bdpm.txt`. Le dépôt doit être cloné sur le disque Windows :
un environnement Python posé dans le dossier WSL (`\\wsl$\...`) serait très lent.
Le numéro du port de la carte se lit dans le Gestionnaire de périphériques, sous
« Ports (COM et LPT) ».

## Utilisation

Lancer les commandes depuis la racine du dépôt, avec l'environnement activé.

### Contrôler un médicament (interface)

```bash
streamlit run ia_integration/app.py
```

L'interface s'appelle **PharmaCheck**. Un **bac** contient les médicaments d'un patient.

1. **Tous les bacs** (page d'accueil) : avancement de chaque bac, unités à vérifier, état du
   poste de contrôle. « Ouvrir ce bac » affiche le détail.
2. **Un bac** : à gauche, une carte par médicament de la liste (« 2/3 », en vert quand la
   ligne est complète). À droite, le dernier contrôle en grand, puis les onglets
   « À vérifier », « Boîtes », « Bilan » et « Historique ». « Changer de patient » revient aux bacs.

L'interface relit le dernier contrôle écrit par le poste (`data/poste/direct.json`) et se
met à jour toute seule. Lancer le poste à part, sur la même machine et depuis le même
dossier (voir [Poste de contrôle](#poste-de-contrôle-carte-caméras-tri)). Pendant une
analyse, l'ancien résultat est masqué.

**Deux modes d'affichage**, avec l'interrupteur en haut à droite. Ils ne changent que ce
qui est montré, jamais la décision :

| Mode | Contenu |
|---|---|
| Pharmacien (par défaut) | Statut et raison en clair, photos, champs lus, décisions manuelles, bilan, historique simplifié du patient. Ni score, ni texte OCR, ni réglage |
| Expert (code) | En plus : zones de texte encadrées, confiances, texte OCR brut, 3 meilleurs candidats, temps par étape, réglages, historique complet et export CSV |

Le code du mode Expert est `1234` par défaut. Il évite une fausse manœuvre, ce n'est
**pas une protection** : il est écrit en clair dans `ia_integration/config_defaut.json`.
Pour le changer, créer `data/config.json` avec `{"code_expert": "..."}`.

**Réglages** (mode Expert), enregistrés dans `data/config.json` (non versionné) : moteur
OCR, seuils, caméras et port série. Le poste les prend en compte à son prochain démarrage ;
ses options en ligne de commande restent prioritaires. Les seuils ne peuvent être que
durcis : une confiance minimale sous 0,5 ou un délai de péremption sous 3 mois est refusé.

**Essais sans le poste.** Dans les Réglages, choisir la source « Fichiers » ou « Webcam du
navigateur », puis « Lancer le contrôle » dans l'onglet « Contrôle ». La webcam passe par le
navigateur, en 1920 × 1080 si elle le permet, même quand l'application tourne sous WSL.
Ouvrir l'application par `http://localhost:8501` : les navigateurs bloquent la caméra sur
une adresse réseau sans HTTPS.

Les listes de préparation sont des fichiers JSON dans `ia_integration/donnees/patients/`
(patients fictifs). Celles de vrais patients vont dans `data/patients/`, qui n'est pas
versionné.

Les couleurs sont regroupées dans `ia_integration/theme.py` et `.streamlit/config.toml`.

### Suivre une préparation

L'interface et le poste de contrôle comptent les unités validées pour chaque ligne de la
liste du patient (unités attendues / déjà validées) :
- une unité CONFORME ajoute 1 à sa ligne ;
- si la ligne est déjà complète, l'unité devient A_VERIFIER, avec la raison
  `UNITE_EN_TROP` ;
- le bilan donne les lignes complètes, les lignes incomplètes (avec ce qui manque) et les
  unités en trop. Il est dans l'onglet « Bilan » et s'affiche à l'arrêt du poste.

L'état est enregistré dans `data/preparations/<patient>.json` (non versionné) après chaque
unité. Au redémarrage, la préparation reprend où elle en était. Pour repartir de zéro :
bouton « Nouvelle préparation » de l'onglet « Bilan », ou option `--nouvelle-preparation`
du poste. L'ancien état est gardé dans `data/preparations/archives/`.

En cas de doute, l'unité n'est pas comptée et part à vérifier : quantité absente de la
liste, état illisible, écriture ou traçabilité impossible. Si la liste du patient change
en cours de route, il faut commencer une nouvelle préparation. Dans l'interface, les mêmes
photos ne comptent qu'une fois, même après un second clic.

**Unités à vérifier.** Les unités A_VERIFIER et NON_CONFORME, venues de l'interface ou du
poste, vont dans une file d'attente et ne bloquent pas la suite. Dans l'onglet
« À vérifier », une personne reprend l'unité, la compare à sa photo, puis :
- **la valide manuellement** : elle confirme le médicament de la liste, corrige au besoin le lot et la
  péremption, et l'unité est comptée (« dont manuel » dans le bilan) ;
- ou **la rejette** : l'unité n'est pas comptée.

Le nom de la personne et le motif sont obligatoires. La décision ajoute une ligne au
journal (`ACCEPTE_A_LA_MAIN` ou `ECARTE_A_LA_MAIN`), avec la mention « décision opérateur » ; la ligne du contrôle d'origine n'est
pas modifiée. Une unité NON_CONFORME, périmée ou en trop ne peut pas être acceptée. Tant
qu'une unité attend, la préparation n'est pas complète.

**Lot et péremption de la boîte.** Une unité découpée n'a souvent ni lot ni date. Avant de
charger la machine, ouvrir l'onglet « Boîtes » et recopier, pour chaque médicament, le lot et la
péremption de la boîte, avec son nom. L'interface, le poste et la machine s'en servent ainsi :
- la boîte ne remplit que ce qui n'a **pas été lu** sur l'unité ; l'écran et le journal indiquent
  alors « d'après la boîte », et par qui elle a été saisie ;
- le nom et le dosage doivent toujours être lus sur l'unité, sinon la boîte n'est pas utilisée ;
- si le lot ou la date lus contredisent la boîte, l'unité est A_VERIFIER (`BOITE_DIFFERENTE`) ;
- une boîte périmée est refusée à la saisie ; une péremption proche donne toujours A_VERIFIER.

**Limite :** le système ne peut pas voir qu'une unité sans lot vient d'une autre boîte. Ne charger
qu'une boîte à la fois par médicament, et n'en changer que lorsque toutes les unités de
l'ancienne sont contrôlées. Une nouvelle préparation efface les boîtes : avec l'option
`--nouvelle-preparation`, les saisir après le démarrage du programme.

La commande `ia_integration.controle` contrôle une unité sans la compter, et sans les boîtes.

### Poste de contrôle (carte, caméras, tri)

Le poste tourne en boucle :
1. il attend `OBJET` de la carte Arduino ;
2. il prend une image par caméra, rangée dans `data/captures/<horodatage>/` ;
3. il lit les images, vérifie le médicament contre la liste du patient, met à jour le
   compteur de la ligne et écrit la traçabilité ;
4. il répond `C` seulement si le médicament est CONFORME, sinon `V`.

La carte bascule alors la plaque et renvoie `PRET`. Le protocole est décrit dans
[docs/protocole_serie.md](docs/protocole_serie.md).

```bash
# Poste réel (sous Windows) : carte sur COM5, caméra du dessus 0, du dessous 1
python -m poste --patient ia_integration/donnees/patients/P003.json --port COM5 --cameras 0 1

# Simulation complète : Entrée = objet, images prises dans un dossier
python -m poste --patient ia_integration/donnees/patients/P003.json --simulation-carte --images data/photos
```

| Option | Effet |
|---|---|
| `--port`, `--vitesse` | Port série de la carte (`COM5`, `/dev/ttyACM0`), débit (115200) |
| `--cameras 0 1` | Indices OpenCV des caméras, une image par caméra |
| `--largeur`, `--hauteur` | Résolution demandée (1920 × 1080) |
| `--mise-au-point` | 0 (loin) à 255 (près) ; automatique par défaut |
| `--exposition` | Sous Windows : `-6` = 1/64 s, plus petit = plus sombre ; automatique par défaut |
| `--stabilisation` | Attente avant la prise de vue (0,5 s) |
| `--simulation-carte` | Sans carte : la touche Entrée remplace `OBJET` |
| `--images dossier/` | Sans caméra : un sous-dossier par objet (ou une image par objet) |
| `--delai-analyse` | Au-delà, réponse `V` (90 s) |
| `--delai-pret` | Attente maximale de `PRET` (30 s) |
| `--cycles N` | S'arrêter après N objets |
| `--nouvelle-preparation` | Remet les compteurs à zéro au lieu de reprendre la préparation |
| `--direct dossier/` | Dossier relu par l'interface pour l'affichage en direct (`data/poste/`) |
| `--preparations dossier/` | Dossier des préparations en cours (`data/preparations/`) |

**Sécurité.**
- La réponse est `V` dans tous les cas autres que CONFORME : NON_CONFORME,
  A_VERIFIER, erreur de caméra ou de lecture, délai dépassé.
- La traçabilité est écrite avant la réponse. Si elle ne peut pas l'être, la réponse
  est `V`.
- EasyOCR est chargé une seule fois, au démarrage.
- **Deux caméras :** si le dessus et le dessous se contredisent (lot, péremption ou
  dose), la réponse est `V`, même si une des deux faces est moins bien lue. Vérifié
  avec des textes simulés, pas encore avec deux vraies caméras.

#### Régler la webcam

À faire sous Windows, avec un médicament posé au centre du champ :

```powershell
python -m poste.tester_camera --lister                                  # caméras et résolution
python -m poste.tester_camera --camera 1                                # capture de test
python -m poste.tester_camera --camera 1 --balayer mise-au-point        # cherche la plus nette
python -m poste.tester_camera --camera 1 --mise-au-point 45 --balayer exposition
```

Les images vont dans `data/captures/test_camera/`. L'outil affiche leur netteté, leur
luminosité et la part de pixels brûlés (reflets). Donner ensuite les valeurs retenues
au poste avec `--mise-au-point` et `--exposition`.

**Réglages de la webcam du projet (provisoires, 15/12/2026).** « USB Camera »
(VID 32E6, PID 9221), indice 1 sur le PC de test, éclairage de la pièce :

| Réglage | Constat | Valeur |
|---|---|---|
| Résolution | 1920 × 1080 obtenu ; pas nettement plus de détails qu'en 1280 × 720 | 1920 × 1080 |
| Mise au point | **Non réglable par logiciel** | À faire à la main : distance, ou bague de l'objectif s'il y en a une |
| Exposition | -3 : étiquette brûlée ; -4 et -5 : claires ; -7 et -8 : trop sombres | Automatique, ou `--exposition -5` |

Premier essai de lecture : une seringue de Lovenox 40 mg dans son emballage, à -5. Ni le
dosage, ni le lot, ni la péremption ne sont lus, et le nom est lu « LOVENG ». La
seringue était trop petite et floue dans l'image. Pour le pôle optique, les points à
régler sont donc la distance et la netteté, puis les reflets du plastique.

#### Carte Arduino

Le programme d'exemple [optique/poste_mega/poste_mega.ino](optique/poste_mega/poste_mega.ino)
(tapis, barrière infrarouge, bascule avec rampe douce) vise une Arduino Mega 2560 avec
le DYNAMIXEL Shield :
- **Liaison avec le PC :** le shield occupe le port série de l'USB. Il faut un
  adaptateur USB-série (compatible 5 V) sur les broches 18 et 19.
- **Alimentation :** 5 V sur le bornier du shield, **cavalier VIN retiré**. Les XL330
  ne supportent pas plus de 6 V.
- **À adapter en tête du fichier :** Dynamixel 1 (tapis lent), 2 (tapis rapide) et 3
  (bascule), barrière sur la broche 3 (la 2 est prise par le shield), angles.

### Machine de tri (convoyeur et OAK-D Lite)

Cycle : tapis en marche, objet passé devant le capteur, porte fermée et tapis arrêté, photo, lecture et
vérification, plaque inclinée à gauche ou à droite, retour à plat, reprise. C'est un
programme séparé du poste décrit plus haut, avec la même lecture et le même suivi.

- **À gauche :** CONFORME et **A_VERIFIER**. PharmaCheck liste les unités à vérifier ; le
  bac ne doit pas sortir tant qu'il en reste.
- **À droite :** NON_CONFORME.

```bash
python -m machine --simulation                     # sans matériel, instantané
python -m machine --simulation --scenario tous     # 15 scénarios : pannes et reprises
python -m machine --simulation --temps-reel        # à la vitesse réelle
```

Sur le PC relié au matériel (`pip install -r requirements.txt -r requirements-machine.txt`) :

```powershell
python -m machine.camera_oak --distance            # netteté en direct, pour régler la hauteur
python -m machine.camera_oak                       # une photo
python -m machine --port COM5 --camera simulee     # moteurs seuls
python -m machine --port COM5 --patient ia_integration/donnees/patients/P003.json
python -m machine --port COM5 --camera webcam --patient ia_integration/donnees/patients/P003.json
```

Pendant la marche, taper puis Entrée : `r` reprendre (plaque vidée), `u` arrêt d'urgence, `q` quitter.
Tous les délais, angles et vitesses sont dans [machine/config.yaml](machine/config.yaml) ;
`--config autre.yaml` n'en remplace que quelques-uns. Le journal va dans
`data/machine/journal.log`.

- [docs/protocole_convoyeur.md](docs/protocole_convoyeur.md) : états, messages, erreurs,
  câblage, capteur, mise en route.
- [docs/camera_oak.md](docs/camera_oak.md) : choix de la caméra, réglages et déclenchement.

### Lire seulement le texte (`vision_ocr`)

```bash
python -m vision_ocr.pipeline data/exemples/ampoule_vue*.jpg --moteur tesseract
```

Toutes les images d'une commande doivent montrer **le même médicament**. Pour une
ampoule, les donner dans l'ordre de rotation. Le format du JSON produit est décrit
dans [docs/format_json.md](docs/format_json.md).

| Option | Effet |
|---|---|
| `--moteur` | `easyocr` (par défaut), `tesseract` ou `paddleocr` |
| `--noms noms.txt` | Liste des noms possibles, un par ligne |
| `--binariser` | Passe l'image en noir et blanc avant l'OCR |
| `--contraste` | Renforce le contraste (CLAHE). Désactivé par défaut : il brouille le texte des plaquettes |
| `--debug dossier/` | Enregistre les images prétraitées |

### Évaluer

Lecture seule (par moteur OCR) :

```bash
python -m vision_ocr.evaluer data/exemples/verite_terrain.csv --noms data/exemples/noms.txt
```

Chaîne complète (identification et statut) :

```bash
python -m ia_integration.evaluer data/verite_ia.csv --date 2026-12-15
```

Le CSV de `ia_integration.evaluer` contient les colonnes suivantes :
- `image` (vues séparées par `;`) ou `lecture` (JSON déjà produit) ;
- `patient`, `nom`, `dosage`, `lot`, `peremption`, `statut`.

Les chemins partent du dossier du CSV. L'option `--date` fixe le jour du contrôle, pour
que les résultats ne changent pas avec le temps.

Les deux scripts séparent les champs **manquants** (rien trouvé) des champs **faux**
(valeur erronée). Les faux sont les plus dangereux : ce sont eux qu'il faut réduire
en priorité.

### Lancer les tests

```bash
pytest
```

497 tests, en quelques secondes. Ils n'appellent ni les moteurs OCR, ni l'API Anthropic, ni la carte ou les caméras
(faux port série).

## Comment la décision est prise

1. **Lecture** (`vision_ocr`) : texte de toutes les vues fusionné, puis champs extraits
   par des règles. Toutes les doses lisibles sont listées, et les quantités illisibles
   sont signalées.
2. **Identification** (`correspondance.py`) : le médicament le plus proche dans le
   référentiel, selon le nom (rapidfuzz), le dosage et la forme. Le système répond
   « non identifié » si le nom est trop éloigné ou hésite entre deux noms, et
   « présentation indéterminée » s'il hésite entre un comprimé et une ampoule du
   même nom.
3. **Vérification** (`verification.py`) :
   - Les doses attendues, tirées de la liste du patient, doivent être retrouvées
     **exactement** dans la lecture, unités converties : « 10 mg/2 ml » = « 5 mg/ml ».
   - Aucune ressemblance approximative n'est acceptée sur les nombres : sinon,
     « 50 mg » serait trouvé dans « 250 mg ».

| Statut | Quand |
|---|---|
| NON_CONFORME | Raison certaine : absent de la liste, autre dose lue clairement par l'OCR, périmé |
| A_VERIFIER | Doute : non identifié, dose non retrouvée ou illisible, lot ou date ni lus ni saisis d'après la boîte, péremption à moins de 3 mois, confiance faible, unité différente de la boîte saisie, unité en trop, valeur lue seulement par l'IA de secours |
| CONFORME | Aucune des raisons ci-dessus |

La liste complète des codes de raison est dans [docs/format_json.md](docs/format_json.md).

**IA de secours** (`llm_secours.py`, désactivée par défaut) :
- **Rôle :** quand l'OCR est incomplet, le modèle `claude-opus-5-5` relit les photos.
- **Données envoyées :** seulement les images et le texte OCR, jamais le patient ni sa
  liste.
- **Consigne :** ne recopier que ce qui est imprimé, sans compléter avec ses
  connaissances.
- **Poids de son avis :** sa lecture ne vaut que si l'OCR la confirme. Une valeur lue
  par l'IA seule donne au mieux A_VERIFIER et ne suffit jamais pour NON_CONFORME.
- **Coût :** chaque appel est facturé par Anthropic.

## Résultats

### Chaîne complète sur de vraies photos

Évaluation du 15/12/2026 avec `data/verite_ia.csv` (non versionné) :
- Valium : 2 photos, chacune lue par EasyOCR puis par Tesseract.
- Actisoufre : 4 vues fusionnées, lues par les deux moteurs.

Cela fait 6 lectures, sans IA de secours.

| Référentiel | Nom | Dosage | Lot | Péremption | Statut | Valeurs fausses |
|---|---|---|---|---|---|---|
| Exemple (50 médicaments) | 4/6 | 3/6 | 6/6 | 6/6 | 6/6 | **0** |
| Base publique complète (15 884) | 4/6 | 2/6 | 6/6 | 6/6 | 6/6 | **0** |

- **Noms manquants :** ce sont les deux lectures de Tesseract, illisibles. Le système
  répond « non identifié » au lieu de deviner.
- **Dosages manquants :** ce sont des présentations indéterminées (plusieurs dosages
  possibles pour le même nom, dose illisible).
- **Actisoufre :** l'ampoule est réellement périmée (EXP 01/11/26), et elle est
  détectée comme telle.
- **Valium :** il ressort A_VERIFIER, car son lot n'est pas visible sur les photos et
  sa péremption (02/2027) tombe dans moins de 3 mois.

6 lectures, c'est trop peu pour mesurer une performance : ces chiffres montrent que la
chaîne fonctionne.

### Plaquettes et réglage du contraste

Le 15/12/2026, trois photos uniques de plaquettes métalliques ont été ajoutées, avec
la liste fictive `P003` :
- Clarithromycine Arrow LM 500 mg ;
- Rosuvastatine Sandoz 5 mg (périmée 09/2025) ;
- Rosuvastatine Sandoz 10 mg (périmée 10/2023).

Au départ, aucune n'était lue correctement. Les causes trouvées :
1. **Le CLAHE** (renforcement de contraste) accentue le motif en losanges de
   l'aluminium et brouille le texte : « Rosucssono » au lieu de « Rosuvastatine ».
2. **Un second objet** coupé par le bord du cadre agrandissait le recadrage : la
   plaquette restait petite et n'était pas redressée.
3. **Le nom est coupé sur deux lignes** (« Rosuvastatine » / « Sandoz 5 mg ») et le
   rapprochement ne cherchait le nom que dans une ligne.

L'orientation n'était pas en cause : les photos redressées étaient à l'endroit.

Corrections :
- le CLAHE est désactivé par défaut (option `--contraste` pour le remettre) ;
- un objet qui touche le bord de la photo est écarté s'il y a un objet entier au
  milieu ;
- deux lignes consécutives sont aussi lues comme une seule ;
- deux génériques qui ne diffèrent que par le laboratoire (« ROSUVASTATINE SANDOZ » /
  « ROSUVASTATINE EG ») sont départagés sur ce mot, s'il est nettement lu.

**Avec ou sans CLAHE, sur les 6 médicaments** (EasyOCR, base publique complète) :

| Réglage | Nom | Dosage | Lot | Péremption | Statut | Valeurs fausses |
|---|---|---|---|---|---|---|
| Avec CLAHE | 3/6 | 2/6 | 4/6 | 4/6 | 4/6 | **0** |
| Sans CLAHE (par défaut) | 2/6 | 2/6 | 4/6 | 5/6 | **5/6** | **0** |

- **Plaquettes, sans CLAHE :** la péremption de la Rosuvastatine 5 mg est lue
  (`EXP: 092025`), et le statut devient NON_CONFORME, comme attendu.
- **Ce que l'on perd :** le nom du Valium sur `ampoule_1` n'est plus trouvé. Le
  statut reste juste (A_VERIFIER).
- **Noms des plaquettes toujours non identifiés :** le système hésite entre
  ROSUVASTATINE SANDOZ et SUN (« Sandoz » lu « SandoreS », et « sur » ressemble à
  « SUN »). Le mot « Clarithromycine » est illisible. Le système refuse de deviner,
  ce qui est le comportement voulu.

Il faut de meilleures photos de plaquettes : éclairage rasant (pôle optique) et
plusieurs vues fusionnées.

### Encre isolée sur l'aluminium gaufré

Le 17/12/2026, une photo nette prise avec un iPhone restait illisible pour EasyOCR :
« Cacrcithrosgcine » au lieu de « Clarithromycine ». La cause était le relief en losanges,
pas la caméra.

**Correction :** l'encre est bien plus sombre que les losanges. `isoler_encre` garde l'encre
et blanchit le reste. Ce traitement ne s'applique qu'aux plaquettes (objet peu allongé, avec
du relief sur toute sa surface), car il fait perdre le lot et la date de l'Actisoufre.

`data/verite_images.csv`, 6 médicaments, base publique complète, date du 15/12/2026 :

| Réglage | Nom | Dosage | Lot | Péremption | Statut | Valeurs fausses | Temps moyen |
|---|---|---|---|---|---|---|---|
| Avant (15/12) | 2/6 | 2/6 | 5/6 | 5/6 | 5/6 | **0** | 35,9 s |
| Encre isolée partout | 6/6 | 4/6 | 4/6 | 4/6 | 5/6 | **0** | 34,1 s |
| **Encre isolée sur l'aluminium (par défaut)** | 5/6 | 4/6 | 5/6 | 5/6 | **6/6** | **0** | 22,6 s |

- **Erreur corrigée :** la Rosuvastatine 10 mg était lue « 80 mg ».
- **Prudence :** le réglage a été choisi sur ces mêmes photos. Il faut le confirmer sur
  d'autres plaquettes. Les temps varient aussi d'un lancement à l'autre.
- **Photo de l'iPhone (Clarithromycine 500 mg) :** nom et dosage lus, en 9 s. Statut
  A_VERIFIER : ni lot ni date sur cette face, et deux présentations possibles.
- Comparer les réglages : `python -m ia_integration.evaluer data/verite_images.csv --encre non`.

### Lots et dates mal étiquetés

Le 15/12/2026, les règles de lecture du lot et de la péremption ont été complétées à
partir de textes réellement lus par l'OCR :
- **Étiquettes abîmées :** `OT;`, `fOT:`, `1OT`, `L0T` valent « LOT » ; `EX8`, `EXR`, `ÈXP`
  valent « EXP ».
- **Date collée :** `092025` est lu 09/2025, seulement après une étiquette de péremption.
  Sans étiquette, six chiffres peuvent être un code : ils sont maintenant ignorés.
- **Lot sans le mot LOT :** `02 2027 F30123` donne le lot F30123, avec une confiance
  réduite. Il doit suivre la date de péremption sur la même ligne, terminer la ligne et
  mélanger lettres et chiffres (au moins 5 caractères). `02 2027 R` (lot coupé sur la
  photo du Valium) ne donne rien.

Évaluation sur `data/verite_images.csv` (6 médicaments, EasyOCR, base publique complète) :

| Version | Nom | Dosage | Lot | Péremption | Statut | Valeurs fausses |
|---|---|---|---|---|---|---|
| Avant | 2/6 | 2/6 | 4/6 | 5/6 | 5/6 | **0** |
| Après | 2/6 | 2/6 | **5/6** | 5/6 | 5/6 | **0** |

Le lot gagné est celui de la Rosuvastatine 5 mg (NM2573, lu `fOT: NM2573`). Il manque
encore la Rosuvastatine 10 mg : `LoT +86846` et `6XP810 2023` sont trop abîmés pour être
lus sans deviner. Aucune des 6 photos ne montre un lot complet sans étiquette : ce cas
n'est vérifié que par des tests sur du texte. Le lot et la péremption absents de
l'emballage comptent comme réussis quand le système ne renvoie rien.

### Robustesse aux angles (données ouvertes)

Test du 15/12/2026 sur 3 boîtes du jeu ouvert
[Italian OTC medicines](https://huggingface.co/datasets/mennox/Italian-OTC-medicines)
(licence Apache 2.0). Chaque boîte est posée sur un fond gris en dégradé, puis tournée de
0°, 40° et 200°. Le nom est cherché dans la liste des 725 noms du jeu (EasyOCR).

| Boîte | 0° | 40° | 200° |
|---|---|---|---|
| SPIDIDOL | ok | ok | ok |
| HYALISTIL | ok | ok | ok |
| ASPIRINA C | lu « ASPIRINA » | lu « ASPIRINA » | lu « ASPIRINA » |

Le résultat ne dépend pas de l'angle : le recadrage et le redressement fonctionnent.
Ces images sont des maquettes nettes, pas des photos : le test mesure la robustesse
aux angles, pas la qualité de lecture. Durée : environ 1 min 30 par image avant
l'accélération, environ 30 s après.

**ASPIRINA C.** L'erreur est la même à tous les angles. Le « C » n'est pas une lettre
retenue pour chercher le nom (mot trop court), et « ASPIRINA », nom plus court de la
liste, gagnait. Désormais, un nom plus long de la liste est préféré si tous ses mots
sont lus à la suite dans une même ligne. Un mot court (« C », « LP ») doit être lu
exactement : « ASPIRINA 500 » ne devient pas « ASPIRINA C ». Sur l'image d'origine,
EasyOCR lit « ASPIRINA C » et le bon nom est trouvé. Sur l'image posée sur fond gris,
il lit « ASPIRINA @ » : le « C » est illisible et le nom court reste choisi. C'est une
erreur de lecture, pas de règle.

Pour le refaire (une fois les images téléchargées dans `data/ouvert/italian_otc/`) :

```bash
python -m vision_ocr.tester_angles --boites 3 --angles 0 40 200
```

### Vitesse

Mesure du 15/12/2026 sur `data/verite_images.csv` (6 médicaments, EasyOCR sur CPU,
chargement du moteur exclu) :

| Version | Temps moyen par médicament | Plus long | Statut juste | Valeurs fausses |
|---|---|---|---|---|
| Avant | 48,0 s | 74,4 s (plaquette) | 5/6 | 0 |
| Après | **19,3 s** | 27,8 s (plaquette) | 5/6 | 0 |

Lors de l'évaluation suivante, le même jour, la moyenne était de 35,9 s (maximum 60,4 s)
sans changement dans la partie OCR. Le temps varie donc beaucoup d'un lancement à l'autre ;
la cause n'a pas été cherchée. Le délai de 90 s du poste n'est pas dépassé.

Les résultats sont identiques, champ par champ. Ce qui a changé :
- **L'orientation est cherchée sur une image réduite** (800 px de grand côté), puis
  l'image est lue une seule fois en pleine taille (1600 px). Avant, chaque quart de
  tour était lu en pleine taille, jusqu'à 4 fois.
- **Arrêt dès qu'une orientation est nette** (score de qualité ≥ 30). Si aucune ne
  l'est assez (< 10), on revient à l'ancienne méthode, en pleine taille.
- **Chaque moteur OCR n'est chargé qu'une fois par processus.**

Ce qui a été essayé et écarté :
- **Ne tester que 0° et 180°** : la bonne lecture est à 90° ou 270° pour 4
  médicaments sur 6 (texte perpendiculaire à l'axe des ampoules, plaquettes presque
  carrées).
- **Lire en moins de 1600 px** : à 1200 px, la péremption de la Rosuvastatine 5 mg
  n'est plus lue.

### Lecture seule (`vision_ocr`)

**Images synthétiques** (14/12/2026, 5 médicaments fictifs, avec la liste de noms) :

| Moteur | Nom | Dosage | Lot | Péremption | Champs faux |
|---|---|---|---|---|---|
| EasyOCR | 100 % | 80 % | 80 % | 100 % | 1 |
| Tesseract 4.1.1 | 100 % | 100 % | 100 % | 100 % | 0 |
| Tesseract 4.1.1, `--binariser` | 100 % | 60 % | 100 % | 80 % | 0 |

Le champ faux est un lot : EasyOCR a lu `238456` au lieu de `23B456`, avec une
confiance de 0,99. Ces images sont bien plus faciles que de vraies photos.

**Vraies photos** (15/12/2026, 3 médicaments) :

| Moteur | Nom | Dosage | Lot | Péremption | Champs faux |
|---|---|---|---|---|---|
| EasyOCR | 3/3 | 1/3 | 3/3 | 3/3 | 0 |
| Tesseract 4.1.1 | 1/3 | 0/3 | 3/3 | 3/3 | 0 |

Sur de vraies photos, EasyOCR lit nettement mieux que Tesseract, à l'inverse des images
synthétiques.

## Limites connues

- **Le nom saisi pour une décision humaine n'est pas vérifié** : il n'y a pas de connexion
  par utilisateur.
- **L'interface n'analyse qu'une unité à la fois** : il faut attendre la fin de la lecture
  avant de passer à la suivante.
- **Le compteur compte des passages, pas des objets.** Sur le poste, la même unité
  repassée deux fois compte deux fois. Ne pas utiliser l'interface et le poste exactement
  en même temps pour le même patient.
- **Le dosage n'est pas toujours connu.** La base publique n'a pas de colonne dosage :
  il est lu dans la dénomination. 2 565 médicaments sur 15 884 n'en ont pas
  (homéopathie, « SPASFON, solution injectable »...) et donnent A_VERIFIER.
- **Un nom générique peut couvrir plusieurs médicaments.** La liste du patient est
  rapprochée par nom : « Paracétamol » correspond à « PARACETAMOL AGUETTANT ». La
  vérification de la présentation limite ce risque.
- **Le recadrage suppose un fond uni.** Un objet coupé par le bord du cadre est
  ignoré, mais deux objets entiers dans le cadre sont pris ensemble. Une ampoule
  incolore sur fond clair sera plus difficile à isoler.
- **Le texte imprimé sur aluminium gaufré est mal lu**, même sans CLAHE.
- **Un lot sans le mot « LOT » n'est reconnu que juste après la date**, sur la même ligne,
  et s'il mélange lettres et chiffres. Un lot tout en chiffres sans étiquette est ignoré.
- **Un texte caché par un reflet est perdu**, sauf si une autre vue le montre.
- **Les textes gravés ou en relief n'ont pas été testés**, alors qu'ils sont fréquents
  pour le lot et la péremption.
- **Une valeur peut être tronquée** si le début ou la fin d'un texte n'apparaît sur
  aucune vue (`250 mg` lu `50 mg`).
- **La machine de tri ne photographie qu'une face.** Un lot ou une date imprimés de
  l'autre côté ne sont pas lus.
- **Deux objets trop rapprochés sur le convoyeur compteraient pour un seul** : le capteur
  doit rester libre 0,15 s entre les deux (`carte.capteur_libre_ms`).
- **Un objet que le capteur infrarouge ne voit pas n'est pas contrôlé**, et peut tomber avec
  le suivant. À craindre avec les ampoules et plastiques transparents.
- **La machine ne sait pas si l'objet est bien tombé de la plaque** après le basculement.
- **EasyOCR est lent sans carte graphique** : de 20 à 35 s par médicament en moyenne
  selon les lancements, jusqu'à 60 s pour une plaquette.

## Structure des dossiers

```
vision_ocr/                 Pôle vision : lecture du texte
  pretraitement.py          Préparation des images
  ocr.py                    Moteurs OCR interchangeables
  multivues.py              Fusion de plusieurs vues
  extraction.py             Nom, dosage, lot, péremption (règles)
  pipeline.py               Commande principale
  evaluer.py                Comparaison à la vérité terrain
  generer_exemples.py       Création des images synthétiques
  tester_angles.py          Test de robustesse aux angles (données ouvertes)
ia_integration/             Pôle IA et intégration : de la lecture à la décision
  referentiel.py            Base publique (CIS_bdpm.txt) ou CSV d'exemple
  extraction.py             Doses comparables, dates de validité
  correspondance.py         Identification dans le référentiel
  verification.py           Statut et raisons
  preparation.py            Compteurs par ligne, unité en trop, bilan, reprise
  tracabilite.py            Journal CSV des contrôles
  llm_secours.py            IA de secours (optionnelle)
  controle.py               Commande de contrôle complète
  app.py                    Interface PharmaCheck (Streamlit)
  theme.py                  Couleurs, CSS et blocs HTML de l'interface
  config.py                 Réglages communs à l'interface et au poste
  evaluer.py                Évaluation de la chaîne complète
  donnees/                  Référentiel d'exemple, patients fictifs
poste/                      Poste de contrôle : boucle carte -> caméras -> décision
  protocole.py              Dialogue série avec la carte (et simulation clavier)
  cameras.py                Webcams OpenCV (et simulation par dossier d'images)
  direct.py                 Dernier contrôle, relu par l'interface
  poste.py                  Boucle de tri et commande python -m poste
  tester_camera.py          Liste les webcams, capture de test, réglages
machine/                    Machine de tri : convoyeur et OAK-D Lite
  config.yaml               Tous les réglages (délais, angles, caméra)
  etats.py                  Machine à états
  materiel.py               Interfaces moteurs, capteur et caméra ; liaison série
  camera_oak.py             OAK-D Lite : réglages et photo
  camera_webcam.py          Webcam, ou téléphone vu comme une webcam
  image.py                  Immobilité, qualité et enregistrement des photos
  controle.py               Lecture, vérification et suivi de chaque unité
  simulation.py             Carte, caméra et analyse simulées, scénarios de panne
optique/                    Pôle optique
  convoyeur_mega/           Programme Arduino du convoyeur
  poste_mega/               Programme d'exemple pour Arduino Mega + DYNAMIXEL Shield
mecanique/                  Pôle mécanique (à venir)
data/                       Photos, journal, lectures : ignorés par git sauf data/exemples/
  ouvert/                   Données ouvertes téléchargées (Italian OTC medicines)
docs/format_json.md         Format des JSON échangés entre les pôles
docs/protocole_serie.md     Protocole série entre la carte et le poste
docs/protocole_convoyeur.md États, messages et erreurs de la machine de tri
docs/camera_oak.md          Choix de la caméra, réglages de l'OAK-D Lite, déclenchement
tests/                      Tests automatiques
```
