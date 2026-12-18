/*
  Convoyeur de la machine de tri : Arduino Mega 2560 + DYNAMIXEL Shield, 3 XL330.

  La carte EXÉCUTE des ordres simples envoyés par le PC (python -m machine), qui porte
  la machine à états. Elle garde seulement les réflexes qui ne peuvent pas attendre :
    - capteur : arrêt du tapis dès qu'un objet est passé, sans attendre le PC ;
    - bouton d'arrêt d'urgence : couple coupé sur les 3 moteurs ;
    - chien de garde : si le PC se tait, tout s'arrête.
  Après un arrêt, la carte reste verrouillée jusqu'à l'ordre REARMER.
  Messages : docs/protocole_convoyeur.md

  Câblage
    - Broches 0, 1 et 2 : bus Dynamixel, prises par le shield. Le câble USB de la Mega
      partage ce port : il ne sert qu'à téléverser (commutateur sur "Upload", puis
      revenir sur "DYNAMIXEL").
    - PC : adaptateur USB-série 5 V sur Serial1. TX -> broche 19, RX -> broche 18,
      GND -> GND.
    - Capteur SunFounder "IR obstacle", au bout du tapis 2 : OUT -> broche 3, + -> 5V,
      GND -> GND, cavalier EN en place. OUT passe à 0 devant un obstacle. L'objet est
      sur la plaque quand le capteur l'a vu PUIS ne le voit plus.
    - Arrêt d'urgence : contact normalement fermé entre la broche 4 et GND. Bouton
      enfoncé ou fil coupé = arrêt. Sans bouton, relier la broche 4 à GND.
      Ce bouton passe par le programme : il ne remplace pas une coupure physique du
      5 V des moteurs.

  Alimentation : cavalier VIN du shield retiré, 5 V sur son bornier. Un XL330 ne
  supporte pas 12 V.

  Moteurs : protocole 2.0, 57600 bauds (réglage d'usine), ID ci-dessous. Neufs, ils ont
  tous l'ID 1 : changer les autres un par un (DYNAMIXEL Wizard).

  Bibliothèques : DynamixelShield et Dynamixel2Arduino.
*/

#include <DynamixelShield.h>
using namespace ControlTableItem;

#define PC Serial1

const uint8_t ID_M1 = 1;      // plaque de tri, mode position
const uint8_t ID_PORTE = 2;   // porte, mode position
const uint8_t ID_TAPIS = 3;   // les 2 tapis (un seul moteur), mode vitesse
const uint8_t MOTEURS[] = {ID_M1, ID_TAPIS, ID_PORTE};

const uint8_t PIN_CAPTEUR = 3;
const uint8_t CAPTEUR_OBJET_VU = LOW;   // HIGH si le capteur fonctionne à l'inverse
const uint8_t PIN_URGENCE = 4;

DynamixelShield dxl;

// --- Réglages : remplacés au démarrage par ceux du PC (machine/config.yaml) ---------
struct Reglage { const char *nom; float valeur; };
enum {
  TAPIS_RPM, PORTE_OUVERTE_DEG, PORTE_FERMEE_DEG, M1_ORIGINE_DEG, M1_GAUCHE_DEG, M1_DROITE_DEG,
  TOLERANCE_DEG, PROFIL_VITESSE, PROFIL_ACCELERATION, MOUVEMENT_MAX_MS,
  CAPTEUR_DETECTION_MS, CAPTEUR_LIBRE_MS, AVANCE_APRES_PASSAGE_MS, CHIEN_DE_GARDE_MS, NB_REGLAGES
};
Reglage reglages[NB_REGLAGES] = {
  {"tapis_rpm", 20}, {"porte_ouverte_deg", 90}, {"porte_fermee_deg", 180},
  {"m1_origine_deg", 180}, {"m1_gauche_deg", 150}, {"m1_droite_deg", 210}, {"tolerance_deg", 3},
  {"profil_vitesse", 60}, {"profil_acceleration", 10}, {"mouvement_max_ms", 4000},
  {"capteur_detection_ms", 30}, {"capteur_libre_ms", 150},
  {"avance_apres_passage_ms", 0}, {"chien_de_garde_ms", 1500},
};

