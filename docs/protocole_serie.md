# Protocole série entre la carte Arduino et le PC

Ce document fixe ce que la carte (pôle optique et mécanique) et le poste de contrôle
(`python -m poste`) s'envoient. Un exemple de programme pour la carte, qui le respecte,
est dans [optique/poste_mega/poste_mega.ino](../optique/poste_mega/poste_mega.ino).

## Liaison

- **Carte :** Arduino Mega 2560 avec le DYNAMIXEL Shield de ROBOTIS.
- **Support :** adaptateur USB-série (compatible 5 V) branché sur `Serial1` de la Mega :
  TX de l'adaptateur vers la broche 19, RX vers la broche 18, GND vers GND. Le câble
  USB de la Mega ne convient pas : le shield utilise le même port série (broches 0 et
  1) pour les moteurs, et l'USB ne marche plus quand son commutateur est sur
  « DYNAMIXEL ».
- **Port à donner au poste :** celui de l'adaptateur (`COM5` sous Windows,
  `/dev/ttyUSB0` sous Linux), pas celui de la Mega.
- **Débit :** 115200 bauds par défaut (option `--vitesse` du poste).
- **Format :** une ligne de texte ASCII par message, terminée par `\n`. `\r\n` est
  accepté. Les majuscules et minuscules sont acceptées à la lecture, mais il faut
  envoyer en majuscules.

## Messages

| Sens | Message | Signification |
|---|---|---|
| Carte → PC | `OBJET` | Un objet est arrêté sur la plaque, les tapis sont arrêtés : le PC peut prendre les photos. |
| PC → carte | `C` | **Conforme** : basculer la plaque à gauche. |
| PC → carte | `V` | **À vérifier** : basculer la plaque à droite. |
| Carte → PC | `PRET` | La plaque est revenue à plat et les tapis ont redémarré. |
| Carte → PC | `ERREUR <texte>` | Information facultative (par exemple `ERREUR OBJET_BLOQUE`). Le PC l'affiche, sans rien changer d'autre. |

Le PC ignore tout autre message (en l'affichant). La carte doit ignorer toute ligne
autre que `C` ou `V`.

## Déroulement

```
Carte                                   PC
  | (au démarrage, plaque à plat) PRET -->|   ignoré : le PC attend OBJET
  |                                       |
  | barrière coupée, tapis arrêtés        |
  |-- OBJET ----------------------------->|   photos, lecture, vérification,
  |                                       |   traçabilité (environ 20 à 60 s)
  |<----------------------------------- C |   (ou V)
  | bascule à gauche (ou à droite),       |
  | pause, retour à plat                  |
  |-- PRET ------------------------------>|
  | tapis redémarrés                      |   attend l'OBJET suivant
```

## Règles de sécurité

1. **Le PC ne répond `C` que si la décision est CONFORME.** Dans tous les autres cas,
   il répond `V` : NON_CONFORME, A_VERIFIER, erreur de caméra ou de lecture, délai
   d'analyse dépassé, journal de traçabilité impossible à écrire.
2. **La carte bascule à droite (`V`) si elle ne reçoit pas de réponse à temps.** Son
   délai (120 s dans l'exemple) doit dépasser celui du PC (`--delai-analyse`, 90 s
   par défaut).
3. **La carte n'envoie pas `OBJET` avant d'avoir envoyé `PRET`** pour l'objet
   précédent. Elle vide aussi ce qu'elle a reçu avant d'envoyer `OBJET`, pour ne pas
   prendre une ancienne réponse.
4. **Pas de nouvel objet tant que la plaque n'est pas libre.** Si la barrière voit
   encore l'objet après la bascule, la carte envoie `ERREUR OBJET_BLOQUE` et attend
   qu'il soit retiré avant `PRET`.
5. **Le PC n'attend `PRET` que `--delai-pret` secondes** (30 par défaut). Passé ce
   délai, il le signale et se remet à attendre `OBJET`.

## Délais à régler

| Côté | Réglage | Valeur par défaut |
|---|---|---|
| PC | `--stabilisation` (attente avant la photo) | 0,5 s |
| PC | `--delai-analyse` (au-delà : `V`) | 90 s |
| PC | `--delai-pret` | 30 s |
| Carte | `DELAI_REPONSE_MS` (au-delà : bascule `V`) | 120 000 ms |
| Carte | `PAUSE_BASCULE_MS` (temps pour que l'objet glisse) | 1 500 ms |

## Tester sans carte

- **Côté PC :** `python -m poste --simulation-carte ...`. La touche Entrée remplace
  `OBJET`, et la réponse s'affiche.
- **Côté carte :** ouvrir le moniteur série de l'IDE Arduino sur le port de
  l'adaptateur (115200 bauds, fin de
  ligne « Nouvelle ligne »), couper la barrière, puis taper `C` ou `V`.
