#!/usr/bin/env python3
"""Calculateur de prix, devis et journal des ventes pour impressions 3D (micro-entrepreneur).

Usage :
    python calcul_prix_3d.py             -> interface graphique (onglets Devis, Ventes et Options)
    python calcul_prix_3d.py --cli       -> version console
    python calcul_prix_3d.py --journal   -> chiffre d'affaires de l'année et suivi des seuils

Fichiers créés à côté du script :
    reglages_prix_3d.json         réglages modifiés dans l'onglet Options
    journal_ventes_prix_3d.json   journal des ventes et compteur des numéros de devis
Supprimer reglages_prix_3d.json pour revenir aux valeurs d'origine écrites ci-dessous.
"""

import argparse
import copy
import csv
import html
import json
import math
import os
import re
import struct
import uuid
import webbrowser
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, timedelta
from pathlib import Path

# ============================================================
#  VALEURS D'ORIGINE (modifiables ici, ou plus simplement dans l'onglet Options)
#  Ce sont des EXEMPLES : à adapter à sa propre situation.
# ============================================================
# Modes de prix (choisis matériau par matériau) :
#  - "catalogue" : prix d'une pièce seule, puis remises par quantité (pratique en FDM)
#  - "reel"      : marge visée appliquée au coût réel du lot, avec ses propres remises éventuelles
#                  (pratique en résine : le temps du plateau ne dépend pas du nombre d'objets)
MODES_PRIX = {
    "catalogue": "Catalogue + remises",
    "reel": "Coût réel + remises",
}

# Nature de l'activité (détermine le taux de cotisations et les seuils surveillés dans le journal)
NATURES = {
    "marchandises": "Vente de marchandises",
    "services": "Prestation de services",
}

# Matériaux : nom -> (type d'impression, prix en €/kg, mode de prix)
MATIERES = {
    "PLA": ("fdm", 20.0, "catalogue"),
    "PETG": ("fdm", 22.0, "catalogue"),
    "ABS": ("fdm", 22.0, "catalogue"),
    "ASA": ("fdm", 28.0, "catalogue"),
    "TPU (flexible)": ("fdm", 30.0, "catalogue"),
    "Résine standard": ("resine", 40.0, "reel"),
    "Résine ABS-like": ("resine", 45.0, "reel"),
    "Résine flexible": ("resine", 60.0, "reel"),
}

# Types d'impression
TYPES_IMPRESSION = {"fdm": "FDM", "resine": "Résine"}

# Imprimantes : nom -> caractéristiques. Une ligne de devis utilise une imprimante du même type que son matériau.
# Coût machine (€/h) = (prix de la machine + entretien sur sa durée de vie) / durée de vie en heures.
# Le coût utilisé par le programme est « cout_machine_h » (le bouton Calculer de l'onglet Options le remplit).
NOM_IMPRIMANTE_PAR_DEFAUT = {"fdm": "Imprimante FDM", "resine": "Imprimante résine"}
IMPRIMANTES = {
    "Imprimante FDM": {"type": "fdm", "puissance_w": 120, "prix_machine": 600.0, "duree_vie_h": 4000.0,
                       "entretien": 600.0, "cout_machine_h": 0.30},
    "Imprimante résine": {"type": "resine", "puissance_w": 60, "prix_machine": 500.0, "duree_vie_h": 2000.0,
                          "entretien": 500.0, "cout_machine_h": 0.50},
}

# Consommables : (nom, type d'impression, coût en €, base de calcul)
# Bases : "plateau" = coût par plateau · "heure" = coût par heure d'impression · "kg" = coût par kg de matière
BASES_CONSOMMABLES = {
    "plateau": "par plateau",
    "heure": "par heure d'impression",
    "kg": "par kg de matière",
}
CONSOMMABLES = [
    ("Alcool isopropylique (lavage)", "resine", 0.50, "plateau"),
    ("Gants et papier absorbant", "resine", 0.20, "plateau"),
    ("Filtres à résine", "resine", 0.10, "plateau"),
    ("Film du bac (FEP)", "resine", 0.02, "heure"),
]

# Remises par quantité : (à partir de N pièces, remise). Deux tableaux, un par mode de prix.
REMISES = [(1, 0.00), (5, 0.05), (10, 0.10), (25, 0.15)]    # mode « Catalogue + remises »
REMISES_REEL = []                                           # mode « Coût réel + remises » (aucune par défaut)

PRIX_KWH = 0.25               # €/kWh
TAUX_HORAIRE = 15.0           # €/h : préparation et finitions
TAUX_CONCEPTION = 20.0        # €/h : conception / modélisation (objets personnalisés, prototypes)
TAUX_ECHEC = 0.10             # 10 % de matière perdue (échecs, supports, purges)
DENSITE_RESINE = 1.10         # g/ml : sert à convertir le volume lu dans un fichier de résine en poids
FRAIS_FIXES = 0.50            # € par pièce (emballage, étiquette…)
COTISATIONS = 0.123           # % du CA, vente de marchandises (à vérifier sur autoentrepreneur.urssaf.fr)
COTISATIONS_SERVICES = 0.212  # % du CA, prestations de services BIC (à vérifier)
COMMISSION = 0.10             # % du prix prélevé par une plateforme de vente en ligne (si la ligne la concerne)
MARGE = 0.30                  # marge nette visée, en % du prix de vente
MARGE_ALERTE = 0.10           # en dessous de cette marge (après remise), le programme avertit
PRIX_MINIMUM = 3.00           # jamais vendre une pièce en dessous
ARRONDI = 0.50                # arrondi au multiple supérieur (4.00, 4.50, 5.00…)
TAUX_TVA = 0.0                # 0 = TVA non applicable (franchise en base). Sinon par ex. 0.20 pour 20 %
VALIDITE_JOURS = 30           # durée de validité d'un devis imprimable
MENTION_TVA = "TVA non applicable, art. 293 B du CGI"  # affichée sur le devis quand le taux de TVA est à 0

# Seuils de chiffre d'affaires surveillés dans le journal des ventes (valeurs 2026, à vérifier chaque année)
SEUIL_MICRO_VENTES = 203100.0         # plafond micro-entreprise : CA mixte (vente + services), 2026-2028
SEUIL_MICRO_SERVICES = 83600.0        # plafond micro-entreprise : part de prestations de services
SEUIL_TVA_VENTES = 85000.0            # franchise de TVA : CA mixte
SEUIL_TVA_VENTES_MAJORE = 93500.0
SEUIL_TVA_SERVICES = 37500.0          # franchise de TVA : part de prestations de services
SEUIL_TVA_SERVICES_MAJORE = 41250.0
ALERTE_SEUIL = 0.80                   # le journal prévient à partir de 80 % d'un seuil

# Informations affichées sur le devis imprimable
ENTREPRISE = {
    "nom": "",
    "siret": "",
    "adresse": "",
    "contact": "",
    "prefixe": "DEV",       # numéro de devis : DEV-2026-0001
    "conditions": "Règlement à la livraison.",
}

# Réglages simples affichés dans l'onglet Options : (nom, libellé, est un pourcentage)
PARAMS = [
    ("PRIX_KWH", "Prix du kWh (€)", False),
    ("TAUX_HORAIRE", "Taux horaire – préparation, finitions (€/h)", False),
    ("TAUX_CONCEPTION", "Taux horaire – conception (€/h)", False),
    ("TAUX_ECHEC", "Perte de matière / échecs (%)", True),
    ("FRAIS_FIXES", "Frais fixes par pièce (€)", False),
    ("DENSITE_RESINE", "Densité de la résine (g/ml)", False),
    ("COTISATIONS", "Cotisations – vente de marchandises (%)", True),
    ("COTISATIONS_SERVICES", "Cotisations – prestations de services (%)", True),
    ("COMMISSION", "Commission de la plateforme (%)", True),
    ("MARGE", "Marge nette visée (%)", True),
    ("MARGE_ALERTE", "Seuil d'alerte de marge (%)", True),
    ("PRIX_MINIMUM", "Prix minimum par pièce (€)", False),
    ("ARRONDI", "Arrondi du prix (€)", False),
    ("TAUX_TVA", "Taux de TVA (%) – 0 = non applicable", True),
    ("VALIDITE_JOURS", "Validité des devis (jours)", False),
]
PARAMS_SEUILS = [
    ("SEUIL_MICRO_VENTES", "Plafond micro – CA mixte (€)", False),
    ("SEUIL_MICRO_SERVICES", "Plafond micro – services (€)", False),
    ("SEUIL_TVA_VENTES", "Franchise TVA – CA mixte (€)", False),
    ("SEUIL_TVA_VENTES_MAJORE", "Franchise TVA – CA mixte, seuil majoré (€)", False),
    ("SEUIL_TVA_SERVICES", "Franchise TVA – services (€)", False),
    ("SEUIL_TVA_SERVICES_MAJORE", "Franchise TVA – services, seuil majoré (€)", False),
    ("ALERTE_SEUIL", "Alerte à partir de (% du seuil)", True),
]
TOUS_PARAMS = PARAMS + PARAMS_SEUILS
# ============================================================

DOSSIER = os.path.dirname(os.path.abspath(__file__))
FICHIER_REGLAGES = os.path.join(DOSSIER, "reglages_prix_3d.json")
FICHIER_DONNEES = os.path.join(DOSSIER, "journal_ventes_prix_3d.json")


# ------------------------------------------------------------
#  Réglages : lecture, validation, application, sauvegarde
# ------------------------------------------------------------
def _etat():
    """Photographie des réglages actuels (au format du fichier JSON)."""
    etat = {cle: globals()[cle] for cle, _, _ in TOUS_PARAMS}
    etat["MENTION_TVA"] = MENTION_TVA
    etat["ENTREPRISE"] = dict(ENTREPRISE)
    etat["IMPRIMANTES"] = copy.deepcopy(IMPRIMANTES)
    etat["MATIERES"] = {nom: [t, p, m] for nom, (t, p, m) in MATIERES.items()}
    etat["CONSOMMABLES"] = [list(c) for c in CONSOMMABLES]
    etat["REMISES"] = [[seuil, r] for seuil, r in REMISES]
    etat["REMISES_REEL"] = [[seuil, r] for seuil, r in REMISES_REEL]
    return etat


DEFAUTS = _etat()


def _mode_defaut(type_imp):
    """Mode de prix par défaut d'un matériau qui n'en a pas (ancien fichier de réglages)."""
    return "reel" if type_imp == "resine" else "catalogue"


def _remises_valides(brut):
    remises = []
    for seuil, remise in brut:
        seuil, remise = int(seuil), float(remise)
        if seuil < 1 or not 0 <= remise < 1:
            raise ValueError("Remises : à partir de 1 pièce minimum, remise entre 0 et 99 %.")
        remises.append((seuil, remise))
    return sorted(remises)


def _appliquer(data):
    """Valide puis applique des réglages. Lève ValueError si quelque chose est incohérent
    (dans ce cas, rien n'est modifié)."""
    g = globals()

    nouveau = {}
    for cle, libelle, _ in TOUS_PARAMS:
        x = float(data.get(cle, g[cle]))
        if x < 0:
            raise ValueError(f"« {libelle} » ne peut pas être négatif.")
        nouveau[cle] = x
    if nouveau["ARRONDI"] <= 0:
        raise ValueError("L'arrondi doit être supérieur à 0.")
    if nouveau["DENSITE_RESINE"] <= 0:
        raise ValueError("La densité de la résine doit être supérieure à 0.")
    if nouveau["TAUX_TVA"] >= 1:
        raise ValueError("Le taux de TVA doit être inférieur à 100 %.")
    for cotisations in ("COTISATIONS", "COTISATIONS_SERVICES"):
        if nouveau[cotisations] + nouveau["MARGE"] + nouveau["COMMISSION"] >= 1:
            raise ValueError("Cotisations + marge + commission doivent faire moins de 100 %.")
    for base, majore in (("SEUIL_TVA_VENTES", "SEUIL_TVA_VENTES_MAJORE"),
                         ("SEUIL_TVA_SERVICES", "SEUIL_TVA_SERVICES_MAJORE")):
        if nouveau[majore] < nouveau[base]:
            raise ValueError("Un seuil de TVA majoré ne peut pas être inférieur au seuil de base.")
    if not 0 < nouveau["ALERTE_SEUIL"] <= 1:
        raise ValueError("L'alerte de seuil doit être comprise entre 0 et 100 %.")

    source = data.get("IMPRIMANTES")
    if source is None and "MACHINES" in data:        # ancien fichier de réglages : une machine par type
        source = {NOM_IMPRIMANTE_PAR_DEFAUT.get(t, f"Imprimante {t}"): {**m, "type": t}
                  for t, m in data["MACHINES"].items()}
    if source is None:
        source = IMPRIMANTES
    imprimantes = {}
    for nom, p in source.items():
        nom = str(nom).strip()
        if not nom:
            raise ValueError("Une imprimante n'a pas de nom.")
        if nom in imprimantes:
            raise ValueError(f"L'imprimante « {nom} » est en double.")
        if p.get("type") not in TYPES_IMPRESSION:
            raise ValueError(f"L'imprimante « {nom} » a un type inconnu : {p.get('type')}.")
        actuel = IMPRIMANTES.get(nom, {})
        valeurs = {
            "puissance_w": float(p["puissance_w"]),
            "prix_machine": float(p.get("prix_machine", actuel.get("prix_machine", 0))),
            "duree_vie_h": float(p.get("duree_vie_h", actuel.get("duree_vie_h", 0))),
            "entretien": float(p.get("entretien", actuel.get("entretien", 0))),
            "cout_machine_h": float(p["cout_machine_h"]),
        }
        if min(valeurs.values()) < 0:
            raise ValueError(f"Imprimante « {nom} » : valeurs négatives impossibles.")
        imprimantes[nom] = {"type": str(p["type"]), **valeurs}
    if not imprimantes:
        raise ValueError("Il faut au moins une imprimante.")
    types_disponibles = {p["type"] for p in imprimantes.values()}

    matieres = {}
    for nom, valeurs in data.get("MATIERES", MATIERES).items():
        type_, prix = valeurs[0], valeurs[1]
        mode = valeurs[2] if len(valeurs) > 2 else _mode_defaut(type_)
        if not str(nom).strip():
            raise ValueError("Un matériau n'a pas de nom.")
        if type_ not in TYPES_IMPRESSION:
            raise ValueError(f"Le matériau « {nom} » a un type inconnu : {type_}.")
        if type_ not in types_disponibles:
            raise ValueError(f"Aucune imprimante de type {TYPES_IMPRESSION[type_]} pour le matériau « {nom} » : "
                             "ajouter une imprimante de ce type.")
        if float(prix) < 0:
            raise ValueError(f"Le prix du matériau « {nom} » ne peut pas être négatif.")
        if mode not in MODES_PRIX:
            raise ValueError(f"Le matériau « {nom} » a un mode de prix inconnu : {mode}.")
        matieres[str(nom).strip()] = (str(type_), float(prix), str(mode))
    if not matieres:
        raise ValueError("Il faut au moins un matériau.")

    consommables = []
    for nom, type_, cout, base in data.get("CONSOMMABLES", CONSOMMABLES):
        if not str(nom).strip():
            raise ValueError("Un consommable n'a pas de nom.")
        if type_ not in TYPES_IMPRESSION:
            raise ValueError(f"Le consommable « {nom} » a un type inconnu : {type_}.")
        if float(cout) < 0:
            raise ValueError(f"Le coût du consommable « {nom} » ne peut pas être négatif.")
        if base not in BASES_CONSOMMABLES:
            raise ValueError(f"Le consommable « {nom} » a une base de calcul inconnue : {base}.")
        consommables.append((str(nom).strip(), str(type_), float(cout), str(base)))

    remises = _remises_valides(data.get("REMISES", REMISES))
    remises_reel = _remises_valides(data.get("REMISES_REEL", REMISES_REEL))

    entreprise = dict(ENTREPRISE)
    for cle, valeur in dict(data.get("ENTREPRISE", {})).items():
        if cle in entreprise:
            entreprise[cle] = str(valeur).strip()
    entreprise["prefixe"] = re.sub(r"[^A-Za-z0-9_-]", "", entreprise["prefixe"]) or "DEV"

    # Tout est valide : on applique (en modifiant les dictionnaires/listes en place)
    g.update(nouveau)
    g["MENTION_TVA"] = str(data.get("MENTION_TVA", MENTION_TVA)).strip()
    ENTREPRISE.clear()
    ENTREPRISE.update(entreprise)
    IMPRIMANTES.clear()
    IMPRIMANTES.update(imprimantes)
    MATIERES.clear()
    MATIERES.update(matieres)
    CONSOMMABLES[:] = consommables
    REMISES[:] = remises
    REMISES_REEL[:] = remises_reel


def charger_reglages():
    """Recharge les réglages enregistrés (s'il y en a). Un fichier abîmé est ignoré."""
    try:
        with open(FICHIER_REGLAGES, encoding="utf-8") as f:
            _appliquer(json.load(f))
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        pass


def sauver_reglages():
    with open(FICHIER_REGLAGES, "w", encoding="utf-8") as f:
        json.dump(_etat(), f, ensure_ascii=False, indent=2)


def cout_horaire_machine(prix_machine, duree_vie_h, entretien=0.0):
    """Coût machine en €/h = (prix + entretien sur la durée de vie) / durée de vie en heures."""
    if duree_vie_h <= 0:
        raise ValueError("La durée de vie doit être supérieure à 0 heure.")
    if prix_machine < 0 or entretien < 0:
        raise ValueError("Le prix et l'entretien ne peuvent pas être négatifs.")
    return (prix_machine + entretien) / duree_vie_h



# ------------------------------------------------------------
#  Utilitaires
# ------------------------------------------------------------
def arrondir_haut(x):
    return math.ceil(round(x / ARRONDI, 6)) * ARRONDI


def remise_pour(quantite, table=None):
    """Remise applicable à une quantité, d'après un tableau de paliers (par défaut : mode catalogue)."""
    table = REMISES if table is None else table
    taux = 0.0
    for seuil, remise in sorted(table):
        if quantite >= seuil:
            taux = remise
    return taux


def nombre(texte):
    """Convertit '2,5' ou '2.5' en float (vide = 0)."""
    return float(str(texte).strip().replace(",", ".") or 0)


def lire_duree(texte):
    """Convertit une durée saisie en heures décimales.
    Formats acceptés : '2:30:15', '2:30', '2h30m15s', '2h 30m', '45m', '90s' ou '2,5' (heures)."""
    t = str(texte).strip().lower().replace(",", ".")
    if not t:
        raise ValueError("durée vide")
    if ":" in t:
        morceaux = t.split(":")
        if len(morceaux) > 3:
            raise ValueError("format de durée invalide")
        h, m, sec = (float(morceaux[i]) if i < len(morceaux) else 0.0 for i in range(3))
    else:
        trouve = re.fullmatch(
            r"(?:(\d+(?:\.\d+)?)\s*h)?\s*(?:(\d+(?:\.\d+)?)\s*(?:min|m))?\s*(?:(\d+(?:\.\d+)?)\s*s)?", t)
        if trouve and any(trouve.groups()):
            h, m, sec = (float(x) if x else 0.0 for x in trouve.groups())
        else:
            h, m, sec = float(t), 0.0, 0.0      # heures décimales
    if min(h, m, sec) < 0:
        raise ValueError("une durée ne peut pas être négative")
    return h + m / 60 + sec / 3600