// --- État ----------------------------------------------------------------------------
bool verrou = true;                 // aucun mouvement tant que le PC n'a pas réarmé
bool urgenceVue = false;
unsigned long dernierMessagePC = 0;

struct Mouvement {
  uint8_t id;
  bool actif;
  float cible;
  unsigned long debut;
  const char *ordre;                // repris dans "ECHEC <ordre>"
  const char *reussite;
};
Mouvement m1 = {ID_M1, false, 0, 0, "", ""};
Mouvement porte = {ID_PORTE, false, 0, 0, "", ""};

bool arretTapisEnCours = false;
unsigned long debutArretTapis = 0;

bool capteurOccupe = false;         // état annoncé au PC
bool capteurBrut = false;
unsigned long capteurDepuis = 0;
bool tapisEnMarche = false;
bool objetParti = false;            // a quitté le capteur, pas encore annoncé
unsigned long departDepuis = 0;

// (Première fonction après les structures : l'IDE Arduino l'exige.)
float reglage(uint8_t i) { return reglages[i].valeur; }

// --- Moteurs --------------------------------------------------------------------------

bool lirePosition(uint8_t id, float &degres) {
  degres = dxl.getPresentPosition(id, UNIT_DEGREE);
  return dxl.getLastLibErrCode() == DXL_LIB_OK;   // sinon la fonction renvoie 0
}

// Remet un moteur en service. Après une surcharge, un XL330 refuse le couple tant
// qu'il n'a pas redémarré.
bool preparerMoteur(uint8_t id) {
  if (!dxl.ping(id)) return false;
  if (dxl.readControlTableItem(HARDWARE_ERROR_STATUS, id) != 0) {
    dxl.reboot(id);
    delay(500);
    if (!dxl.ping(id)) return false;
  }
  if (!dxl.torqueOff(id)) return false;           // obligatoire pour changer de mode
  if (!dxl.setOperatingMode(id, id == ID_TAPIS ? OP_VELOCITY : OP_POSITION)) return false;
  // Consigne = situation actuelle, pour que rien ne bouge au retour du couple.
  if (id == ID_TAPIS) {
    if (!couperTapis()) return false;
  } else {
    float ici;
    if (!lirePosition(id, ici) || !dxl.setGoalPosition(id, ici, UNIT_DEGREE)) return false;
  }
  return dxl.torqueOn(id);
}

void lancerMouvement(Mouvement &m, float cible, const char *ordre, const char *reussite) {
  m.cible = cible;
  m.ordre = ordre;
  m.reussite = reussite;
  m.debut = millis();
  // Réécrit à chaque fois : un moteur redémarré oublie son profil et partirait à fond.
  bool ok = dxl.writeControlTableItem(PROFILE_ACCELERATION, m.id, reglage(PROFIL_ACCELERATION))
         && dxl.writeControlTableItem(PROFILE_VELOCITY, m.id, reglage(PROFIL_VITESSE))
         && dxl.setGoalPosition(m.id, cible, UNIT_DEGREE);
  m.actif = ok;
  if (!ok) annoncer("ECHEC", ordre);
}

void figer(Mouvement &m) {
  m.actif = false;
  float ici;
  if (lirePosition(m.id, ici)) dxl.setGoalPosition(m.id, ici, UNIT_DEGREE);
}

void suivreMouvement(Mouvement &m) {
  if (!m.actif) return;
  float ici;
  // Confirmé par la position mesurée, pas seulement par la fin de l'ordre.
  if (lirePosition(m.id, ici) && fabs(ici - m.cible) <= reglage(TOLERANCE_DEG)) {
    m.actif = false;
    PC.println(m.reussite);
  } else if (millis() - m.debut > (unsigned long)reglage(MOUVEMENT_MAX_MS)) {
    figer(m);                                     // ne force pas sur un obstacle
    annoncer("ECHEC", m.ordre);
  }
}

bool couperTapis() {
  tapisEnMarche = false;
  for (uint8_t essai = 0; essai < 3; essai++)
    if (dxl.setGoalVelocity(ID_TAPIS, 0, UNIT_RPM)) return true;
  return false;
}

