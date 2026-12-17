/*
  Poste de contrôle des médicaments : programme d'exemple pour une Arduino Mega 2560
  avec le DYNAMIXEL Shield de ROBOTIS.

  Respecte docs/protocole_serie.md :
    - arrête les tapis quand la barrière infrarouge voit un objet ;
    - envoie "OBJET" au PC et attend "C" (conforme) ou "V" (à vérifier) ;
    - bascule la plaque à gauche (C) ou à droite (V), avec une rampe douce ;
    - sans réponse à temps : bascule à droite (V), par sécurité ;
    - revient à plat, envoie "PRET" et redémarre les tapis.

  Câblage :
    - Le shield prend les broches 0 et 1 (bus Dynamixel, même port série que l'USB)
      et la broche 2 (sens du bus). L'USB de la Mega ne sert donc qu'à téléverser.
    - Liaison avec le PC : adaptateur USB-série (compatible 5 V) sur Serial1 :
        adaptateur TX -> broche 19 (RX1), adaptateur RX -> broche 18 (TX1),
        GND -> GND. C'est le port COM de l'adaptateur qu'il faut donner au poste.
    - Barrière infrarouge : broche PIN_BARRIERE (sortie à 0 quand coupée).

  ALIMENTATION, à vérifier avant de brancher les moteurs :
    les XL330 acceptent 3,7 à 6 V (5 V conseillés). Retirer le cavalier VIN du shield
    et l'alimenter en 5 V par son bornier. Cavalier en place avec une alimentation
    12 V sur la Mega, les moteurs recevraient 12 V et seraient détruits.

  Téléversement : commutateur du shield sur "Upload" pour téléverser par l'USB,
  puis sur "DYNAMIXEL" pour faire tourner le programme.

  Dynamixel XL330, protocole 2.0, 57600 bauds (réglage d'usine) :
    ID 1 : tapis d'amenée (lent), ID 2 : second tapis (rapide), mode vitesse ;
    ID 3 : bascule de la plaque, mode position.
    Les moteurs neufs ont tous l'ID 1 : changer l'ID des deux autres, un moteur
    branché à la fois (DYNAMIXEL Wizard ou exemple "id" de la bibliothèque).

  Bibliothèque : Dynamixel2Arduino. Carte : "Arduino Mega or Mega 2560".

  Programme compilé, mais pas essayé sur la carte : à vérifier par le pôle optique.
*/

#include <Dynamixel2Arduino.h>

// --- Liaisons (Mega 2560 + DYNAMIXEL Shield) ----------------------------------
#define DXL_SERIAL Serial    // bus Dynamixel, imposé par le shield (broches 0 et 1)
#define PC_SERIAL  Serial1   // PC, par l'adaptateur USB-série (broches 18 et 19)
const int DXL_DIR_PIN = 2;   // sens du bus, imposé par le shield

// --- Réglages -----------------------------------------------------------------
const uint8_t ID_TAPIS_LENT = 1;
const uint8_t ID_TAPIS_RAPIDE = 2;
const uint8_t ID_BASCULE = 3;

const int PIN_BARRIERE = 3;  // pas la 2 : prise par le shield
const bool BARRIERE_ACTIVE_A_ZERO = true;  // faux si la sortie passe à 1 quand coupée

const float VITESSE_LENT_RPM = 15.0;    // changer le signe pour inverser un tapis
const float VITESSE_RAPIDE_RPM = 40.0;

const float ANGLE_PLAT = 180.0;         // degrés (0 à 360 sur un XL330)
const float ANGLE_GAUCHE = 150.0;       // C : conforme
const float ANGLE_DROITE = 210.0;       // V : à vérifier

// Rampe douce de la bascule, pour ne pas projeter les ampoules.
// Profile Velocity : unité 0,229 tr/min (20 = environ 4,6 tr/min).
// Profile Acceleration : unité 214,577 tr/min² (5 = démarrage progressif).
const uint32_t RAMPE_VITESSE = 20;
const uint32_t RAMPE_ACCELERATION = 5;

const unsigned long DELAI_REPONSE_MS = 120000;  // doit dépasser --delai-analyse du PC
const unsigned long PAUSE_BASCULE_MS = 1500;    // temps pour que l'objet glisse
const unsigned long DELAI_MOUVEMENT_MS = 5000;  // sécurité si la bascule bloque
const unsigned long ANTI_REBOND_MS = 50;