def formater_duree(heures):
    """2.504166… -> '2:30:15'"""
    total = round(heures * 3600)
    return f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}"



def _nombre_txt(x):
    """2.5 -> '2,5' ; 203100.0 -> '203100' (pour remplir un champ de saisie)"""
    texte = f"{x:.6f}".rstrip("0").rstrip(".")
    return (texte if texte not in ("", "-0") else "0").replace(".", ",")


def _pct(x):
    """0.075 -> '7,5 %'"""
    return f"{x * 100:g} %".replace(".", ",")


def _pct1(x):
    """0.4567 -> '45,7 %'"""
    return f"{x * 100:.1f} %".replace(".", ",")


def _eur(x):
    """Montant pour un fichier CSV : 12.5 -> '12,50'"""
    return f"{x:.2f}".replace(".", ",")


def eur_fr(x):
    """Montant lisible : 1234.5 -> '1 234,50 €' (espaces insécables)"""
    return f"{x:,.2f}".replace(",", "\u00a0").replace(".", ",") + "\u00a0€"


# ------------------------------------------------------------
#  Calculs
# ------------------------------------------------------------
def imprimante_pour(matiere, imprimante=None):
    """Nom de l'imprimante utilisée pour un matériau. Sans choix (None ou ""), la première imprimante du
    type du matériau. Lève ValueError si l'imprimante n'existe pas ou n'est pas du bon type."""
    type_imp = MATIERES[matiere][0]
    if imprimante in (None, ""):
        for nom, p in IMPRIMANTES.items():
            if p["type"] == type_imp:
                return nom
        raise ValueError(f"Aucune imprimante de type {TYPES_IMPRESSION[type_imp]} : en ajouter une dans Options.")
    if imprimante not in IMPRIMANTES:
        raise ValueError(f"Imprimante inconnue : {imprimante}")
    if IMPRIMANTES[imprimante]["type"] != type_imp:
        raise ValueError(f"L'imprimante « {imprimante} » n'est pas de type {TYPES_IMPRESSION[type_imp]}.")
    return imprimante


def imprimantes_du_type(type_imp):
    """Noms des imprimantes configurées d'un type (« fdm » ou « resine »)."""
    return [nom for nom, p in IMPRIMANTES.items() if p["type"] == type_imp]


def _couts(matiere, quantite, poids_piece_g, heures_piece, prepa_min, finitions_min, frais_supp,
           conception_min=0.0, plateaux=1, imprimante=None):
    """Coûts d'UNE pièce. Le poids et la durée reçus sont ceux d'une pièce ; la préparation (par plateau),
    la conception et les consommables « par plateau » sont ceux du lot, répartis sur la quantité."""
    type_imp, prix_kg, _ = MATIERES[matiere]
    m = IMPRIMANTES[imprimante_pour(matiere, imprimante)]
    par = {base: sum(c for _, t, c, b in CONSOMMABLES if t == type_imp and b == base)
           for base in BASES_CONSOMMABLES}
    detail = {
        "Matière": poids_piece_g / 1000 * prix_kg * (1 + TAUX_ECHEC),
        "Électricité": m["puissance_w"] / 1000 * heures_piece * PRIX_KWH,
        "Usure machine": heures_piece * m["cout_machine_h"],
        "Consommables": (par["heure"] * heures_piece + par["kg"] * poids_piece_g / 1000
                         + par["plateau"] * plateaux / quantite),
        "Finitions": finitions_min / 60 * TAUX_HORAIRE,
        "Préparation": prepa_min * plateaux / 60 * TAUX_HORAIRE / quantite,
        "Conception": conception_min / 60 * TAUX_CONCEPTION / quantite,
        "Frais fixes": FRAIS_FIXES + frais_supp,
    }
    return type_imp, detail


def calculer_ligne(designation, matiere, quantite, poids_g, heures, prepa_min=0.0, finitions_min=0.0,
                   frais_supp=0.0, conception_min=0.0, plateaux=1, plateforme=False, nature="marchandises",
                   imprimante=None, appliquer_remises=True):
    """Calcule une ligne de devis (mode de prix « catalogue » ou « coût réel » selon le matériau).
    Pour tout le lot : poids (g), durée (h, tous plateaux), conception (min).
    Par plateau : préparation (min). Par pièce : finitions (min) et frais supplémentaires (€).
    plateforme = vente via une plateforme qui prélève une commission.
    nature = « marchandises » ou « services » (taux de cotisations différent).
    imprimante = nom de l'imprimante utilisée (par défaut : la première du type du matériau).
    appliquer_remises = False : aucune remise par quantité (ni celle du tableau « catalogue », ni celle du
    tableau « coût réel + remises »)."""
    if nature not in NATURES:
        raise ValueError(f"nature inconnue : {nature}")
    imprimante = imprimante_pour(matiere, imprimante)
    quantite = max(1, int(quantite))
    plateaux = max(1, int(plateaux))
    heures_piece = heures / quantite      # la durée saisie est celle du lot entier
    poids_piece_g = poids_g / quantite    # le poids saisi est celui du lot entier

    type_imp, detail = _couts(matiere, quantite, poids_piece_g, heures_piece, prepa_min, finitions_min,
                              frais_supp, conception_min, plateaux, imprimante)
    cout_revient = sum(detail.values())

    taux_cotisations = COTISATIONS_SERVICES if nature == "services" else COTISATIONS
    taux_commission = COMMISSION if plateforme else 0.0
    diviseur = 1 - taux_cotisations - MARGE - taux_commission

    mode = MATIERES[matiere][2]
    if mode == "reel":
        # Marge visée appliquée au coût réel du lot, puis remise éventuelle du tableau « coût réel »
        prix_catalogue = max(PRIX_MINIMUM, arrondir_haut(cout_revient / diviseur))
        remise = remise_pour(quantite, REMISES_REEL) if appliquer_remises else 0.0
    else:
        # Prix « catalogue » = prix d'une seule pièce (tout le lot supporté par cette pièce), puis remise
        _, detail_1 = _couts(matiere, 1, poids_piece_g, heures_piece, prepa_min, finitions_min,
                             frais_supp, conception_min, 1, imprimante)
        prix_catalogue = max(PRIX_MINIMUM, arrondir_haut(sum(detail_1.values()) / diviseur))
        remise = remise_pour(quantite) if appliquer_remises else 0.0
    prix_unitaire = max(PRIX_MINIMUM, arrondir_haut(prix_catalogue * (1 - remise)))

    cotisations = prix_unitaire * taux_cotisations
    commission = prix_unitaire * taux_commission
    benefice = prix_unitaire - cout_revient - cotisations - commission
    marge_pct = benefice / prix_unitaire

    alerte = ""
    if benefice < 0:
        alerte = "⚠ Vente à perte !"
    elif marge_pct < MARGE_ALERTE:
        alerte = f"⚠ Marge faible ({marge_pct:.0%})"

    return {
        "designation": designation or "Pièce",
        "matiere": matiere,
        "type": type_imp,
        "imprimante": imprimante,
        "mode": mode,
        "appliquer_remises": bool(appliquer_remises),
        "nature": nature,
        "plateforme": bool(plateforme),
        "quantite": quantite,
        "plateaux": plateaux,
        "poids_g": poids_g,
        "heures": heures,
        "detail": detail,
        "cout_revient": cout_revient,
        "prix_catalogue": prix_catalogue,
        "remise": remise,
        "prix_unitaire": prix_unitaire,
        "total": prix_unitaire * quantite,
        "cotisations": cotisations,
        "commission": commission,
        "benefice": benefice,
        "benefice_total": benefice * quantite,
        "marge_pct": marge_pct,
        "alerte": alerte,
    }


def decomposition_prix(r):
    """Décompose le prix de vente HT d'une pièce : liste de (libellé, montant, part du prix, est un sous-total).
    Les postes à 0 € (consommables, conception…) sont omis. Les parts sont exprimées en % du prix de vente."""
    prix = r["prix_unitaire"]
    lignes = []
    for nom, valeur in r["detail"].items():
        if valeur > 0.004 or nom in ("Matière", "Électricité", "Usure machine"):
            lignes.append((nom, valeur, valeur / prix, False))
    lignes.append(("Coût de revient", r["cout_revient"], r["cout_revient"] / prix, True))
    taux = COTISATIONS_SERVICES if r.get("nature") == "services" else COTISATIONS
    lignes.append((f"Cotisations ({_pct(taux)})", r["cotisations"], r["cotisations"] / prix, False))
    if r.get("commission", 0) > 0.004:
        lignes.append((f"Commission plateforme ({_pct(COMMISSION)})", r["commission"], r["commission"] / prix, False))
    lignes.append(("Bénéfice net", r["benefice"], r["benefice"] / prix, True))
    lignes.append(("Prix de vente HT", prix, 1.0, True))
    return lignes


def valider_remise_exceptionnelle(remise):
    """Remise exceptionnelle sur le total d'un devis, en fraction (0.10 = 10 %). ValueError si hors de [0 ; 1[."""
    remise = float(remise)
    if not 0 <= remise < 1:
        raise ValueError("La remise exceptionnelle doit être comprise entre 0 et 99 %.")
    return remise


def montants_devis(lignes, remise_exceptionnelle=0.0):
    """Totaux d'un devis. La remise exceptionnelle (fraction du total HT) s'applique au total du devis :
    HT avant remise, montant de la remise, HT, TVA (0 si non applicable), TTC, bénéfice net et HT par nature.
    Le bénéfice tient compte de la remise : cotisations et commission baissent avec le prix de vente."""
    f = 1 - valider_remise_exceptionnelle(remise_exceptionnelle)
    ht_brut = sum(l["total"] for l in lignes)
    ht = ht_brut * f
    tva = round(ht * TAUX_TVA, 2)
    par_nature = {nature: 0.0 for nature in NATURES}
    for l in lignes:
        par_nature[l.get("nature", "marchandises")] += l["total"] * f
    benefice = sum(l["quantite"] * (f * (l["prix_unitaire"] - l["cotisations"] - l.get("commission", 0.0))
                                    - l["cout_revient"]) for l in lignes)
    return {"ht_brut": ht_brut, "remise": 1 - f, "remise_montant": ht_brut - ht, "ht": ht, "tva": tva,
            "ttc": ht + tva, "benefice": benefice, "par_nature": par_nature}


