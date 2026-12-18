"""Lecture et contrôle de config.yaml."""

from pathlib import Path

import yaml

CHEMIN = Path(__file__).with_name("config.yaml")
VIDAGE_WEBCAM_S = 0.5  # temps passé à jeter les images en mémoire
PEUT_ETRE_VIDE = {("camera", "mise_au_point"), ("camera", "balance_blancs_k"),
                  ("webcam", "exposition")}
ENTIERS = {
    ("cycle", "essais_photo"),
    ("cycle", "essais_retour_m1"),
    ("webcam", "largeur"),
    ("webcam", "hauteur"),
    ("serie", "vitesse"),
    *(("camera", c) for c in (
        "exposition_us", "iso", "mise_au_point", "balance_blancs_k", "nettete",
        "debruitage", "largeur", "hauteur", "images_stables")),
}
PEUT_ETRE_NEGATIF = {("carte", "tapis_rpm"), ("webcam", "exposition")}


class ConfigInvalide(ValueError):
    pass


def lire(chemin: Path | str = CHEMIN) -> dict:
    """Réglages par défaut, remplacés par ceux de `chemin` (qui peut être partiel)."""
    config = yaml.safe_load(CHEMIN.read_text(encoding="utf-8"))
    if Path(chemin) != CHEMIN:
        try:
            local = yaml.safe_load(Path(chemin).read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError) as e:
            raise ConfigInvalide(f"{chemin} : {e}") from e
        if not isinstance(local, dict):
            raise ConfigInvalide(f"{chemin} : sections attendues")
        for section, valeurs in local.items():
            if section not in config:
                raise ConfigInvalide(f"réglage inconnu : {section}")
            if not isinstance(config[section], dict):
                config[section] = valeurs
                continue
            for cle, valeur in (valeurs or {}).items():
                if cle not in config[section]:
                    raise ConfigInvalide(f"réglage inconnu : {section}.{cle}")
                config[section][cle] = valeur
    verifier(config)
    return config


def verifier(config: dict) -> None:
    for section, valeurs in config.items():
        if not isinstance(valeurs, dict) or section == "tri":
            continue
        for cle, v in valeurs.items():
            if (section, cle) in (("camera", "dossier"), ("webcam", "indices")):
                continue
            if v is None and (section, cle) in PEUT_ETRE_VIDE:
                continue
            attendu = int if (section, cle) in ENTIERS else (int, float)
            if isinstance(v, bool) or not isinstance(v, attendu):
                raise ConfigInvalide(f"{section}.{cle} : nombre attendu, reçu {v!r}")
            if v < 0 and (section, cle) not in PEUT_ETRE_NEGATIF:
                raise ConfigInvalide(f"{section}.{cle} : ne peut pas être négatif")

    def exiger(condition, texte):
        if not condition:
            raise ConfigInvalide(texte)

    cycle, delais, carte, cam = (config[s] for s in ("cycle", "delais", "carte", "camera"))
    tri = config["tri"]
    exiger(all(c in ("gauche", "droite") for c in tri.values()), "tri : « gauche » ou « droite »")
    exiger(tri["NON_CONFORME"] != tri["CONFORME"],
           "tri : conformes et non conformes doivent être séparés")
    exiger(min(cycle["essais_photo"], cycle["essais_retour_m1"]) >= 1,
           "cycle : au moins un essai")
    exiger(delais["action_s"] * 1000 > carte["mouvement_max_ms"],
           "delais.action_s doit dépasser carte.mouvement_max_ms")
    exiger(carte["chien_de_garde_ms"] > 2000 * config["serie"]["ping_s"],
           "carte.chien_de_garde_ms doit dépasser deux fois serie.ping_s")
    exiger(delais["carte_muette_s"] > 2 * config["serie"]["ping_s"],
           "delais.carte_muette_s doit dépasser deux fois serie.ping_s")
    indices = config["webcam"]["indices"]
    exiger(isinstance(indices, list) and indices
           and all(type(i) is int and i >= 0 for i in indices),
           "webcam.indices : liste de numéros de caméra, par exemple [1, 2]")
    exiger(len(set(indices)) == len(indices), "webcam.indices : deux fois la même caméra")
    # Les webcams photographient l'une après l'autre.
    exiger(delais["photo_s"] > len(indices) * (cam["attente_stable_s"] + VIDAGE_WEBCAM_S),
           "delais.photo_s doit dépasser le temps de toutes les photos "
           f"(nombre de caméras x (camera.attente_stable_s + {VIDAGE_WEBCAM_S:g} s))")
    for cle in ("porte_ouverte_deg", "porte_fermee_deg", "m1_origine_deg",
                "m1_gauche_deg", "m1_droite_deg"):
        exiger(0 <= carte[cle] <= 360, f"carte.{cle} : entre 0 et 360")
    # Une vitesse ou une accélération de profil nulle veut dire « sans limite » (XL330).
    for cle in ("profil_vitesse", "profil_acceleration", "tolerance_deg"):
        exiger(carte[cle] > 0, f"carte.{cle} : supérieur à 0")
    exiger(cam["images_par_s"] > 0, "camera.images_par_s : supérieur à 0")
    exiger(1 <= cam["exposition_us"] <= 1e6 / cam["images_par_s"]
           and cam["exposition_us"] <= 33000,
           "camera.exposition_us : au plus 33000 et une période d'image")
    exiger(100 <= cam["iso"] <= 1600, "camera.iso : entre 100 et 1600")
    exiger(cam["mise_au_point"] is None or cam["mise_au_point"] <= 255,
           "camera.mise_au_point : entre 0 et 255")
    exiger(cam["balance_blancs_k"] is None or 1000 <= cam["balance_blancs_k"] <= 12000,
           "camera.balance_blancs_k : entre 1000 et 12000")
    exiger(cam["nettete"] <= 4 and cam["debruitage"] <= 4,
           "camera.nettete et debruitage : entre 0 et 4")
