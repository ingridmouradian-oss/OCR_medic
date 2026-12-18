# Caméra : choix, réglages et déclenchement

## Laquelle utiliser ?

Il faut environ 20 pixels par hauteur de lettre, soit un champ d'environ 12 cm de large en
1920 pixels pour des lettres de 1,5 mm (ordre de grandeur, à confirmer par les essais).

| Ordre | Caméra | Pour | Contre |
|---|---|---|---|
| **1** | **Téléphone** au-dessus de la plaque, vu comme une webcam (DroidCam, Iriun, Camo) | Autofocus, net de près, rien à acheter | À fixer, à laisser branché ; image limitée par l'application |
| **2** | **OAK-D Lite + lentille +4 dioptries** | 13 Mpx, réglages fixes, déjà programmée | Lentille à acheter et à essayer |
| 3 | Webcam HD | Déjà branchée | Essai du 15/12 : flou, détails d'une image agrandie. À retenter si l'objectif se tourne à la main |
| 4 | DJI Osmo Action 4 | | Nette à partir de 40 cm, champ de 155° : lettre de quelques pixels seulement |

Une lentille macro existe pour l'Action 4 (Neewer LS-68), mais elle est nette à 3-4 cm :
trop près pour un objet qui arrive sur une plaque et pour l'éclairer.

```powershell
python -m poste.tester_camera --lister                 # trouver l'indice
python -m machine.camera_webcam --indices 1 --distance # netteté en direct, un téléphone à la fois
python -m machine.camera_webcam --indices 1 2          # une photo de chaque face
python -m machine --port COM5 --camera webcam --patient ia_integration/donnees/patients/P003.json
```

Les indices se règlent ensuite dans `webcam.indices` de `config.yaml`. La suite de ce
document concerne l'OAK-D Lite.

**iPhone avec Iriun, essayé le 17/12/2026.** Sous Windows, il faut aussi l'application
« Appareils Apple » du Microsoft Store : sans elle, Iriun ne trouve pas l'iPhone en USB.
L'iPhone doit apparaître dans cette application, puis ouvrir Iriun sur l'iPhone et sur le PC.
Sur le PC de test, la caméra 0 est la webcam intégrée, l'iPhone est la **1**. Garder l'iPhone
déverrouillé, Iriun à l'écran : verrouillé, l'image devient noire ou figée, et la photo est
refusée.

**Deux téléphones (décidé le 17/12/2026, pas encore essayé).** Un au-dessus de la plaque, un
en dessous, qui photographie à travers le plexi : les deux faces sont lues sans retourner
l'objet. Les photos sont prises l'une après l'autre. Si une seule est ratée, les deux sont
refaites ; après 3 essais, la machine s'arrête. Si les deux faces se contredisent, l'unité est
A_VERIFIER.
- Ouvrir Iriun sur les deux téléphones, tous deux en USB. Le second devrait prendre l'indice 2 :
  à vérifier avec une photo de chacun.
- Les indices peuvent changer après un rebranchement : contrôler avant chaque démonstration.
- Plexi transparent, propre et sans rayures. Lumière de côté : une lampe face au plexi s'y
  reflète. Le téléphone du dessous doit être protégé des chutes et hors du passage de la plaque.
- L'image ne doit pas être en miroir (réglage d'Iriun), sinon l'OCR ne lit rien.

**Critère :** si le lot et la date ne se lisent pas à l'œil sur la photo, changer de caméra
ou de distance avant de toucher à l'OCR.

Code : [machine/camera_oak.py](../machine/camera_oak.py). Réglages : section `camera` de
[machine/config.yaml](../machine/config.yaml).

## Notre caméra est à mise au point fixe

Elle est annoncée nette **à partir de 50 cm**. Champ de 69°, 4208 pixels de large :

| Montage | Distance nette | Finesse | Lettre de 1,5 mm |
|---|---|---|---|
| Caméra seule | 50 cm et plus | 6 pixels/mm | 9 pixels : trop petit |
| **Avec une lentille +4 dioptries** | environ 17 à 25 cm | 18 à 12 pixels/mm | 27 à 18 pixels |
| Avec une lentille +5 dioptries | environ 14 à 20 cm | 22 à 15 pixels/mm | 33 à 23 pixels |
| Version autofocus (autre caméra) | dès 8 cm | 20 pixels/mm à 15 cm | 31 pixels |