# ------------------------------------------------------------
#  Export CSV (séparateur « ; » et UTF-8 : s'ouvre bien dans Excel/LibreOffice)
# ------------------------------------------------------------
def exporter_csv(chemin, lignes, client="", interne=False, remise_exceptionnelle=0.0):
    """Devis client (par défaut) ou export interne avec coûts et bénéfices.
    remise_exceptionnelle : fraction appliquée au total HT du devis (0.10 = 10 %)."""
    with open(chemin, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Export interne" if interne else "Devis", date.today().strftime("%d/%m/%Y")])
        if client:
            w.writerow(["Client", client])
        w.writerow([])

        entete = ["Désignation", "Matériau", "Quantité", "Poids du lot (g)", "Durée du lot (h:min:s)",
                  "Prix unitaire HT (€)", "Remise", "Total HT (€)"]
        if interne:
            entete += ["Coût de revient unitaire (€)", "Cotisations unitaires (€)", "Commission unitaire (€)",
                       "Bénéfice unitaire (€)", "Bénéfice total (€)", "Mode de prix", "Nature"]
        if interne:
            entete.insert(2, "Imprimante")
        w.writerow(entete)

        for l in lignes:
            row = [l["designation"], l["matiere"], l["quantite"], _eur(l["poids_g"]),
                   formater_duree(l["heures"]), _eur(l["prix_unitaire"]),
                   _pct(l["remise"]) if l["remise"] else "", _eur(l["total"])]
            if interne:
                row.insert(2, l.get("imprimante") or "–")
                row += [_eur(l["cout_revient"]), _eur(l["cotisations"]), _eur(l.get("commission", 0.0)),
                        _eur(l["benefice"]), _eur(l["benefice_total"]), MODES_PRIX[l["mode"]],
                        NATURES[l.get("nature", "marchandises")]]
            w.writerow(row)

        m = montants_devis(lignes, remise_exceptionnelle)
        w.writerow([])
        if m["remise"] > 0:
            w.writerow(["TOTAL HT avant remise", "", "", "", "", "", "", _eur(m["ht_brut"])])
            w.writerow([f"Remise exceptionnelle ({_pct(m['remise'])})", "", "", "", "", "", "",
                        "-" + _eur(m["remise_montant"])])
        w.writerow(["TOTAL HT", "", "", "", "", "", "", _eur(m["ht"])])
        if TAUX_TVA > 0:
            w.writerow([f"TVA ({_pct(TAUX_TVA)})", "", "", "", "", "", "", _eur(m["tva"])])
            w.writerow(["TOTAL TTC", "", "", "", "", "", "", _eur(m["ttc"])])
        if interne:
            w.writerow(["BÉNÉFICE NET TOTAL", "", "", "", "", "", "", _eur(m["benefice"])])
        elif TAUX_TVA == 0 and MENTION_TVA:
            w.writerow([MENTION_TVA])


def _texte_remises_table(table):
    return " · ".join(f"{s}+ pièces : -{_pct(r)}" for s, r in sorted(table) if r > 0)


def texte_remises():
    catalogue, reel = _texte_remises_table(REMISES), _texte_remises_table(REMISES_REEL)
    parties = []
    if catalogue:
        parties.append("Remises (mode catalogue) : " + catalogue)
    if reel:
        parties.append("Remises (mode coût réel) : " + reel)
    return "\n".join(parties) if parties else "Aucune remise par quantité"



# ------------------------------------------------------------
#  Enregistrer / rouvrir un devis (fichier JSON)
# ------------------------------------------------------------
CLES_LIGNE = ("designation", "matiere", "quantite", "poids_g", "heures", "prix_unitaire", "remise",
              "total", "cout_revient", "cotisations", "benefice", "benefice_total", "mode", "entrees")
CLES_ENTREES = ("designation", "matiere", "quantite", "poids_g", "heures",
                "prepa_min", "finitions_min", "frais_supp")
# Champs ajoutés dans des versions plus récentes : valeur prise quand un ancien devis ne les contient pas
ENTREES_OPTIONNELLES = {"conception_min": 0.0, "plateaux": 1, "plateforme": False, "nature": "marchandises",
                        "imprimante": "", "appliquer_remises": True}


def sauver_devis(chemin, lignes, client="", meta=None):
    """Enregistre le devis (prix compris) dans un fichier JSON pour le rouvrir plus tard.
    meta : {"numero", "date", "client_adresse", "remise_exceptionnelle"} (facultatif)."""
    meta = meta or {}
    if any("entrees" not in l for l in lignes):
        raise ValueError("Une ligne du devis ne peut pas être enregistrée (saisie d'origine manquante).")
    donnees = {"format": 2, "enregistre_le": date.today().isoformat(), "client": client,
               "client_adresse": meta.get("client_adresse", ""), "numero": meta.get("numero", ""),
               "date_emission": meta.get("date", ""),
               "remise_exceptionnelle": valider_remise_exceptionnelle(meta.get("remise_exceptionnelle", 0.0)),
               "lignes": lignes}
    with open(chemin, "w", encoding="utf-8") as f:
        json.dump(donnees, f, ensure_ascii=False, indent=2)


def charger_devis(chemin):
    """Relit un devis enregistré et retourne (client, lignes, meta).
    Lève ValueError (message clair) si le fichier n'est pas un devis valide.
    Les devis enregistrés par une version plus ancienne se rouvrent normalement."""
    try:
        with open(chemin, encoding="utf-8") as f:
            donnees = json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("Ce fichier n'est pas un devis enregistré (contenu illisible).") from None
    if not isinstance(donnees, dict) or not isinstance(donnees.get("lignes"), list):
        raise ValueError("Ce fichier n'est pas un devis enregistré par ce programme.")

    for i, l in enumerate(donnees["lignes"], start=1):
        try:
            if not isinstance(l, dict) or not isinstance(l.get("entrees"), dict):
                raise ValueError
            if any(cle not in l for cle in CLES_LIGNE) or any(cle not in l["entrees"] for cle in CLES_ENTREES):
                raise ValueError
            for cle in ("poids_g", "heures", "prix_unitaire", "remise", "total", "cout_revient",
                        "cotisations", "benefice", "benefice_total"):
                l[cle] = float(l[cle])
            l["quantite"] = int(l["quantite"])
            if l["mode"] not in MODES_PRIX:
                raise ValueError
            l["commission"] = float(l.get("commission", 0.0))
            l["nature"] = l.get("nature", "marchandises")
            l["plateforme"] = bool(l.get("plateforme", False))
            l["plateaux"] = int(l.get("plateaux", 1))
            l["imprimante"] = str(l.get("imprimante", ""))
            l["appliquer_remises"] = bool(l.get("appliquer_remises", True))

            e = l["entrees"]
            for cle, defaut in ENTREES_OPTIONNELLES.items():
                e.setdefault(cle, defaut)
            for cle in ("poids_g", "heures", "prepa_min", "finitions_min", "frais_supp", "conception_min"):
                e[cle] = float(e[cle])
            e["quantite"] = int(e["quantite"])
            e["plateaux"] = int(e["plateaux"])
            e["plateforme"] = bool(e["plateforme"])
            e["imprimante"] = str(e["imprimante"])
            e["appliquer_remises"] = bool(e["appliquer_remises"])
            if l["nature"] not in NATURES or e["nature"] not in NATURES or e["plateaux"] < 1:
                raise ValueError
        except (ValueError, TypeError):
            raise ValueError(f"La ligne {i} du devis est incomplète ou abîmée.") from None
    try:
        remise_exceptionnelle = valider_remise_exceptionnelle(donnees.get("remise_exceptionnelle", 0.0))
    except (ValueError, TypeError):
        raise ValueError("La remise exceptionnelle enregistrée dans ce devis est invalide.") from None
    meta = {"numero": str(donnees.get("numero", "")), "date": str(donnees.get("date_emission", "")),
            "client_adresse": str(donnees.get("client_adresse", "")),
            "remise_exceptionnelle": remise_exceptionnelle}
    return str(donnees.get("client", "")), donnees["lignes"], meta


# ------------------------------------------------------------
#  Import du poids et de la durée depuis un fichier du trancheur
# ------------------------------------------------------------
# Formats de fichiers du trancheur pris en charge : clé, nom affiché, type d'impression, extensions.
FORMATS_TRANCHEUR = [
    {"cle": "gcode", "nom": "G-code (FDM)", "type": "fdm", "extensions": (".gcode", ".gco", ".g", ".txt")},
    {"cle": "3mf", "nom": "3mf tranché – Bambu Studio, OrcaSlicer (FDM)", "type": "fdm", "extensions": (".3mf",)},
    {"cle": "anycubic", "nom": "Anycubic Photon Workshop (résine)", "type": "resine",
     "extensions": (".pmx2", ".pwmx", ".pwma", ".pwmb", ".pwms", ".pwmo", ".pm3", ".pm3m", ".pm3r", ".pm3n", ".pm4n",
                    ".pm5", ".pm5s", ".pmsq", ".px6s", ".pws", ".pw0", ".pwx", ".dlp", ".dl2p")},
    {"cle": "chitubox", "nom": "ChiTuBox : CTB, CBDDLP, Photon (résine)", "type": "resine",
     "extensions": (".ctb", ".cbddlp", ".photon")},
    {"cle": "goo", "nom": "Elegoo / Phrozen GOO (résine)", "type": "resine", "extensions": (".goo", ".prz")},
    {"cle": "sl1", "nom": "PrusaSlicer SLA – SL1 (résine)", "type": "resine", "extensions": (".sl1", ".sl1s")},
]

# Formats reconnus mais non lisibles : extension -> explication
EXTENSIONS_NON_SUPPORTEES = {
    ".bgcode": "Le G-code binaire (.bgcode) n'est pas pris en charge : exporter en G-code texte (.gcode).",
    ".phz": "Le format Chitubox PHZ n'est pas pris en charge : exporter en .ctb ou .cbddlp, ou saisir "
            "à la main le poids et la durée affichés par le logiciel de tranchage.",
    ".fdg": "Le format Voxelab FDG n'est pas pris en charge : exporter en .ctb ou .cbddlp, ou saisir "
            "à la main le poids et la durée affichés par le logiciel de tranchage.",
    ".cws": "Le format CWS n'est pas pris en charge : saisir à la main le poids et la durée.",
    ".zcode": "Le format ZCode n'est pas pris en charge : saisir à la main le poids et la durée.",
}

MAGIQUES_CHITUBOX = {0x12FD0019: "CBDDLP / Photon", 0x12FD0086: "CTB", 0x12FD0106: "CTB v4/v5",
                     0xFF220810: "CTB (GKtwo)"}


def filtres_import(type_imp=None):
    """Filtres de types de fichiers pour la boîte « Ouvrir » (format tkinter) : d'abord tous les formats du
    type donné (par exemple la résine), puis l'autre type, puis chaque format séparément."""
    def motifs(formats):
        return " ".join("*" + ext for f in formats for ext in f["extensions"])

    ordre = [type_imp] + [t for t in TYPES_IMPRESSION if t != type_imp] if type_imp in TYPES_IMPRESSION \
        else list(TYPES_IMPRESSION)
    filtres = []
    for t in ordre:
        formats = [f for f in FORMATS_TRANCHEUR if f["type"] == t]
        if formats:
            filtres.append((f"Tous les fichiers {TYPES_IMPRESSION[t]}", motifs(formats)))
    filtres += [(f["nom"], motifs([f])) for f in FORMATS_TRANCHEUR]
    filtres.append(("Tous les fichiers", "*.*"))
    return filtres


def _duree_texte_en_heures(texte):
    """'1d 2h 3m 4s' -> heures décimales (None si ce n'est pas une durée)."""
    trouve = re.fullmatch(r"\s*(?:(\d+)\s*d\s*)?(?:(\d+)\s*h\s*)?(?:(\d+)\s*m\s*)?(?:(\d+)\s*s\s*)?", texte, re.I)
    if not trouve or not any(trouve.groups()):
        return None
    jours, h, mn, sec = (int(x) if x else 0 for x in trouve.groups())
    return jours * 24 + h + mn / 60 + sec / 3600


def _somme_nombres(texte):
    return sum(float(x) for x in re.findall(r"\d+(?:\.\d+)?", texte))


def analyser_gcode(texte):
    """Cherche le poids (g) et la durée (h) dans les commentaires d'un G-code.
    Retourne {"poids_g", "heures", "format", "notes"} (None si l'information est absente)."""
    notes = []

    heures = None
    for motif in (r"total estimated time:\s*([0-9dhms \t]+)",                         # Bambu Studio, OrcaSlicer
                  r"estimated printing time \(normal mode\)\s*=\s*([0-9dhms \t]+)"):  # PrusaSlicer, SuperSlicer
        trouve = re.search(motif, texte, re.I)
        if trouve:
            heures = _duree_texte_en_heures(trouve.group(1))
            if heures is not None:
                break
    if heures is None:
        trouve = re.search(r"^;\s*TIME:\s*(\d+(?:\.\d+)?)", texte, re.I | re.M)       # Cura (en secondes)
        if trouve:
            heures = float(trouve.group(1)) / 3600

    poids = None
    for motif in (r"total filament weight \[g\]\s*[:=]\s*([0-9., \t]+)",              # Bambu Studio, OrcaSlicer
                  r"total filament used \[g\]\s*[:=]\s*([0-9., \t]+)",                 # PrusaSlicer récent
                  r"^;\s*filament used \[g\]\s*[:=]\s*([0-9., \t]+)"):                 # PrusaSlicer, SuperSlicer
        trouve = re.search(motif, texte, re.I | re.M)
        if trouve:
            poids = _somme_nombres(trouve.group(1))
            break
    if poids is None:                                                                  # Cura : longueur seulement
        trouve = re.search(r"^;\s*Filament used:\s*([0-9.]+)\s*m\b", texte, re.I | re.M)
        if trouve:
            longueur_cm = float(trouve.group(1)) * 100
            poids = math.pi * (0.175 / 2) ** 2 * longueur_cm * 1.24
            notes.append("Poids estimé à partir de la longueur de filament "
                         "(1,75 mm, densité 1,24 g/cm³ : PLA) : à vérifier.")

    format_ = "G-code"
    for nom, motif in (("OrcaSlicer", "orcaslicer"), ("Bambu Studio", "bambustudio"),
                       ("PrusaSlicer", "prusaslicer"), ("SuperSlicer", "superslicer"),
                       ("Cura", "cura_steamengine|generated with cura")):
        if re.search(motif, texte[:20000], re.I):
            format_ = f"G-code {nom}"
            break
    return {"poids_g": poids, "heures": heures, "format": format_, "notes": notes}


def _lire_3mf(chemin):
    """Lit un .3mf déjà tranché (Bambu Studio, OrcaSlicer) : durée et poids de chaque plaque."""
    try:
        with zipfile.ZipFile(chemin) as z:
            noms = [n for n in z.namelist() if n.lower().endswith("slice_info.config")]
            if not noms:
                raise ValueError("Ce fichier 3mf ne contient pas de données de tranchage : dans Bambu Studio / "
                                 "OrcaSlicer, trancher la plaque puis l'exporter « tranchée » (.gcode.3mf).")
            contenu = z.read(noms[0])
    except zipfile.BadZipFile:
        raise ValueError("Ce fichier 3mf est illisible.") from None
    try:
        racine = ET.fromstring(contenu)
    except ET.ParseError:
        raise ValueError("Les données de tranchage de ce fichier 3mf sont illisibles.") from None

    secondes, poids, plaques = 0.0, 0.0, 0
    for plaque in racine.iter("plate"):
        meta = {m.get("key"): m.get("value") for m in plaque.findall("metadata")}
        try:
            duree = float(meta["prediction"])
        except (KeyError, TypeError, ValueError):
            continue
        try:
            p = float(meta["weight"])
        except (KeyError, TypeError, ValueError):
            try:
                p = sum(float(f.get("used_g") or 0) for f in plaque.findall("filament"))
            except ValueError:
                p = 0.0
        secondes += duree
        poids += p
        plaques += 1
    if not plaques:
        raise ValueError("Aucune durée de tranchage trouvée dans ce fichier 3mf.")
    notes = [f"{plaques} plaques additionnées."] if plaques > 1 else []
    return {"poids_g": poids, "heures": secondes / 3600, "format": "3mf Bambu Studio / OrcaSlicer", "notes": notes}


def _lire_gcode(chemin):
    """G-code texte : seuls le début et la fin du fichier sont lus (les informations sont dans les commentaires)."""
    taille = 400_000
    with open(chemin, "rb") as f:
        f.seek(0, os.SEEK_END)
        fin = f.tell()
        f.seek(0)
        if fin <= 2 * taille:
            brut = f.read()
        else:
            tete = f.read(taille)
            f.seek(fin - taille)
            brut = tete + b"\n" + f.read()
    return analyser_gcode(brut.decode("utf-8", errors="ignore"))


def _plausible(valeur, maximum):
    """La valeur si c'est un nombre fini, positif et raisonnable (sinon None : champ absent ou illisible)."""
    return valeur if isinstance(valeur, (int, float)) and math.isfinite(valeur) and 0 < valeur <= maximum else None


def _resultat_resine(nom_format, secondes, volume_ml, poids_fichier_g, machine=""):
    """Résultat d'un fichier de résine : le poids est calculé avec le volume lu et la densité réglée dans les
    options (le logiciel de tranchage utilise sa propre densité) ; à défaut, le poids du fichier."""
    secondes = _plausible(secondes, 10_000_000)
    volume_ml = _plausible(volume_ml, 100_000)
    poids_fichier_g = _plausible(poids_fichier_g, 200_000)
    notes = []
    poids = None
    if volume_ml:
        poids = volume_ml * DENSITE_RESINE
        notes.append(f"Poids calculé : volume {_nombre_txt(round(volume_ml, 2))} ml × densité "
                     f"{_nombre_txt(DENSITE_RESINE)} g/ml (réglable dans Options)."
                     + (f" Le fichier indique {_nombre_txt(round(poids_fichier_g, 2))} g." if poids_fichier_g else ""))
    elif poids_fichier_g:
        poids = poids_fichier_g
        notes.append("Poids lu directement dans le fichier.")
    return {"poids_g": poids, "heures": secondes / 3600 if secondes else None, "format": nom_format,
            "notes": notes, "type": "resine", "machine": machine}


def _lire_anycubic(chemin):
    """Anycubic Photon Workshop (.pmx2, .pwmx, .pwma, .pwmb, …) : table « HEADER » du fichier
    (durée d'impression en secondes, volume en ml, poids) ; nom de la machine dans la table « MACHINE »."""
    with open(chemin, "rb") as f:
        debut = f.read(48)
        if len(debut) < 24 or not debut.startswith(b"ANYCUBIC"):
            raise ValueError("Ce fichier n'est pas un fichier Anycubic Photon Workshop valide "
                             "(marqueur « ANYCUBIC » absent).")
        version, _, adresse_entete = struct.unpack_from("<III", debut, 12)
        f.seek(adresse_entete)
        bloc = f.read(16 + 72)
        if not bloc.startswith(b"HEADER"):
            raise ValueError("L'en-tête de ce fichier Anycubic est illisible.")
        corps = bloc[16:]

        def champ(format_, decalage):
            if len(corps) < decalage + struct.calcsize(format_):
                return None
            return struct.unpack_from(format_, corps, decalage)[0]

        volume, poids, secondes = champ("<f", 36), champ("<f", 52), champ("<I", 68)
        machine = ""
        if version >= 516 and len(debut) >= 48:
            adresse_machine = struct.unpack_from("<I", debut, 44)[0]
            if adresse_machine:
                f.seek(adresse_machine)
                table = f.read(16 + 96)
                if table.startswith(b"MACHINE"):
                    machine = table[16:112].split(b"\x00")[0].decode("utf-8", errors="ignore").strip()
    return _resultat_resine("Anycubic Photon Workshop", secondes, volume, poids, machine)


def _lire_chitubox(chemin):
    """ChiTuBox (.ctb, .cbddlp, .photon) : durée d'impression en secondes dans l'en-tête, volume et poids
    dans les paramètres d'impression."""
    with open(chemin, "rb") as f:
        entete = f.read(112)
        if len(entete) < 88:
            raise ValueError("Ce fichier n'est pas un fichier ChiTuBox valide (trop court).")
        magique, version = struct.unpack_from("<II", entete, 0)
        if magique not in MAGIQUES_CHITUBOX:
            raise ValueError("Ce fichier n'est pas un fichier ChiTuBox valide (marqueur inconnu).")
        secondes = struct.unpack_from("<I", entete, 76)[0]
        adresse_parametres = struct.unpack_from("<I", entete, 84)[0]
        volume = poids = None
        if adresse_parametres:
            f.seek(adresse_parametres)
            parametres = f.read(28)
            if len(parametres) >= 28:
                volume, poids = struct.unpack_from("<ff", parametres, 20)
    return _resultat_resine(f"ChiTuBox {MAGIQUES_CHITUBOX[magique]} (version {version})", secondes, volume, poids)


# En-tête .goo (Elegoo, Phrozen) : champs numériques après les deux aperçus d'image, en gros-boutiste
_GOO_APERCUS = 194 + 116 * 116 * 2 + 2 + 290 * 290 * 2 + 2
_GOO_CHAMPS = ">IHHBB5fB8fI16fHHBI3f"


def _lire_goo(chemin):
    """Elegoo / Phrozen GOO : durée d'impression (secondes), poids et volume dans l'en-tête."""
    with open(chemin, "rb") as f:
        debut = f.read(194)
        if len(debut) < 194 or debut[4:12] != b"\x07\x00\x00\x00DLP\x00":
            raise ValueError("Ce fichier n'est pas un fichier GOO valide (marqueur absent).")
        machine = debut[92:124].split(b"\x00")[0].decode("utf-8", errors="ignore").strip()
        f.seek(_GOO_APERCUS)
        corps = f.read(struct.calcsize(_GOO_CHAMPS))
    if len(corps) < struct.calcsize(_GOO_CHAMPS):
        raise ValueError("L'en-tête de ce fichier GOO est incomplet.")
    valeurs = struct.unpack(_GOO_CHAMPS, corps)
    secondes, volume_mm3, grammes = valeurs[-4], valeurs[-3], valeurs[-2]
    if _plausible(grammes, 200_000):
        return _resultat_resine("Elegoo / Phrozen GOO", secondes, None, grammes, machine)
    return _resultat_resine("Elegoo / Phrozen GOO", secondes, volume_mm3 / 1000, None, machine)


def _lire_sl1(chemin):
    """PrusaSlicer SLA (.sl1, .sl1s) : archive zip dont le fichier config.ini donne printTime (secondes)
    et usedMaterial (ml)."""
    try:
        with zipfile.ZipFile(chemin) as z:
            nom = next((n for n in z.namelist() if n.lower() == "config.ini"), None)
            if nom is None:
                raise ValueError("Ce fichier SL1 ne contient pas de fichier config.ini.")
            texte = z.read(nom).decode("utf-8", errors="ignore")
    except zipfile.BadZipFile:
        raise ValueError("Ce fichier SL1 est illisible.") from None
    valeurs = {}
    for ligne in texte.splitlines():
        cle, egal, valeur = ligne.partition("=")
        if egal:
            valeurs[cle.strip().lower()] = valeur.strip()

    def nombre_ini(cle):
        try:
            return float(valeurs[cle])
        except (KeyError, ValueError):
            return None

    return _resultat_resine("PrusaSlicer SL1", nombre_ini("printtime"), nombre_ini("usedmaterial"), None,
                            valeurs.get("printermodel", ""))


def detecter_format(chemin):
    """Clé du format d'un fichier du trancheur : d'après son extension, puis d'après son contenu."""
    extension = os.path.splitext(chemin)[1].lower()
    for f in FORMATS_TRANCHEUR:
        if extension in f["extensions"]:
            return f["cle"]
    with open(chemin, "rb") as fichier:
        debut = fichier.read(16)
    if debut.startswith(b"ANYCUBIC"):
        return "anycubic"
    if len(debut) >= 4 and struct.unpack("<I", debut[:4])[0] in MAGIQUES_CHITUBOX:
        return "chitubox"
    if debut[4:12] == b"\x07\x00\x00\x00DLP\x00":
        return "goo"
    if debut.startswith(b"PK"):
        try:
            with zipfile.ZipFile(chemin) as z:
                noms = [n.lower() for n in z.namelist()]
            if "config.ini" in noms:
                return "sl1"
            if any(n.endswith("slice_info.config") for n in noms):
                return "3mf"
        except zipfile.BadZipFile:
            pass
    return "gcode"


_LECTEURS = {"gcode": _lire_gcode, "3mf": _lire_3mf, "anycubic": _lire_anycubic, "chitubox": _lire_chitubox,
             "goo": _lire_goo, "sl1": _lire_sl1}


def lire_fichier_trancheur(chemin, format_=None):
    """Lit le poids (g) et la durée (h) d'un fichier du trancheur.
    FDM : G-code texte (Bambu Studio, OrcaSlicer, PrusaSlicer, Cura…) et .3mf tranché.
    Résine : Anycubic Photon Workshop (.pmx2, .pwmx…), ChiTuBox (.ctb, .cbddlp, .photon), Elegoo/Phrozen (.goo),
    PrusaSlicer SLA (.sl1).
    format_ : clé d'un format de FORMATS_TRANCHEUR pour imposer le lecteur (sinon détection automatique).
    Retourne {"poids_g", "heures", "format", "type", "machine", "notes"}.
    Lève ValueError (message clair) si le fichier est illisible ou sans information."""
    extension = os.path.splitext(chemin)[1].lower()
    if format_ is None and extension in EXTENSIONS_NON_SUPPORTEES:
        raise ValueError(EXTENSIONS_NON_SUPPORTEES[extension])
    cle = format_ or detecter_format(chemin)
    if cle not in _LECTEURS:
        raise ValueError(f"Format de fichier inconnu : {cle}")
    resultat = _LECTEURS[cle](chemin)
    type_format = next(f["type"] for f in FORMATS_TRANCHEUR if f["cle"] == cle)
    resultat.setdefault("type", type_format)
    resultat.setdefault("machine", "")
    if resultat["poids_g"] is None and resultat["heures"] is None:
        if type_format == "resine":
            raise ValueError("Aucun poids ni aucune durée trouvés dans ce fichier. Le fichier a-t-il bien été "
                             "enregistré par le logiciel de tranchage de la résine ?")
        raise ValueError("Aucun poids ni aucune durée trouvés dans ce fichier. Est-ce bien un G-code exporté par "
                         "le trancheur ? (Ces informations se trouvent dans les commentaires, au début ou à la fin.)")
    if resultat["poids_g"] is None:
        resultat["notes"].append("Poids non trouvé dans le fichier : à saisir à la main.")
    if resultat["heures"] is None:
        resultat["notes"].append("Durée non trouvée dans le fichier : à saisir à la main.")
    return resultat


def _normaliser(texte):
    return re.sub(r"[^a-z0-9]", "", str(texte).lower())


def imprimante_correspondante(machine, type_imp=None):
    """Nom de l'imprimante configurée qui correspond au nom de machine lu dans un fichier
    (« Photon Mono X2 » ~ « Anycubic Photon Mono X2 »), ou None."""
    cible = _normaliser(machine)
    if len(cible) < 3:
        return None
    for nom, p in IMPRIMANTES.items():
        if type_imp and p["type"] != type_imp:
            continue
        candidat = _normaliser(nom)
        if len(candidat) >= 3 and (candidat in cible or cible in candidat):
            return nom
    return None


# ------------------------------------------------------------
#  Journal des ventes, suivi des seuils et numérotation des devis
# ------------------------------------------------------------
def _donnees_vides():
    return {"ventes": [], "numerotation": {"annee": 0, "dernier": 0}}


def _valider_donnees(brut):
    if not isinstance(brut, dict) or not isinstance(brut.get("ventes"), list):
        raise ValueError
    ventes = []
    for v in brut["ventes"]:
        date.fromisoformat(str(v["date"]))
        if v["nature"] not in NATURES:
            raise ValueError
        ventes.append({"id": str(v.get("id") or uuid.uuid4().hex[:8]), "date": str(v["date"]),
                       "client": str(v.get("client", "")), "libelle": str(v.get("libelle", "")),
                       "nature": v["nature"], "montant_ht": float(v["montant_ht"]),
                       "devis": str(v.get("devis", ""))})
    num = brut.get("numerotation", {})
    return {"ventes": ventes, "numerotation": {"annee": int(num.get("annee", 0)), "dernier": int(num.get("dernier", 0))}}


def charger_donnees(chemin=None):
    """Charge le journal des ventes et le compteur de devis. Pas de fichier = journal vide.
    Si le fichier est illisible, il est mis de côté (« .illisible ») et une ValueError l'explique ;
    l'appelant continue alors avec un journal vide."""
    chemin = chemin or FICHIER_DONNEES
    try:
        with open(chemin, encoding="utf-8") as f:
            brut = json.load(f)
        return _valider_donnees(brut)
    except FileNotFoundError:
        return _donnees_vides()
    except (ValueError, KeyError, TypeError, AttributeError):    # contenu invalide (JSON ou structure)
        try:
            os.replace(chemin, chemin + ".illisible")
        except OSError:
            pass
        raise ValueError("Le journal des ventes était illisible : il a été conservé sous le nom « "
                         f"{os.path.basename(chemin)}.illisible » et un journal vide est utilisé.") from None


def sauver_donnees(donnees, chemin=None):
    with open(chemin or FICHIER_DONNEES, "w", encoding="utf-8") as f:
        json.dump(donnees, f, ensure_ascii=False, indent=2)


def lire_date(texte):
    """'08/12/2026' ou '2026-12-08' -> '2026-12-08' (ValueError si la date est invalide)."""
    t = str(texte).strip()
    for motif, ordre in ((r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", "jma"), (r"(\d{4})-(\d{1,2})-(\d{1,2})", "amj")):
        trouve = re.fullmatch(motif, t)
        if trouve:
            a, b, c = (int(x) for x in trouve.groups())
            try:
                return (date(c, b, a) if ordre == "jma" else date(a, b, c)).isoformat()
            except ValueError:
                break
    raise ValueError("Date invalide (format attendu : JJ/MM/AAAA).")


def date_fr(iso):
    """'2026-12-08' -> '08/12/2026'"""
    return date.fromisoformat(iso).strftime("%d/%m/%Y")


def ajouter_vente(donnees, date_iso, client, libelle, nature, montant_ht, devis=""):
    """Ajoute une vente (montant HT encaissé) au journal. Lève ValueError si une donnée est invalide."""
    date.fromisoformat(date_iso)
    if nature not in NATURES:
        raise ValueError("Nature de la vente inconnue.")
    montant_ht = float(montant_ht)
    if montant_ht <= 0:
        raise ValueError("Le montant doit être supérieur à 0.")
    vente = {"id": uuid.uuid4().hex[:8], "date": date_iso, "client": str(client).strip(),
             "libelle": str(libelle).strip(), "nature": nature, "montant_ht": round(montant_ht, 2),
             "devis": str(devis).strip()}
    donnees["ventes"].append(vente)
    return vente


def supprimer_ventes(donnees, ids):
    ids = set(ids)
    donnees["ventes"][:] = [v for v in donnees["ventes"] if v["id"] not in ids]


def ventes_annee(donnees, annee):
    """Ventes d'une année civile, triées par date."""
    return sorted((v for v in donnees["ventes"] if v["date"].startswith(f"{int(annee):04d}-")),
                  key=lambda v: v["date"])


def ca_annee(ventes):
    """Chiffre d'affaires HT d'une liste de ventes : total et par nature."""
    ca = {"total": 0.0, "marchandises": 0.0, "services": 0.0, "nombre": len(ventes)}
    for v in ventes:
        ca[v["nature"]] += v["montant_ht"]
        ca["total"] += v["montant_ht"]
    return ca


TRIMESTRES = {1: "T1 (janv.–mars)", 2: "T2 (avr.–juin)", 3: "T3 (juil.–sept.)", 4: "T4 (oct.–déc.)"}


def trimestre_de(date_iso):
    """'2026-05-17' -> 2 (trimestres civils : T1 janvier-mars, T2 avril-juin, T3 juillet-septembre, T4 octobre-décembre)"""
    return (int(date_iso[5:7]) - 1) // 3 + 1


def ventes_periode(donnees, annee, trimestre=None):
    """Ventes d'une année, ou d'un seul trimestre de cette année (1 à 4), triées par date."""
    ventes = ventes_annee(donnees, annee)
    return ventes if trimestre is None else [v for v in ventes if trimestre_de(v["date"]) == trimestre]


def ca_par_trimestre(ventes):
    """Chiffre d'affaires HT de chaque trimestre pour une liste de ventes d'une même année :
    {1: {...}, 2: {...}, 3: {...}, 4: {...}} (même structure que ca_annee)."""
    return {t: ca_annee([v for v in ventes if trimestre_de(v["date"]) == t]) for t in TRIMESTRES}


def _barre(nom, ca, seuil, majore=None):
    pct = ca / seuil if seuil > 0 else 0.0
    reste = max(0.0, seuil - ca)
    if majore is not None and ca >= majore:
        etat, message = "depasse", "Seuil majoré dépassé : la TVA devient due en cours d'année (à vérifier)."
    elif ca >= seuil:
        if majore is None:
            etat, message = "depasse", "Plafond dépassé : les règles de sortie du régime micro sont à vérifier."
        else:
            etat, message = "tolerance", "Seuil de base dépassé : tolérance jusqu'au seuil majoré (à vérifier)."
    elif pct >= ALERTE_SEUIL:
        etat, message = "proche", f"Attention : il reste {eur_fr(reste)} avant le seuil."
    else:
        etat, message = "ok", f"Il reste {eur_fr(reste)} avant le seuil."
    return {"nom": nom, "ca": ca, "seuil": seuil, "majore": majore, "pct": pct,
            "reste": reste, "etat": etat, "message": message}


def suivi_seuils(ca):
    """Compare le chiffre d'affaires de l'année aux plafonds de la micro-entreprise et aux seuils de
    franchise de TVA. En activité mixte, le CA mixte (marchandises + services) et la part de services sont
    suivis séparément."""
    return [
        _barre("Plafond micro-entreprise – CA mixte", ca["total"], SEUIL_MICRO_VENTES),
        _barre("Plafond micro-entreprise – prestations de services", ca["services"], SEUIL_MICRO_SERVICES),
        _barre("Franchise de TVA – CA mixte", ca["total"], SEUIL_TVA_VENTES, SEUIL_TVA_VENTES_MAJORE),
        _barre("Franchise de TVA – prestations de services", ca["services"],
               SEUIL_TVA_SERVICES, SEUIL_TVA_SERVICES_MAJORE),
    ]


def exporter_journal_csv(chemin, donnees, annee):
    """Exporte les ventes d'une année et le suivi des seuils (CSV pour Excel/LibreOffice)."""
    ventes = ventes_annee(donnees, annee)
    ca = ca_annee(ventes)
    with open(chemin, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Journal des ventes", annee])
        w.writerow([])
        w.writerow(["Date", "Client", "Libellé", "Nature", "Montant HT (€)", "Devis"])
        for v in ventes:
            w.writerow([date_fr(v["date"]), v["client"], v["libelle"], NATURES[v["nature"]],
                        _eur(v["montant_ht"]), v["devis"]])
        w.writerow([])
        w.writerow(["CA mixte HT", "", "", "", _eur(ca["total"])])
        w.writerow(["dont ventes de marchandises", "", "", "", _eur(ca["marchandises"])])
        w.writerow(["dont prestations de services", "", "", "", _eur(ca["services"])])
        w.writerow([])
        w.writerow(["CA par trimestre", "Ventes", "Marchandises (€)", "Services (€)", "CA mixte (€)"])
        for trimestre, ca_t in ca_par_trimestre(ventes).items():
            w.writerow([TRIMESTRES[trimestre], ca_t["nombre"], _eur(ca_t["marchandises"]), _eur(ca_t["services"]),
                        _eur(ca_t["total"])])
        w.writerow([])
        w.writerow(["Suivi des seuils", "CA concerné (€)", "Seuil (€)", "Part du seuil", "Reste (€)"])
        for b in suivi_seuils(ca):
            w.writerow([b["nom"], _eur(b["ca"]), _eur(b["seuil"]), _pct1(b["pct"]), _eur(b["reste"])])


def numero_devis(donnees, aujourd_hui=None, reserver=False):
    """Numéro de devis « PREFIXE-AAAA-NNNN », le compteur repartant de 1 chaque année.
    reserver=False : simple aperçu du prochain numéro ; reserver=True : le numéro est consommé
    (penser à enregistrer les données ensuite)."""
    jour = aujourd_hui or date.today()
    num = donnees["numerotation"]
    suivant = (num["dernier"] if num["annee"] == jour.year else 0) + 1
    if reserver:
        num["annee"], num["dernier"] = jour.year, suivant
    return f"{ENTREPRISE['prefixe'] or 'DEV'}-{jour.year}-{suivant:04d}"


# ------------------------------------------------------------
#  Devis imprimable (page HTML à imprimer ou à enregistrer en PDF depuis le navigateur)
# ------------------------------------------------------------
_MODELE_DEVIS = """<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Devis @@NUMERO@@</title>
<style>
  @page { size: A4; margin: 14mm; }
  * { box-sizing: border-box; }
  body { font-family: Arial, Helvetica, sans-serif; color: #1f2933; font-size: 13px; line-height: 1.45;
         max-width: 820px; margin: 24px auto; padding: 0 16px; }
  .bouton { float: right; padding: 8px 14px; font-size: 13px; cursor: pointer; }
  header { display: flex; justify-content: space-between; gap: 24px; border-bottom: 2px solid #1f2933;
           padding-bottom: 14px; margin-bottom: 18px; }
  .emetteur { max-width: 55%; }
  .titre { text-align: right; }
  h1 { margin: 0 0 4px; font-size: 26px; letter-spacing: 2px; }
  h2 { font-size: 12px; text-transform: uppercase; letter-spacing: 1px; color: #52606d; margin: 0 0 6px; }
  .client { margin-bottom: 18px; padding: 10px 12px; background: #f5f7fa; border-radius: 4px; }
  table { width: 100%; border-collapse: collapse; margin-bottom: 14px; }
  th { text-align: left; font-size: 12px; color: #52606d; border-bottom: 2px solid #cbd2d9; padding: 6px 8px; }
  td { padding: 8px; border-bottom: 1px solid #e4e7eb; vertical-align: top; }
  .n { text-align: right; white-space: nowrap; }
  th.n { text-align: right; }
  .sous { color: #7b8794; font-size: 11px; }
  .totaux { width: 48%; margin-left: auto; }
  .totaux td { border: none; padding: 4px 8px; }
  .totaux tr.fort td { font-weight: bold; font-size: 15px; border-top: 2px solid #1f2933; }
  .mention, .conditions { color: #52606d; font-size: 12px; margin: 8px 0; }
  .signature { margin-top: 28px; border: 1px solid #cbd2d9; border-radius: 4px; padding: 10px 12px; height: 90px; }
  @media print { .bouton { display: none; } body { margin: 0; max-width: none; padding: 0; } }
</style>
</head>
<body>
<button class="bouton" onclick="window.print()">Imprimer / Enregistrer en PDF</button>
<header>
  <div class="emetteur">@@EMETTEUR@@</div>
  <div class="titre">
    <h1>DEVIS</h1>
    N° @@NUMERO@@<br>
    Date : @@DATE@@<br>
    Valable jusqu'au : @@VALIDITE@@
  </div>
</header>
<div class="client"><h2>Client</h2>@@CLIENT@@</div>
<table>
  <thead><tr><th>Désignation</th><th class="n">Qté</th><th class="n">Prix unitaire HT</th><th class="n">Remise</th><th class="n">Total HT</th></tr></thead>
  <tbody>
@@LIGNES@@
  </tbody>
</table>
<table class="totaux">
@@TOTAUX@@
</table>
@@MENTION@@
<p class="conditions">@@CONDITIONS@@</p>
<div class="signature">Bon pour accord, date et signature du client :</div>
</body>
</html>
"""


def generer_devis_html(lignes, client="", client_adresse="", numero="", date_emission=None,
                       remise_exceptionnelle=0.0):
    """Page HTML d'un devis, avec les informations de l'entreprise (onglet Options), le numéro,
    la date d'émission et la durée de validité. Tout le texte saisi est protégé (html.escape)."""
    esc = html.escape
    e = ENTREPRISE
    emission = date_emission or date.today()
    validite = emission + timedelta(days=int(VALIDITE_JOURS))
    m = montants_devis(lignes, remise_exceptionnelle)

    nom_entreprise = e["nom"] or "Nom de l’entreprise (à renseigner dans Options)"
    emetteur = [f"<strong>{esc(nom_entreprise)}</strong>"]
    if e["adresse"]:
        emetteur.append(esc(e["adresse"]))
    if e["siret"]:
        emetteur.append("SIRET : " + esc(e["siret"]))
    if e["contact"]:
        emetteur.append(esc(e["contact"]))

    destinataire = [f"<strong>{esc(client)}</strong>" if client else "&nbsp;"]
    if client_adresse:
        destinataire.append(esc(client_adresse))

    lignes_html = []
    for l in lignes:
        remise = "−" + _pct(l["remise"]) if l["remise"] else ""
        lignes_html.append(
            f"    <tr><td>{esc(l['designation'])}<div class=\"sous\">{esc(l['matiere'])}</div></td>"
            f"<td class=\"n\">{l['quantite']}</td><td class=\"n\">{eur_fr(l['prix_unitaire'])}</td>"
            f"<td class=\"n\">{remise}</td><td class=\"n\">{eur_fr(l['total'])}</td></tr>")

    totaux = []
    if m["remise"] > 0:
        totaux.append(f"  <tr><td>Total HT avant remise</td><td class=\"n\">{eur_fr(m['ht_brut'])}</td></tr>")
        totaux.append(f"  <tr><td>Remise exceptionnelle ({_pct(m['remise'])})</td>"
                      f"<td class=\"n\">−{eur_fr(m['remise_montant'])}</td></tr>")
    totaux.append(f"  <tr><td>Total HT</td><td class=\"n\">{eur_fr(m['ht'])}</td></tr>")
    if TAUX_TVA > 0:
        totaux.append(f"  <tr><td>TVA ({_pct(TAUX_TVA)})</td><td class=\"n\">{eur_fr(m['tva'])}</td></tr>")
        totaux.append(f"  <tr class=\"fort\"><td>Total TTC</td><td class=\"n\">{eur_fr(m['ttc'])}</td></tr>")
    else:
        totaux[-1] = totaux[-1].replace("<tr>", "<tr class=\"fort\">", 1)
    mention = f"<p class=\"mention\">{esc(MENTION_TVA)}</p>" if TAUX_TVA == 0 and MENTION_TVA else ""

    remplacements = {
        "@@NUMERO@@": esc(numero or "(non numéroté)"),
        "@@EMETTEUR@@": "<br>".join(emetteur),
        "@@DATE@@": emission.strftime("%d/%m/%Y"),
        "@@VALIDITE@@": validite.strftime("%d/%m/%Y"),
        "@@CLIENT@@": "<br>".join(destinataire),
        "@@LIGNES@@": "\n".join(lignes_html),
        "@@TOTAUX@@": "\n".join(totaux),
        "@@MENTION@@": mention,
        "@@CONDITIONS@@": esc(e["conditions"]),
    }
    page = _MODELE_DEVIS
    for cle, valeur in remplacements.items():
        page = page.replace(cle, valeur)
    return page



# ------------------------------------------------------------
#  Interface graphique (tkinter, inclus avec Python)
# ------------------------------------------------------------
TITRE_FENETRE = "Calculateur de prix – impressions 3D"


def _cle_nature(libelle):
    """'Prestation de services' -> 'services' (par défaut : marchandises)"""
    return next((cle for cle, lib in NATURES.items() if lib == libelle), "marchandises")


def lancer_gui(acces=None):
    """Lance l'interface. Le paramètre `acces` (un dictionnaire) sert aux tests : il reçoit les variables
    et fonctions internes de la fenêtre, qui n'est alors pas affichée."""
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox

    racine = tk.Tk()
    racine.title(TITRE_FENETRE)

    onglets = ttk.Notebook(racine)
    onglets.pack(fill="both", expand=True)
    onglet_devis = ttk.Frame(onglets, padding=5)
    onglet_ventes = ttk.Frame(onglets, padding=5)
    onglet_options = ttk.Frame(onglets, padding=5)
    onglets.add(onglet_devis, text="Devis")
    onglets.add(onglet_ventes, text="Ventes")
    onglets.add(onglet_options, text="Options")

    lignes = []
    meta = {"numero": "", "date": ""}        # numéro et date d'émission du devis en cours
    try:
        donnees = charger_donnees()          # journal des ventes + compteur des numéros de devis
    except (OSError, ValueError) as e:
        messagebox.showerror("Journal des ventes", str(e))
        donnees = _donnees_vides()

    # ====================== ONGLET DEVIS ======================
    v = {
        "designation": tk.StringVar(),
        "matiere": tk.StringVar(value=next(iter(MATIERES))),
        "imprimante": tk.StringVar(),
        "nature": tk.StringVar(value=NATURES["marchandises"]),
        "quantite": tk.StringVar(value="1"),
        "plateaux": tk.StringVar(value="1"),
        "poids": tk.StringVar(value="50"),
        "h": tk.StringVar(value="2"),
        "min": tk.StringVar(value="0"),
        "sec": tk.StringVar(value="0"),
        "prepa": tk.StringVar(value="10"),
        "conception": tk.StringVar(value="0"),
        "finitions": tk.StringVar(value="5"),
        "frais": tk.StringVar(value="0"),
    }
    plateforme = tk.BooleanVar(value=False)
    appliquer_remises = tk.BooleanVar(value=True)
    remise_exc = tk.StringVar(value="0")          # remise exceptionnelle sur le total du devis, en %
    client = tk.StringVar()
    client_adresse = tk.StringVar()
    apercu = tk.StringVar()
    total_txt = tk.StringVar(value="Devis vide")
    numero_txt = tk.StringVar()
    edition_txt = tk.StringVar()
    edition = {"index": None}                # ligne du devis en cours de modification
    remises_txt = tk.StringVar(value=texte_remises())

    form = ttk.LabelFrame(onglet_devis, text="Nouvelle ligne", padding=10)
    form.grid(row=0, column=0, rowspan=2, sticky="nsew", padx=10, pady=10)

    libelles = [
        ("Désignation", "designation"),
        ("Matériau", "matiere"),
        ("Imprimante", "imprimante"),
        ("Nature de l'activité", "nature"),
        ("Quantité (pièces)", "quantite"),
        ("Nombre de plateaux", "plateaux"),
        ("Poids total du lot (g)", "poids"),
        ("Durée totale du lot", "heures"),
        ("Préparation par plateau (min)", "prepa"),
        ("Conception du lot (min)", "conception"),
        ("Finitions par pièce (min)", "finitions"),
        ("Frais supp. par pièce (€)", "frais"),
    ]
    cb_matiere = cb_imprimante = None
    for i, (texte, cle) in enumerate(libelles):
        ttk.Label(form, text=texte).grid(row=i, column=0, sticky="w", pady=2)
        if cle == "matiere":
            cb_matiere = ttk.Combobox(form, textvariable=v[cle], values=list(MATIERES),
                                      state="readonly", width=22)
            widget = cb_matiere
        elif cle == "imprimante":
            cb_imprimante = ttk.Combobox(form, textvariable=v[cle], values=[], state="readonly", width=22)
            widget = cb_imprimante
        elif cle == "nature":
            widget = ttk.Combobox(form, textvariable=v[cle], values=list(NATURES.values()),
                                  state="readonly", width=22)
        elif cle == "heures":
            widget = ttk.Frame(form)
            for sous_cle, unite in (("h", "h"), ("min", "min"), ("sec", "s")):
                ttk.Entry(widget, textvariable=v[sous_cle], width=5).pack(side="left")
                ttk.Label(widget, text=unite).pack(side="left", padx=(2, 10))
        else:
            widget = ttk.Entry(form, textvariable=v[cle], width=24)
        widget.grid(row=i, column=1, padx=(10, 0), pady=2)

    n = len(libelles)
    ttk.Checkbutton(form, text="Vente via une plateforme (commission)", variable=plateforme).grid(
        row=n, column=0, columnspan=2, sticky="w", pady=(4, 0))
    ttk.Checkbutton(form, text="Appliquer les remises par quantité", variable=appliquer_remises).grid(
        row=n + 1, column=0, columnspan=2, sticky="w", pady=(2, 0))
    ttk.Label(form, textvariable=remises_txt, foreground="gray", justify="left").grid(
        row=n + 2, column=0, columnspan=2, sticky="w", pady=(8, 0))
    ttk.Label(form, textvariable=apercu, justify="left", font=("TkDefaultFont", 10, "bold")).grid(
        row=n + 3, column=0, columnspan=2, sticky="w", pady=(8, 0))
    ttk.Button(form, text="Importer depuis le trancheur…", command=lambda: importer_trancheur()).grid(
        row=n + 4, column=0, columnspan=2, sticky="w", pady=(10, 0))
    ttk.Label(form, textvariable=edition_txt, foreground="#b45309", wraplength=330, justify="left").grid(
        row=n + 5, column=0, columnspan=2, sticky="w", pady=(6, 0))

    def lire():
        """Relit le formulaire (ValueError si une valeur est invalide)."""
        heures, minutes, secondes = nombre(v["h"].get()), nombre(v["min"].get()), nombre(v["sec"].get())
        saisie = dict(
            designation=v["designation"].get().strip(),
            matiere=v["matiere"].get(),
            imprimante=v["imprimante"].get(),
            nature=_cle_nature(v["nature"].get()),
            quantite=int(nombre(v["quantite"].get())),
            plateaux=int(nombre(v["plateaux"].get())),
            poids_g=nombre(v["poids"].get()),
            heures=heures + minutes / 60 + secondes / 3600,
            prepa_min=nombre(v["prepa"].get()),
            conception_min=nombre(v["conception"].get()),
            finitions_min=nombre(v["finitions"].get()),
            frais_supp=nombre(v["frais"].get()),
            plateforme=bool(plateforme.get()),
            appliquer_remises=bool(appliquer_remises.get()),
        )
        negatif = min(heures, minutes, secondes, saisie["poids_g"], saisie["prepa_min"],
                      saisie["conception_min"], saisie["finitions_min"], saisie["frais_supp"]) < 0
        if negatif or saisie["quantite"] < 1 or saisie["plateaux"] < 1:
            raise ValueError("valeur négative, ou quantité / plateaux inférieurs à 1")
        return saisie

    def maj_detail(r):
        """Détail des coûts d'une pièce, en € et en % du prix de vente."""
        detail_tab.delete(*detail_tab.get_children())
        if r is None:
            return
        for nom, montant, part, fort in decomposition_prix(r):
            detail_tab.insert("", "end", values=(nom, f"{montant:.2f} €", _pct1(part)),
                              tags=("fort",) if fort else ())

    def maj_apercu(*_):
        try:
            r = calculer_ligne(**lire())
            texte = (f"Coût de revient : {r['cout_revient']:.2f} € / pièce\n"
                     f"Prix de vente HT : {r['prix_unitaire']:.2f} € / pièce"
                     + (f"  ·  TTC {r['prix_unitaire'] * (1 + TAUX_TVA):.2f} €" if TAUX_TVA > 0 else "")
                     + (f"  (remise -{_pct(r['remise'])})" if r["remise"]
                        else "  (prix au coût réel)" if r["mode"] == "reel" else "")
                     + ("  (remises désactivées)" if not r["appliquer_remises"] else "")
                     + f"\nTotal : {r['total']:.2f} €  ·  Bénéfice net : {r['benefice_total']:.2f} €")
            if r["alerte"]:
                texte += "\n" + r["alerte"]
            maj_detail(r)
        except (ValueError, KeyError, ZeroDivisionError):
            texte = "Renseigne des valeurs numériques valides."
            maj_detail(None)
        apercu.set(texte)

    def maj_imprimantes(*_):
        """Liste les imprimantes du type du matériau choisi et garde un choix valide."""
        matiere = v["matiere"].get()
        noms = imprimantes_du_type(MATIERES[matiere][0]) if matiere in MATIERES else list(IMPRIMANTES)
        cb_imprimante["values"] = noms
        if v["imprimante"].get() not in noms:
            v["imprimante"].set(noms[0] if noms else "")

    v["matiere"].trace_add("write", maj_imprimantes)       # avant l'aperçu : l'imprimante doit être à jour
    for var in list(v.values()) + [plateforme, appliquer_remises]:
        var.trace_add("write", maj_apercu)

    # --- Tableau du devis, client, totaux ---
    cadre = ttk.LabelFrame(onglet_devis, text="Devis", padding=10)
    cadre.grid(row=0, column=1, sticky="nsew", padx=(0, 10), pady=(10, 5))
    onglet_devis.columnconfigure(1, weight=1)
    onglet_devis.rowconfigure(0, weight=1)

    colonnes = ("designation", "matiere", "imprimante", "qte", "pu", "remise", "total", "benefice")
    titres = ("Désignation", "Matériau", "Imprimante", "Qté", "Prix unit. HT", "Remise", "Total HT", "Bénéfice")
    tableau = ttk.Treeview(cadre, columns=colonnes, show="headings", height=6)
    for col, titre in zip(colonnes, titres):
        tableau.heading(col, text=titre)
        tableau.column(col, width=120 if col in ("designation", "matiere", "imprimante") else 80, anchor="w")
    tableau.pack(fill="both", expand=True)

    for etiquette, variable in (("Client :", client), ("Adresse du client :", client_adresse)):
        ligne_saisie = ttk.Frame(cadre)
        ligne_saisie.pack(fill="x", pady=(6, 0))
        ttk.Label(ligne_saisie, text=etiquette, width=24).pack(side="left")
        ttk.Entry(ligne_saisie, textvariable=variable).pack(side="left", fill="x", expand=True)
    ligne_remise = ttk.Frame(cadre)
    ligne_remise.pack(fill="x", pady=(6, 0))
    ttk.Label(ligne_remise, text="Remise exceptionnelle (%) :", width=24).pack(side="left")
    ttk.Entry(ligne_remise, textvariable=remise_exc, width=8).pack(side="left")
    ttk.Label(ligne_remise, text="appliquée au total du devis", foreground="gray").pack(side="left", padx=(8, 0))
    ttk.Label(cadre, textvariable=numero_txt, foreground="gray").pack(anchor="w", pady=(6, 0))
    ttk.Label(cadre, textvariable=total_txt, font=("TkDefaultFont", 11, "bold"), justify="left").pack(
        anchor="w", pady=(2, 0))

    # --- Détail des coûts ---
    cadre_detail = ttk.LabelFrame(onglet_devis, text="Détail des coûts d'une pièce (ligne en cours de saisie)",
                                  padding=10)
    cadre_detail.grid(row=1, column=1, sticky="nsew", padx=(0, 10), pady=(0, 5))
    detail_tab = ttk.Treeview(cadre_detail, columns=("poste", "montant", "part"), show="headings", height=11)
    for col, titre, largeur in (("poste", "Poste", 240), ("montant", "€ / pièce", 90), ("part", "% du prix", 90)):
        detail_tab.heading(col, text=titre)
        detail_tab.column(col, width=largeur, anchor="w")
    detail_tab.tag_configure("fort", font=("TkDefaultFont", 9, "bold"))
    detail_tab.pack(fill="both", expand=True)

    def maj_numero():
        numero_txt.set(f"Devis n° {meta['numero']}" if meta["numero"] else "")

    def titre_fenetre(nom_fichier=None):
        racine.title(f"{TITRE_FENETRE} – {nom_fichier}" if nom_fichier else TITRE_FENETRE)

    def rafraichir():
        tableau.delete(*tableau.get_children())
        for l in lignes:
            tableau.insert("", "end", values=(
                l["designation"], l["matiere"], l.get("imprimante", ""), l["quantite"], f"{l['prix_unitaire']:.2f} €",
                f"-{_pct(l['remise'])}" if l["remise"] else "", f"{l['total']:.2f} €",
                f"{l['benefice_total']:.2f} €"))
        if lignes:
            try:
                remise, invalide = lire_remise_exc(), False
            except ValueError:
                remise, invalide = 0.0, True
            m = montants_devis(lignes, remise)
            texte = []
            if invalide:
                texte.append("⚠ Remise exceptionnelle invalide (0 à 99 %) : ignorée.")
            if m["remise"] > 0:
                texte.append(f"Total HT avant remise : {m['ht_brut']:.2f} €   ·   "
                             f"Remise exceptionnelle ({_pct(m['remise'])}) : -{m['remise_montant']:.2f} €")
            benefice = f"Bénéfice net : {m['benefice']:.2f} €" + ("  ⚠ vente à perte" if m["benefice"] < 0 else "")
            if TAUX_TVA > 0:
                texte.append(f"Total HT : {m['ht']:.2f} €   ·   TVA {_pct(TAUX_TVA)} : {m['tva']:.2f} €"
                             f"   ·   Total TTC : {m['ttc']:.2f} €")
                texte.append(benefice)
            else:
                texte.append(f"Total HT : {m['ht']:.2f} €   ·   {benefice}")
            total_txt.set("\n".join(texte))
        else:
            total_txt.set("Devis vide")

    def lire_remise_exc():
        """Remise exceptionnelle du devis en fraction (ValueError si ce n'est pas un nombre entre 0 et 99 %)."""
        return valider_remise_exceptionnelle(nombre(remise_exc.get()) / 100)

    def remise_ou_erreur():
        """Remise exceptionnelle, ou None après avoir affiché un message si elle est invalide."""
        try:
            return lire_remise_exc()
        except ValueError:
            messagebox.showerror("Remise exceptionnelle",
                                 "La remise exceptionnelle doit être un nombre compris entre 0 et 99 %.")
            return None

    remise_exc.trace_add("write", lambda *_: rafraichir())

    def reset_edition():
        edition["index"] = None
        edition_txt.set("")

    def ajouter():
        try:
            saisie = lire()
            r = calculer_ligne(**saisie)
        except (ValueError, KeyError, ZeroDivisionError):
            messagebox.showerror("Erreur", "Vérifie les valeurs saisies (nombres uniquement).")
            return
        r["entrees"] = saisie       # pour pouvoir recalculer si les options changent
        lignes.append(r)
        reset_edition()
        rafraichir()

    def supprimer():
        for index in sorted((tableau.index(i) for i in tableau.selection()), reverse=True):
            del lignes[index]
        reset_edition()
        rafraichir()

    def vider():
        if lignes and messagebox.askyesno("Vider le devis", "Supprimer toutes les lignes ?"):
            lignes.clear()
            meta.update(numero="", date="")
            remise_exc.set("0")
            reset_edition()
            maj_numero()
            titre_fenetre()
            rafraichir()

    def mettre_duree(heures):
        total = round(heures * 3600)
        v["h"].set(str(total // 3600))
        v["min"].set(str(total % 3600 // 60))
        v["sec"].set(str(total % 60))

    def remplir_formulaire(e):
        """Recopie la saisie d'une ligne dans le formulaire."""
        if e["matiere"] in MATIERES:
            v["matiere"].set(e["matiere"])
        else:
            v["matiere"].set(next(iter(MATIERES)))
            messagebox.showinfo("Matériau introuvable", f"Le matériau « {e['matiere']} » n'existe plus : "
                                                        f"« {v['matiere'].get()} » est sélectionné à la place.")
        souhaitee = e.get("imprimante", "")
        if souhaitee in imprimantes_du_type(MATIERES[v["matiere"].get()][0]):
            v["imprimante"].set(souhaitee)
        elif souhaitee:
            messagebox.showinfo("Imprimante introuvable",
                                f"L'imprimante « {souhaitee} » n'existe plus (ou n'est plus du bon type) : "
                                f"« {v['imprimante'].get()} » est sélectionnée à la place.")
        v["designation"].set(e["designation"])
        v["nature"].set(NATURES.get(e.get("nature", "marchandises"), NATURES["marchandises"]))
        v["quantite"].set(str(e["quantite"]))
        v["plateaux"].set(str(e.get("plateaux", 1)))
        v["poids"].set(_nombre_txt(e["poids_g"]))
        mettre_duree(e["heures"])
        v["prepa"].set(_nombre_txt(e["prepa_min"]))
        v["conception"].set(_nombre_txt(e.get("conception_min", 0.0)))
        v["finitions"].set(_nombre_txt(e["finitions_min"]))
        v["frais"].set(_nombre_txt(e["frais_supp"]))
        plateforme.set(bool(e.get("plateforme", False)))
        appliquer_remises.set(bool(e.get("appliquer_remises", True)))

    def modifier():
        selection = tableau.selection()
        if not selection:
            messagebox.showinfo("Modifier une ligne",
                                "Sélectionne d'abord une ligne dans le tableau (ou double-clique dessus).")
            return
        index = tableau.index(selection[0])
        remplir_formulaire(lignes[index]["entrees"])
        edition["index"] = index
        edition_txt.set(f"✎ Modification de la ligne n° {index + 1} (« {lignes[index]['designation']} ») : "
                        "change les champs puis clique sur « Mettre à jour la ligne ».")

    def mettre_a_jour():
        index = edition["index"]
        if index is None or index >= len(lignes):
            messagebox.showinfo("Mettre à jour la ligne", "Sélectionne une ligne et clique d'abord sur "
                                                          "« Modifier la ligne ».")
            return
        try:
            saisie = lire()
            r = calculer_ligne(**saisie)
        except (ValueError, KeyError, ZeroDivisionError):
            messagebox.showerror("Erreur", "Vérifie les valeurs saisies (nombres uniquement).")
            return
        r["entrees"] = saisie
        lignes[index] = r
        reset_edition()
        rafraichir()

    def recalculer_lignes():
        """Recalcule les lignes avec les options actuelles. Retourne le nombre de lignes
        qui n'ont pas pu l'être (ex. matériau supprimé) : elles gardent leur ancien prix."""
        intactes = 0
        for i, l in enumerate(lignes):
            try:
                r = calculer_ligne(**l["entrees"])
            except (KeyError, ZeroDivisionError, ValueError):
                intactes += 1
                continue
            r["entrees"] = l["entrees"]
            lignes[i] = r
        rafraichir()
        return intactes

    def ouvrir_devis():
        if lignes and not messagebox.askyesno("Ouvrir un devis", "Le devis en cours sera remplacé. Continuer ?"):
            return
        chemin = filedialog.askopenfilename(title="Ouvrir un devis enregistré",
                                            filetypes=[("Devis enregistré", "*.json"), ("Tous les fichiers", "*.*")])
        if not chemin:
            return
        try:
            nom_client, ouvertes, meta_ouvert = charger_devis(chemin)
        except (OSError, ValueError) as e:
            messagebox.showerror("Ouvrir un devis", str(e))
            return
        lignes[:] = ouvertes
        client.set(nom_client)
        client_adresse.set(meta_ouvert["client_adresse"])
        meta.update(numero=meta_ouvert["numero"], date=meta_ouvert["date"])
        remise_exc.set(_nombre_txt(round(meta_ouvert["remise_exceptionnelle"] * 100, 4)))
        reset_edition()
        maj_numero()
        rafraichir()
        titre_fenetre(os.path.basename(chemin))

        differentes = 0
        for l in lignes:
            try:
                if abs(calculer_ligne(**l["entrees"])["prix_unitaire"] - l["prix_unitaire"]) > 0.004:
                    differentes += 1
            except (KeyError, ZeroDivisionError, ValueError):
                differentes += 1
        if differentes and messagebox.askyesno(
                "Prix différents",
                f"Les options ont changé depuis l'enregistrement de ce devis : {differentes} ligne(s) auraient "
                "un prix différent.\n\nRecalculer avec les options actuelles ?\n"
                "(Non = garder les prix enregistrés.)"):
            recalculer_lignes()

    def enregistrer_devis():
        if not lignes:
            messagebox.showinfo("Devis vide", "Ajoute d'abord au moins une ligne.")
            return
        chemin = filedialog.asksaveasfilename(defaultextension=".json",
                                              initialfile=f"devis_{date.today():%Y%m%d}.json",
                                              filetypes=[("Devis enregistré", "*.json")])
        if not chemin:
            return
        remise = remise_ou_erreur()
        if remise is None:
            return
        infos = {"numero": meta["numero"], "date": meta["date"], "client_adresse": client_adresse.get().strip(),
                 "remise_exceptionnelle": remise}
        try:
            sauver_devis(chemin, lignes, client.get().strip(), infos)
        except (OSError, ValueError) as e:
            messagebox.showerror("Enregistrer le devis", f"Impossible d'enregistrer le devis :\n{e}")
            return
        titre_fenetre(os.path.basename(chemin))
        messagebox.showinfo("Devis enregistré",
                            f"Fichier enregistré :\n{chemin}\n\nIl se rouvre avec « Ouvrir un devis… ».")

    def importer_trancheur():
        matiere = v["matiere"].get()
        type_actuel = MATIERES[matiere][0] if matiere in MATIERES else None
        chemin = filedialog.askopenfilename(title="Fichier du trancheur", filetypes=filtres_import(type_actuel))
        if not chemin:
            return
        try:
            r = lire_fichier_trancheur(chemin)
        except (OSError, ValueError) as e:
            messagebox.showerror("Import depuis le trancheur", str(e))
            return
        infos = [f"Fichier lu : {r['format']}"]
        if r["type"] != type_actuel:                 # ex. fichier de résine alors qu'un matériau FDM est choisi
            nouveau = next((nom for nom, (t, _, _) in MATIERES.items() if t == r["type"]), None)
            if nouveau:
                v["matiere"].set(nouveau)
                infos.append(f"Matériau sélectionné : {nouveau} (type {TYPES_IMPRESSION[r['type']]}, d'après le fichier).")
        if r.get("machine"):
            correspondante = imprimante_correspondante(r["machine"], r["type"])
            if correspondante and correspondante in imprimantes_du_type(MATIERES[v["matiere"].get()][0]):
                v["imprimante"].set(correspondante)
                infos.append(f"Imprimante du fichier : {r['machine']} → « {correspondante} » sélectionnée.")
            else:
                infos.append(f"Imprimante du fichier : {r['machine']} (absente de tes imprimantes : "
                             "à ajouter dans Options si besoin).")
        if r["poids_g"] is not None:
            v["poids"].set(_nombre_txt(round(r["poids_g"], 2)))
            infos.append(f"Poids : {_nombre_txt(round(r['poids_g'], 2))} g")
        if r["heures"] is not None:
            mettre_duree(r["heures"])
            infos.append(f"Durée : {formater_duree(r['heures'])}")
        infos += r["notes"]
        infos.append("\nCes valeurs sont celles de tout le plateau : vérifie que la quantité (et le nombre de "
                     "plateaux) correspondent à ce qui est imprimé.")
        messagebox.showinfo("Import depuis le trancheur", "\n".join(infos))

    def exporter(interne):
        if not lignes:
            messagebox.showinfo("Devis vide", "Ajoute d'abord au moins une ligne.")
            return
        remise = remise_ou_erreur()
        if remise is None:
            return
        nom = f"{'interne' if interne else 'devis'}_{date.today():%Y%m%d}.csv"
        chemin = filedialog.asksaveasfilename(defaultextension=".csv", initialfile=nom,
                                              filetypes=[("Fichier CSV", "*.csv")])
        if chemin:
            exporter_csv(chemin, lignes, client.get().strip(), interne, remise)
            messagebox.showinfo("Export terminé", f"Fichier enregistré :\n{chemin}")

    def devis_imprimable():
        if not lignes:
            messagebox.showinfo("Devis vide", "Ajoute d'abord au moins une ligne.")
            return
        remise = remise_ou_erreur()
        if remise is None:
            return
        numero = meta["numero"] or numero_devis(donnees)        # simple aperçu : pas encore consommé
        chemin = filedialog.asksaveasfilename(defaultextension=".html", initialfile=f"{numero}.html",
                                              filetypes=[("Page web (HTML)", "*.html")])
        if not chemin:
            return
        if not meta["numero"]:
            meta["numero"] = numero_devis(donnees, reserver=True)
            meta["date"] = date.today().isoformat()
            try:
                sauver_donnees(donnees)
            except OSError as e:
                messagebox.showerror("Numéro de devis", f"Le compteur de devis n'a pas pu être enregistré :\n{e}")
            maj_numero()
        emission = date.fromisoformat(meta["date"]) if meta["date"] else date.today()
        page = generer_devis_html(lignes, client.get().strip(), client_adresse.get().strip(),
                                  meta["numero"], emission, remise)
        try:
            with open(chemin, "w", encoding="utf-8") as f:
                f.write(page)
        except OSError as e:
            messagebox.showerror("Devis imprimable", f"Impossible d'enregistrer le fichier :\n{e}")
            return
        try:
            webbrowser.open(Path(chemin).resolve().as_uri())
        except Exception:
            pass
        messagebox.showinfo("Devis imprimable",
                            f"Devis n° {meta['numero']} enregistré :\n{chemin}\n\nIl s'ouvre dans le navigateur : "
                            "utilise « Imprimer » puis « Enregistrer au format PDF » pour obtenir un PDF.")

    boutons = ttk.Frame(onglet_devis)
    boutons.grid(row=2, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 6))
    ttk.Button(boutons, text="Ajouter au devis", command=ajouter).pack(side="left")
    ttk.Button(boutons, text="Modifier la ligne", command=modifier).pack(side="left", padx=6)
    ttk.Button(boutons, text="Mettre à jour la ligne", command=mettre_a_jour).pack(side="left")
    ttk.Button(boutons, text="Supprimer la sélection", command=supprimer).pack(side="left", padx=6)
    ttk.Button(boutons, text="Tout vider", command=vider).pack(side="left")
    ttk.Button(boutons, text="Ajouter le devis au journal des ventes",
               command=lambda: bouton_ajouter_devis_au_journal()).pack(side="right")

    boutons_fichiers = ttk.Frame(onglet_devis)
    boutons_fichiers.grid(row=3, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 10))
    ttk.Button(boutons_fichiers, text="Ouvrir un devis…", command=ouvrir_devis).pack(side="left")
    ttk.Button(boutons_fichiers, text="Enregistrer le devis…", command=enregistrer_devis).pack(side="left", padx=6)
    ttk.Button(boutons_fichiers, text="Devis imprimable (HTML)…", command=devis_imprimable).pack(side="left")
    ttk.Button(boutons_fichiers, text="Export interne (avec coûts)", command=lambda: exporter(True)).pack(side="right")
    ttk.Button(boutons_fichiers, text="Exporter le devis (CSV client)", command=lambda: exporter(False)).pack(
        side="right", padx=6)

    tableau.bind("<Double-1>", lambda _evenement: modifier())      # double-clic = modifier la ligne


    # ====================== ONGLET VENTES ======================
    annee = tk.StringVar(value=str(date.today().year))
    vente_date = tk.StringVar(value=date.today().strftime("%d/%m/%Y"))
    vente_client = tk.StringVar()
    vente_libelle = tk.StringVar()
    vente_nature = tk.StringVar(value=NATURES["marchandises"])
    vente_montant = tk.StringVar()
    resume_txt = tk.StringVar()
    PERIODE_ANNEE = "Année entière"
    periode = tk.StringVar(value=PERIODE_ANNEE)         # année entière ou un trimestre
    affichees = []                  # identifiants des ventes affichées (même ordre que le tableau)
    barres = []                     # les 4 barres de suivi des seuils
    COULEURS_SEUILS = {"ok": "#15803d", "proche": "#b45309", "tolerance": "#b45309", "depasse": "#b91c1c"}

    def annee_affichee():
        try:
            return int(nombre(annee.get()))
        except ValueError:
            annee.set(str(date.today().year))
            return date.today().year

    def trimestre_choisi():
        """Trimestre sélectionné (1 à 4), ou None pour l'année entière."""
        return next((t for t, libelle in TRIMESTRES.items() if libelle == periode.get()), None)

    def maj_suivi():
        """Remplit le tableau des ventes de la période, le CA trimestriel et les barres de suivi des seuils."""
        an = annee_affichee()
        ventes_an = ventes_annee(donnees, an)
        trimestre = trimestre_choisi()
        ventes = ventes_an if trimestre is None else ventes_periode(donnees, an, trimestre)
        ca = ca_annee(ventes_an)                     # les seuils sont annuels
        ca_periode = ca_annee(ventes)
        affichees[:] = [vente["id"] for vente in ventes]
        tab_ventes.delete(*tab_ventes.get_children())
        for vente in ventes:
            tab_ventes.insert("", "end", values=(date_fr(vente["date"]), vente["client"], vente["libelle"],
                                                 NATURES[vente["nature"]], eur_fr(vente["montant_ht"]),
                                                 vente["devis"]))
        nom_periode = f"CA mixte {an}" if trimestre is None else f"CA mixte {TRIMESTRES[trimestre]} {an}"
        resume_txt.set(f"{nom_periode} : {eur_fr(ca_periode['total'])} HT ({ca_periode['nombre']} vente(s))   ·   "
                       f"marchandises {eur_fr(ca_periode['marchandises'])}   ·   "
                       f"services {eur_fr(ca_periode['services'])}")
        tab_trim.delete(*tab_trim.get_children())
        for t, ca_t in ca_par_trimestre(ventes_an).items():
            tab_trim.insert("", "end", values=(TRIMESTRES[t], ca_t["nombre"], eur_fr(ca_t["marchandises"]),
                                               eur_fr(ca_t["services"]), eur_fr(ca_t["total"])))
        tab_trim.insert("", "end", values=(f"Année {an}", ca["nombre"], eur_fr(ca["marchandises"]),
                                           eur_fr(ca["services"]), eur_fr(ca["total"])), tags=("fort",))
        for slot, b in zip(barres, suivi_seuils(ca)):
            slot["titre"].set(b["nom"])
            slot["barre"]["value"] = min(100.0, b["pct"] * 100)
            detail = f"{eur_fr(b['ca'])} / {eur_fr(b['seuil'])} ({_pct1(b['pct'])})"
            if b["majore"] is not None:
                detail += f"  ·  seuil majoré {eur_fr(b['majore'])}"
            slot["detail"].set(detail)
            slot["message"].set(b["message"])
            couleur = COULEURS_SEUILS[b["etat"]]
            slot["etiquette"].configure(foreground=couleur)
            slot["texte"].configure(foreground=couleur)

    def enregistrer_journal():
        try:
            sauver_donnees(donnees)
        except OSError as e:
            messagebox.showerror("Journal des ventes", f"Impossible d'enregistrer le journal :\n{e}")

    def bouton_ajouter_vente():
        try:
            montant = nombre(vente_montant.get())
        except ValueError:
            messagebox.showerror("Nouvelle vente", "Le montant doit être un nombre.")
            return
        try:
            iso = lire_date(vente_date.get())
            ajouter_vente(donnees, iso, vente_client.get(), vente_libelle.get(),
                          _cle_nature(vente_nature.get()), montant)
        except ValueError as e:
            messagebox.showerror("Nouvelle vente", str(e))
            return
        enregistrer_journal()
        annee.set(iso[:4])
        vente_montant.set("")
        vente_libelle.set("")
        maj_suivi()

    def bouton_ajouter_devis_au_journal():
        if not lignes:
            messagebox.showinfo("Devis vide", "Ajoute d'abord au moins une ligne au devis.")
            return
        try:
            iso = lire_date(vente_date.get())
        except ValueError as e:
            messagebox.showerror("Date de la vente", f"{e}\n(Date saisie dans l'onglet Ventes.)")
            return
        numero = meta["numero"]
        if numero and any(vente["devis"] == numero for vente in donnees["ventes"]):
            if not messagebox.askyesno("Déjà dans le journal",
                                       f"Le devis {numero} est déjà dans le journal des ventes. L'ajouter quand même ?"):
                return
        remise = remise_ou_erreur()
        if remise is None:
            return
        nom = client.get().strip() or "Client"
        ajoutees = []
        for nature, montant in montants_devis(lignes, remise)["par_nature"].items():
            if montant > 0:
                ajouter_vente(donnees, iso, nom, f"Devis {numero}" if numero else "Devis", nature, montant, numero)
                ajoutees.append(f"{NATURES[nature]} : {eur_fr(montant)}")
        enregistrer_journal()
        annee.set(iso[:4])
        maj_suivi()
        messagebox.showinfo("Journal des ventes", "Ajouté au journal (montants HT) :\n" + "\n".join(ajoutees))

    def bouton_supprimer_ventes():
        ids = [affichees[tab_ventes.index(i)] for i in tab_ventes.selection()]
        if not ids:
            messagebox.showinfo("Journal des ventes", "Sélectionne d'abord une ou plusieurs ventes.")
            return
        if not messagebox.askyesno("Supprimer", f"Supprimer {len(ids)} vente(s) du journal ?"):
            return
        supprimer_ventes(donnees, ids)
        enregistrer_journal()
        maj_suivi()

    def bouton_exporter_journal():
        an = annee_affichee()
        chemin = filedialog.asksaveasfilename(defaultextension=".csv", initialfile=f"journal_ventes_{an}.csv",
                                              filetypes=[("Fichier CSV", "*.csv")])
        if chemin:
            exporter_journal_csv(chemin, donnees, an)
            messagebox.showinfo("Export terminé", f"Fichier enregistré :\n{chemin}")

    cadre_vente = ttk.LabelFrame(onglet_ventes, text="Nouvelle vente (montant HT encaissé)", padding=10)
    cadre_vente.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)
    for i, (texte, variable) in enumerate((("Date (JJ/MM/AAAA)", vente_date), ("Client", vente_client),
                                           ("Libellé", vente_libelle), ("Nature", vente_nature),
                                           ("Montant HT (€)", vente_montant))):
        ttk.Label(cadre_vente, text=texte).grid(row=i, column=0, sticky="w", pady=2)
        if variable is vente_nature:
            widget = ttk.Combobox(cadre_vente, textvariable=variable, values=list(NATURES.values()),
                                  state="readonly", width=22)
        else:
            widget = ttk.Entry(cadre_vente, textvariable=variable, width=25)
        widget.grid(row=i, column=1, padx=(10, 0), pady=2)
    ttk.Button(cadre_vente, text="Ajouter la vente", command=bouton_ajouter_vente).grid(
        row=5, column=0, columnspan=2, sticky="w", pady=(10, 0))
    ttk.Label(cadre_vente, foreground="gray", wraplength=300, justify="left",
              text="Le devis en cours peut aussi être ajouté au journal avec le bouton de l'onglet Devis "
                   "(la date saisie ici est utilisée).").grid(row=6, column=0, columnspan=2, sticky="w", pady=(10, 0))

    cadre_journal = ttk.LabelFrame(onglet_ventes, text="Journal des ventes", padding=10)
    cadre_journal.grid(row=0, column=1, sticky="nsew", padx=(0, 10), pady=10)
    onglet_ventes.columnconfigure(1, weight=1)
    tab_ventes = ttk.Treeview(cadre_journal, columns=("date", "client", "libelle", "nature", "montant", "devis"),
                              show="headings", height=9)
    for col, titre, largeur in (("date", "Date", 80), ("client", "Client", 130), ("libelle", "Libellé", 150),
                                ("nature", "Nature", 140), ("montant", "Montant HT", 100), ("devis", "Devis", 110)):
        tab_ventes.heading(col, text=titre)
        tab_ventes.column(col, width=largeur, anchor="w")
    tab_ventes.pack(fill="both", expand=True)
    boutons_journal = ttk.Frame(cadre_journal)
    boutons_journal.pack(fill="x", pady=(8, 0))
    ttk.Button(boutons_journal, text="Supprimer la sélection (journal)", command=bouton_supprimer_ventes).pack(
        side="left")
    ttk.Button(boutons_journal, text="Exporter le journal (CSV)", command=bouton_exporter_journal).pack(side="right")

    cadre_ca = ttk.LabelFrame(onglet_ventes, text="Chiffre d'affaires de l'année, par trimestre, et seuils annuels",
                              padding=10)
    cadre_ca.grid(row=1, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 10))
    ttk.Label(cadre_ca, text="Année :").grid(row=0, column=0, sticky="w")
    ttk.Entry(cadre_ca, textvariable=annee, width=7).grid(row=0, column=1, sticky="w", padx=(0, 10))
    ttk.Label(cadre_ca, text="Période affichée dans le journal :").grid(row=0, column=2, sticky="e", padx=(10, 4))
    ttk.Combobox(cadre_ca, textvariable=periode, values=[PERIODE_ANNEE] + list(TRIMESTRES.values()),
                 state="readonly", width=18).grid(row=0, column=3, sticky="w")
    ttk.Button(cadre_ca, text="Afficher", command=maj_suivi).grid(row=0, column=4, sticky="w", padx=(10, 0))
    ttk.Label(cadre_ca, textvariable=resume_txt, font=("TkDefaultFont", 10, "bold")).grid(
        row=1, column=0, columnspan=5, sticky="w", pady=(8, 0))
    tab_trim = ttk.Treeview(cadre_ca, columns=("periode", "ventes", "marchandises", "services", "mixte"),
                            show="headings", height=5)
    for col, titre, largeur in (("periode", "CA trimestriel (HT)", 180), ("ventes", "Ventes", 70),
                                ("marchandises", "Marchandises", 130), ("services", "Services", 130),
                                ("mixte", "CA mixte", 130)):
        tab_trim.heading(col, text=titre)
        tab_trim.column(col, width=largeur, anchor="w")
    tab_trim.tag_configure("fort", font=("TkDefaultFont", 9, "bold"))
    tab_trim.grid(row=2, column=0, columnspan=5, sticky="w", pady=(8, 0))
    periode.trace_add("write", lambda *_: maj_suivi())
    for i in range(4):
        slot = {"titre": tk.StringVar(), "detail": tk.StringVar(), "message": tk.StringVar()}
        slot["etiquette"] = ttk.Label(cadre_ca, textvariable=slot["titre"], font=("TkDefaultFont", 9, "bold"))
        slot["etiquette"].grid(row=3 + 2 * i, column=0, columnspan=3, sticky="w", pady=(8, 0))
        slot["barre"] = ttk.Progressbar(cadre_ca, maximum=100, length=320)
        slot["barre"].grid(row=4 + 2 * i, column=0, columnspan=2, sticky="w")
        ttk.Label(cadre_ca, textvariable=slot["detail"]).grid(row=4 + 2 * i, column=2, sticky="w", padx=10)
        slot["texte"] = ttk.Label(cadre_ca, textvariable=slot["message"])
        slot["texte"].grid(row=4 + 2 * i, column=3, sticky="w")
        barres.append(slot)
    ttk.Label(cadre_ca, foreground="gray", wraplength=900, justify="left",
              text="Montants HT encaissés. Les barres comparent le CA de l'année entière aux seuils annuels (modifiables dans "
                   "Options > Seuils ; valeurs 2026 par défaut) ; le tableau donne le CA de chaque trimestre civil. "
                   "En activité mixte, le CA mixte (marchandises + services) et la part de services sont suivis séparément. "
                   "Indicatif : vérifier les règles sur impots.gouv.fr et urssaf.fr.").grid(
        row=11, column=0, columnspan=5, sticky="w", pady=(10, 0))


    # ====================== ONGLET OPTIONS ======================
    opt = {cle: tk.StringVar() for cle, _, _ in TOUS_PARAMS}
    opt_tva = tk.StringVar()
    opt_ent = {cle: tk.StringVar() for cle in ENTREPRISE}
    imp_edit = {}           # copie de travail des imprimantes : nom -> caractéristiques
    imp_nom, imp_type = tk.StringVar(), tk.StringVar()
    imp_puissance, imp_prix, imp_duree, imp_entretien, imp_cout = (tk.StringVar() for _ in range(5))
    mat_edit = {}           # copies de travail, appliquées seulement par « Enregistrer les options »
    cons_edit = []
    rem_edit = []
    rem_reel_edit = []
    mat_nom, mat_type, mat_prix, mat_mode = (tk.StringVar() for _ in range(4))
    cons_nom, cons_type, cons_cout, cons_base = (tk.StringVar() for _ in range(4))
    statut = tk.StringVar()
    txt = _nombre_txt

    # --- Imprimantes ---
    def type_depuis_libelle(libelle):
        return next((cle for cle, lib in TYPES_IMPRESSION.items() if lib == libelle), None)

    def rafraichir_imp():
        tab_imp.delete(*tab_imp.get_children())
        for nom, p in imp_edit.items():
            tab_imp.insert("", "end", values=(nom, TYPES_IMPRESSION[p["type"]], f"{txt(p['puissance_w'])} W",
                                              f"{txt(p['cout_machine_h'])} €/h"))

    def choisir_imp(*_):
        selection = tab_imp.selection()
        if selection:
            nom = list(imp_edit)[tab_imp.index(selection[0])]
            p = imp_edit[nom]
            imp_nom.set(nom)
            imp_type.set(TYPES_IMPRESSION[p["type"]])
            imp_puissance.set(txt(p["puissance_w"]))
            imp_prix.set(txt(p["prix_machine"]))
            imp_duree.set(txt(p["duree_vie_h"]))
            imp_entretien.set(txt(p["entretien"]))
            imp_cout.set(txt(p["cout_machine_h"]))

    def calculer_cout_machine():
        """Aide au calcul : coût horaire = (prix + entretien) / durée de vie."""
        try:
            prix, duree, entretien = nombre(imp_prix.get()), nombre(imp_duree.get()), nombre(imp_entretien.get())
        except ValueError:
            messagebox.showerror("Coût machine", "Le prix, la durée de vie et l'entretien doivent être des nombres.")
            return
        try:
            cout = cout_horaire_machine(prix, duree, entretien)
        except ValueError as e:
            messagebox.showerror("Coût machine", str(e))
            return
        imp_cout.set(txt(round(cout, 4)))

    def ajouter_imp():
        nom = imp_nom.get().strip()
        type_ = type_depuis_libelle(imp_type.get())
        try:
            valeurs = {"puissance_w": nombre(imp_puissance.get()), "prix_machine": nombre(imp_prix.get()),
                       "duree_vie_h": nombre(imp_duree.get()), "entretien": nombre(imp_entretien.get()),
                       "cout_machine_h": nombre(imp_cout.get())}
        except ValueError:
            messagebox.showerror("Imprimante", "La puissance, le prix, la durée de vie, l'entretien et le coût "
                                               "machine doivent être des nombres.")
            return
        if not nom or type_ is None or min(valeurs.values()) < 0:
            messagebox.showerror("Imprimante", "Indique un nom, un type et des valeurs positives.")
            return
        imp_edit[nom] = {"type": type_, **valeurs}
        rafraichir_imp()

    def supprimer_imp():
        noms = [list(imp_edit)[tab_imp.index(i)] for i in tab_imp.selection()]
        for nom in noms:
            del imp_edit[nom]
        rafraichir_imp()

    # --- Consommables ---
    def rafraichir_cons():
        tab_cons.delete(*tab_cons.get_children())
        for nom, type_imp, cout, base in cons_edit:
            tab_cons.insert("", "end", values=(nom, type_imp.upper(), f"{txt(cout)} €", BASES_CONSOMMABLES[base]))

    def choisir_cons(*_):
        selection = tab_cons.selection()
        if selection:
            nom, type_imp, cout, base = cons_edit[tab_cons.index(selection[0])]
            cons_nom.set(nom)
            cons_type.set(type_imp)
            cons_cout.set(txt(cout))
            cons_base.set(BASES_CONSOMMABLES[base])

    def ajouter_cons():
        nom = cons_nom.get().strip()
        base = next((cle for cle, lib in BASES_CONSOMMABLES.items() if lib == cons_base.get()), None)
        try:
            cout = nombre(cons_cout.get())
        except ValueError:
            messagebox.showerror("Consommable", "Le coût doit être un nombre.")
            return
        if not nom or cons_type.get() not in TYPES_IMPRESSION or base is None or cout < 0:
            messagebox.showerror("Consommable", "Indique un nom, un type, un coût positif et une base de calcul.")
            return
        entree = (nom, cons_type.get(), cout, base)
        for i, (n, t, _, _) in enumerate(cons_edit):
            if n == nom and t == cons_type.get():
                cons_edit[i] = entree
                break
        else:
            cons_edit.append(entree)
        rafraichir_cons()

    def supprimer_cons():
        for index in sorted((tab_cons.index(i) for i in tab_cons.selection()), reverse=True):
            del cons_edit[index]
        rafraichir_cons()

    # --- Matériaux ---
    def rafraichir_mat():
        tab_mat.delete(*tab_mat.get_children())
        for nom, (t, p, m) in mat_edit.items():
            tab_mat.insert("", "end", values=(nom, t, txt(p), MODES_PRIX[m]))

    def choisir_mat(*_):
        selection = tab_mat.selection()
        if selection:
            nom = list(mat_edit)[tab_mat.index(selection[0])]
            mat_nom.set(nom)
            mat_type.set(mat_edit[nom][0])
            mat_prix.set(txt(mat_edit[nom][1]))
            mat_mode.set(MODES_PRIX[mat_edit[nom][2]])

    def ajouter_mat():
        nom = mat_nom.get().strip()
        try:
            prix = nombre(mat_prix.get())
        except ValueError:
            messagebox.showerror("Matériau", "Le prix au kg doit être un nombre.")
            return
        mode = next((cle for cle, lib in MODES_PRIX.items() if lib == mat_mode.get()), None)
        if not nom or mat_type.get() not in TYPES_IMPRESSION or mode is None:
            messagebox.showerror("Matériau", "Indique un nom, un type et un mode de prix.")
            return
        mat_edit[nom] = (mat_type.get(), prix, mode)
        rafraichir_mat()

    def supprimer_mat():
        noms = [list(mat_edit)[tab_mat.index(i)] for i in tab_mat.selection()]
        for nom in noms:
            del mat_edit[nom]
        rafraichir_mat()

    # --- Remises : une fabrique pour les deux tableaux ---
    def table_remises(parent, titre, liste, colonne):
        seuil_var, taux_var = tk.StringVar(), tk.StringVar()

        def rafraichir_table():
            tab.delete(*tab.get_children())
            for seuil, r in liste:
                tab.insert("", "end", values=(f"{seuil} pièces et +", _pct(r)))

        def choisir(*_):
            selection = tab.selection()
            if selection:
                seuil, r = liste[tab.index(selection[0])]
                seuil_var.set(str(seuil))
                taux_var.set(txt(r * 100))

        def ajouter_palier():
            try:
                seuil, taux = int(nombre(seuil_var.get())), nombre(taux_var.get()) / 100
            except ValueError:
                messagebox.showerror("Remise", "La quantité et la remise doivent être des nombres.")
                return
            if seuil < 1 or not 0 <= taux < 1:
                messagebox.showerror("Remise", "Quantité : 1 minimum. Remise : entre 0 et 99 %.")
                return
            liste[:] = sorted([x for x in liste if x[0] != seuil] + [(seuil, taux)])
            rafraichir_table()

        def supprimer_palier():
            for i in sorted((tab.index(i) for i in tab.selection()), reverse=True):
                del liste[i]
            rafraichir_table()

        cadre_r = ttk.LabelFrame(parent, text=titre, padding=10)
        cadre_r.grid(row=0, column=colonne, sticky="nsew", padx=5, pady=5)
        parent.columnconfigure(colonne, weight=1)
        tab = ttk.Treeview(cadre_r, columns=("seuil", "remise"), show="headings", height=8)
        tab.heading("seuil", text="À partir de")
        tab.heading("remise", text="Remise")
        tab.column("seuil", width=150, anchor="w")
        tab.column("remise", width=90, anchor="w")
        tab.grid(row=0, column=0, columnspan=4, sticky="ew")
        tab.bind("<<TreeviewSelect>>", choisir)
        ttk.Label(cadre_r, text="Quantité / remise (%) :").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(cadre_r, textvariable=seuil_var, width=8).grid(row=1, column=1, pady=(6, 0), padx=4)
        ttk.Entry(cadre_r, textvariable=taux_var, width=8).grid(row=1, column=2, pady=(6, 0), padx=4)
        ttk.Button(cadre_r, text="Ajouter / modifier le palier", command=ajouter_palier).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Button(cadre_r, text="Supprimer le palier", command=supprimer_palier).grid(
            row=2, column=2, columnspan=2, sticky="e", pady=(6, 0))
        return {"tab": tab, "seuil": seuil_var, "taux": taux_var, "liste": liste, "rafraichir": rafraichir_table,
                "ajouter": ajouter_palier, "supprimer": supprimer_palier}

    # --- Structure : sous-onglets ---
    onglet_options.columnconfigure(0, weight=1)
    onglet_options.rowconfigure(0, weight=1)
    sous = ttk.Notebook(onglet_options)
    sous.grid(row=0, column=0, sticky="nsew")
    sous_general = ttk.Frame(sous, padding=5)
    sous_machines = ttk.Frame(sous, padding=5)
    sous_matieres = ttk.Frame(sous, padding=5)
    sous_remises = ttk.Frame(sous, padding=5)
    sous_seuils = ttk.Frame(sous, padding=5)
    sous.add(sous_general, text="Général")
    sous.add(sous_machines, text="Imprimantes et consommables")
    sous.add(sous_matieres, text="Matériaux")
    sous.add(sous_remises, text="Remises")
    sous.add(sous_seuils, text="Seuils")

    # Général : paramètres et informations de l'entreprise
    gauche = ttk.LabelFrame(sous_general, text="Paramètres généraux", padding=10)
    gauche.grid(row=0, column=0, sticky="nsew", padx=(5, 10), pady=5)
    for i, (cle, libelle, _) in enumerate(PARAMS):
        ttk.Label(gauche, text=libelle).grid(row=i, column=0, sticky="w", pady=2)
        ttk.Entry(gauche, textvariable=opt[cle], width=10).grid(row=i, column=1, padx=(10, 0), pady=2)

    droite = ttk.LabelFrame(sous_general, text="Mon entreprise (devis imprimable)", padding=10)
    droite.grid(row=0, column=1, sticky="nsew", padx=(0, 5), pady=5)
    sous_general.columnconfigure(1, weight=1)
    for i, (cle, libelle) in enumerate((("nom", "Nom / raison sociale"), ("siret", "SIRET"), ("adresse", "Adresse"),
                                        ("contact", "Téléphone / e-mail"), ("prefixe", "Préfixe du n° de devis"),
                                        ("conditions", "Conditions (paiement, délai…)"))):
        ttk.Label(droite, text=libelle).grid(row=i, column=0, sticky="w", pady=2)
        ttk.Entry(droite, textvariable=opt_ent[cle], width=46).grid(row=i, column=1, padx=(10, 0), pady=2)
    ttk.Label(droite, text="Mention du devis quand la TVA est à 0 (vide = aucune)").grid(
        row=6, column=0, columnspan=2, sticky="w", pady=(10, 2))
    ttk.Entry(droite, textvariable=opt_tva, width=60).grid(row=7, column=0, columnspan=2, sticky="ew")

    # Imprimantes et consommables
    cadre_imp = ttk.LabelFrame(sous_machines, text="Imprimantes (FDM et résine)", padding=10)
    cadre_imp.grid(row=0, column=0, sticky="nsew", padx=5, pady=5)
    sous_machines.columnconfigure(0, weight=1)
    tab_imp = ttk.Treeview(cadre_imp, columns=("nom", "type", "puissance", "cout"), show="headings", height=4)
    for col, titre, largeur in (("nom", "Imprimante", 260), ("type", "Type", 80), ("puissance", "Puissance", 100),
                                ("cout", "Coût machine", 110)):
        tab_imp.heading(col, text=titre)
        tab_imp.column(col, width=largeur, anchor="w")
    tab_imp.grid(row=0, column=0, columnspan=5, sticky="ew")
    tab_imp.bind("<<TreeviewSelect>>", choisir_imp)
    for ligne, (texte_g, var_g, texte_d, var_d) in enumerate((
            ("Nom", imp_nom, "Type", imp_type),
            ("Puissance moyenne (W)", imp_puissance, "Coût machine (€/h)", imp_cout),
            ("Prix de l'imprimante (€)", imp_prix, "Durée de vie (h)", imp_duree),
            ("Entretien sur la durée de vie (€)", imp_entretien, "", None)), start=1):
        ttk.Label(cadre_imp, text=texte_g).grid(row=ligne, column=0, sticky="w", pady=2)
        if var_g is imp_nom:
            ttk.Entry(cadre_imp, textvariable=var_g, width=28).grid(row=ligne, column=1, sticky="w", padx=4)
        else:
            ttk.Entry(cadre_imp, textvariable=var_g, width=11).grid(row=ligne, column=1, sticky="w", padx=4)
        if var_d is not None:
            ttk.Label(cadre_imp, text=texte_d).grid(row=ligne, column=2, sticky="w", padx=(12, 0))
            if var_d is imp_type:
                ttk.Combobox(cadre_imp, textvariable=var_d, values=list(TYPES_IMPRESSION.values()),
                             state="readonly", width=9).grid(row=ligne, column=3, sticky="w", padx=4)
            else:
                ttk.Entry(cadre_imp, textvariable=var_d, width=11).grid(row=ligne, column=3, sticky="w", padx=4)
    ttk.Button(cadre_imp, text="Calculer le coût machine", command=calculer_cout_machine).grid(
        row=2, column=4, sticky="w", padx=4)
    ttk.Button(cadre_imp, text="Ajouter / modifier l'imprimante", command=ajouter_imp).grid(
        row=5, column=0, columnspan=2, sticky="w", pady=(8, 0))
    ttk.Button(cadre_imp, text="Supprimer l'imprimante", command=supprimer_imp).grid(
        row=5, column=3, columnspan=2, sticky="e", pady=(8, 0))
    ttk.Label(cadre_imp, foreground="gray", wraplength=760, justify="left",
              text="Coût machine = (prix de l'imprimante + entretien sur sa durée de vie) ÷ durée de vie en heures. "
                   "« Calculer » remplit le coût machine ; il peut aussi se saisir à la main (c'est lui qui est "
                   "utilisé dans les calculs). Pour modifier une imprimante : la sélectionner, changer les champs, "
                   "puis « Ajouter / modifier ». Chaque ligne de devis choisit l'imprimante utilisée ; l'export "
                   "interne l'indique.").grid(row=6, column=0, columnspan=5, sticky="w", pady=(8, 0))

    cadre_cons = ttk.LabelFrame(sous_machines, text="Consommables (comptés automatiquement)", padding=10)
    cadre_cons.grid(row=1, column=0, sticky="nsew", padx=5, pady=5)
    tab_cons = ttk.Treeview(cadre_cons, columns=("nom", "type", "cout", "base"), show="headings", height=6)
    for col, titre, largeur in (("nom", "Consommable", 230), ("type", "Type", 70), ("cout", "Coût", 80),
                                ("base", "Base de calcul", 170)):
        tab_cons.heading(col, text=titre)
        tab_cons.column(col, width=largeur, anchor="w")
    tab_cons.grid(row=0, column=0, columnspan=5, sticky="ew")
    tab_cons.bind("<<TreeviewSelect>>", choisir_cons)
    ttk.Entry(cadre_cons, textvariable=cons_nom, width=30).grid(row=1, column=0, pady=(6, 0), sticky="w")
    ttk.Combobox(cadre_cons, textvariable=cons_type, values=list(TYPES_IMPRESSION), state="readonly", width=8).grid(
        row=1, column=1, pady=(6, 0), padx=4)
    ttk.Entry(cadre_cons, textvariable=cons_cout, width=8).grid(row=1, column=2, pady=(6, 0), padx=4)
    ttk.Combobox(cadre_cons, textvariable=cons_base, values=list(BASES_CONSOMMABLES.values()),
                 state="readonly", width=22).grid(row=1, column=3, pady=(6, 0), padx=4)
    ttk.Button(cadre_cons, text="Ajouter / modifier le consommable", command=ajouter_cons).grid(
        row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
    ttk.Button(cadre_cons, text="Supprimer le consommable", command=supprimer_cons).grid(
        row=2, column=2, columnspan=3, sticky="e", pady=(6, 0))
    ttk.Label(cadre_cons, foreground="gray", wraplength=760, justify="left",
              text="Par plateau : alcool de lavage, gants, filtres… · Par heure d'impression : film du bac (FEP), "
                   "écran… · Par kg de matière : produit proportionnel à la résine. "
                   "Les consommables d'un type ne s'appliquent qu'aux matériaux de ce type.").grid(
        row=3, column=0, columnspan=5, sticky="w", pady=(6, 0))

    # Matériaux
    cadre_mat = ttk.LabelFrame(sous_matieres, text="Matériaux (prix au kg et mode de prix)", padding=10)
    cadre_mat.grid(row=0, column=0, sticky="nsew", padx=5, pady=5)
    tab_mat = ttk.Treeview(cadre_mat, columns=("nom", "type", "prix", "mode"), show="headings", height=10)
    for col, titre, largeur in (("nom", "Matériau", 180), ("type", "Type", 70),
                                ("prix", "Prix (€/kg)", 90), ("mode", "Mode de prix", 150)):
        tab_mat.heading(col, text=titre)
        tab_mat.column(col, width=largeur, anchor="w")
    tab_mat.grid(row=0, column=0, columnspan=4, sticky="ew")
    tab_mat.bind("<<TreeviewSelect>>", choisir_mat)
    ttk.Entry(cadre_mat, textvariable=mat_nom, width=22).grid(row=1, column=0, pady=(6, 0), sticky="w")
    ttk.Combobox(cadre_mat, textvariable=mat_type, values=list(TYPES_IMPRESSION), state="readonly", width=8).grid(
        row=1, column=1, pady=(6, 0), padx=4)
    ttk.Entry(cadre_mat, textvariable=mat_prix, width=8).grid(row=1, column=2, pady=(6, 0), padx=4)
    ttk.Combobox(cadre_mat, textvariable=mat_mode, values=list(MODES_PRIX.values()),
                 state="readonly", width=18).grid(row=1, column=3, pady=(6, 0), padx=4)
    ttk.Button(cadre_mat, text="Ajouter / modifier le matériau", command=ajouter_mat).grid(
        row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
    ttk.Button(cadre_mat, text="Supprimer le matériau", command=supprimer_mat).grid(
        row=2, column=2, columnspan=2, sticky="e", pady=(6, 0))
    ttk.Label(cadre_mat, foreground="gray", justify="left", wraplength=560,
              text="Catalogue + remises : prix d'une pièce seule, puis remises par quantité (tableau « Catalogue »).\n"
                   "Coût réel + remises : marge visée appliquée au coût réel du lot, avec les remises du tableau « Coût réel + remises » "
                   "(aucune par défaut).").grid(row=3, column=0, columnspan=4, sticky="w", pady=(6, 0))

    # Remises : deux tableaux
    rem_cat = table_remises(sous_remises, "Mode « Catalogue + remises »", rem_edit, 0)
    rem_reel = table_remises(sous_remises, "Mode « Coût réel + remises »", rem_reel_edit, 1)

    # Seuils
    cadre_seuils = ttk.LabelFrame(sous_seuils, text="Seuils de chiffre d'affaires (suivi dans l'onglet Ventes)",
                                  padding=10)
    cadre_seuils.grid(row=0, column=0, sticky="nsew", padx=5, pady=5)
    for i, (cle, libelle, _) in enumerate(PARAMS_SEUILS):
        ttk.Label(cadre_seuils, text=libelle).grid(row=i, column=0, sticky="w", pady=2)
        ttk.Entry(cadre_seuils, textvariable=opt[cle], width=12).grid(row=i, column=1, padx=(10, 0), pady=2)
    ttk.Label(cadre_seuils, foreground="gray", wraplength=520, justify="left",
              text="Valeurs par défaut : plafonds micro-entreprise 2026-2028 et franchise de TVA 2026. "
                   "Ces montants sont révisés régulièrement : vérifier sur impots.gouv.fr / urssaf.fr.").grid(
        row=len(PARAMS_SEUILS), column=0, columnspan=2, sticky="w", pady=(10, 0))

    # --- Chargement et lecture du formulaire ---
    def charger_formulaire():
        for cle, _, pct in TOUS_PARAMS:
            valeur = globals()[cle]
            opt[cle].set(txt(valeur * 100 if pct else valeur))
        opt_tva.set(MENTION_TVA)
        for cle, var in opt_ent.items():
            var.set(ENTREPRISE[cle])
        imp_edit.clear()
        imp_edit.update(copy.deepcopy(IMPRIMANTES))
        for var in (imp_nom, imp_puissance, imp_prix, imp_duree, imp_entretien, imp_cout):
            var.set("")
        imp_type.set(TYPES_IMPRESSION["fdm"])
        rafraichir_imp()
        mat_edit.clear()
        mat_edit.update(MATIERES)
        cons_edit[:] = list(CONSOMMABLES)
        rem_edit[:] = list(REMISES)
        rem_reel_edit[:] = list(REMISES_REEL)
        mat_type.set(next(iter(TYPES_IMPRESSION)))
        mat_mode.set(MODES_PRIX["catalogue"])
        mat_nom.set("")
        mat_prix.set("")
        cons_type.set(next(iter(TYPES_IMPRESSION)))
        cons_base.set(BASES_CONSOMMABLES["plateau"])
        cons_nom.set("")
        cons_cout.set("")
        rafraichir_mat()
        rafraichir_cons()
        rem_cat["rafraichir"]()
        rem_reel["rafraichir"]()

    def lire_options():
        """Relit tout le formulaire. Lève ValueError avec un message clair si un champ est invalide."""
        def num(var, libelle):
            try:
                return nombre(var.get())
            except ValueError:
                raise ValueError(f"Valeur invalide : {libelle}") from None

        data = {}
        for cle, libelle, pct in TOUS_PARAMS:
            x = num(opt[cle], libelle)
            data[cle] = x / 100 if pct else x
        data["MENTION_TVA"] = opt_tva.get()
        data["ENTREPRISE"] = {cle: var.get() for cle, var in opt_ent.items()}
        data["IMPRIMANTES"] = {nom: dict(p) for nom, p in imp_edit.items()}
        data["MATIERES"] = dict(mat_edit)
        data["CONSOMMABLES"] = list(cons_edit)
        data["REMISES"] = list(rem_edit)
        data["REMISES_REEL"] = list(rem_reel_edit)
        return data

    def apres_changement():
        """Met à jour les autres onglets après un changement d'options."""
        cb_matiere["values"] = list(MATIERES)
        if v["matiere"].get() not in MATIERES:
            v["matiere"].set(next(iter(MATIERES)))
        maj_imprimantes()
        remises_txt.set(texte_remises())
        maj_apercu()
        rafraichir()
        maj_suivi()
        if lignes and messagebox.askyesno(
                "Recalculer le devis ?",
                "Recalculer les lignes déjà présentes dans le devis avec ces nouvelles options ?"):
            intactes = recalculer_lignes()
            if intactes:
                messagebox.showinfo("Devis", f"{intactes} ligne(s) n'ont pas pu être recalculées "
                                             "(matériau supprimé) : elles gardent leur ancien prix.")

    def enregistrer():
        try:
            _appliquer(lire_options())
        except ValueError as e:
            messagebox.showerror("Options invalides", str(e))
            return
        try:
            sauver_reglages()
            statut.set(f"✔ Options enregistrées ({os.path.basename(FICHIER_REGLAGES)})")
        except OSError as e:
            statut.set("⚠ Options appliquées mais non enregistrées")
            messagebox.showerror("Enregistrement", f"Impossible d'écrire le fichier :\n{e}")
        charger_formulaire()
        apres_changement()

    def reinitialiser():
        if not messagebox.askyesno("Valeurs d'origine", "Rétablir toutes les options aux valeurs d'origine ?\n"
                                                        "(Les informations de l'entreprise sont conservées.)"):
            return
        _appliquer({**DEFAUTS, "ENTREPRISE": dict(ENTREPRISE)})
        try:
            sauver_reglages()
        except OSError:
            pass
        statut.set("Valeurs d'origine rétablies")
        charger_formulaire()
        apres_changement()

    bas = ttk.Frame(onglet_options)
    bas.grid(row=1, column=0, sticky="ew", padx=10, pady=(5, 10))
    ttk.Button(bas, text="Enregistrer les options", command=enregistrer).pack(side="left")
    ttk.Button(bas, text="Rétablir les valeurs d'origine", command=reinitialiser).pack(side="left", padx=6)
    ttk.Label(bas, textvariable=statut).pack(side="left", padx=10)

    charger_formulaire()
    maj_imprimantes()
    maj_apercu()
    maj_suivi()
    if acces is not None:                    # utilisé par les tests : pas de fenêtre affichée
        acces.update(locals())
        return
    racine.mainloop()


# ------------------------------------------------------------
#  Version console
# ------------------------------------------------------------
def _demander(question, defaut, convertir=float):
    reponse = input(f"{question} [{defaut}] : ").strip()
    try:
        return convertir(nombre(reponse)) if reponse else convertir(defaut)
    except ValueError:
        print("  → Valeur invalide, valeur par défaut utilisée.")
        return convertir(defaut)


def _demander_duree(question, defaut):
    while True:
        reponse = input(f"{question} [{defaut}] : ").strip() or defaut
        try:
            return lire_duree(reponse)
        except ValueError:
            print("  → Format non reconnu. Exemples : 2:30:15 · 2h30m · 1h15m30s · 45m · 2,5 (heures)")


def _oui(question, defaut="n"):
    reponse = input(f"{question} (o/n) [{defaut}] : ").strip().lower() or defaut
    return reponse in ("o", "oui")


def _charger_donnees_cli():
    try:
        return charger_donnees()
    except (OSError, ValueError) as e:
        print(f"  → {e}")
        return _donnees_vides()


def afficher_suivi_console(donnees, annee):
    """Affiche le chiffre d'affaires d'une année et le suivi des seuils."""
    ventes = ventes_annee(donnees, annee)
    ca = ca_annee(ventes)
    print(f"\n=== Journal des ventes {annee} ===")
    print(f"{ca['nombre']} vente(s) – CA mixte HT : {eur_fr(ca['total'])} "
          f"(marchandises {eur_fr(ca['marchandises'])} · services {eur_fr(ca['services'])})")
    print("CA par trimestre :")
    for trimestre, ca_t in ca_par_trimestre(ventes).items():
        print(f"- {TRIMESTRES[trimestre]} : {eur_fr(ca_t['total'])} "
              f"(marchandises {eur_fr(ca_t['marchandises'])} · services {eur_fr(ca_t['services'])}) "
              f"– {ca_t['nombre']} vente(s)")
    for b in suivi_seuils(ca):
        print(f"- {b['nom']} : {eur_fr(b['ca'])} / {eur_fr(b['seuil'])} ({_pct1(b['pct'])}) – {b['message']}")


def lancer_cli():
    print("=== Calculateur de prix – impressions 3D ===")
    print(texte_remises(), "\n")
    noms = list(MATIERES)
    lignes = []
    client = ""
    meta = {"numero": "", "date": "", "client_adresse": "", "remise_exceptionnelle": 0.0}
    donnees = _charger_donnees_cli()

    chemin_devis = input("Reprendre un devis enregistré ? Chemin du fichier .json "
                         "(Entrée = nouveau devis) : ").strip().strip('"')
    if chemin_devis:
        try:
            client, lignes, meta = charger_devis(chemin_devis)
            print(f"→ {len(lignes)} ligne(s) reprise(s), total HT {montants_devis(lignes)['ht']:.2f} €\n")
        except (OSError, ValueError) as e:
            print(f"  → {e} Nouveau devis.\n")
            lignes = []

    while True:
        designation = input("Désignation [Pièce] : ").strip() or "Pièce"
        print("Matériaux :", ", ".join(noms))
        choix = input(f"Matériau [{noms[0]}] : ").strip().lower()
        matiere = next((n for n in noms if n.lower().startswith(choix)), noms[0]) if choix else noms[0]

        defaut_poids, defaut_duree, machine_fichier = 50, "2:00:00", ""
        fichier = input("Fichier du trancheur (.gcode, .3mf, .pmx2, .pwmx, .ctb, .goo, .sl1…) pour pré-remplir "
                        "le poids et la durée (Entrée = saisie manuelle) : ").strip().strip('"')
        if fichier:
            try:
                info = lire_fichier_trancheur(fichier)
            except (OSError, ValueError) as e:
                print(f"  → {e}")
            else:
                print(f"  → Fichier lu : {info['format']}")
                if info["poids_g"] is not None:
                    defaut_poids = round(info["poids_g"], 2)
                    print(f"     Poids : {defaut_poids} g")
                if info["heures"] is not None:
                    defaut_duree = formater_duree(info["heures"])
                    print(f"     Durée : {defaut_duree}")
                for note in info["notes"]:
                    print(f"     {note}")
                if info["type"] != MATIERES[matiere][0]:         # ex. fichier de résine, matériau FDM choisi
                    nouveau = next((nom for nom, (t, _, _) in MATIERES.items() if t == info["type"]), None)
                    if nouveau:
                        matiere = nouveau
                        print(f"     Matériau sélectionné : {nouveau} (type {TYPES_IMPRESSION[info['type']]}, "
                              "d'après le fichier).")
                machine_fichier = info["machine"]

        type_imp = MATIERES[matiere][0]
        candidates = imprimantes_du_type(type_imp)
        imprimante = candidates[0] if candidates else None
        correspondante = imprimante_correspondante(machine_fichier, type_imp) if machine_fichier else None
        if correspondante:
            imprimante = correspondante
            print(f"     Imprimante du fichier : {machine_fichier} → « {correspondante} »")
        if len(candidates) > 1:
            print("Imprimantes :", ", ".join(candidates))
            choix_imprimante = input(f"Imprimante [{imprimante}] : ").strip().lower()
            if choix_imprimante:
                imprimante = next((n for n in candidates if n.lower().startswith(choix_imprimante)), imprimante)

        entrees = dict(
            designation=designation, matiere=matiere,
            quantite=_demander("Quantité", 1, int),
            poids_g=_demander("Poids total du lot (g)", defaut_poids),
            heures=_demander_duree("Durée totale du lot (ex : 2:30:15 ou 2h30m)", defaut_duree),
            prepa_min=_demander("Préparation par plateau (min)", 10),
            finitions_min=_demander("Finitions par pièce (min)", 5),
            frais_supp=_demander("Frais supplémentaires par pièce (€)", 0),
        )
        entrees.update(conception_min=0.0, plateaux=1, plateforme=False, nature="marchandises",
                       imprimante=imprimante, appliquer_remises=True)
        if _oui("Options avancées (nature, plateaux, conception, plateforme, remises) ?"):
            nature = input("Nature : m = vente de marchandises, s = prestation de services [m] : ").strip().lower()
            entrees["nature"] = "services" if nature.startswith("s") else "marchandises"
            entrees["plateaux"] = max(1, _demander("Nombre de plateaux", 1, int))
            entrees["conception_min"] = _demander("Conception du lot (min)", 0)
            entrees["plateforme"] = _oui("Vente via une plateforme (commission) ?")
            entrees["appliquer_remises"] = _oui("Appliquer les remises par quantité ?", "o")
        try:
            r = calculer_ligne(**entrees)
        except (KeyError, ValueError, ZeroDivisionError) as e:
            print(f"  → Calcul impossible : {e}")
            continue
        r["entrees"] = entrees
        lignes.append(r)

        print(f"\n--- Détail (par pièce) – imprimante : {r['imprimante']} ---")
        for nom, valeur, part, fort in decomposition_prix(r)[:-1]:
            print(f"{nom:<36} {valeur:>8.2f} €   {_pct1(part):>7}")
        print(f"{'PRIX DE VENTE HT UNITAIRE':<36} {r['prix_unitaire']:>8.2f} €"
              + (f"  (remise -{_pct(r['remise'])})" if r["remise"]
                 else "  (prix au coût réel)" if r["mode"] == "reel" else ""))
        print(f"{'TOTAL LIGNE':<36} {r['total']:>8.2f} €")
        print(f"{'BÉNÉFICE NET LIGNE':<36} {r['benefice_total']:>8.2f} €")
        if r["alerte"]:
            print(r["alerte"])
        print()

        if input("Ajouter une autre ligne au devis ? (o/n) [o] : ").strip().lower() in ("n", "non"):
            break
        print()

    defaut_remise = _nombre_txt(round(meta.get("remise_exceptionnelle", 0.0) * 100, 4))
    saisie_remise = input(f"Remise exceptionnelle sur le total du devis, en % (0 = aucune) "
                          f"[{defaut_remise}] : ").strip() or defaut_remise
    try:
        remise = valider_remise_exceptionnelle(nombre(saisie_remise) / 100)
    except ValueError:
        print("  → La remise doit être comprise entre 0 et 99 % : aucune remise appliquée.")
        remise = 0.0
    meta["remise_exceptionnelle"] = remise
    m = montants_devis(lignes, remise)
    if m["remise"] > 0:
        print(f"\nTOTAL DEVIS HT AVANT REMISE : {m['ht_brut']:.2f} €")
        print(f"Remise exceptionnelle ({_pct(m['remise'])}) : -{m['remise_montant']:.2f} €")
    print(f"\nTOTAL DEVIS HT : {m['ht']:.2f} €")
    if TAUX_TVA > 0:
        print(f"TVA ({_pct(TAUX_TVA)}) : {m['tva']:.2f} €")
        print(f"TOTAL DEVIS TTC : {m['ttc']:.2f} €")
    elif MENTION_TVA:
        print(MENTION_TVA)

    if _oui("Exporter en CSV ?"):
        client = input(f"Nom du client (facultatif) [{client}] : ").strip() or client
        exporter_csv(f"devis_{date.today():%Y%m%d}.csv", lignes, client, remise_exceptionnelle=remise)
        exporter_csv(f"interne_{date.today():%Y%m%d}.csv", lignes, client, interne=True, remise_exceptionnelle=remise)
        print("Fichiers créés : devis_….csv (client) et interne_….csv (avec coûts et bénéfices)")

    if _oui("Générer le devis imprimable (HTML) ?"):
        client = input(f"Nom du client (facultatif) [{client}] : ").strip() or client
        meta["client_adresse"] = input(f"Adresse du client (facultatif) [{meta['client_adresse']}] : ").strip() \
            or meta["client_adresse"]
        if not meta["numero"]:
            meta["numero"] = numero_devis(donnees, reserver=True)
            meta["date"] = date.today().isoformat()
            try:
                sauver_donnees(donnees)
            except OSError as e:
                print(f"  → Le compteur de devis n'a pas pu être enregistré : {e}")
        chemin = f"{meta['numero']}.html"
        try:
            with open(chemin, "w", encoding="utf-8") as f:
                f.write(generer_devis_html(lignes, client, meta["client_adresse"], meta["numero"],
                                           date.fromisoformat(meta["date"]), remise))
            print(f"Devis imprimable créé : {chemin} (à ouvrir dans le navigateur, puis Imprimer ou PDF)")
            try:
                webbrowser.open(Path(chemin).resolve().as_uri())
            except Exception:
                pass
        except OSError as e:
            print(f"  → Impossible de créer le devis : {e}")

    if _oui("Ajouter ce devis au journal des ventes ?"):
        saisie = input(f"Date de la vente (JJ/MM/AAAA) [{date.today():%d/%m/%Y}] : ").strip() \
            or date.today().strftime("%d/%m/%Y")
        try:
            iso = lire_date(saisie)
            for nature, montant in m["par_nature"].items():
                if montant > 0:
                    ajouter_vente(donnees, iso, client or "Client",
                                  f"Devis {meta['numero']}" if meta["numero"] else "Devis", nature, montant,
                                  meta["numero"])
            sauver_donnees(donnees)
            print("Devis ajouté au journal des ventes (montants HT).")
        except (OSError, ValueError) as e:
            print(f"  → {e}")

    if _oui("Enregistrer le devis pour le rouvrir plus tard ?"):
        if not client:
            client = input("Nom du client (facultatif) : ").strip()
        chemin = f"devis_{date.today():%Y%m%d}.json"
        try:
            sauver_devis(chemin, lignes, client, meta)
            print(f"Devis enregistré : {chemin}")
        except (OSError, ValueError) as e:
            print(f"  → Impossible d'enregistrer le devis : {e}")


def main():
    parser = argparse.ArgumentParser(description="Calculateur de prix et de devis pour impressions 3D")
    parser.add_argument("--cli", action="store_true", help="version console au lieu de l'interface graphique")
    parser.add_argument("--journal", action="store_true",
                        help="affiche le chiffre d'affaires de l'année et le suivi des seuils")
    args = parser.parse_args()

    charger_reglages()

    if args.journal:
        afficher_suivi_console(_charger_donnees_cli(), date.today().year)
        return
    if args.cli:
        lancer_cli()
        return
    try:
        lancer_gui()
    except ImportError:
        print("tkinter n'est pas installé : passage en mode console.\n"
              "(Sous Raspberry Pi / Linux : sudo apt install python3-tk)\n")
        lancer_cli()


if __name__ == "__main__":
    main()