void suivreArretTapis() {
  if (!arretTapisEnCours) return;
  float vitesse = dxl.getPresentVelocity(ID_TAPIS, UNIT_RPM);
  if (dxl.getLastLibErrCode() == DXL_LIB_OK && fabs(vitesse) < 1.0) {
    arretTapisEnCours = false;
    PC.println("TAPIS_ARRETE");
  } else if (millis() - debutArretTapis > (unsigned long)reglage(MOUVEMENT_MAX_MS)) {
    arretTapisEnCours = false;
    annoncer("ECHEC", "TAPIS_ARRET");
  }
}

// --- Arrêts ---------------------------------------------------------------------------

void annoncer(const char *genre, const char *detail) {
  PC.print(genre);
  PC.print(' ');
  PC.println(detail);
}

// Arrêt sur erreur : tapis coupé, porte et plaque tenues où elles sont.
void toutArreter() {
  verrou = true;
  arretTapisEnCours = objetParti = false;
  couperTapis();
  figer(m1);
  figer(porte);
}

// Arrêt d'urgence : plus de couple, une main ou un objet coincé peut être dégagé.
void arretUrgence() {
  verrou = true;
  arretTapisEnCours = m1.actif = porte.actif = tapisEnMarche = objetParti = false;
  for (uint8_t essai = 0; essai < 2; essai++)     // deux passages : un ordre peut se perdre
    for (uint8_t i = 0; i < 3; i++) dxl.torqueOff(MOTEURS[i]);
  PC.println("ARRET_URGENCE");
}

// --- Capteur ---------------------------------------------------------------------------

void suivreCapteur() {
  bool lu = digitalRead(PIN_CAPTEUR) == CAPTEUR_OBJET_VU;
  unsigned long maintenant = millis();
  if (lu != capteurBrut) {
    capteurBrut = lu;
    capteurDepuis = maintenant;
  }
  unsigned long tenu = maintenant - capteurDepuis;
  if (!capteurOccupe && lu && tenu >= (unsigned long)reglage(CAPTEUR_DETECTION_MS)) {
    capteurOccupe = true;
    PC.println("OBJET_DETECTE");
  } else if (capteurOccupe && !lu && tenu >= (unsigned long)reglage(CAPTEUR_LIBRE_MS)) {
    capteurOccupe = false;
    if (verrou) {                                 // enlevé à la main pendant un arrêt
      PC.println("OBJET_RETIRE");
    } else {
      objetParti = true;
      departDepuis = maintenant;
    }
  }
  // Tapis à l'arrêt, l'annonce attend qu'il reparte : un objet qui glisse hors du
  // capteur pendant une analyse n'est pas oublié.
  if (objetParti && tapisEnMarche
      && maintenant - departDepuis >= (unsigned long)reglage(AVANCE_APRES_PASSAGE_MS)) {
    objetParti = false;
    couperTapis();                                // réflexe, sans attendre le PC
    PC.println("OBJET_PASSE");
  }
}

// --- Ordres du PC -----------------------------------------------------------------------

void rearmer() {
  if (digitalRead(PIN_URGENCE) == HIGH) {         // bouton encore enfoncé
    arretUrgence();
    return;
  }
  m1.actif = porte.actif = arretTapisEnCours = false;
  for (uint8_t i = 0; i < 3; i++) {
    if (!preparerMoteur(MOTEURS[i])) {
      PC.print("ERREUR MOTEUR_ABSENT ");
      PC.println(MOTEURS[i]);
      return;
    }
  }
  couperTapis();
  dernierMessagePC = millis();
  verrou = false;
  PC.print("REARME_OK ");
  PC.println(capteurOccupe ? 1 : 0);
}

void configurer(const char *nom, const char *valeur) {
  for (uint8_t i = 0; nom && valeur && i < NB_REGLAGES; i++) {
    if (strcmp(nom, reglages[i].nom) == 0) {
      reglages[i].valeur = atof(valeur);
      annoncer("CONFIG_OK", nom);
      return;
    }
  }
  annoncer("ERREUR REGLAGE_INCONNU", nom ? nom : "");
}

