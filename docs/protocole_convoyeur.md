# Convoyeur : machine à états et protocole série

Côté PC : `python -m machine` ([machine/](../machine)). Côté carte :
[optique/convoyeur_mega/convoyeur_mega.ino](../optique/convoyeur_mega/convoyeur_mega.ino).

## Où est la machine à états ?

**Sur le PC.** La carte exécute des ordres simples et garde trois réflexes.

| Pourquoi le PC | |
|---|---|
| La caméra et l'OCR y sont | La photo et le côté du tri se décident là où est l'image. |
| Un seul fichier de réglages | `machine/config.yaml`. Changer un délai ne demande pas de reprogrammer la carte. |
| Simulation et journal | Toute la logique se teste sans matériel, avec les mêmes messages qu'en vrai. |

Ce qui ne peut pas attendre le PC reste **sur la carte** :
- **arrêt du tapis** dès que l'objet est passé devant le capteur ;
- **bouton d'arrêt d'urgence** : couple coupé sur les trois moteurs ;
- **chien de garde** : sans message du PC pendant 1,5 s, tout s'arrête.

## Cycle

```
CONNEXION -> REARMEMENT -> CONFIGURATION -> REFERENCE (porte fermée, M1 à l'origine)
                                                |
   +--------------------------------------------+
   v
REPRISE --> RUN --> ARRET_CONVOYEUR --> STABILISATION --> PHOTO --> ANALYSE
   ^                                                                   |
   +---- M1_RETOUR <---- CHUTE <---- M1_ROTATION (gauche ou droite) <--+

Depuis tout état : ERREUR ou ARRET_URGENCE -> (l'opérateur demande la reprise) -> CONNEXION
```

| État | Ordres envoyés | Passe à la suite quand |
|---|---|---|
| `RUN` | aucun | `OBJET_PASSE` : le capteur a vu l'objet, puis ne le voit plus |
| `ARRET_CONVOYEUR` | `TAPIS_ARRET`, `PORTE_FERMER` | les deux sont confirmés |
| `STABILISATION` | aucun | `cycle.stabilisation_s` est écoulé |
| `PHOTO` | aucun (demande à la caméra) | toutes les photos (une par face) sont bonnes **et** enregistrées |
| `ANALYSE` | aucun (OCR et vérification) | la décision est rendue **et** enregistrée |
| `M1_ROTATION` | `M1_GAUCHE` ou `M1_DROITE` | `M1_GAUCHE_OK` ou `M1_DROITE_OK` |
| `CHUTE` | aucun | `cycle.chute_s` est écoulé |
| `M1_RETOUR` | `M1_RETOUR` | `M1_RETOUR_OK` |
| `REPRISE` | `PORTE_OUVRIR`, `TAPIS_MARCHE` | les deux sont confirmés |

## Tri

| Décision | Côté | Suivi |
|---|---|---|
| CONFORME | gauche | compté |
| A_VERIFIER | gauche, avec les conformes | dans la file d'attente de PharmaCheck |
| NON_CONFORME | droite | dans la file d'attente de PharmaCheck |

Réglable dans la section `tri` de `config.yaml`. Une unité à vérifier est dans le bac du
patient : **le bac ne doit pas sortir tant que PharmaCheck affiche des unités en
attente.** Panne d'OCR ou analyse de plus de 90 s : A_VERIFIER. Si la décision ne peut pas
être enregistrée, la machine s'arrête sans trier : le pharmacien ne la verrait pas.

## Capteur : SunFounder IR obstacle

Il est au bout du tapis 2. L'objet passe devant (`OBJET_DETECTE`, le tapis continue), puis
le quitte : il est alors sur la plaque, la carte arrête le tapis et envoie `OBJET_PASSE`.

**Réglage.** Portée de 2 à 30 cm, mesurée sur une surface blanche, réglée par
potentiomètre. Tapis vide, la LED doit être éteinte ; avec un objet, allumée.

**À essayer avant de le fixer, avec chaque type de médicament.** Il fonctionne par
réflexion. Les objets sombres se voient de moins loin, et les objets transparents (ampoule,
coque de plaquette) risquent de ne pas être vus. **Un objet non vu arrive sur la plaque sans
arrêter le tapis**, et peut tomber avec le suivant. Si cela arrive : approcher le capteur,
le placer de côté, ou le remplacer par une barrière (émetteur et récepteur face à face).

| Réglage | Si c'est trop petit | Si c'est trop grand |
|---|---|---|
| `capteur_libre_ms` (150) | Un objet ajouré compte deux fois | Deux objets rapprochés comptent pour un ; arrêt plus tardif |
| `avance_apres_passage_ms` (0) | L'objet reste entre le tapis et la plaque | Le suivant arrive aussi |

Le capteur ne voit pas la plaque : la machine **ne sait pas si l'objet est bien tombé**
après le basculement.

## Messages

Une ligne ASCII par message, terminée par `\n`, à 115200 bauds.