Dynamixel2Arduino dxl(DXL_SERIAL, DXL_DIR_PIN);
using namespace ControlTableItem;

// --- Outils -------------------------------------------------------------------

bool objet_present() {
  return digitalRead(PIN_BARRIERE) == (BARRIERE_ACTIVE_A_ZERO ? LOW : HIGH);
}

void demarrer_tapis() {
  dxl.setGoalVelocity(ID_TAPIS_LENT, VITESSE_LENT_RPM, UNIT_RPM);
  dxl.setGoalVelocity(ID_TAPIS_RAPIDE, VITESSE_RAPIDE_RPM, UNIT_RPM);
}

void arreter_tapis() {
  dxl.setGoalVelocity(ID_TAPIS_LENT, 0);
  dxl.setGoalVelocity(ID_TAPIS_RAPIDE, 0);
}

// Va à l'angle demandé et attend la fin du mouvement (rampe comprise).
void aller_a(float angle) {
  dxl.setGoalPosition(ID_BASCULE, angle, UNIT_DEGREE);
  delay(50);  // laisse le servo commencer à bouger
  unsigned long debut = millis();
  while (dxl.readControlTableItem(MOVING, ID_BASCULE) == 1) {
    if (millis() - debut > DELAI_MOUVEMENT_MS) {
      PC_SERIAL.println("ERREUR BASCULE_BLOQUEE");
      return;
    }
    delay(10);
  }
}

void vider_entree() {
  while (PC_SERIAL.available()) PC_SERIAL.read();
}

// Attend "C" ou "V" (une ligne). Toute autre ligne est ignorée.
// Sans réponse à temps : 'V', par sécurité.
char attendre_reponse() {
  String ligne = "";
  unsigned long debut = millis();
  while (millis() - debut < DELAI_REPONSE_MS) {
    while (PC_SERIAL.available()) {
      char c = PC_SERIAL.read();
      if (c == '\n') {
        ligne.trim();  // retire un éventuel '\r'
        ligne.toUpperCase();
        if (ligne == "C" || ligne == "V") return ligne[0];
        ligne = "";
      } else if (ligne.length() < 32) {
        ligne += c;
      }
    }
  }
  PC_SERIAL.println("ERREUR DELAI_REPONSE");
  return 'V';
}

void configurer_tapis(uint8_t id) {
  dxl.torqueOff(id);
  dxl.setOperatingMode(id, OP_VELOCITY);
  dxl.torqueOn(id);
}

// --- Programme ------------------------------------------------------------------

void setup() {
  PC_SERIAL.begin(115200);
  pinMode(PIN_BARRIERE, INPUT_PULLUP);

  dxl.begin(57600);
  dxl.setPortProtocolVersion(2.0);

  configurer_tapis(ID_TAPIS_LENT);
  configurer_tapis(ID_TAPIS_RAPIDE);

  dxl.torqueOff(ID_BASCULE);
  dxl.setOperatingMode(ID_BASCULE, OP_POSITION);
  dxl.writeControlTableItem(PROFILE_VELOCITY, ID_BASCULE, RAMPE_VITESSE);
  dxl.writeControlTableItem(PROFILE_ACCELERATION, ID_BASCULE, RAMPE_ACCELERATION);
  dxl.torqueOn(ID_BASCULE);
  aller_a(ANGLE_PLAT);

  demarrer_tapis();
  PC_SERIAL.println("PRET");
}

void loop() {
  if (!objet_present()) return;
  delay(ANTI_REBOND_MS);
  if (!objet_present()) return;

  // 1. Objet sur la plaque : on arrête tout et on prévient le PC.
  arreter_tapis();
  vider_entree();  // pas de vieille réponse
  PC_SERIAL.println("OBJET");

  // 2. Réponse du PC (ou 'V' si elle n'arrive pas).
  char reponse = attendre_reponse();

  // 3. Bascule, pause pour que l'objet glisse, retour à plat.
  aller_a(reponse == 'C' ? ANGLE_GAUCHE : ANGLE_DROITE);
  delay(PAUSE_BASCULE_MS);
  aller_a(ANGLE_PLAT);

  // 4. La plaque doit être libre avant de repartir.
  if (objet_present()) {
    PC_SERIAL.println("ERREUR OBJET_BLOQUE");
    while (objet_present()) delay(100);
  }

  PC_SERIAL.println("PRET");
  demarrer_tapis();
}