void executer(char *ligne) {
  char *ordre = strtok(ligne, " \r");
  if (!ordre) return;
  dernierMessagePC = millis();
  if (!strcmp(ordre, "PING")) { PC.println("PONG"); return; }
  if (!strcmp(ordre, "ARRET")) { toutArreter(); return; }
  if (!strcmp(ordre, "ARRET_URGENCE")) { arretUrgence(); return; }
  if (!strcmp(ordre, "REARMER")) { rearmer(); return; }
  if (verrou) { PC.println("ERREUR VERROUILLE"); return; }

  if (!strcmp(ordre, "CONFIG")) {
    char *nom = strtok(NULL, " \r");
    char *valeur = strtok(NULL, " \r");
    configurer(nom, valeur);
  } else if (!strcmp(ordre, "TAPIS_MARCHE")) {
    arretTapisEnCours = false;
    if (dxl.setGoalVelocity(ID_TAPIS, reglage(TAPIS_RPM), UNIT_RPM)) {
      tapisEnMarche = true;
      departDepuis = millis();
      PC.println("TAPIS_EN_MARCHE");
    } else annoncer("ECHEC", "TAPIS_MARCHE");
  } else if (!strcmp(ordre, "TAPIS_ARRET")) {
    couperTapis();
    arretTapisEnCours = true;
    debutArretTapis = millis();
  } else if (!strcmp(ordre, "PORTE_OUVRIR")) {
    lancerMouvement(porte, reglage(PORTE_OUVERTE_DEG), "PORTE_OUVRIR", "PORTE_OUVERTE");
  } else if (!strcmp(ordre, "PORTE_FERMER")) {
    lancerMouvement(porte, reglage(PORTE_FERMEE_DEG), "PORTE_FERMER", "PORTE_FERMEE");
  } else if (!strcmp(ordre, "M1_GAUCHE")) {
    lancerMouvement(m1, reglage(M1_GAUCHE_DEG), "M1_GAUCHE", "M1_GAUCHE_OK");
  } else if (!strcmp(ordre, "M1_DROITE")) {
    lancerMouvement(m1, reglage(M1_DROITE_DEG), "M1_DROITE", "M1_DROITE_OK");
  } else if (!strcmp(ordre, "M1_RETOUR")) {
    lancerMouvement(m1, reglage(M1_ORIGINE_DEG), "M1_RETOUR", "M1_RETOUR_OK");
  } else {
    annoncer("ERREUR COMMANDE_INCONNUE", ordre);
  }
}

void lirePC() {
  static char ligne[48];
  static uint8_t n = 0;
  static bool tropLongue = false;
  while (PC.available()) {
    char c = PC.read();
    if (c == '\n') {
      ligne[n] = '\0';
      if (!tropLongue) executer(ligne);
      n = 0;
      tropLongue = false;
    } else if (n < sizeof(ligne) - 1) {
      ligne[n++] = c;
    } else {
      tropLongue = true;
    }
  }
}

// --- Programme --------------------------------------------------------------------------

void setup() {
  pinMode(PIN_CAPTEUR, INPUT_PULLUP);
  pinMode(PIN_URGENCE, INPUT_PULLUP);
  PC.begin(115200);
  dxl.begin(57600);
  dxl.setPortProtocolVersion(2.0);
  couperTapis();                                  // carte redémarrée tapis en marche
  capteurOccupe = capteurBrut = digitalRead(PIN_CAPTEUR) == CAPTEUR_OBJET_VU;
  PC.println("PRET");
}

void loop() {
  bool urgence = digitalRead(PIN_URGENCE) == HIGH;
  if (urgence && !urgenceVue) arretUrgence();
  urgenceVue = urgence;

  suivreCapteur();
  lirePC();

  if (!verrou && millis() - dernierMessagePC > (unsigned long)reglage(CHIEN_DE_GARDE_MS)) {
    toutArreter();
    PC.println("ERREUR PC_MUET");
  }

  // Suivi toutes les 20 ms : le bus à 57600 bauds reste libre pour les ordres.
  static unsigned long dernierSuivi = 0;
  if (millis() - dernierSuivi >= 20) {
    dernierSuivi = millis();
    suivreMouvement(m1);
    suivreMouvement(porte);
    suivreArretTapis();
  }
}