| PC → carte | Réponse de la carte |
|---|---|
| `PING` (toutes les 0,4 s) | `PONG` |
| `REARMER` | `REARME_OK <0 ou 1>` (1 = capteur occupé) |
| `CONFIG <réglage> <valeur>` | `CONFIG_OK <réglage>` |
| `PORTE_OUVRIR` / `PORTE_FERMER` | `PORTE_OUVERTE` / `PORTE_FERMEE` |
| `TAPIS_MARCHE` / `TAPIS_ARRET` | `TAPIS_EN_MARCHE` / `TAPIS_ARRETE` (vitesse mesurée nulle) |
| `M1_GAUCHE` / `M1_DROITE` | `M1_GAUCHE_OK` / `M1_DROITE_OK` (position mesurée) |
| `M1_RETOUR` | `M1_RETOUR_OK` (position mesurée) |
| `ARRET` | aucune : tapis coupé, porte et plaque tenues, carte verrouillée |
| `ARRET_URGENCE` | `ARRET_URGENCE` : couple coupé, carte verrouillée |

| Message spontané de la carte | Sens |
|---|---|
| `PRET` | La carte vient de démarrer |
| `OBJET_DETECTE` | Un objet arrive devant le capteur |
| `OBJET_PASSE` | Il l'a quitté, tapis en marche : il est sur la plaque, tapis arrêté |
| `OBJET_RETIRE` | Il l'a quitté pendant un arrêt : enlevé à la main |
| `ECHEC <ordre>` | Mouvement non terminé à temps ; un nouvel essai est permis |
| `ERREUR <code>` | `PC_MUET`, `MOTEUR_ABSENT n`, `VERROUILLE`, `COMMANDE_INCONNUE`, `REGLAGE_INCONNU` |
| `ARRET_URGENCE` | Bouton enfoncé, ou encore enfoncé au moment de `REARMER` |

`PHOTO_OK` n'est pas envoyé à la carte : la photo est prise et confirmée sur le PC. Il
figure dans le journal, et déclenche l'analyse.

## Erreurs

| Code | Cause | Réaction |
|---|---|---|
| `CAPTEUR_SANS_OBJET` | Rien vu pendant 60 s : fin du bac, bourrage ou capteur en panne | Arrêt |
| `OBJET_COINCE` | Capteur occupé 8 s, tapis en marche : objet coincé, ou capteur qui voit le tapis | Arrêt |
| `SUIVI_IMPOSSIBLE` | Décision impossible à enregistrer | Arrêt, objet pas trié |
| `PHOTO_IMPOSSIBLE` | 3 photos ratées (floue, sombre, claire, caméra muette) | Arrêt |
| `M1_PAS_REVENU` | 2 retours manqués | Arrêt |
| `ACTION_ECHOUEE`, `DELAI_ACTION` | Porte, tapis ou M1 bloqué, ou réponse perdue | Arrêt |
| `CARTE_ABSENTE`, `CARTE_MUETTE`, `CARTE_REDEMARREE`, `LIAISON_SERIE` | Liaison ou alimentation | Arrêt |
| `CARTE` | `ERREUR` envoyée par la carte | Arrêt |

**Au démarrage aussi, vérifier que la plaque est vide** : rien ne permet à la machine de le
savoir. Rien ne redémarre seul. L'opérateur **vide la plaque**, puis tape `r`. Le journal dit quoi
faire de l'objet en cours :
- pas encore contrôlé : le remettre à l'entrée ;
- déjà enregistré : le déposer à la main du bon côté, sans le repasser (il compterait deux
  fois).

## Câblage

| Mega | Branchement |
|---|---|
| 0, 1, 2 | Bus Dynamixel, pris par le shield |
| 3 | `OUT` du capteur SunFounder (0 = objet vu) ; `+` vers 5V, `GND` vers GND, cavalier `EN` en place |
| 4 | Arrêt d'urgence, contact normalement fermé vers GND. Sans bouton : relier à GND |
| 18 (TX1), 19 (RX1), GND | Adaptateur USB-série **5 V** vers le PC |

Le câble USB de la Mega ne peut pas servir à cette liaison : il partage son port série
avec les moteurs. Moteurs : ID 1 = plaque (M1), 2 = porte, 3 = les deux tapis (un seul moteur).

**Le bouton passe par le programme de la carte.** Il ne remplace pas une coupure
physique du 5 V des moteurs.

## Mise en route

1. Retirer le cavalier VIN, alimenter le shield en 5 V, donner leurs ID aux moteurs.
2. Démonter ou dégager porte et plaque : les angles de `config.yaml` sont des exemples.
3. `python -m machine --port COM5 --camera simulee --detail` : moteurs sans caméra.
4. Régler angles et vitesses, puis remonter la mécanique.
5. Vérifier le bouton d'arrêt, puis débrancher l'adaptateur tapis en marche : il doit
   s'arrêter en moins de 2 s.

Source pour le capteur :
[SunFounder](https://docs.sunfounder.com/projects/umsk/en/latest/01_components_basic/08-component_ir_obstacle.html).