Une lentille convergente (bonnette macro) devant l'objectif rapproche la zone nette. Calcul
théorique : avec D dioptries, elle va de 1/(D+2) à 1/D mètre. À mesurer.

**Essai gratuit :** tenir un verre de lunettes de lecture (+3 : environ 20 à 33 cm) devant
l'objectif **couleur**, celui du centre, puis :

```powershell
python -m machine.camera_oak --distance
```

Déplacer l'objet et garder la distance où la netteté est la plus haute. Vérifier ensuite
sur une photo que le lot et la péremption se lisent à l'œil : si ce n'est pas le cas, l'OCR
ne les lira pas. Fixer enfin la lentille bien à plat et la hauteur de la caméra.

## Réglages de départ (objet arrêté, éclairage intérieur)

| Réglage | Valeur | Raison |
|---|---|---|
| Temps de pose | **20 ms** (1/50 s) | L'objet ne bouge pas. Multiple de 10 ms : pas de bandes sous un éclairage 50 Hz |
| ISO | **100** | Le moins de bruit possible |
| Mise au point | fixe, pas de réglage (`null`) | C'est la distance qui fait la netteté |
| Balance des blancs | fixe, 4000 K | Couleurs identiques d'une photo à l'autre |
| Accentuation, débruitage | 1 sur 4 | Trop de débruitage efface les petits caractères |

Ordre de grandeur : à f/2,2 et ISO 100, il faut environ 24 ms pour 500 lux. Les 20 ms
conviennent donc à une pièce bien éclairée.

### Compromis netteté / bruit

- **Pose plus longue :** plus de lumière, moins de bruit, mais flou si quelque chose
  bouge. À 15 cm, un tapis à 50 mm/s pendant 20 ms déplace l'objet de 1 mm, soit
  **20 pixels** : illisible. D'où l'arrêt et la stabilisation.
- **ISO plus élevé :** image plus claire sans flou, mais le bruit abîme les petits
  caractères. Au-delà de 400, mieux vaut ajouter de la lumière.
- **Image trop sombre :** d'abord une lampe, ensuite 30 ms (le maximum utile est de
  33 ms), l'ISO en dernier.
- **Image trop claire ou reflets :** 10 ms, et une lumière diffuse ou de côté. Un reflet
  brûlé ne se rattrape pas avec l'exposition.

`--comparer` prend le même objet à 10, 20 et 30 ms, à luminosité à peu près égale
(tant que l'ISO reste entre 100 et 1600).

## Quand déclencher ?

| | Photo sur événement | Vidéo continue |
|---|---|---|
| Calcul sur le PC | Presque nul, une image par objet | Choisir la meilleure image parmi 10 à 30 par seconde |
| Transfert USB | 20 Mo par objet | 200 Mo/s à 10 images/s en 13 Mpx, trop pour l'USB 2 |
| Netteté | Objet arrêté : pose de 20 ms possible | Objet en mouvement : pose sous 1 ms, donc beaucoup de lumière |
| OCR | 20 à 60 s par objet sur ce PC | Impossible sur chaque image |
| Risque | Dépend du capteur et du délai | Associer une image au mauvais objet |

**Choix : la photo sur événement, avec une vérification d'immobilité** (mode hybride).

1. Le capteur arrête le tapis, puis on attend `stabilisation_s`.
2. Un petit flux de 320 × 240 confirme que l'image ne bouge plus (3 images de suite).
3. Une seule image de 13 Mpx est envoyée au PC.
4. Sa netteté et sa luminosité sont contrôlées ; sinon, nouvel essai.

La réduction en 320 × 240 est faite par la caméra, et l'image de 13 Mpx y reste tant
qu'elle n'est pas demandée. La comparaison des petites images est faite par le PC : elle
prend 0,14 ms par image. La porter sur le processeur de la caméra demanderait un modèle
compilé exprès, sans gain utile.

Une photo plus ancienne que la demande est refusée : elle pourrait montrer l'objet
précédent.

## Pas encore vérifié

Aucune caméra n'était branchée pendant l'écriture. Les réglages sont acceptés par
DepthAI 3.13, mais le flux complet, le temps de transfert, `nettete_min` et les seuils de
mouvement sont à régler sur place.

Sources : [Osmo Action 4](https://www.dji.com/global/mobile/osmo-action-4/specs) (DJI), [OAK-D Lite](https://docs.luxonis.com/hardware/products/OAK-D%20Lite),
[IMX214](https://docs.luxonis.com/hardware/sensors/IMX214) (Luxonis).
