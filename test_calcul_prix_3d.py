#!/usr/bin/env python3
"""Tests automatiques du calculateur de prix et de devis pour impressions 3D.

Lancer, depuis le dossier du programme :
    python -m unittest -v test_calcul_prix_3d
ou simplement :
    python test_calcul_prix_3d.py

Aucune dépendance : bibliothèque standard uniquement. Chaque test travaille dans un dossier temporaire
(vos réglages et votre journal des ventes ne sont jamais touchés) et repart des valeurs d'origine.
L'interface graphique est testée avec un tkinter simulé : aucune fenêtre ne s'ouvre.
"""

import builtins
import contextlib
import copy
import csv
import io
import json
import os
import struct
import sys
import tempfile
import types
import unittest
import zipfile
from datetime import date, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import calcul_prix_3d as c          # noqa: E402  (le programme testé)


class BaseTest(unittest.TestCase):
    """Isole chaque test : réglages d'origine, fichiers dans un dossier temporaire."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dossier = tmp.name
        sauvegarde = (c.FICHIER_REGLAGES, c.FICHIER_DONNEES)
        c.FICHIER_REGLAGES = os.path.join(self.dossier, "reglages.json")
        c.FICHIER_DONNEES = os.path.join(self.dossier, "journal.json")
        c._appliquer(copy.deepcopy(c.DEFAUTS))
        self.addCleanup(self._restaurer, sauvegarde)

    @staticmethod
    def _restaurer(sauvegarde):
        c.FICHIER_REGLAGES, c.FICHIER_DONNEES = sauvegarde
        c._appliquer(copy.deepcopy(c.DEFAUTS))

    def chemin(self, nom):
        return os.path.join(self.dossier, nom)

    def ecrire(self, nom, contenu, binaire=False):
        with open(self.chemin(nom), "wb" if binaire else "w", **({} if binaire else {"encoding": "utf-8"})) as f:
            f.write(contenu)
        return self.chemin(nom)

    def lire(self, nom):
        with open(self.chemin(nom), encoding="utf-8-sig") as f:
            return f.read()

    def ligne(self, matiere="PLA", quantite=10, poids=500, heures=5, prepa=10, finitions=5, frais=0, **plus):
        """Ligne de devis prête à l'emploi (avec sa saisie d'origine, comme dans l'interface)."""
        saisie = dict(designation=f"Pièce {matiere}", matiere=matiere, quantite=quantite, poids_g=poids,
                      heures=heures, prepa_min=prepa, finitions_min=finitions, frais_supp=frais)
        saisie.update(plus)
        r = c.calculer_ligne(**saisie)
        r["entrees"] = saisie
        return r


# ============================================================ utilitaires
class TestUtilitaires(BaseTest):
    def test_nombre_virgule_point_vide(self):
        self.assertEqual(c.nombre("2,5"), 2.5)
        self.assertEqual(c.nombre(" 2.5 "), 2.5)
        self.assertEqual(c.nombre(""), 0.0)
        with self.assertRaises(ValueError):
            c.nombre("abc")

    def test_arrondi_haut(self):
        self.assertEqual(c.arrondir_haut(4.01), 4.5)
        self.assertEqual(c.arrondir_haut(4.5), 4.5)
        self.assertEqual(c.arrondir_haut(8.0000000001), 8.0)     # pas d'erreur de virgule flottante
        self.assertEqual(c.arrondir_haut(4.51), 5.0)

    def test_lire_duree_formats(self):
        cas = {"2:30:15": 2 + 30 / 60 + 15 / 3600, "2:30": 2.5, "2h30m15s": 2 + 30 / 60 + 15 / 3600,
               "2h 30m": 2.5, "2h30min": 2.5, "45m": 0.75, "90s": 0.025, "1h": 1.0, "2,5": 2.5, "2.5": 2.5,
               "5": 5.0, " 0:45:00 ": 0.75, "26:00:00": 26.0, "3H20M": 3 + 20 / 60}
        for texte, attendu in cas.items():
            with self.subTest(texte=texte):
                self.assertAlmostEqual(c.lire_duree(texte), attendu, places=9)

    def test_lire_duree_invalide(self):
        for mauvais in ("", "abc", "1:2:3:4", "-1:30", "2h15", "1h-5m", "::"):
            with self.subTest(texte=mauvais), self.assertRaises(ValueError):
                c.lire_duree(mauvais)

    def test_formater_duree_aller_retour(self):
        for texte in ("2:30:15", "0:00:45", "10:05:00", "26:00:00"):
            self.assertEqual(c.formater_duree(c.lire_duree(texte)), texte)
        self.assertEqual(c.formater_duree(2.5), "2:30:00")

    def test_formats_texte(self):
        self.assertEqual(c._nombre_txt(2.5), "2,5")
        self.assertEqual(c._nombre_txt(203100.0), "203100")
        self.assertEqual(c._nombre_txt(1234567.0), "1234567")        # pas de notation scientifique
        self.assertEqual(c._nombre_txt(0.123 * 100), "12,3")
        self.assertEqual(c._nombre_txt(0), "0")
        self.assertEqual(c._pct(0.075), "7,5 %")
        self.assertEqual(c._pct1(0.4567), "45,7 %")
        self.assertEqual(c._eur(12.5), "12,50")
        self.assertEqual(c.eur_fr(1234.5), "1\u00a0234,50\u00a0€")

    def test_dates(self):
        self.assertEqual(c.lire_date("08/12/2026"), "2026-12-08")
        self.assertEqual(c.lire_date("8-1-2026"), "2026-01-08")
        self.assertEqual(c.lire_date("2026-12-08"), "2026-12-08")
        self.assertEqual(c.date_fr("2026-12-08"), "08/12/2026")
        for mauvaise in ("", "31/02/2026", "demain", "2026/12/08", "32/01/2026"):
            with self.subTest(date=mauvaise), self.assertRaises(ValueError):
                c.lire_date(mauvaise)


# ============================================================ calculs
class TestCalculs(BaseTest):
    def test_fdm_catalogue_reference(self):
        """10 supports PLA : 500 g, 5 h pour le plateau, 10 min de préparation, 5 min de finitions par pièce."""
        r = c.calculer_ligne("x", "PLA", 10, 500, 5, 10, 5)
        self.assertAlmostEqual(r["cout_revient"], 3.265, places=3)
        self.assertEqual(r["prix_catalogue"], 10.0)
        self.assertEqual(r["remise"], 0.10)
        self.assertEqual(r["prix_unitaire"], 9.0)
        self.assertEqual(r["total"], 90.0)
        self.assertEqual(r["mode"], "catalogue")

    def test_une_piece_unique(self):
        r = c.calculer_ligne("x", "PLA", 1, 50, 2, 10, 5)
        self.assertEqual(r["remise"], 0.0)
        self.assertEqual(r["prix_unitaire"], r["prix_catalogue"])

    def test_detail_resine_avec_consommables(self):
        """20 objets de 10 g sur un plateau de 3 h : calcul de chaque poste vérifié à la main."""
        r = c.calculer_ligne("x", "Résine standard", 20, 200, 3, 10, 5)
        d = r["detail"]
        self.assertAlmostEqual(d["Matière"], 0.010 * 40 * 1.1, places=9)
        self.assertAlmostEqual(d["Électricité"], 0.060 * 0.15 * 0.25, places=9)
        self.assertAlmostEqual(d["Usure machine"], 0.15 * 0.50, places=9)
        self.assertAlmostEqual(d["Consommables"], (0.50 + 0.20 + 0.10) / 20 + 0.02 * 0.15, places=9)
        self.assertAlmostEqual(d["Finitions"], 5 / 60 * 15, places=9)
        self.assertAlmostEqual(d["Préparation"], 10 / 60 * 15 / 20, places=9)
        self.assertEqual(d["Conception"], 0.0)
        self.assertAlmostEqual(d["Frais fixes"], 0.50, places=9)
        self.assertAlmostEqual(r["cout_revient"], sum(d.values()), places=9)

    def test_consommables_selon_le_type(self):
        """Les consommables « résine » ne s'appliquent pas à un matériau FDM."""
        self.assertEqual(c.calculer_ligne("x", "PLA", 1, 50, 2, 10, 5)["detail"]["Consommables"], 0.0)
        self.assertGreater(c.calculer_ligne("x", "Résine standard", 1, 50, 2, 10, 5)["detail"]["Consommables"], 0.0)

    def test_consommables_par_kg(self):
        c._appliquer({"CONSOMMABLES": [["Additif", "fdm", 3.0, "kg"]]})
        r = c.calculer_ligne("x", "PLA", 1, 200, 2, 0, 0)
        self.assertAlmostEqual(r["detail"]["Consommables"], 3.0 * 0.2, places=9)

    def test_plateaux_multiplient_preparation_et_consommables_par_plateau(self):
        un = c.calculer_ligne("x", "Résine standard", 10, 100, 4, 10, 5, plateaux=1)["detail"]
        deux = c.calculer_ligne("x", "Résine standard", 10, 100, 4, 10, 5, plateaux=2)["detail"]
        self.assertAlmostEqual(deux["Préparation"], 2 * un["Préparation"], places=9)
        plateau = (0.50 + 0.20 + 0.10) / 10
        self.assertAlmostEqual(deux["Consommables"] - un["Consommables"], plateau, places=9)
        self.assertAlmostEqual(deux["Matière"], un["Matière"], places=9)          # le reste ne change pas

    def test_conception(self):
        r = c.calculer_ligne("x", "PLA", 4, 100, 2, 0, 0, conception_min=90)
        self.assertAlmostEqual(r["detail"]["Conception"], 90 / 60 * c.TAUX_CONCEPTION / 4, places=9)
        c._appliquer({"TAUX_CONCEPTION": 40})
        r2 = c.calculer_ligne("x", "PLA", 4, 100, 2, 0, 0, conception_min=90)
        self.assertAlmostEqual(r2["detail"]["Conception"], 2 * r["detail"]["Conception"], places=9)

    def test_commission_plateforme(self):
        sans = c.calculer_ligne("x", "PLA", 1, 100, 2, 10, 5, plateforme=False)
        avec = c.calculer_ligne("x", "PLA", 1, 100, 2, 10, 5, plateforme=True)
        self.assertEqual(sans["commission"], 0.0)
        self.assertGreater(avec["prix_unitaire"], sans["prix_unitaire"])
        self.assertAlmostEqual(avec["commission"], avec["prix_unitaire"] * c.COMMISSION, places=9)
        self.assertAlmostEqual(avec["benefice"], avec["prix_unitaire"] - avec["cout_revient"]
                               - avec["cotisations"] - avec["commission"], places=9)
        # la marge visée est respectée malgré la commission (au centime d'arrondi près)
        self.assertGreaterEqual(avec["marge_pct"], c.MARGE - 1e-9)

    def test_nature_services_utilise_ses_cotisations(self):
        m = c.calculer_ligne("x", "PLA", 1, 100, 2, 10, 5, nature="marchandises")
        s = c.calculer_ligne("x", "PLA", 1, 100, 2, 10, 5, nature="services")
        self.assertAlmostEqual(m["cotisations"], m["prix_unitaire"] * c.COTISATIONS, places=9)
        self.assertAlmostEqual(s["cotisations"], s["prix_unitaire"] * c.COTISATIONS_SERVICES, places=9)
        self.assertGreaterEqual(s["prix_unitaire"], m["prix_unitaire"])
        with self.assertRaises(ValueError):
            c.calculer_ligne("x", "PLA", 1, 100, 2, nature="autre")

    def test_mode_cout_reel_sans_remise_par_defaut(self):
        qte1 = c.calculer_ligne("x", "Résine standard", 1, 10, 3, 10, 5)
        qte20 = c.calculer_ligne("x", "Résine standard", 20, 200, 3, 10, 5)
        self.assertEqual(qte20["remise"], 0.0)
        self.assertLess(qte20["prix_unitaire"], qte1["prix_unitaire"])
        attendu = max(c.PRIX_MINIMUM, c.arrondir_haut(qte20["cout_revient"] / (1 - c.COTISATIONS - c.MARGE)))
        self.assertEqual(qte20["prix_unitaire"], attendu)

    def test_deuxieme_tableau_de_remises_pour_le_cout_reel(self):
        c._appliquer({"REMISES_REEL": [[10, 0.10]]})
        sans = c.calculer_ligne("x", "Résine standard", 9, 90, 3, 10, 5)
        avec = c.calculer_ligne("x", "Résine standard", 10, 100, 3, 10, 5)
        self.assertEqual(sans["remise"], 0.0)
        self.assertEqual(avec["remise"], 0.10)
        plein = max(c.PRIX_MINIMUM, c.arrondir_haut(avec["cout_revient"] / (1 - c.COTISATIONS - c.MARGE)))
        self.assertEqual(avec["prix_catalogue"], plein)
        self.assertEqual(avec["prix_unitaire"], max(c.PRIX_MINIMUM, c.arrondir_haut(plein * 0.9)))
        # le tableau « catalogue » reste indépendant
        pla = c.calculer_ligne("x", "PLA", 10, 500, 5, 10, 5)
        self.assertEqual(pla["remise"], 0.10)
        c._appliquer({"REMISES_REEL": [], "REMISES": [[1, 0.0]]})
        self.assertEqual(c.calculer_ligne("x", "PLA", 10, 500, 5, 10, 5)["remise"], 0.0)

    def test_prix_minimum(self):
        c._appliquer({"PRIX_MINIMUM": 12})
        self.assertEqual(c.calculer_ligne("x", "PLA", 1, 5, 0.1, 0, 0)["prix_unitaire"], 12)

    def test_alertes(self):
        self.assertEqual(c.calculer_ligne("x", "PLA", 1, 100, 2, 10, 5)["alerte"], "")
        c._appliquer({"REMISES": [[1, 0.95]], "PRIX_MINIMUM": 0.5})
        r = c.calculer_ligne("x", "PLA", 1, 500, 10, 30, 30)
        self.assertTrue(r["alerte"].startswith("⚠"))
        self.assertLess(r["benefice"], 0)

    def test_matiere_inconnue(self):
        with self.assertRaises(KeyError):
            c.calculer_ligne("x", "Bois", 1, 50, 1)

    def test_decomposition_du_prix(self):
        for r in (c.calculer_ligne("x", "Résine standard", 5, 50, 3, 10, 5, plateforme=True, conception_min=30),
                  c.calculer_ligne("x", "PLA", 10, 500, 5, 10, 5)):
            lignes = c.decomposition_prix(r)
            libelles = [l[0] for l in lignes]
            self.assertEqual(libelles[-1], "Prix de vente HT")
            self.assertEqual(lignes[-1][2], 1.0)
            self.assertIn("Coût de revient", libelles)
            self.assertIn("Bénéfice net", libelles)
            postes = [l for l in lignes if not l[3] and not l[0].startswith(("Cotisations", "Commission"))]
            self.assertAlmostEqual(sum(l[1] for l in postes), r["cout_revient"], places=2)
            # coût + cotisations + commission + bénéfice = prix
            elements = [l[1] for l in lignes if l[0] == "Coût de revient" or l[0].startswith(("Cotisations", "Commission"))
                        or l[0] == "Bénéfice net"]
            self.assertAlmostEqual(sum(elements), r["prix_unitaire"], places=9)

    def test_decomposition_omet_les_postes_a_zero(self):
        libelles = [l[0] for l in c.decomposition_prix(c.calculer_ligne("x", "PLA", 1, 50, 2, 0, 0))]
        self.assertNotIn("Conception", libelles)
        self.assertNotIn("Consommables", libelles)
        self.assertNotIn("Préparation", libelles)
        self.assertIn("Matière", libelles)

    def test_montants_devis(self):
        lignes = [self.ligne("PLA", 10, 500, 5), self.ligne("Résine standard", 1, 30, 2.25, nature="services")]
        m = c.montants_devis(lignes)
        self.assertAlmostEqual(m["ht"], sum(l["total"] for l in lignes), places=9)
        self.assertAlmostEqual(m["par_nature"]["services"], lignes[1]["total"], places=9)
        self.assertAlmostEqual(m["par_nature"]["marchandises"], lignes[0]["total"], places=9)
        self.assertEqual(m["tva"], 0)
        self.assertEqual(m["ttc"], m["ht"])
        c._appliquer({"TAUX_TVA": 0.20})
        m = c.montants_devis(lignes)
        self.assertEqual(m["tva"], round(m["ht"] * 0.2, 2))
        self.assertAlmostEqual(m["ttc"], m["ht"] + m["tva"], places=9)

    def test_cout_horaire_machine(self):
        self.assertAlmostEqual(c.cout_horaire_machine(600, 4000, 600), 0.30)
        self.assertAlmostEqual(c.cout_horaire_machine(500, 2000, 500), 0.50)
        self.assertAlmostEqual(c.cout_horaire_machine(1000, 5000), 0.20)
        for args in ((600, 0, 0), (600, -5, 0), (-1, 100, 0), (600, 100, -1)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                c.cout_horaire_machine(*args)

    def test_valeurs_machine_par_defaut_coherentes(self):
        """Les valeurs d'exemple (prix, durée de vie, entretien) redonnent bien le coût horaire utilisé."""
        for nom, m in c.DEFAUTS["IMPRIMANTES"].items():
            with self.subTest(machine=nom):
                self.assertAlmostEqual(c.cout_horaire_machine(m["prix_machine"], m["duree_vie_h"], m["entretien"]),
                                       m["cout_machine_h"], places=9)

    def test_texte_remises(self):
        self.assertIn("catalogue", c.texte_remises())
        self.assertNotIn("coût réel", c.texte_remises())
        c._appliquer({"REMISES_REEL": [[10, 0.075]]})
        self.assertIn("coût réel", c.texte_remises())
        self.assertIn("7,5 %", c.texte_remises())
        c._appliquer({"REMISES": [], "REMISES_REEL": []})
        self.assertEqual(c.texte_remises(), "Aucune remise par quantité")


# ============================================================ réglages
class TestReglages(BaseTest):
    def test_valeurs_par_defaut_valides(self):
        c._appliquer(copy.deepcopy(c.DEFAUTS))          # ne doit rien lever

    def test_refus_et_aucune_modification(self):
        mauvais = [
            ({"PRIX_KWH": -1}, "négatif"),
            ({"ARRONDI": 0}, "arrondi"),
            ({"TAUX_TVA": 1}, "TVA"),
            ({"COTISATIONS": 0.5, "MARGE": 0.4, "COMMISSION": 0.2}, "commission"),
            ({"COTISATIONS_SERVICES": 0.7, "MARGE": 0.3}, "100 %"),
            ({"SEUIL_TVA_VENTES": 90000, "SEUIL_TVA_VENTES_MAJORE": 80000}, "majoré"),
            ({"SEUIL_TVA_SERVICES": 90000, "SEUIL_TVA_SERVICES_MAJORE": 80000}, "majoré"),
            ({"ALERTE_SEUIL": 0}, "alerte"),
            ({"ALERTE_SEUIL": 1.5}, "alerte"),
            ({"IMPRIMANTES": {"X": {"type": "fdm", "puissance_w": 100, "cout_machine_h": -1}}}, "négatives"),
            ({"IMPRIMANTES": {}}, "au moins une imprimante"),
            ({"IMPRIMANTES": {"X": {"type": "laser", "puissance_w": 100, "cout_machine_h": 1}}}, "type inconnu"),
            ({"IMPRIMANTES": {"  ": {"type": "fdm", "puissance_w": 100, "cout_machine_h": 1}}}, "pas de nom"),
            ({"IMPRIMANTES": {"A": {"type": "fdm", "puissance_w": 1, "cout_machine_h": 1},
                              " A": {"type": "fdm", "puissance_w": 1, "cout_machine_h": 1}}}, "en double"),
            ({"IMPRIMANTES": {"A": {"type": "fdm", "puissance_w": 1, "cout_machine_h": 1}}}, "Aucune imprimante de type Résine"),
            ({"DENSITE_RESINE": 0}, "densité"),
            ({"MATIERES": {}}, "matériau"),
            ({"MATIERES": {"X": ["inconnu", 10, "catalogue"]}}, "type inconnu"),
            ({"MATIERES": {"X": ["fdm", 10, "bizarre"]}}, "mode de prix"),
            ({"MATIERES": {"X": ["fdm", -10, "catalogue"]}}, "négatif"),
            ({"CONSOMMABLES": [["", "resine", 1, "plateau"]]}, "nom"),
            ({"CONSOMMABLES": [["IPA", "inconnu", 1, "plateau"]]}, "type inconnu"),
            ({"CONSOMMABLES": [["IPA", "resine", -1, "plateau"]]}, "négatif"),
            ({"CONSOMMABLES": [["IPA", "resine", 1, "au_litre"]]}, "base de calcul"),
            ({"REMISES": [[0, 0.1]]}, "Remises"),
            ({"REMISES_REEL": [[5, 1.0]]}, "Remises"),
        ]
        avant = c._etat()
        for data, mot in mauvais:
            with self.subTest(data=str(data)[:60]):
                with self.assertRaises(ValueError) as erreur:
                    c._appliquer(data)
                self.assertIn(mot, str(erreur.exception))
                self.assertEqual(c._etat(), avant, "rien ne doit être modifié après un refus")

    def test_application_complete(self):
        c._appliquer({
            "TAUX_HORAIRE": 18, "TAUX_CONCEPTION": 35, "COMMISSION": 0.12, "COTISATIONS_SERVICES": 0.23,
            "ENTREPRISE": {"nom": "Atelier 3D", "siret": "123 456 789 00012", "prefixe": "FA-26 !"},
            "IMPRIMANTES": {"Bambu X1C": {"type": "fdm", "puissance_w": 150, "prix_machine": 800, "duree_vie_h": 5000,
                                          "entretien": 200, "cout_machine_h": 0.2},
                            "Imprimante résine": {"type": "resine", "puissance_w": 60, "cout_machine_h": 0.5}},
            "CONSOMMABLES": [["Colle", "fdm", 0.05, "plateau"]],
            "REMISES_REEL": [[20, 0.05]],
        })
        self.assertEqual(c.TAUX_HORAIRE, 18)
        self.assertEqual(c.COMMISSION, 0.12)
        self.assertEqual(c.ENTREPRISE["nom"], "Atelier 3D")
        self.assertEqual(c.ENTREPRISE["prefixe"], "FA-26", "le préfixe est nettoyé (lettres, chiffres, - et _)")
        self.assertEqual(list(c.IMPRIMANTES), ["Bambu X1C", "Imprimante résine"])
        self.assertEqual(c.IMPRIMANTES["Bambu X1C"]["prix_machine"], 800)
        self.assertEqual(c.IMPRIMANTES["Bambu X1C"]["type"], "fdm")
        self.assertEqual(c.IMPRIMANTES["Imprimante résine"]["prix_machine"], 500, "valeurs absentes : on garde les actuelles")
        self.assertEqual(c.CONSOMMABLES, [("Colle", "fdm", 0.05, "plateau")])
        self.assertEqual(c.REMISES_REEL, [(20, 0.05)])

    def test_prefixe_vide_redevient_dev(self):
        c._appliquer({"ENTREPRISE": {"prefixe": "!!!"}})
        self.assertEqual(c.ENTREPRISE["prefixe"], "DEV")

    def test_sauvegarde_et_rechargement(self):
        c._appliquer({"TAUX_HORAIRE": 22, "ENTREPRISE": {"nom": "Mon Atelier", "adresse": "1 rue des Lilas, 83170 Brignoles"},
                      "CONSOMMABLES": [["Colle", "fdm", 0.05, "plateau"]], "REMISES_REEL": [[10, 0.1]],
                      "SEUIL_MICRO_VENTES": 210000})
        c.sauver_reglages()
        c._appliquer(copy.deepcopy(c.DEFAUTS))
        self.assertEqual(c.TAUX_HORAIRE, 15)
        c.charger_reglages()
        self.assertEqual(c.TAUX_HORAIRE, 22)
        self.assertEqual(c.ENTREPRISE["nom"], "Mon Atelier")
        self.assertEqual(c.CONSOMMABLES, [("Colle", "fdm", 0.05, "plateau")])
        self.assertEqual(c.REMISES_REEL, [(10, 0.1)])
        self.assertEqual(c.SEUIL_MICRO_VENTES, 210000)
        with open(c.FICHIER_REGLAGES, encoding="utf-8") as f:
            cles = json.load(f).keys()
        for attendu in ("TAUX_CONCEPTION", "COMMISSION", "ENTREPRISE", "CONSOMMABLES", "REMISES_REEL", "SEUIL_TVA_VENTES"):
            self.assertIn(attendu, cles)

    def test_ancien_fichier_de_reglages(self):
        """Un fichier écrit par une version précédente (sans les nouvelles clés) se charge normalement."""
        ancien = {"TAUX_HORAIRE": 19, "MATIERES": {"PLA": ["fdm", 25], "Résine X": ["resine", 50]},
                  "MACHINES": {"fdm": {"puissance_w": 100, "cout_machine_h": 0.4},
                               "resine": {"puissance_w": 50, "cout_machine_h": 0.6}},
                  "REMISES": [[1, 0], [10, 0.2]]}
        self.ecrire("reglages.json", json.dumps(ancien))
        c.charger_reglages()
        self.assertEqual(c.TAUX_HORAIRE, 19)
        self.assertEqual(c.MATIERES["PLA"], ("fdm", 25.0, "catalogue"))
        self.assertEqual(c.MATIERES["Résine X"], ("resine", 50.0, "reel"))
        self.assertEqual(list(c.IMPRIMANTES), ["Imprimante FDM", "Imprimante résine"], "une imprimante par type")
        self.assertEqual(c.IMPRIMANTES["Imprimante FDM"]["puissance_w"], 100)
        self.assertEqual(c.IMPRIMANTES["Imprimante résine"]["type"], "resine")
        self.assertEqual(c.IMPRIMANTES["Imprimante FDM"]["duree_vie_h"], 4000, "champ absent : valeur actuelle conservée")
        self.assertEqual(c.TAUX_CONCEPTION, 20.0)

    def test_fichier_illisible_ignore(self):
        self.ecrire("reglages.json", "{pas du json")
        c.charger_reglages()
        self.assertEqual(c.TAUX_HORAIRE, 15)
        self.ecrire("reglages.json", json.dumps({"MATIERES": {"X": ["inconnu", 1]}}))
        c.charger_reglages()
        self.assertIn("PLA", c.MATIERES)
        self.ecrire("reglages.json", json.dumps(["liste"]))
        c.charger_reglages()


# ============================================================ devis enregistré
class TestDevisFichier(BaseTest):
    def lignes_exemple(self):
        return [self.ligne("PLA", 10, 500, 5), self.ligne("Résine standard", 2, 40, 3, nature="services",
                                                          plateaux=2, conception_min=45, plateforme=True)]

    def test_aller_retour(self):
        lignes = self.lignes_exemple()
        meta = {"numero": "DEV-2026-0007", "date": "2026-12-08", "client_adresse": "3 rue du Port, Brignoles"}
        c.sauver_devis(self.chemin("d.json"), lignes, "M. Dupont", meta)
        client, relues, meta2 = c.charger_devis(self.chemin("d.json"))
        self.assertEqual(client, "M. Dupont")
        self.assertEqual({cle: meta2[cle] for cle in meta}, meta)
        self.assertEqual(meta2["remise_exceptionnelle"], 0.0)
        self.assertEqual(len(relues), 2)
        for avant, apres in zip(lignes, relues):
            for cle in ("designation", "matiere", "quantite", "prix_unitaire", "total", "mode", "nature",
                        "plateforme", "plateaux", "commission", "benefice_total"):
                self.assertEqual(apres[cle], avant[cle], cle)
            for cle, valeur in avant["entrees"].items():             # la saisie d'origine est conservée
                self.assertEqual(apres["entrees"][cle], valeur, cle)
        self.assertAlmostEqual(c.montants_devis(relues)["ht"], c.montants_devis(lignes)["ht"], places=9)

    def test_ligne_relue_se_recalcule_a_l_identique(self):
        for l in self.lignes_exemple():
            c.sauver_devis(self.chemin("d.json"), [l])
            relue = c.charger_devis(self.chemin("d.json"))[1][0]
            nouveau = c.calculer_ligne(**relue["entrees"])
            self.assertAlmostEqual(nouveau["prix_unitaire"], relue["prix_unitaire"], places=9)
            self.assertAlmostEqual(nouveau["cout_revient"], relue["cout_revient"], places=9)

    def test_devis_d_une_ancienne_version(self):
        """Un devis sans les champs récents (nature, plateaux, conception, commission) se rouvre normalement."""
        l = self.ligne("PLA", 10, 500, 5)
        c.sauver_devis(self.chemin("d.json"), [l], "Ancien client")
        with open(self.chemin("d.json"), encoding="utf-8") as f:
            brut = json.load(f)
        for cle in ("nature", "plateforme", "plateaux", "commission"):
            brut["lignes"][0].pop(cle, None)
        for cle in ("conception_min", "plateaux", "plateforme", "nature"):
            brut["lignes"][0]["entrees"].pop(cle, None)
        for cle in ("numero", "date_emission", "client_adresse", "format"):
            brut.pop(cle, None)
        self.ecrire("ancien.json", json.dumps(brut))
        client, lignes, meta = c.charger_devis(self.chemin("ancien.json"))
        self.assertEqual((client, meta["numero"], meta["client_adresse"]), ("Ancien client", "", ""))
        e = lignes[0]["entrees"]
        self.assertEqual((e["nature"], e["plateaux"], e["conception_min"], e["plateforme"]), ("marchandises", 1, 0.0, False))
        self.assertEqual(lignes[0]["nature"], "marchandises")
        self.assertAlmostEqual(c.calculer_ligne(**e)["prix_unitaire"], l["prix_unitaire"], places=9)
        c.exporter_csv(self.chemin("e.csv"), lignes, client, interne=True)         # et s'exporte sans erreur

    def test_fichiers_invalides(self):
        c.sauver_devis(self.chemin("ok.json"), self.lignes_exemple(), "X")
        with open(self.chemin("ok.json"), encoding="utf-8") as f:
            ok = json.load(f)

        def variante(modif):
            donnees = copy.deepcopy(ok)
            modif(donnees)
            return json.dumps(donnees)

        mauvais = {
            "pas_json": "ceci n'est pas du json {",
            "autre_json": json.dumps({"TAUX_HORAIRE": 15}),
            "liste": "[1, 2, 3]",
            "prix_manquant": variante(lambda d: d["lignes"][1].pop("prix_unitaire")),
            "sans_entrees": variante(lambda d: d["lignes"][0].pop("entrees")),
            "mode_inconnu": variante(lambda d: d["lignes"][0].update(mode="n'importe quoi")),
            "texte_a_la_place_d_un_nombre": variante(lambda d: d["lignes"][0]["entrees"].update(poids_g="abc")),
            "nature_inconnue": variante(lambda d: d["lignes"][0]["entrees"].update(nature="autre")),
            "plateaux_nuls": variante(lambda d: d["lignes"][0]["entrees"].update(plateaux=0)),
            "ligne_pas_un_objet": variante(lambda d: d["lignes"].append("texte")),
        }
        for nom, contenu in mauvais.items():
            with self.subTest(fichier=nom):
                self.ecrire(f"{nom}.json", contenu)
                with self.assertRaises(ValueError) as erreur:
                    c.charger_devis(self.chemin(f"{nom}.json"))
                self.assertTrue(str(erreur.exception))

    def test_fichier_absent_et_ligne_sans_saisie(self):
        with self.assertRaises(OSError):
            c.charger_devis(self.chemin("absent.json"))
        with self.assertRaises(ValueError):
            c.sauver_devis(self.chemin("x.json"), [{"designation": "sans saisie d'origine"}])


# ============================================================ import depuis le trancheur
BAMBU = """; HEADER_BLOCK_START
; BambuStudio 01.09.00.70
; model printing time: 1h 5m 33s; total estimated time: 1h 12m 54s
; total layer number: 150
; total filament length [mm] : 7123.45
; total filament weight [g] : 21.34
; filament_density: 1.26
; HEADER_BLOCK_END
G1 X0 Y0
"""
PRUSA = """G1 X1 Y1
; filament used [mm] = 5000.00
; filament used [g] = 14.88
; total filament used [g] = 14.88
; estimated printing time (normal mode) = 1d 2h 3m 4s
; prusaslicer_config = begin
; layer_height = 0.2
"""
PRUSA_MULTI = "; generated by PrusaSlicer 2.7.1\n; filament used [g] = 1.2, 3.4\n; estimated printing time (normal mode) = 45m 10s\n"
CURA = ";FLAVOR:Marlin\n;TIME:3939\n;Filament used: 2.34567m\n;Layer height: 0.2\n;Generated with Cura_SteamEngine 5.7.0\nG1 X0\n"
ORCA = "; generated by OrcaSlicer 2.1.0\n; model printing time: 20m 1s; total estimated time: 25m 30s\n; total filament weight [g] : 3.5,4.5\n"
SLICE_UNE = ('<?xml version="1.0"?><config><header><header_item key="X" value="1"/></header><plate>'
             '<metadata key="index" value="1"/><metadata key="prediction" value="3939"/>'
             '<metadata key="weight" value="21.34"/><filament id="1" type="PLA" used_m="7.1" used_g="21.34"/></plate></config>')
SLICE_DEUX = ('<config><plate><metadata key="prediction" value="3939"/><metadata key="weight" value="21.34"/></plate>'
              '<plate><metadata key="prediction" value="1800"/><filament id="1" used_g="6.5"/>'
              '<filament id="2" used_g="3.5"/></plate></config>')


class TestTrancheur(BaseTest):
    def lire_g(self, nom, texte):
        return c.lire_fichier_trancheur(self.ecrire(nom, texte))

    def faire_3mf(self, nom, xml, entree="Metadata/slice_info.config"):
        chemin = self.chemin(nom)
        with zipfile.ZipFile(chemin, "w") as z:
            z.writestr("3D/3dmodel.model", "<model/>")
            if xml is not None:
                z.writestr(entree, xml)
        return chemin

    def test_bambu_studio(self):
        r = self.lire_g("bambu.gcode", BAMBU)
        self.assertAlmostEqual(r["heures"], 1 + 12 / 60 + 54 / 3600, places=9)
        self.assertAlmostEqual(r["poids_g"], 21.34)
        self.assertIn("Bambu", r["format"])
        self.assertEqual(r["notes"], [])

    def test_prusaslicer_jours_et_total(self):
        r = self.lire_g("prusa.gcode", PRUSA)
        self.assertAlmostEqual(r["heures"], 26 + 3 / 60 + 4 / 3600, places=9)
        self.assertAlmostEqual(r["poids_g"], 14.88)

    def test_plusieurs_filaments_additionnes(self):
        self.assertAlmostEqual(self.lire_g("multi.gcode", PRUSA_MULTI)["poids_g"], 4.6)
        r = self.lire_g("orca.gcode", ORCA)
        self.assertAlmostEqual(r["poids_g"], 8.0)
        self.assertIn("Orca", r["format"])

    def test_cura_poids_estime_et_signale(self):
        r = self.lire_g("cura.gcode", CURA)
        self.assertAlmostEqual(r["heures"], 3939 / 3600, places=9)
        self.assertAlmostEqual(r["poids_g"], 6.997, delta=0.01)
        self.assertTrue(r["notes"] and "estimé" in r["notes"][0])
        self.assertIn("Cura", r["format"])

    def test_gros_fichier_infos_en_fin(self):
        chemin = self.chemin("gros.gcode")
        with open(chemin, "w", encoding="utf-8") as f:
            f.write("; generated by PrusaSlicer 2.7.1\n")
            f.write("G1 X10.123 Y20.456 E0.01234\n" * 80_000)           # ~2,3 Mo
            f.write(PRUSA)
        self.assertGreater(os.path.getsize(chemin), 2 * 400_000)
        self.assertAlmostEqual(c.lire_fichier_trancheur(chemin)["poids_g"], 14.88)

    def test_informations_partielles(self):
        r = self.lire_g("poids.gcode", "; total filament weight [g] : 12.5\n")
        self.assertIsNone(r["heures"])
        self.assertTrue(any("Durée non trouvée" in n for n in r["notes"]))
        r = self.lire_g("duree.gcode", ";TIME:600\n")
        self.assertIsNone(r["poids_g"])
        self.assertTrue(any("Poids non trouvé" in n for n in r["notes"]))

    def test_gcode_sans_information(self):
        for nom, contenu in (("vide.gcode", ""), ("rien.gcode", "G1 X0 Y0\nG1 X1 Y1\n"), ("bin.gcode", "\x00\x01\x02")):
            with self.subTest(fichier=nom), self.assertRaises(ValueError):
                self.lire_g(nom, contenu)

    def test_3mf_une_et_deux_plaques(self):
        r = c.lire_fichier_trancheur(self.faire_3mf("une.gcode.3mf", SLICE_UNE))
        self.assertAlmostEqual(r["heures"], 3939 / 3600, places=9)
        self.assertAlmostEqual(r["poids_g"], 21.34)
        r = c.lire_fichier_trancheur(self.faire_3mf("deux.3mf", SLICE_DEUX))
        self.assertAlmostEqual(r["heures"], 5739 / 3600, places=9)
        self.assertAlmostEqual(r["poids_g"], 31.34)               # 2e plaque : somme des used_g
        self.assertEqual(r["notes"], ["2 plaques additionnées."])

    def test_3mf_invalides(self):
        self.faire_3mf("non_tranche.3mf", None)
        self.faire_3mf("sans_duree.3mf", '<config><plate><metadata key="index" value="1"/></plate></config>')
        self.faire_3mf("xml_casse.3mf", "<config><plate>")
        self.ecrire("pas_un_zip.3mf", "texte simple")
        for nom in ("non_tranche.3mf", "sans_duree.3mf", "xml_casse.3mf", "pas_un_zip.3mf"):
            with self.subTest(fichier=nom), self.assertRaises(ValueError) as erreur:
                c.lire_fichier_trancheur(self.chemin(nom))
            self.assertTrue(str(erreur.exception))

    def test_formats_resine_et_binaires_refuses(self):
        for nom in ("piece.pwmx", "piece.ctb", "piece.photon", "plan.bgcode"):
            self.ecrire(nom, "x")
            with self.subTest(fichier=nom), self.assertRaises(ValueError):
                c.lire_fichier_trancheur(self.chemin(nom))

    def test_fichier_absent(self):
        with self.assertRaises(OSError):
            c.lire_fichier_trancheur(self.chemin("absent.gcode"))


# ============================================================ exports CSV et devis imprimable
class TestExports(BaseTest):
    def lignes(self):
        return [self.ligne("PLA", 10, 500, 5), self.ligne("Résine standard", 1, 30, 2.25, nature="services",
                                                         plateforme=True)]

    def test_csv_client_sans_tva(self):
        c.exporter_csv(self.chemin("d.csv"), self.lignes(), "M. Dupont")
        texte = self.lire("d.csv")
        self.assertIn("Client;M. Dupont", texte)
        self.assertIn("Durée du lot (h:min:s)", texte)
        self.assertIn(";5:00:00;", texte)
        self.assertIn("10 %", texte)
        self.assertIn("TOTAL HT", texte)
        self.assertIn(c.MENTION_TVA, texte)
        self.assertNotIn("TTC", texte)
        self.assertNotIn("Bénéfice", texte, "le devis client ne montre ni coûts ni bénéfices")

    def test_csv_client_avec_tva(self):
        c._appliquer({"TAUX_TVA": 0.20})
        c.exporter_csv(self.chemin("d.csv"), self.lignes())
        texte = self.lire("d.csv")
        self.assertIn("TVA (20 %)", texte)
        self.assertIn("TOTAL TTC", texte)
        self.assertNotIn("293 B", texte)

    def test_csv_interne(self):
        c.exporter_csv(self.chemin("i.csv"), self.lignes(), interne=True)
        texte = self.lire("i.csv")
        for attendu in ("Commission unitaire", "Cotisations unitaires", "Bénéfice total", "Mode de prix", "Nature",
                        "Coût réel", "Catalogue + remises", "Prestation de services", "Vente de marchandises",
                        "BÉNÉFICE NET TOTAL"):
            self.assertIn(attendu, texte)
        self.assertNotIn(c.MENTION_TVA, texte)

    def test_csv_ouvrable_en_excel(self):
        c.exporter_csv(self.chemin("d.csv"), self.lignes())
        with open(self.chemin("d.csv"), encoding="utf-8-sig", newline="") as f:
            lignes = list(csv.reader(f, delimiter=";"))
        self.assertGreater(len(lignes), 5)
        with open(self.chemin("d.csv"), "rb") as f:
            self.assertEqual(f.read(3), b"\xef\xbb\xbf")                                   # BOM UTF-8

    # ---- devis imprimable
    def test_html_contenu(self):
        c._appliquer({"ENTREPRISE": {"nom": "Atelier 3D Stéphane", "siret": "123 456 789 00012",
                                     "adresse": "1 rue des Lilas, 83170 Brignoles", "contact": "06 00 00 00 00",
                                     "conditions": "Règlement à 30 jours."}, "VALIDITE_JOURS": 45})
        page = c.generer_devis_html(self.lignes(), "M. Dupont", "3 rue du Port", "DEV-2026-0007", date(2026, 12, 8))
        for attendu in ("Atelier 3D Stéphane", "SIRET : 123 456 789 00012", "1 rue des Lilas, 83170 Brignoles",
                        "06 00 00 00 00", "N° DEV-2026-0007", "Date : 08/12/2026",
                        f"Valable jusqu'au : {(date(2026, 12, 8) + timedelta(days=45)).strftime('%d/%m/%Y')}",
                        "M. Dupont", "3 rue du Port", "Pièce PLA", "Règlement à 30 jours.", "Bon pour accord",
                        "Total HT", c.MENTION_TVA, "window.print()"):
            self.assertIn(attendu, page)
        self.assertNotIn("Total TTC", page)
        self.assertNotIn("@@", page, "aucun emplacement du modèle ne doit rester vide")
        self.assertTrue(page.startswith("<!DOCTYPE html>"))

    def test_html_avec_tva(self):
        c._appliquer({"TAUX_TVA": 0.20})
        page = c.generer_devis_html(self.lignes(), "X", numero="DEV-2026-0001")
        self.assertIn("TVA (20 %)", page)
        self.assertIn("Total TTC", page)
        self.assertNotIn(c.MENTION_TVA, page)
        m = c.montants_devis(self.lignes())
        self.assertIn(c.eur_fr(m["ttc"]), page)

    def test_html_remise_affichee(self):
        self.assertIn("−10 %", c.generer_devis_html([self.ligne("PLA", 10, 500, 5)]))

    def test_html_echappe_les_saisies(self):
        c._appliquer({"ENTREPRISE": {"nom": "<b>Mon</b> & Cie", "conditions": "<script>alert(2)</script>"}})
        l = self.ligne("PLA", 1, 50, 1)
        l["designation"] = 'Support "mural" <img src=x onerror=alert(1)>'
        page = c.generer_devis_html([l], "<script>alert(1)</script>", "<i>adresse</i>", "DEV-1")
        for dangereux in ("<script>alert", "<b>Mon", "<img src=x", "<i>adresse"):
            self.assertNotIn(dangereux, page)
        for protege in ("&lt;script&gt;alert(1)&lt;/script&gt;", "&lt;b&gt;Mon&lt;/b&gt; &amp; Cie", "&lt;img src=x"):
            self.assertIn(protege, page)

    def test_html_entreprise_non_renseignee(self):
        page = c.generer_devis_html(self.lignes())
        self.assertIn("à renseigner dans Options", page)
        self.assertIn("(non numéroté)", page)

    def test_html_validite_par_defaut(self):
        page = c.generer_devis_html(self.lignes(), date_emission=date(2026, 12, 8))
        self.assertIn("Valable jusqu'au : 07/01/2027", page)


# ============================================================ journal des ventes et numérotation
class TestJournal(BaseTest):
    def donnees(self):
        d = c._donnees_vides()
        c.ajouter_vente(d, "2026-03-10", "A", "Support", "marchandises", 100)
        c.ajouter_vente(d, "2026-05-02", "B", "Boîtier sur plan", "services", 250.5)
        c.ajouter_vente(d, "2025-12-30", "C", "Ancienne vente", "marchandises", 999)
        return d

    def test_absent_donne_un_journal_vide(self):
        self.assertEqual(c.charger_donnees(), c._donnees_vides())

    def test_sauvegarde_et_rechargement(self):
        d = self.donnees()
        c.sauver_donnees(d)
        self.assertEqual(c.charger_donnees(), d)

    def test_ajout_validations(self):
        d = c._donnees_vides()
        for args in (("2026-13-01", "A", "x", "marchandises", 10), ("2026-01-01", "A", "x", "autre", 10),
                     ("2026-01-01", "A", "x", "marchandises", 0), ("2026-01-01", "A", "x", "marchandises", -5)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                c.ajouter_vente(d, *args)
        self.assertEqual(d["ventes"], [])
        v = c.ajouter_vente(d, "2026-01-01", "  Client  ", " lib ", "services", 10.456, "DEV-2026-0001")
        self.assertEqual((v["client"], v["libelle"], v["montant_ht"], v["devis"]), ("Client", "lib", 10.46, "DEV-2026-0001"))

    def test_ventes_par_annee_triees(self):
        d = self.donnees()
        self.assertEqual([v["client"] for v in c.ventes_annee(d, 2026)], ["A", "B"])
        self.assertEqual([v["client"] for v in c.ventes_annee(d, 2025)], ["C"])
        self.assertEqual(c.ventes_annee(d, 2024), [])
        c.ajouter_vente(d, "2026-01-05", "D", "x", "marchandises", 1)
        self.assertEqual([v["client"] for v in c.ventes_annee(d, 2026)], ["D", "A", "B"])

    def test_chiffre_d_affaires(self):
        ca = c.ca_annee(c.ventes_annee(self.donnees(), 2026))
        self.assertEqual(ca, {"total": 350.5, "marchandises": 100.0, "services": 250.5, "nombre": 2})
        self.assertEqual(c.ca_annee([])["total"], 0)

    def test_suppression(self):
        d = self.donnees()
        a_supprimer = [d["ventes"][0]["id"], "inexistant"]
        c.supprimer_ventes(d, a_supprimer)
        self.assertEqual(len(d["ventes"]), 2)
        self.assertNotIn("A", [v["client"] for v in d["ventes"]])

    def test_suivi_des_seuils_etats(self):
        def etat(ca_total, ca_services):
            ca = {"total": ca_total, "marchandises": ca_total - ca_services, "services": ca_services, "nombre": 1}
            return [b["etat"] for b in c.suivi_seuils(ca)]
        # ordre : micro total, micro services, TVA total, TVA services
        self.assertEqual(etat(0, 0), ["ok", "ok", "ok", "ok"])
        self.assertEqual(etat(60000, 20000), ["ok", "ok", "ok", "ok"])
        self.assertEqual(etat(70000, 30000), ["ok", "ok", "proche", "proche"])          # 82 % et 80 % des seuils TVA
        self.assertEqual(etat(86000, 38000), ["ok", "ok", "tolerance", "tolerance"])    # seuils de base TVA dépassés
        self.assertEqual(etat(94000, 42000), ["ok", "ok", "depasse", "depasse"])        # seuils majorés dépassés
        self.assertEqual(etat(170000, 70000), ["proche", "proche", "depasse", "depasse"])
        self.assertEqual(etat(210000, 90000), ["depasse", "depasse", "depasse", "depasse"])

    def test_suivi_des_seuils_valeurs(self):
        b = c.suivi_seuils({"total": 40000.0, "marchandises": 25000.0, "services": 15000.0, "nombre": 3})
        self.assertEqual(len(b), 4)
        self.assertAlmostEqual(b[0]["pct"], 40000 / 203100)
        self.assertAlmostEqual(b[0]["reste"], 203100 - 40000)
        self.assertEqual(b[0]["majore"], None)
        self.assertEqual(b[2]["majore"], 93500.0)
        self.assertEqual(b[3]["seuil"], 37500.0)
        self.assertIn("Il reste", b[0]["message"])

    def test_seuils_modifiables(self):
        c._appliquer({"SEUIL_TVA_VENTES": 100000, "SEUIL_TVA_VENTES_MAJORE": 110000, "ALERTE_SEUIL": 0.5})
        ca = {"total": 60000.0, "marchandises": 60000.0, "services": 0.0, "nombre": 1}
        self.assertEqual(c.suivi_seuils(ca)[2]["etat"], "proche")                 # 60 % >= 50 %

    def test_export_csv_du_journal(self):
        c.exporter_journal_csv(self.chemin("j.csv"), self.donnees(), 2026)
        texte = self.lire("j.csv")
        for attendu in ("Journal des ventes;2026", "10/03/2026;A;Support;Vente de marchandises;100,00",
                        "02/05/2026;B;Boîtier sur plan;Prestation de services;250,50", "CA mixte HT;;;;350,50",
                        "Suivi des seuils", "Plafond micro-entreprise"):
            self.assertIn(attendu, texte)
        self.assertNotIn("Ancienne vente", texte, "seule l'année demandée est exportée")

    def test_journal_illisible_mis_de_cote(self):
        self.ecrire("journal.json", "{ceci n'est pas du json")
        with self.assertRaises(ValueError) as erreur:
            c.charger_donnees()
        self.assertIn("illisible", str(erreur.exception))
        self.assertFalse(os.path.exists(self.chemin("journal.json")))
        self.assertTrue(os.path.exists(self.chemin("journal.json.illisible")))
        self.assertEqual(c.charger_donnees(), c._donnees_vides())             # le suivant repart d'un journal vide

    def test_journal_structure_invalide(self):
        for contenu in ('{"ventes": [{"date": "pas une date", "nature": "services", "montant_ht": 5}]}',
                        '{"ventes": [{"date": "2026-01-01", "nature": "autre", "montant_ht": 5}]}',
                        '{"ventes": [{"date": "2026-01-01", "nature": "services"}]}', '{"ventes": "oups"}', "[]"):
            with self.subTest(contenu=contenu[:40]):
                self.ecrire("journal.json", contenu)
                with self.assertRaises(ValueError):
                    c.charger_donnees()

    # ---- numérotation des devis
    def test_numerotation(self):
        d = c._donnees_vides()
        jour = date(2026, 12, 8)
        self.assertEqual(c.numero_devis(d, jour), "DEV-2026-0001")
        self.assertEqual(c.numero_devis(d, jour), "DEV-2026-0001", "un aperçu ne consomme pas le numéro")
        self.assertEqual(c.numero_devis(d, jour, reserver=True), "DEV-2026-0001")
        self.assertEqual(c.numero_devis(d, jour), "DEV-2026-0002")
        self.assertEqual(c.numero_devis(d, jour, reserver=True), "DEV-2026-0002")
        self.assertEqual(c.numero_devis(d, jour, reserver=True), "DEV-2026-0003")
        self.assertEqual(c.numero_devis(d, date(2027, 1, 4), reserver=True), "DEV-2027-0001", "repart de 1 chaque année")
        self.assertEqual(d["numerotation"], {"annee": 2027, "dernier": 1})

    def test_numerotation_prefixe_et_persistance(self):
        c._appliquer({"ENTREPRISE": {"prefixe": "AT3D"}})
        d = c._donnees_vides()
        self.assertEqual(c.numero_devis(d, date(2026, 5, 1), reserver=True), "AT3D-2026-0001")
        c.sauver_donnees(d)
        d2 = c.charger_donnees()
        self.assertEqual(c.numero_devis(d2, date(2026, 6, 1), reserver=True), "AT3D-2026-0002")


# ============================================================ interface graphique (tkinter simulé)
class _Variable:
    def __init__(self, value=""):
        self._valeur = value
        self._rappels = []

    def get(self):
        return self._valeur

    def set(self, valeur):
        self._valeur = valeur
        for rappel in list(self._rappels):
            rappel()

    def trace_add(self, mode, rappel):
        self._rappels.append(rappel)


class _VariableBooleenne(_Variable):
    def __init__(self, value=False):
        super().__init__(value)


class _Widget:
    """Widget simulé : ne dessine rien, mais garde ses options, ses lignes (Treeview) et ses événements."""

    def __init__(self, *args, **options):
        self.options = dict(options)
        self.valeurs = {}
        self.evenements = {}
        self.lignes = []
        self.etiquettes = []
        self.selection_courante = []

    def grid(self, *a, **k):
        return None

    pack = columnconfigure = rowconfigure = title = mainloop = add = heading = column = tag_configure = grid

    def configure(self, **options):
        self.options.update(options)

    def bind(self, evenement, rappel):
        self.evenements[evenement] = rappel

    def __setitem__(self, cle, valeur):
        self.valeurs[cle] = valeur

    def __getitem__(self, cle):
        return self.valeurs[cle]

    # --- comportement de Treeview
    def delete(self, *identifiants):
        self.lignes, self.etiquettes = [], []

    def get_children(self):
        return list(range(len(self.lignes)))

    def insert(self, parent, position, values=(), tags=(), **options):
        self.lignes.append(tuple(values))
        self.etiquettes.append(tuple(tags))

    def selection(self):
        return list(self.selection_courante)

    def index(self, identifiant):
        return identifiant


class InterfaceSimulee:
    """Remplace tkinter par une version simulée le temps d'un test (aucune fenêtre ne s'ouvre)."""
    NOMS = ("tkinter", "tkinter.ttk", "tkinter.messagebox", "tkinter.filedialog")

    def __init__(self):
        self.messages = []                  # (type, titre, texte)
        self.reponse_oui = True             # réponse donnée aux questions oui/non
        self.fichier_a_ouvrir = ""          # chemin « choisi » dans la boîte Ouvrir (vide = annulation)
        self.fichier_a_enregistrer = ""     # idem pour Enregistrer sous
        self.proposition = ""               # nom de fichier proposé par la dernière boîte Enregistrer sous
        self.filtres = None                 # types de fichiers proposés par la dernière boîte Ouvrir
        self.boutons = {}

    def __enter__(self):
        ici = self
        tk = types.ModuleType("tkinter")
        tk.StringVar, tk.BooleanVar, tk.Tk = _Variable, _VariableBooleenne, _Widget
        ttk = types.ModuleType("tkinter.ttk")
        for nom in ("Notebook", "Frame", "Label", "Entry", "Checkbutton", "LabelFrame", "Treeview", "Progressbar"):
            setattr(ttk, nom, type(nom, (_Widget,), {}))

        class Combobox(_Widget):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                self.valeurs["values"] = k.get("values")

        class Button(_Widget):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                ici.boutons[k.get("text")] = k.get("command")

        ttk.Combobox, ttk.Button = Combobox, Button
        mb = types.ModuleType("tkinter.messagebox")
        mb.showinfo = lambda titre, texte, **k: ici.messages.append(("info", titre, texte))
        mb.showerror = lambda titre, texte, **k: ici.messages.append(("erreur", titre, texte))

        def question(titre, texte, **k):
            ici.messages.append(("question", titre, texte))
            return ici.reponse_oui
        mb.askyesno = question
        fd = types.ModuleType("tkinter.filedialog")

        def ouvrir(**k):
            ici.filtres = k.get("filetypes")
            return ici.fichier_a_ouvrir
        fd.askopenfilename = ouvrir

        def enregistrer_sous(**k):
            ici.proposition = k.get("initialfile", "")
            return ici.fichier_a_enregistrer
        fd.asksaveasfilename = enregistrer_sous
        tk.ttk, tk.messagebox, tk.filedialog = ttk, mb, fd
        self._avant = {nom: sys.modules.get(nom) for nom in self.NOMS}
        sys.modules.update({"tkinter": tk, "tkinter.ttk": ttk, "tkinter.messagebox": mb, "tkinter.filedialog": fd})
        return self

    def __exit__(self, *exc):
        for nom, module in self._avant.items():
            if module is None:
                sys.modules.pop(nom, None)
            else:
                sys.modules[nom] = module

    def dernier(self, type_=None):
        """Dernier message affiché (éventuellement d'un type donné)."""
        for message in reversed(self.messages):
            if type_ is None or message[0] == type_:
                return message
        return None


class InterfaceBase(BaseTest):
    """Fenêtre simulée et aides communes aux tests d'interface."""
    def setUp(self):
        super().setUp()
        self.tk = InterfaceSimulee()
        self.tk.__enter__()
        self.addCleanup(self.tk.__exit__)
        patch = mock.patch.object(c.webbrowser, "open")
        self.navigateur = patch.start()
        self.addCleanup(patch.stop)
        self.a = {}
        c.lancer_gui(self.a)
        self.v = self.a["v"]

    # ---- aides
    def saisir(self, designation="Pièce", matiere="PLA", quantite=1, poids=50, h=2, mn=0, s=0, prepa=10,
               conception=0, finitions=5, frais=0, plateaux=1, nature="Vente de marchandises", plateforme=False):
        valeurs = dict(designation=designation, matiere=matiere, quantite=quantite, poids=poids, h=h, min=mn, sec=s,
                       prepa=prepa, conception=conception, finitions=finitions, frais=frais, plateaux=plateaux,
                       nature=nature)
        for cle, valeur in valeurs.items():
            self.v[cle].set(str(valeur))
        self.a["plateforme"].set(plateforme)

    def ajouter(self, **saisie):
        self.saisir(**saisie)
        self.a["ajouter"]()

    @property
    def table(self):
        return self.a["tableau"].lignes

    @property
    def detail(self):
        return self.a["detail_tab"].lignes

    def selectionner(self, index):
        self.a["tableau"].selection_courante = [index]


class TestInterface(InterfaceBase):
    # ---- démarrage
    def test_demarrage(self):
        self.assertEqual(self.a["lignes"], [])
        self.assertEqual(self.table, [])
        self.assertEqual(self.a["total_txt"].get(), "Devis vide")
        self.assertIn("Coût de revient", self.a["apercu"].get())
        self.assertTrue(self.detail, "le détail des coûts est rempli dès l'ouverture")
        for bouton in ("Ajouter au devis", "Modifier la ligne", "Mettre à jour la ligne", "Supprimer la sélection",
                       "Tout vider", "Ouvrir un devis…", "Enregistrer le devis…", "Devis imprimable (HTML)…",
                       "Export interne (avec coûts)", "Exporter le devis (CSV client)", "Importer depuis le trancheur…",
                       "Ajouter la vente", "Enregistrer les options", "Rétablir les valeurs d'origine",
                       "Ajouter le devis au journal des ventes"):
            self.assertIn(bouton, self.tk.boutons, bouton)

    def test_boutons_branches_sur_les_bonnes_fonctions(self):
        self.ajouter(designation="Via bouton")
        self.assertEqual(len(self.a["lignes"]), 1)
        self.tk.boutons["Ajouter au devis"]()
        self.assertEqual(len(self.a["lignes"]), 2)
        self.tk.boutons["Tout vider"]()
        self.assertEqual(self.a["lignes"], [])

    # ---- ajout d'une ligne et détail des coûts
    def test_ajout_d_une_ligne_fdm(self):
        self.ajouter(designation="Supports", quantite=10, poids=500, h=5)
        attendu = c.calculer_ligne("x", "PLA", 10, 500, 5, 10, 5)
        self.assertEqual(self.table[0][:7], ("Supports", "PLA", "Imprimante FDM", 10, "9.00 €", "-10 %", "90.00 €"))
        self.assertEqual(self.a["lignes"][0]["prix_unitaire"], attendu["prix_unitaire"])
        e = self.a["lignes"][0]["entrees"]
        self.assertEqual((e["plateaux"], e["conception_min"], e["plateforme"], e["nature"]),
                         (1, 0.0, False, "marchandises"))
        self.assertIn("Total HT : 90.00 €", self.a["total_txt"].get())

    def test_detail_des_couts_en_direct(self):
        self.saisir(matiere="Résine standard", quantite=5, poids=50, h=3, conception=30, plateaux=1)
        noms = [l[0] for l in self.detail]
        for poste in ("Matière", "Électricité", "Usure machine", "Consommables", "Finitions", "Préparation",
                      "Conception", "Frais fixes", "Coût de revient", "Bénéfice net", "Prix de vente HT"):
            self.assertIn(poste, noms)
        self.assertNotIn("Commission plateforme (10 %)", noms)
        self.assertEqual(self.detail[-1][2], "100,0 %")
        self.assertIn("fort", self.a["detail_tab"].etiquettes[-1], "les sous-totaux sont en gras")
        self.a["plateforme"].set(True)
        self.assertTrue(any(l[0].startswith("Commission plateforme") for l in self.detail))
        r = c.calculer_ligne("x", "Résine standard", 5, 50, 3, 10, 5, conception_min=30, plateforme=True)
        self.assertEqual(self.detail[-1][1], f"{r['prix_unitaire']:.2f} €")
        cout = next(l for l in self.detail if l[0] == "Coût de revient")
        self.assertEqual(cout[1], f"{r['cout_revient']:.2f} €")

    def test_apercu_invalide_vide_le_detail(self):
        self.v["poids"].set("abc")
        self.assertIn("valeurs numériques valides", self.a["apercu"].get())
        self.assertEqual(self.detail, [])
        self.v["poids"].set("50")
        self.assertTrue(self.detail)

    def test_nouveaux_champs_modifient_le_prix(self):
        base = c.calculer_ligne("x", "Résine standard", 4, 80, 2, 10, 5)
        self.ajouter(matiere="Résine standard", quantite=4, poids=80, h=2)
        self.ajouter(matiere="Résine standard", quantite=4, poids=80, h=2, plateaux=2, conception=60,
                     nature="Prestation de services", plateforme=True)
        avance = c.calculer_ligne("x", "Résine standard", 4, 80, 2, 10, 5, conception_min=60, plateaux=2,
                                  plateforme=True, nature="services")
        self.assertEqual(self.a["lignes"][0]["prix_unitaire"], base["prix_unitaire"])
        self.assertEqual(self.a["lignes"][1]["prix_unitaire"], avance["prix_unitaire"])
        self.assertGreater(avance["prix_unitaire"], base["prix_unitaire"])
        self.assertEqual(self.a["lignes"][1]["nature"], "services")

    def test_valeurs_invalides_refusees(self):
        for cle, mauvaise in (("quantite", "0"), ("plateaux", "0"), ("min", "-5"), ("poids", "-1"),
                              ("prepa", "abc"), ("conception", "-10"), ("quantite", "")):
            with self.subTest(champ=cle, valeur=mauvaise):
                self.saisir()
                self.v[cle].set(mauvaise)
                avant = len(self.tk.messages)
                self.a["ajouter"]()
                self.assertEqual(self.a["lignes"], [])
                self.assertEqual(self.tk.messages[avant][0], "erreur")

    # ---- modifier une ligne
    def test_modifier_et_mettre_a_jour(self):
        self.ajouter(designation="Support", quantite=10, poids=500, h=5)
        self.ajouter(designation="Boîtier", matiere="Résine standard", quantite=2, poids=40, h=2, mn=15, s=30,
                     plateaux=2, conception=45, nature="Prestation de services", plateforme=True)
        self.a["tableau"].selection_courante = []
        self.a["modifier"]()
        self.assertEqual(self.tk.dernier()[0], "info")
        self.a["mettre_a_jour"]()
        self.assertIn("Modifier la ligne", self.tk.dernier()[2])

        self.selectionner(1)
        self.a["modifier"]()
        self.assertEqual((self.v["designation"].get(), self.v["matiere"].get(), self.v["quantite"].get(),
                          self.v["plateaux"].get(), self.v["conception"].get(), self.v["nature"].get(),
                          self.a["plateforme"].get()),
                         ("Boîtier", "Résine standard", "2", "2", "45", "Prestation de services", True))
        self.assertEqual((self.v["h"].get(), self.v["min"].get(), self.v["sec"].get()), ("2", "15", "30"))
        self.assertIn("ligne n° 2", self.a["edition_txt"].get())
        self.v["designation"].set("Boîtier v2")
        self.v["conception"].set("0")
        self.a["plateforme"].set(False)
        self.a["mettre_a_jour"]()
        attendu = c.calculer_ligne("x", "Résine standard", 2, 40, 2 + 15 / 60 + 30 / 3600, 10, 5, plateaux=2,
                                   nature="services")
        self.assertEqual(len(self.table), 2)
        self.assertEqual(self.table[1][0], "Boîtier v2")
        self.assertEqual(self.a["lignes"][1]["prix_unitaire"], attendu["prix_unitaire"])
        self.assertEqual(self.table[0][0], "Support")
        self.assertEqual(self.a["edition_txt"].get(), "")

    def test_double_clic_ajouter_et_supprimer_pendant_une_edition(self):
        self.ajouter(designation="A")
        self.ajouter(designation="B")
        self.selectionner(1)
        self.a["tableau"].evenements["<Double-1>"](None)
        self.assertEqual(self.v["designation"].get(), "B")
        self.v["designation"].set("B copie")
        self.a["ajouter"]()                                         # copie, fin de l'édition
        self.assertEqual([l[0] for l in self.table], ["A", "B", "B copie"])
        self.assertEqual(self.a["edition_txt"].get(), "")
        self.selectionner(0)
        self.a["modifier"]()
        self.selectionner(2)
        self.a["supprimer"]()
        self.assertEqual(len(self.table), 2)
        self.assertEqual(self.a["edition_txt"].get(), "")

    def test_mise_a_jour_invalide_laisse_la_ligne_intacte(self):
        self.ajouter(designation="A")
        self.selectionner(0)
        self.a["modifier"]()
        self.v["min"].set("-3")
        self.a["mettre_a_jour"]()
        self.assertEqual(self.tk.dernier()[0], "erreur")
        self.assertEqual(self.table[0][0], "A")

    def test_materiau_supprime_signale_au_rechargement(self):
        self.ajouter(designation="A", matiere="ASA")
        c._appliquer({"MATIERES": {"PETG": ["fdm", 22, "catalogue"]}})
        self.selectionner(0)
        self.a["modifier"]()
        self.assertIn("n'existe plus", self.tk.dernier()[2])
        self.assertEqual(self.v["matiere"].get(), "PETG")

    # ---- enregistrer / ouvrir un devis
    def test_enregistrer_et_ouvrir_un_devis(self):
        self.ajouter(designation="Support", quantite=10, poids=500, h=5)
        self.ajouter(designation="Boîtier", matiere="Résine standard", plateaux=2, conception=20)
        self.a["client"].set("M. Dupont")
        self.a["client_adresse"].set("3 rue du Port")
        self.a["meta"].update(numero="DEV-2026-0042", date="2026-12-01")
        avant = list(self.table)
        self.tk.fichier_a_enregistrer = self.chemin("devis.json")
        self.a["enregistrer_devis"]()
        self.assertEqual(self.tk.dernier()[0], "info")
        self.assertTrue(os.path.exists(self.chemin("devis.json")))

        self.tk.reponse_oui = True
        self.a["vider"]()
        self.assertEqual((self.table, self.a["meta"]["numero"], self.a["numero_txt"].get()), ([], "", ""))
        self.a["client"].set("")
        self.a["client_adresse"].set("")
        self.tk.fichier_a_ouvrir = self.chemin("devis.json")
        self.a["ouvrir_devis"]()
        self.assertEqual(self.table, avant)
        self.assertEqual((self.a["client"].get(), self.a["client_adresse"].get(), self.a["meta"]["numero"]),
                         ("M. Dupont", "3 rue du Port", "DEV-2026-0042"))
        self.assertIn("DEV-2026-0042", self.a["numero_txt"].get())
        e = self.a["lignes"][1]["entrees"]
        self.assertEqual((e["plateaux"], e["conception_min"]), (2, 20.0))

    def test_annulations_et_fichiers_invalides(self):
        self.ajouter()
        n = len(self.tk.messages)
        self.tk.fichier_a_enregistrer = ""
        self.a["enregistrer_devis"]()
        self.tk.fichier_a_ouvrir = ""
        self.a["ouvrir_devis"]()
        self.assertEqual(len(self.tk.messages), n + 1, "seule la question « remplacer le devis ? » est posée")
        self.tk.reponse_oui = True
        self.tk.fichier_a_ouvrir = self.ecrire("faux.json", '{"TAUX_HORAIRE": 15}')
        self.a["ouvrir_devis"]()
        self.assertEqual(self.tk.dernier()[0], "erreur")
        self.assertEqual(len(self.table), 1, "le devis en cours est conservé")
        self.tk.fichier_a_ouvrir = self.chemin("absent.json")
        self.a["ouvrir_devis"]()
        self.assertEqual(self.tk.dernier()[0], "erreur")

    def test_refus_de_remplacer_le_devis_en_cours(self):
        self.ajouter()
        self.tk.fichier_a_enregistrer = self.chemin("d.json")
        self.a["enregistrer_devis"]()
        self.ajouter(designation="Autre")
        self.tk.reponse_oui = False
        self.tk.fichier_a_ouvrir = self.chemin("d.json")
        self.a["ouvrir_devis"]()
        self.assertEqual(len(self.table), 2)

    def test_ouverture_apres_changement_d_options(self):
        self.ajouter(designation="Support", quantite=10, poids=500, h=5)
        self.tk.fichier_a_enregistrer = self.chemin("d.json")
        self.a["enregistrer_devis"]()
        ancien_prix = self.table[0][4]
        c._appliquer({"TAUX_HORAIRE": 60})
        self.tk.reponse_oui = True
        self.a["vider"]()
        self.tk.fichier_a_ouvrir = self.chemin("d.json")
        self.tk.reponse_oui = False                       # « Non » : garder les prix enregistrés
        self.a["ouvrir_devis"]()
        self.assertEqual(self.table[0][4], ancien_prix)
        self.assertEqual(self.tk.dernier("question")[1], "Prix différents")
        self.tk.reponse_oui = True
        self.a["lignes"].clear()
        self.a["ouvrir_devis"]()                          # « Oui » : recalcul avec les options actuelles
        self.assertNotEqual(self.table[0][4], ancien_prix)
        self.assertEqual(self.a["lignes"][0]["prix_unitaire"], c.calculer_ligne(**self.a["lignes"][0]["entrees"])["prix_unitaire"])

    # ---- import depuis le trancheur
    def test_import_trancheur(self):
        self.saisir(designation="P", quantite=3, poids=99, h=9, mn=9, s=9, prepa=7)
        self.tk.fichier_a_ouvrir = self.ecrire("b.gcode", BAMBU)
        self.a["importer_trancheur"]()
        self.assertEqual(self.v["poids"].get(), "21,34")
        self.assertEqual((self.v["h"].get(), self.v["min"].get(), self.v["sec"].get()), ("1", "12", "54"))
        self.assertEqual((self.v["quantite"].get(), self.v["prepa"].get()), ("3", "7"), "les autres champs ne bougent pas")
        self.assertIn("Bambu Studio", self.tk.dernier("info")[2])
        self.assertIn("plateau", self.tk.dernier("info")[2])

    def test_import_partiel_erreurs_et_annulation(self):
        self.saisir(poids=77, h=3)
        self.tk.fichier_a_ouvrir = self.ecrire("d.gcode", ";TIME:600\n")
        self.a["importer_trancheur"]()
        self.assertEqual(self.v["poids"].get(), "77")
        self.assertEqual((self.v["h"].get(), self.v["min"].get()), ("0", "10"))
        self.assertIn("Poids non trouvé", self.tk.dernier("info")[2])
        for nom, mot in (("x.pwmx", "Anycubic"), ("rien.gcode", "Aucun poids")):
            avant = (self.v["poids"].get(), self.v["h"].get())
            self.tk.fichier_a_ouvrir = self.ecrire(nom, "G1 X0\n")
            self.a["importer_trancheur"]()
            self.assertEqual(self.tk.dernier()[0], "erreur")
            self.assertIn(mot, self.tk.dernier()[2])
            self.assertEqual((self.v["poids"].get(), self.v["h"].get()), avant)
        n = len(self.tk.messages)
        self.tk.fichier_a_ouvrir = ""
        self.a["importer_trancheur"]()
        self.assertEqual(len(self.tk.messages), n)

    def test_valeurs_importees_alimentent_le_calcul(self):
        self.saisir(quantite=4, prepa=10)
        self.tk.fichier_a_ouvrir = self.ecrire("b.gcode", BAMBU)
        self.a["importer_trancheur"]()
        attendu = c.calculer_ligne("x", "PLA", 4, 21.34, 1 + 12 / 60 + 54 / 3600, 10, 5)
        self.assertIn(f"Coût de revient : {attendu['cout_revient']:.2f} €", self.a["apercu"].get())

    # ---- devis imprimable
    def test_devis_imprimable(self):
        c._appliquer({"ENTREPRISE": {"nom": "Atelier 3D", "siret": "123 456 789 00012"}})
        self.ajouter(designation="Support", quantite=10, poids=500, h=5)
        self.a["client"].set("M. Dupont")
        self.a["client_adresse"].set("3 rue du Port")
        annee = date.today().year
        self.tk.fichier_a_enregistrer = self.chemin("devis.html")
        self.a["devis_imprimable"]()
        self.assertEqual(self.tk.proposition, f"DEV-{annee}-0001.html")
        self.assertEqual(self.a["meta"]["numero"], f"DEV-{annee}-0001")
        self.assertEqual(self.a["meta"]["date"], date.today().isoformat())
        self.assertIn(f"DEV-{annee}-0001", self.a["numero_txt"].get())
        page = self.lire("devis.html")
        for attendu in (f"N° DEV-{annee}-0001", "Atelier 3D", "SIRET : 123 456 789 00012", "M. Dupont", "3 rue du Port",
                        "Support", "Bon pour accord", c.MENTION_TVA):
            self.assertIn(attendu, page)
        self.navigateur.assert_called_once()
        self.assertTrue(self.navigateur.call_args[0][0].startswith("file://"))
        self.assertIn("PDF", self.tk.dernier("info")[2])
        with open(c.FICHIER_DONNEES, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["numerotation"], {"annee": annee, "dernier": 1})

        self.a["devis_imprimable"]()                                  # même devis : même numéro, rien de consommé
        self.assertEqual(self.tk.proposition, f"DEV-{annee}-0001.html")
        self.assertEqual(c.charger_donnees()["numerotation"]["dernier"], 1)

        self.a["vider"]()
        self.ajouter(designation="Autre devis")
        self.a["devis_imprimable"]()
        self.assertEqual(self.a["meta"]["numero"], f"DEV-{annee}-0002")

    def test_devis_imprimable_annule_ne_consomme_pas_de_numero(self):
        self.ajouter()
        self.tk.fichier_a_enregistrer = ""
        self.a["devis_imprimable"]()
        self.assertEqual(self.a["meta"]["numero"], "")
        self.assertEqual(c.charger_donnees()["numerotation"]["dernier"], 0)
        self.navigateur.assert_not_called()

    def test_devis_imprimable_avec_tva(self):
        c._appliquer({"TAUX_TVA": 0.20})
        self.ajouter()
        self.tk.fichier_a_enregistrer = self.chemin("t.html")
        self.a["devis_imprimable"]()
        self.assertIn("Total TTC", self.lire("t.html"))
        self.assertIn("TTC", self.a["total_txt"].get())

    def test_devis_vide_refuse(self):
        for fonction in ("devis_imprimable", "enregistrer_devis", "bouton_ajouter_devis_au_journal"):
            self.a[fonction]()
            self.assertEqual(self.tk.dernier()[0], "info", fonction)
        self.a["exporter"](False)
        self.assertEqual(self.tk.dernier()[0], "info")

    def test_numero_enregistre_avec_le_devis(self):
        self.ajouter()
        self.tk.fichier_a_enregistrer = self.chemin("devis.html")
        self.a["devis_imprimable"]()
        numero = self.a["meta"]["numero"]
        self.tk.fichier_a_enregistrer = self.chemin("devis.json")
        self.a["enregistrer_devis"]()
        self.assertEqual(c.charger_devis(self.chemin("devis.json"))[2]["numero"], numero)

    # ---- exports CSV
    def test_exports_csv(self):
        self.ajouter(designation="Support", quantite=10, poids=500, h=5)
        self.a["client"].set("M. Dupont")
        self.tk.fichier_a_enregistrer = self.chemin("client.csv")
        self.a["exporter"](False)
        self.tk.fichier_a_enregistrer = self.chemin("interne.csv")
        self.a["exporter"](True)
        self.assertIn("Client;M. Dupont", self.lire("client.csv"))
        self.assertIn("Commission unitaire", self.lire("interne.csv"))

    # ---- onglet Ventes
    def test_ajouter_une_vente(self):
        a = self.a
        a["vente_date"].set("15/06/2026")
        a["vente_client"].set("Mme Martin")
        a["vente_libelle"].set("Figurines")
        a["vente_montant"].set("120,50")
        a["bouton_ajouter_vente"]()
        self.assertEqual(a["annee"].get(), "2026")
        self.assertEqual(a["tab_ventes"].lignes[0],
                         ("15/06/2026", "Mme Martin", "Figurines", "Vente de marchandises", c.eur_fr(120.5), ""))
        self.assertIn("120,50", a["resume_txt"].get())
        self.assertEqual(a["vente_montant"].get(), "")
        journal = c.charger_donnees()
        self.assertEqual([v["montant_ht"] for v in journal["ventes"]], [120.5])

    def test_vente_invalide_refusee(self):
        a = self.a
        for date_, montant in (("15/06/2026", "abc"), ("15/06/2026", "0"), ("15/06/2026", "-5"), ("31/02/2026", "10"),
                               ("pas une date", "10")):
            with self.subTest(date=date_, montant=montant):
                a["vente_date"].set(date_)
                a["vente_montant"].set(montant)
                a["bouton_ajouter_vente"]()
                self.assertEqual(self.tk.dernier()[0], "erreur")
        self.assertEqual(c.charger_donnees()["ventes"], [])

    def test_devis_au_journal_reparti_par_nature(self):
        a = self.a
        self.ajouter(designation="Objets", quantite=10, poids=500, h=5)
        self.ajouter(designation="Sur plan", matiere="Résine standard", quantite=1, poids=30, h=2,
                     nature="Prestation de services")
        a["client"].set("M. Dupont")
        a["vente_date"].set("15/06/2026")
        attendu = c.montants_devis(a["lignes"])["par_nature"]
        a["bouton_ajouter_devis_au_journal"]()
        ventes = c.charger_donnees()["ventes"]
        self.assertEqual({v["nature"]: v["montant_ht"] for v in ventes},
                         {"marchandises": round(attendu["marchandises"], 2), "services": round(attendu["services"], 2)})
        self.assertTrue(all(v["client"] == "M. Dupont" and v["date"] == "2026-06-15" for v in ventes))
        self.assertEqual(a["annee"].get(), "2026")
        self.assertEqual(len(a["tab_ventes"].lignes), 2)
        self.assertEqual(self.tk.dernier("info")[1], "Journal des ventes")

    def test_devis_deja_au_journal_demande_confirmation(self):
        a = self.a
        self.ajouter(designation="Objets", quantite=10, poids=500, h=5)
        a["meta"].update(numero="DEV-2026-0003", date="2026-06-15")
        a["bouton_ajouter_devis_au_journal"]()
        self.assertEqual(len(c.charger_donnees()["ventes"]), 1)
        self.assertEqual(c.charger_donnees()["ventes"][0]["devis"], "DEV-2026-0003")
        self.tk.reponse_oui = False
        a["bouton_ajouter_devis_au_journal"]()
        self.assertEqual(len(c.charger_donnees()["ventes"]), 1, "refus : rien n'est ajouté")
        self.tk.reponse_oui = True
        a["bouton_ajouter_devis_au_journal"]()
        self.assertEqual(len(c.charger_donnees()["ventes"]), 2)

    def test_devis_au_journal_date_invalide(self):
        self.ajouter()
        self.a["vente_date"].set("n'importe quoi")
        self.a["bouton_ajouter_devis_au_journal"]()
        self.assertEqual(self.tk.dernier()[0], "erreur")
        self.assertEqual(c.charger_donnees()["ventes"], [])

    def test_supprimer_des_ventes(self):
        a = self.a
        for jour, client in (("10/03/2026", "A"), ("05/01/2026", "B"), ("20/05/2026", "C")):
            a["vente_date"].set(jour)
            a["vente_client"].set(client)
            a["vente_montant"].set("10")
            a["bouton_ajouter_vente"]()
        self.assertEqual([l[1] for l in a["tab_ventes"].lignes], ["B", "A", "C"], "triées par date")
        a["bouton_supprimer_ventes"]()                                            # rien de sélectionné
        self.assertEqual(self.tk.dernier()[0], "info")
        a["tab_ventes"].selection_courante = [1]                                  # « A »
        self.tk.reponse_oui = False
        a["bouton_supprimer_ventes"]()
        self.assertEqual(len(c.charger_donnees()["ventes"]), 3)
        self.tk.reponse_oui = True
        a["bouton_supprimer_ventes"]()
        self.assertEqual(sorted(v["client"] for v in c.charger_donnees()["ventes"]), ["B", "C"])
        self.assertEqual([l[1] for l in a["tab_ventes"].lignes], ["B", "C"])

    def test_suivi_des_seuils_dans_l_onglet(self):
        a = self.a
        annee = date.today().year
        c.ajouter_vente(a["donnees"], f"{annee}-02-01", "A", "x", "services", 30000)     # 80 % du seuil TVA services
        c.ajouter_vente(a["donnees"], f"{annee}-02-02", "B", "y", "marchandises", 10000)
        a["maj_suivi"]()
        barres = a["barres"]
        self.assertEqual(len(barres), 4)
        self.assertEqual(barres[0]["titre"].get(), "Plafond micro-entreprise – CA mixte")
        self.assertIn("40\u00a0000,00\u00a0€ / 203\u00a0100,00\u00a0€", barres[0]["detail"].get())
        self.assertAlmostEqual(barres[0]["barre"]["value"], 40000 / 203100 * 100)
        self.assertEqual(barres[3]["etiquette"].options["foreground"], "#b45309")           # proche
        self.assertEqual(barres[0]["etiquette"].options["foreground"], "#15803d")           # ok
        self.assertIn("seuil majoré", barres[3]["detail"].get())
        self.assertIn("Attention", barres[3]["message"].get())
        c.ajouter_vente(a["donnees"], f"{annee}-03-01", "C", "z", "services", 20000)        # 50 000 € de services
        a["maj_suivi"]()
        self.assertEqual(barres[3]["etiquette"].options["foreground"], "#b91c1c")           # seuil majoré dépassé
        self.assertEqual(barres[3]["barre"]["value"], 100.0, "la barre est plafonnée à 100 %")
        self.assertIn("majoré dépassé", barres[3]["message"].get())

    def test_changer_d_annee(self):
        a = self.a
        c.ajouter_vente(a["donnees"], "2025-12-30", "Ancien", "x", "marchandises", 500)
        c.ajouter_vente(a["donnees"], "2026-01-02", "Récent", "y", "marchandises", 200)
        a["annee"].set("2025")
        a["maj_suivi"]()
        self.assertEqual([l[1] for l in a["tab_ventes"].lignes], ["Ancien"])
        self.assertIn("CA mixte 2025", a["resume_txt"].get())
        a["annee"].set("pas une année")
        a["maj_suivi"]()
        self.assertEqual(a["annee"].get(), str(date.today().year))

    def test_export_du_journal(self):
        a = self.a
        a["vente_date"].set("15/06/2026")
        a["vente_client"].set("Mme Martin")
        a["vente_montant"].set("120,50")
        a["bouton_ajouter_vente"]()
        self.tk.fichier_a_enregistrer = self.chemin("journal.csv")
        a["bouton_exporter_journal"]()
        self.assertEqual(self.tk.proposition, "journal_ventes_2026.csv")
        self.assertIn("15/06/2026;Mme Martin", self.lire("journal.csv"))
        self.assertIn("Suivi des seuils", self.lire("journal.csv"))

    def test_le_journal_persiste_entre_deux_lancements(self):
        a = self.a
        a["vente_date"].set("15/06/2026")
        a["vente_montant"].set("42")
        a["bouton_ajouter_vente"]()
        b = {}
        c.lancer_gui(b)
        b["annee"].set("2026")
        b["maj_suivi"]()
        self.assertEqual(len(b["tab_ventes"].lignes), 1)

    def test_journal_illisible_au_demarrage(self):
        self.ecrire("journal.json", "{abîmé")
        b = {}
        c.lancer_gui(b)
        self.assertEqual(self.tk.dernier()[0], "erreur")
        self.assertIn("illisible", self.tk.dernier()[2])
        self.assertEqual(b["donnees"]["ventes"], [])
        self.assertTrue(os.path.exists(self.chemin("journal.json.illisible")))

    # ---- ajouter le devis au journal : bouton de l'onglet Devis
    def test_bouton_journal_de_l_onglet_devis(self):
        self.ajouter()
        self.tk.boutons["Ajouter le devis au journal des ventes"]()
        self.assertEqual(len(c.charger_donnees()["ventes"]), 1)

    # ---- onglet Options
    def test_options_affichage_initial(self):
        o = self.a["opt"]
        self.assertEqual((o["COTISATIONS"].get(), o["MARGE"].get(), o["TAUX_TVA"].get(), o["SEUIL_MICRO_VENTES"].get(),
                          o["ALERTE_SEUIL"].get(), o["TAUX_CONCEPTION"].get(), o["COMMISSION"].get()),
                         ("12,3", "30", "0", "203100", "80", "20", "10"))
        self.assertEqual(list(self.a["imp_edit"]), ["Imprimante FDM", "Imprimante résine"])
        self.assertEqual(self.a["tab_imp"].lignes[0], ("Imprimante FDM", "FDM", "120 W", "0,3 €/h"))
        self.assertEqual(len(self.a["tab_mat"].lignes), len(c.MATIERES))
        self.assertEqual(len(self.a["tab_cons"].lignes), len(c.CONSOMMABLES))
        self.assertEqual(len(self.a["rem_cat"]["tab"].lignes), 4)
        self.assertEqual(self.a["rem_reel"]["tab"].lignes, [])

    def test_options_enregistrer(self):
        a = self.a
        for cle, valeur in (("TAUX_HORAIRE", "18"), ("MARGE", "35"), ("TAUX_CONCEPTION", "30"), ("COMMISSION", "8"),
                            ("COTISATIONS_SERVICES", "21,2"), ("VALIDITE_JOURS", "60")):
            a["opt"][cle].set(valeur)
        a["enregistrer"]()
        self.assertEqual((c.TAUX_HORAIRE, c.MARGE, c.TAUX_CONCEPTION, c.COMMISSION, c.VALIDITE_JOURS),
                         (18, 0.35, 30, 0.08, 60))
        self.assertIn("enregistrées", a["statut"].get())
        with open(c.FICHIER_REGLAGES, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["TAUX_CONCEPTION"], 30)
        self.assertEqual(a["opt"]["MARGE"].get(), "35")

    def test_options_valeurs_invalides(self):
        a = self.a
        a["opt"]["COTISATIONS"].set("abc")
        a["enregistrer"]()
        self.assertEqual(self.tk.dernier()[0], "erreur")
        self.assertIn("Cotisations – vente de marchandises", self.tk.dernier()[2])
        a["opt"]["COTISATIONS"].set("80")
        a["opt"]["MARGE"].set("35")
        a["enregistrer"]()
        self.assertIn("100 %", self.tk.dernier()[2])
        self.assertEqual((c.COTISATIONS, c.MARGE), (0.123, 0.3))
        self.assertFalse(os.path.exists(c.FICHIER_REGLAGES))

    def test_options_entreprise_et_mention(self):
        a = self.a
        for cle, valeur in (("nom", "Atelier X"), ("siret", "111 222 333 00044"), ("adresse", "2 rue Basse"),
                            ("contact", "a@b.fr"), ("prefixe", "AX"), ("conditions", "Paiement à 15 jours.")):
            a["opt_ent"][cle].set(valeur)
        a["opt_tva"].set("Mention personnalisée")
        a["enregistrer"]()
        self.assertEqual(c.ENTREPRISE["nom"], "Atelier X")
        self.assertEqual(c.MENTION_TVA, "Mention personnalisée")
        self.ajouter()
        self.tk.fichier_a_enregistrer = self.chemin("d.html")
        a["devis_imprimable"]()
        page = self.lire("d.html")
        for attendu in ("Atelier X", "SIRET : 111 222 333 00044", "Mention personnalisée", "Paiement à 15 jours.",
                        f"AX-{date.today().year}-0001"):
            self.assertIn(attendu, page)

    def test_options_tva_dans_les_totaux(self):
        self.ajouter(quantite=10, poids=500, h=5)
        self.assertNotIn("TTC", self.a["total_txt"].get())
        self.a["opt"]["TAUX_TVA"].set("20")
        self.a["enregistrer"]()
        self.assertIn("Total TTC : 108.00 €", self.a["total_txt"].get())
        self.assertIn("TTC", self.a["apercu"].get())

    def test_options_aide_au_calcul_du_cout_machine(self):
        a = self.a
        a["imp_prix"].set("1500")
        a["imp_duree"].set("5000")
        a["imp_entretien"].set("0")
        a["calculer_cout_machine"]()
        self.assertEqual(a["imp_cout"].get(), "0,3")
        a["imp_prix"].set("1200")
        a["imp_entretien"].set("300")
        a["imp_duree"].set("3000")
        a["calculer_cout_machine"]()
        self.assertEqual(a["imp_cout"].get(), "0,5")
        a["imp_nom"].set("Imprimante FDM")
        a["imp_type"].set("FDM")
        a["imp_puissance"].set("150")
        a["ajouter_imp"]()                                           # même nom : modification
        a["enregistrer"]()
        p = c.IMPRIMANTES["Imprimante FDM"]
        self.assertEqual((p["cout_machine_h"], p["prix_machine"], p["duree_vie_h"], p["puissance_w"]), (0.5, 1200, 3000, 150))
        self.assertAlmostEqual(c.calculer_ligne("x", "PLA", 1, 50, 2, 0, 0)["detail"]["Usure machine"], 1.0)

    def test_options_aide_au_calcul_erreurs(self):
        a = self.a
        a["imp_cout"].set("0,42")
        a["imp_prix"].set("500")
        a["imp_entretien"].set("0")
        a["imp_duree"].set("0")
        a["calculer_cout_machine"]()
        self.assertEqual(self.tk.dernier()[0], "erreur")
        a["imp_duree"].set("abc")
        a["calculer_cout_machine"]()
        self.assertIn("nombres", self.tk.dernier()[2])
        self.assertEqual(a["imp_cout"].get(), "0,42", "le coût n'est pas modifié en cas d'erreur")

    def test_options_consommables(self):
        a = self.a
        a["cons_nom"].set("Colle")
        a["cons_type"].set("fdm")
        a["cons_cout"].set("0,05")
        a["cons_base"].set("par plateau")
        a["ajouter_cons"]()
        self.assertIn(("Colle", "fdm", 0.05, "plateau"), a["cons_edit"])
        self.assertEqual(a["tab_cons"].lignes[-1], ("Colle", "FDM", "0,05 €", "par plateau"))
        n = len(a["cons_edit"])
        a["cons_cout"].set("0,08")
        a["ajouter_cons"]()                                              # même nom et type : modification
        self.assertEqual(len(a["cons_edit"]), n)
        self.assertIn(("Colle", "fdm", 0.08, "plateau"), a["cons_edit"])
        for nom, cout, base in (("", "1", "par plateau"), ("X", "-1", "par plateau"), ("X", "abc", "par plateau"),
                                ("X", "1", "")):
            a["cons_nom"].set(nom)
            a["cons_cout"].set(cout)
            a["cons_base"].set(base)
            a["ajouter_cons"]()
            self.assertEqual(self.tk.dernier()[0], "erreur", (nom, cout, base))
        self.assertEqual(len(a["cons_edit"]), n)
        a["enregistrer"]()
        self.assertIn(("Colle", "fdm", 0.08, "plateau"), c.CONSOMMABLES)
        self.assertAlmostEqual(c.calculer_ligne("x", "PLA", 1, 50, 2, 0, 0)["detail"]["Consommables"], 0.08)
        # sélection d'une ligne : ses valeurs reviennent dans les champs, puis suppression
        index = [x[0] for x in a["cons_edit"]].index("Colle")
        a["tab_cons"].selection_courante = [index]
        a["tab_cons"].evenements["<<TreeviewSelect>>"]()
        self.assertEqual((a["cons_nom"].get(), a["cons_cout"].get(), a["cons_base"].get()), ("Colle", "0,08", "par plateau"))
        a["supprimer_cons"]()
        a["enregistrer"]()
        self.assertNotIn("Colle", [x[0] for x in c.CONSOMMABLES])

    def test_options_consommables_par_defaut_resine(self):
        noms = [x[0] for x in c.CONSOMMABLES]
        for attendu in ("Alcool isopropylique (lavage)", "Gants et papier absorbant", "Filtres à résine", "Film du bac (FEP)"):
            self.assertIn(attendu, noms)

    def test_options_materiaux(self):
        a = self.a
        a["mat_nom"].set("Nylon")
        a["mat_type"].set("fdm")
        a["mat_prix"].set("60")
        a["mat_mode"].set("Coût réel + remises")
        a["ajouter_mat"]()
        a["enregistrer"]()
        self.assertEqual(c.MATIERES["Nylon"], ("fdm", 60.0, "reel"))
        self.assertIn("Nylon", a["cb_matiere"].valeurs["values"])
        a["mat_nom"].set("PLA")
        a["mat_type"].set("fdm")
        a["mat_prix"].set("25")
        a["mat_mode"].set("Catalogue + remises")
        a["ajouter_mat"]()
        a["mat_nom"].set("")
        a["ajouter_mat"]()
        self.assertEqual(self.tk.dernier()[0], "erreur")
        a["tab_mat"].selection_courante = [list(a["mat_edit"]).index("ASA")]
        a["supprimer_mat"]()
        a["enregistrer"]()
        self.assertEqual(c.MATIERES["PLA"][1], 25.0)
        self.assertNotIn("ASA", c.MATIERES)

    def test_options_deux_tableaux_de_remises(self):
        a = self.a
        a["rem_reel"]["seuil"].set("10")
        a["rem_reel"]["taux"].set("12,5")
        a["rem_reel"]["ajouter"]()
        a["rem_cat"]["seuil"].set("50")
        a["rem_cat"]["taux"].set("20")
        a["rem_cat"]["ajouter"]()
        a["rem_reel"]["seuil"].set("0")
        a["rem_reel"]["ajouter"]()
        self.assertEqual(self.tk.dernier()[0], "erreur")
        a["rem_reel"]["seuil"].set("20")
        a["rem_reel"]["taux"].set("100")
        a["rem_reel"]["ajouter"]()
        self.assertEqual(self.tk.dernier()[0], "erreur")
        a["enregistrer"]()
        self.assertEqual(c.REMISES_REEL, [(10, 0.125)])
        self.assertIn((50, 0.2), c.REMISES)
        self.assertIn("coût réel", a["remises_txt"].get())
        self.assertEqual(a["rem_reel"]["tab"].lignes, [("10 pièces et +", "12,5 %")])
        # la remise « coût réel » s'applique à la résine, pas au PLA
        self.ajouter(matiere="Résine standard", quantite=10, poids=100, h=3)
        self.assertEqual(self.table[-1][5], "-12,5 %")
        self.ajouter(matiere="PLA", quantite=10, poids=500, h=5)
        self.assertEqual(self.table[-1][5], "-10 %")
        # modifier un palier existant, puis le supprimer
        a["rem_reel"]["tab"].selection_courante = [0]
        a["rem_reel"]["tab"].evenements["<<TreeviewSelect>>"]()
        self.assertEqual((a["rem_reel"]["seuil"].get(), a["rem_reel"]["taux"].get()), ("10", "12,5"))
        a["rem_reel"]["supprimer"]()
        a["enregistrer"]()
        self.assertEqual(c.REMISES_REEL, [])

    def test_options_seuils_mis_a_jour_dans_l_onglet_ventes(self):
        a = self.a
        a["opt"]["SEUIL_TVA_SERVICES"].set("40000")
        a["opt"]["SEUIL_TVA_SERVICES_MAJORE"].set("44000")
        a["enregistrer"]()
        self.assertEqual((c.SEUIL_TVA_SERVICES, c.SEUIL_TVA_SERVICES_MAJORE), (40000, 44000))
        self.assertIn("40\u00a0000,00\u00a0€", a["barres"][3]["detail"].get())
        a["opt"]["SEUIL_TVA_SERVICES_MAJORE"].set("30000")
        a["enregistrer"]()
        self.assertIn("majoré", self.tk.dernier()[2])

    def test_options_recalcul_du_devis(self):
        self.ajouter(quantite=10, poids=500, h=5)
        ancien = self.table[0][4]
        self.a["opt"]["TAUX_HORAIRE"].set("60")
        self.tk.reponse_oui = False
        self.a["enregistrer"]()
        self.assertEqual(self.table[0][4], ancien, "refus du recalcul : les lignes gardent leur prix")
        self.a["opt"]["TAUX_HORAIRE"].set("90")
        self.tk.reponse_oui = True
        self.a["enregistrer"]()
        self.assertNotEqual(self.table[0][4], ancien)

    def test_options_recalcul_materiau_supprime(self):
        self.ajouter(matiere="ASA")
        self.a["mat_edit"].pop("ASA")
        self.a["enregistrer"]()
        self.assertEqual(self.tk.dernier("info")[1], "Devis")
        self.assertEqual(len(self.table), 1, "la ligne est conservée avec son ancien prix")

    def test_options_reinitialiser_conserve_l_entreprise(self):
        a = self.a
        a["opt_ent"]["nom"].set("Mon Atelier")
        a["opt"]["TAUX_HORAIRE"].set("22")
        a["enregistrer"]()
        self.tk.reponse_oui = False
        a["reinitialiser"]()
        self.assertEqual(c.TAUX_HORAIRE, 22)
        self.tk.reponse_oui = True
        a["reinitialiser"]()
        self.assertEqual(c.TAUX_HORAIRE, 15)
        self.assertEqual(c.ENTREPRISE["nom"], "Mon Atelier")
        self.assertEqual(a["opt"]["TAUX_HORAIRE"].get(), "15")
        self.assertEqual(c.charger_reglages(), None)
        with open(c.FICHIER_REGLAGES, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["TAUX_HORAIRE"], 15)


# ============================================================ console
class ConsoleBase(BaseTest):
    """Session console simulée et aides communes."""
    def setUp(self):
        super().setUp()
        ancien = os.getcwd()
        os.chdir(self.dossier)
        self.addCleanup(os.chdir, ancien)
        patch = mock.patch.object(c.webbrowser, "open")
        self.navigateur = patch.start()
        self.addCleanup(patch.stop)

    def cli(self, reponses):
        """Joue une session console avec des réponses prévues ; vérifie qu'aucune n'est oubliée ni manquante."""
        suite = iter(reponses)
        sortie = io.StringIO()

        def faux_input(invite=""):
            print(invite)
            try:
                return next(suite)
            except StopIteration:
                raise AssertionError("le programme pose plus de questions que prévu : " + invite) from None

        with mock.patch.object(builtins, "input", faux_input), contextlib.redirect_stdout(sortie):
            c.lancer_cli()
        self.assertEqual(list(suite), [], "réponses non utilisées")
        return sortie.getvalue()


class TestConsole(ConsoleBase):
    def test_import_trancheur_valeurs_par_defaut_et_enregistrement(self):
        gcode = self.ecrire("b.gcode", BAMBU)
        sortie = self.cli(["", "Support", "pla", gcode, "4", "", "", "10", "5", "0", "n", "n", "", "n", "n", "n", "o",
                           "M. Dupont"])
        attendu = c.calculer_ligne("Support", "PLA", 4, 21.34, 1 + 12 / 60 + 54 / 3600, 10, 5, 0)
        self.assertIn("Fichier lu : G-code Bambu Studio", sortie)
        self.assertIn("(g) [21.34]", sortie)
        self.assertIn("[1:12:54]", sortie)
        self.assertIn(f"TOTAL DEVIS HT : {attendu['total']:.2f} €", sortie)
        self.assertIn(c.MENTION_TVA, sortie)
        fichier = f"devis_{date.today():%Y%m%d}.json"
        client, lignes, _ = c.charger_devis(fichier)
        self.assertEqual((client, len(lignes), lignes[0]["entrees"]["poids_g"]), ("M. Dupont", 1, 21.34))

    def test_options_avancees(self):
        sortie = self.cli(["", "Sur plan", "résine standard", "", "4", "80", "2:00:00", "10", "5", "0",
                           "o", "s", "2", "30", "o", "", "n", "", "n", "n", "n", "n"])
        attendu = c.calculer_ligne("x", "Résine standard", 4, 80, 2, 10, 5, conception_min=30, plateaux=2,
                                   plateforme=True, nature="services")
        self.assertIn(f"TOTAL DEVIS HT : {attendu['total']:.2f} €", sortie)
        self.assertIn("Conception", sortie)
        self.assertIn("Commission plateforme", sortie)
        self.assertIn("Consommables", sortie)
        sans = c.calculer_ligne("x", "Résine standard", 4, 80, 2, 10, 5)
        self.assertGreater(attendu["total"], sans["total"])

    def test_reprise_d_un_devis(self):
        c.sauver_devis(self.chemin("d.json"), [self.ligne("PLA", 10, 500, 5)], "M. Dupont")
        sortie = self.cli([self.chemin("d.json"), "Boîtier", "résine standard", "", "1", "30", "2:15:00", "10", "5", "0",
                           "n", "n", "", "n", "n", "n", "n"])
        ancienne = c.calculer_ligne("x", "PLA", 10, 500, 5, 10, 5)["total"]
        nouvelle = c.calculer_ligne("x", "Résine standard", 1, 30, 2.25, 10, 5)["total"]
        self.assertIn("1 ligne(s) reprise(s)", sortie)
        self.assertIn(f"total HT {ancienne:.2f} €", sortie)
        self.assertIn(f"TOTAL DEVIS HT : {ancienne + nouvelle:.2f} €", sortie)

    def test_fichiers_invalides_valeurs_par_defaut(self):
        sortie = self.cli([self.chemin("absent.json"), "P", "pla", self.chemin("absent.gcode"), "1", "", "", "10", "5",
                           "0", "n", "n", "", "n", "n", "n", "n"])
        self.assertIn("Nouveau devis", sortie)
        self.assertIn("(g) [50]", sortie)
        self.assertIn("[2:00:00]", sortie)
        resine = self.ecrire("p.pwmx", "x")
        sortie = self.cli(["", "P", "pla", resine, "1", "", "", "10", "5", "0", "n", "n", "", "n", "n", "n", "n"])
        self.assertIn("Anycubic Photon Workshop valide", sortie)

    def test_devis_imprimable_journal_et_csv(self):
        c._appliquer({"ENTREPRISE": {"nom": "Atelier 3D"}})
        sortie = self.cli(["", "Support", "pla", "", "10", "500", "5h", "10", "5", "0", "n", "n", "",
                           "o", "M. Dupont",                                   # export CSV + nom du client
                           "o", "", "3 rue du Port",                           # devis imprimable : client, adresse
                           "o", "15/06/2026",                                  # journal : date
                           "n"])                                               # pas d'enregistrement JSON
        annee = date.today().year
        numero = f"DEV-{annee}-0001"
        self.assertIn(f"Devis imprimable créé : {numero}.html", sortie)
        self.assertTrue(os.path.exists(f"devis_{date.today():%Y%m%d}.csv"))
        self.assertTrue(os.path.exists(f"interne_{date.today():%Y%m%d}.csv"))
        page = self.lire(f"{numero}.html")
        for attendu in ("Atelier 3D", "M. Dupont", "3 rue du Port", numero, "Support"):
            self.assertIn(attendu, page)
        self.navigateur.assert_called_once()
        journal = c.charger_donnees()
        self.assertEqual(journal["numerotation"], {"annee": annee, "dernier": 1})
        self.assertEqual(len(journal["ventes"]), 1)
        vente = journal["ventes"][0]
        self.assertEqual((vente["date"], vente["client"], vente["montant_ht"], vente["devis"], vente["nature"]),
                         ("2026-06-15", "M. Dupont", 90.0, numero, "marchandises"))
        self.assertIn("Devis ajouté au journal", sortie)

    def test_journal_date_invalide(self):
        sortie = self.cli(["", "P", "pla", "", "1", "50", "2", "10", "5", "0", "n", "n", "", "n", "n", "o", "bof", "n"])
        self.assertIn("Date invalide", sortie)
        self.assertEqual(c.charger_donnees()["ventes"], [])

    def test_duree_invalide_redemandee(self):
        sortie = self.cli(["", "P", "pla", "", "1", "50", "bidon", "1h30m", "10", "5", "0", "n", "n", "", "n", "n", "n", "n"])
        self.assertIn("Format non reconnu", sortie)


# ============================================================ point d'entrée
class TestPrincipal(BaseTest):
    def lancer(self, *arguments):
        sortie = io.StringIO()
        with mock.patch.object(sys, "argv", ["calcul_prix_3d.py", *arguments]), contextlib.redirect_stdout(sortie):
            c.main()
        return sortie.getvalue()

    def test_option_journal(self):
        d = c._donnees_vides()
        annee = date.today().year
        c.ajouter_vente(d, f"{annee}-01-10", "A", "x", "marchandises", 12000)
        c.ajouter_vente(d, f"{annee}-02-10", "B", "y", "services", 31000)
        c.sauver_donnees(d)
        sortie = self.lancer("--journal")
        self.assertIn(f"Journal des ventes {annee}", sortie)
        self.assertIn("2 vente(s)", sortie)
        self.assertIn("43\u00a0000,00\u00a0€", sortie)
        self.assertIn("Plafond micro-entreprise – CA mixte", sortie)
        self.assertIn("Franchise de TVA – prestations de services", sortie)
        self.assertIn("Attention", sortie)

    def test_option_journal_sans_ventes(self):
        self.assertIn("0 vente(s)", self.lancer("--journal"))

    def test_option_cli(self):
        with mock.patch.object(c, "lancer_cli") as cli, mock.patch.object(c, "lancer_gui") as gui:
            self.lancer("--cli")
        cli.assert_called_once()
        gui.assert_not_called()

    def test_sans_tkinter_bascule_en_console(self):
        with mock.patch.object(c, "lancer_cli") as cli, mock.patch.object(c, "lancer_gui", side_effect=ImportError):
            sortie = self.lancer()
        cli.assert_called_once()
        self.assertIn("tkinter n'est pas installé", sortie)

    def test_les_reglages_enregistres_sont_charges(self):
        c._appliquer({"TAUX_HORAIRE": 27})
        c.sauver_reglages()
        c._appliquer(copy.deepcopy(c.DEFAUTS))
        with mock.patch.object(c, "lancer_gui"):
            self.lancer()
        self.assertEqual(c.TAUX_HORAIRE, 27)



# ============================================================ plusieurs imprimantes
def deux_imprimantes_par_type():
    """Réglages avec deux imprimantes FDM et deux imprimantes résine."""
    return {"IMPRIMANTES": {
        "Imprimante FDM": dict(c.DEFAUTS["IMPRIMANTES"]["Imprimante FDM"]),
        "Bambu X1C": {"type": "fdm", "puissance_w": 200, "prix_machine": 1200, "duree_vie_h": 6000,
                      "entretien": 600, "cout_machine_h": 0.60},
        "Imprimante résine": dict(c.DEFAUTS["IMPRIMANTES"]["Imprimante résine"]),
        "Anycubic Photon Mono X2": {"type": "resine", "puissance_w": 90, "prix_machine": 400, "duree_vie_h": 2000,
                                    "entretien": 400, "cout_machine_h": 0.40},
    }}


class TestImprimantes(BaseTest):
    def test_imprimante_par_defaut_selon_le_type(self):
        self.assertEqual(c.calculer_ligne("x", "PLA", 1, 50, 2)["imprimante"], "Imprimante FDM")
        self.assertEqual(c.calculer_ligne("x", "Résine standard", 1, 50, 2)["imprimante"], "Imprimante résine")
        self.assertEqual(c.calculer_ligne("x", "PLA", 1, 50, 2, imprimante="")["imprimante"], "Imprimante FDM")

    def test_le_choix_de_l_imprimante_change_le_cout(self):
        c._appliquer(deux_imprimantes_par_type())
        base = c.calculer_ligne("x", "PLA", 1, 100, 3, 0, 0)
        bambu = c.calculer_ligne("x", "PLA", 1, 100, 3, 0, 0, imprimante="Bambu X1C")
        self.assertEqual((base["imprimante"], bambu["imprimante"]), ("Imprimante FDM", "Bambu X1C"))
        self.assertAlmostEqual(base["detail"]["Électricité"], 0.120 * 3 * 0.25, places=9)
        self.assertAlmostEqual(bambu["detail"]["Électricité"], 0.200 * 3 * 0.25, places=9)
        self.assertAlmostEqual(base["detail"]["Usure machine"], 3 * 0.30, places=9)
        self.assertAlmostEqual(bambu["detail"]["Usure machine"], 3 * 0.60, places=9)
        self.assertGreater(bambu["cout_revient"], base["cout_revient"])
        self.assertAlmostEqual(bambu["detail"]["Matière"], base["detail"]["Matière"], places=9)

    def test_le_choix_joue_aussi_en_mode_catalogue_et_cout_reel(self):
        c._appliquer(deux_imprimantes_par_type())
        for matiere, autre in (("PLA", "Bambu X1C"), ("Résine standard", "Anycubic Photon Mono X2")):
            d = c.calculer_ligne("x", matiere, 4, 80, 6, 10, 5)
            a = c.calculer_ligne("x", matiere, 4, 80, 6, 10, 5, imprimante=autre)
            self.assertNotAlmostEqual(d["cout_revient"], a["cout_revient"], places=3, msg=matiere)

    def test_imprimante_invalide(self):
        c._appliquer(deux_imprimantes_par_type())
        with self.assertRaises(ValueError) as e:
            c.calculer_ligne("x", "PLA", 1, 50, 2, imprimante="Inconnue")
        self.assertIn("inconnue", str(e.exception))
        with self.assertRaises(ValueError) as e:
            c.calculer_ligne("x", "PLA", 1, 50, 2, imprimante="Anycubic Photon Mono X2")     # une résine pour du PLA
        self.assertIn("n'est pas de type FDM", str(e.exception))
        c.IMPRIMANTES.pop("Imprimante résine")
        c.IMPRIMANTES.pop("Anycubic Photon Mono X2")
        with self.assertRaises(ValueError) as e:
            c.calculer_ligne("x", "Résine standard", 1, 50, 2)
        self.assertIn("Aucune imprimante de type Résine", str(e.exception))

    def test_imprimantes_du_type(self):
        c._appliquer(deux_imprimantes_par_type())
        self.assertEqual(c.imprimantes_du_type("fdm"), ["Imprimante FDM", "Bambu X1C"])
        self.assertEqual(c.imprimantes_du_type("resine"), ["Imprimante résine", "Anycubic Photon Mono X2"])
        self.assertEqual(c.imprimantes_du_type("laser"), [])

    def test_export_interne_indique_l_imprimante(self):
        c._appliquer(deux_imprimantes_par_type())
        lignes = [self.ligne("PLA", 10, 500, 5, imprimante="Bambu X1C"),
                  self.ligne("Résine standard", 1, 30, 2.25, imprimante="Anycubic Photon Mono X2"),
                  self.ligne("PLA", 1, 50, 1)]
        c.exporter_csv(self.chemin("i.csv"), lignes, interne=True)
        with open(self.chemin("i.csv"), encoding="utf-8-sig", newline="") as f:
            rangees = list(csv.reader(f, delimiter=";"))
        entete = next(r for r in rangees if r and r[0] == "Désignation")
        self.assertEqual(entete[:4], ["Désignation", "Matériau", "Imprimante", "Quantité"])
        donnees = [r for r in rangees if r and r[0].startswith("Pièce")]
        self.assertEqual([r[2] for r in donnees], ["Bambu X1C", "Anycubic Photon Mono X2", "Imprimante FDM"])
        c.exporter_csv(self.chemin("c.csv"), lignes)
        self.assertNotIn("Imprimante", self.lire("c.csv"), "le devis client ne mentionne pas l'imprimante")

    def test_export_interne_ligne_sans_imprimante(self):
        l = self.ligne("PLA", 1, 50, 1)
        del l["imprimante"]
        c.exporter_csv(self.chemin("i.csv"), [l], interne=True)
        self.assertIn(";–;", self.lire("i.csv"))

    def test_devis_enregistre_conserve_l_imprimante(self):
        c._appliquer(deux_imprimantes_par_type())
        l = self.ligne("PLA", 10, 500, 5, imprimante="Bambu X1C")
        c.sauver_devis(self.chemin("d.json"), [l])
        relue = c.charger_devis(self.chemin("d.json"))[1][0]
        self.assertEqual((relue["imprimante"], relue["entrees"]["imprimante"]), ("Bambu X1C", "Bambu X1C"))
        self.assertAlmostEqual(c.calculer_ligne(**relue["entrees"])["cout_revient"], l["cout_revient"], places=9)

    def test_ancien_devis_sans_imprimante(self):
        l = self.ligne("PLA", 10, 500, 5)
        c.sauver_devis(self.chemin("d.json"), [l])
        with open(self.chemin("d.json"), encoding="utf-8") as f:
            brut = json.load(f)
        brut["lignes"][0].pop("imprimante")
        brut["lignes"][0]["entrees"].pop("imprimante", None)
        self.ecrire("ancien.json", json.dumps(brut))
        relue = c.charger_devis(self.chemin("ancien.json"))[1][0]
        self.assertEqual(relue["imprimante"], "")
        self.assertEqual(relue["entrees"]["imprimante"], "")
        self.assertEqual(c.calculer_ligne(**relue["entrees"])["imprimante"], "Imprimante FDM")

    def test_sauvegarde_et_rechargement_des_imprimantes(self):
        c._appliquer(deux_imprimantes_par_type())
        c.sauver_reglages()
        c._appliquer(copy.deepcopy(c.DEFAUTS))
        self.assertEqual(len(c.IMPRIMANTES), 2)
        c.charger_reglages()
        self.assertEqual(list(c.IMPRIMANTES), ["Imprimante FDM", "Bambu X1C", "Imprimante résine",
                                               "Anycubic Photon Mono X2"])
        self.assertEqual(c.IMPRIMANTES["Bambu X1C"]["type"], "fdm")
        self.assertEqual(c.IMPRIMANTES["Anycubic Photon Mono X2"]["cout_machine_h"], 0.4)
        with open(c.FICHIER_REGLAGES, encoding="utf-8") as f:
            self.assertNotIn("MACHINES", json.load(f))

    def test_supprimer_la_derniere_imprimante_d_un_type_utilise_est_refuse(self):
        c._appliquer(deux_imprimantes_par_type())
        sans_resine = {"IMPRIMANTES": {k: v for k, v in c.IMPRIMANTES.items() if v["type"] == "fdm"}}
        with self.assertRaises(ValueError):
            c._appliquer(sans_resine)
        sans_une = {"IMPRIMANTES": {k: v for k, v in c.IMPRIMANTES.items() if k != "Imprimante résine"}}
        c._appliquer(sans_une)                                     # il reste une imprimante résine : accepté
        self.assertEqual(c.imprimantes_du_type("resine"), ["Anycubic Photon Mono X2"])

    def test_densite_de_la_resine_reglable(self):
        self.assertEqual(c.DENSITE_RESINE, 1.10)
        c._appliquer({"DENSITE_RESINE": 1.25})
        self.assertEqual(c.DENSITE_RESINE, 1.25)


# ============================================================ fichiers de résine
def _anycubic(version=517, secondes=12300, volume=48.5, poids=53.35, machine="Photon Mono X2", marque=b"ANYCUBIC",
              adresse_entete=200, avec_machine=True):
    """Fichier Anycubic Photon Workshop minimal : marqueur, adresses, tables HEADER et MACHINE."""
    adresse_machine = 400 if (avec_machine and version >= 516) else 0
    entete = struct.pack("<12sII9I", marque.ljust(12, b"\0"), version, 9, adresse_entete, 0, 0, 0, 0, 0,
                         adresse_machine, 0, 0)
    corps = struct.pack("<10f3I2f4sII", 50.0, 0.05, 2.0, 0.5, 30.0, 6.0, 5.0, 3.0, 3.0, volume, 4, 1620, 2560,
                        poids, 3.5, b"$\0\0\0", 1, secondes)
    data = bytearray(700)
    data[0:len(entete)] = entete
    table = b"HEADER".ljust(12, b"\0") + struct.pack("<I", len(corps)) + corps
    data[adresse_entete:adresse_entete + len(table)] = table
    if adresse_machine:
        machine_table = b"MACHINE".ljust(12, b"\0") + struct.pack("<I", 112) + machine.encode().ljust(96, b"\0")
        data[adresse_machine:adresse_machine + len(machine_table)] = machine_table
    return bytes(data)


def _chitubox(magique=0x12FD0086, version=4, secondes=5400, volume=30.0, poids=33.0, avec_parametres=True):
    entete = bytearray(112)
    struct.pack_into("<II", entete, 0, magique, version)
    struct.pack_into("<I", entete, 76, secondes)
    struct.pack_into("<I", entete, 84, 200 if avec_parametres else 0)
    data = bytearray(400)
    data[0:112] = entete
    if avec_parametres:
        struct.pack_into("<ff", data, 200 + 20, volume, poids)
    return bytes(data)


def _goo(secondes=7200, volume_mm3=25000.0, grammes=27.5, machine="Elegoo Saturn 3 Ultra"):
    tete = bytearray(194)
    tete[0:4] = b"V3.0"
    tete[4:12] = b"\x07\x00\x00\x00DLP\x00"
    tete[92:92 + len(machine)] = machine.encode()
    apercus = bytes(116 * 116 * 2 + 2 + 290 * 290 * 2 + 2)
    corps = struct.pack(">IHHBB5fB8fI16fHHBI3f", 100, 11520, 5120, 0, 0, 218.88, 122.88, 260.0, 0.05, 2.5, 1,
                        *([1.0] * 7), 30.0, 6, *([0.0] * 16), 255, 255, 0, secondes, volume_mm3, grammes, 1.5)
    return bytes(tete) + apercus + corps + bytes(64)


class TestFichiersResine(BaseTest):
    def fichier(self, nom, contenu):
        return self.ecrire(nom, contenu, binaire=True)

    # ---- Anycubic Photon Workshop (.pmx2, .pwmx…)
    def test_anycubic_pmx2(self):
        r = c.lire_fichier_trancheur(self.fichier("piece.pmx2", _anycubic()))
        self.assertAlmostEqual(r["heures"], 12300 / 3600, places=9)
        self.assertAlmostEqual(r["poids_g"], 48.5 * 1.10, places=6)
        self.assertEqual((r["type"], r["machine"]), ("resine", "Photon Mono X2"))
        self.assertIn("Anycubic", r["format"])
        self.assertIn("48,5 ml", r["notes"][0])
        self.assertIn("53,35 g", r["notes"][0], "le poids écrit dans le fichier est rappelé")

    def test_anycubic_toute_la_famille_d_extensions(self):
        for extension in (".pwmx", ".pwma", ".pwmb", ".pwms", ".pwmo", ".pm3", ".pm3m", ".pm5s", ".px6s", ".pws", ".dlp"):
            with self.subTest(extension=extension):
                r = c.lire_fichier_trancheur(self.fichier("p" + extension, _anycubic()))
                self.assertAlmostEqual(r["heures"], 12300 / 3600, places=9)
                self.assertEqual(r["type"], "resine")

    def test_anycubic_ancienne_version_sans_machine(self):
        r = c.lire_fichier_trancheur(self.fichier("p.pwms", _anycubic(version=515, avec_machine=False)))
        self.assertEqual(r["machine"], "")
        self.assertAlmostEqual(r["poids_g"], 48.5 * 1.10, places=6)

    def test_anycubic_poids_du_fichier_si_pas_de_volume(self):
        r = c.lire_fichier_trancheur(self.fichier("p.pmx2", _anycubic(volume=0.0, poids=40.0)))
        self.assertAlmostEqual(r["poids_g"], 40.0)
        self.assertIn("directement dans le fichier", r["notes"][0])

    def test_anycubic_champs_absents_ou_absurdes(self):
        r = c.lire_fichier_trancheur(self.fichier("p.pmx2", _anycubic(secondes=0)))
        self.assertIsNone(r["heures"])
        self.assertTrue(any("Durée non trouvée" in n for n in r["notes"]))
        r = c.lire_fichier_trancheur(self.fichier("q.pmx2", _anycubic(volume=float("nan"), poids=float("inf"))))
        self.assertIsNone(r["poids_g"])
        self.assertTrue(any("Poids non trouvé" in n for n in r["notes"]))
        with self.assertRaises(ValueError) as e:
            c.lire_fichier_trancheur(self.fichier("r.pmx2", _anycubic(secondes=0, volume=0.0, poids=0.0)))
        self.assertIn("Aucun poids ni aucune durée", str(e.exception))

    def test_anycubic_fichier_invalide(self):
        for nom, contenu in (("x.pmx2", b"x"), ("faux.pmx2", _anycubic(marque=b"AUTRECHOSE")),
                             ("loin.pmx2", _anycubic(adresse_entete=100000)), ("vide.pmx2", b"")):
            with self.subTest(fichier=nom), self.assertRaises(ValueError):
                c.lire_fichier_trancheur(self.fichier(nom, contenu))

    def test_la_densite_des_options_sert_au_calcul_du_poids(self):
        c._appliquer({"DENSITE_RESINE": 1.25})
        r = c.lire_fichier_trancheur(self.fichier("p.pmx2", _anycubic()))
        self.assertAlmostEqual(r["poids_g"], 48.5 * 1.25, places=6)
        self.assertIn("1,25 g/ml", r["notes"][0])

    # ---- ChiTuBox
    def test_chitubox_les_trois_familles(self):
        for extension, magique in ((".cbddlp", 0x12FD0019), (".photon", 0x12FD0019), (".ctb", 0x12FD0086),
                                   (".ctb", 0x12FD0106), (".ctb", 0xFF220810)):
            with self.subTest(extension=extension, magique=hex(magique)):
                r = c.lire_fichier_trancheur(self.fichier("p" + extension, _chitubox(magique=magique)))
                self.assertAlmostEqual(r["heures"], 1.5, places=9)
                self.assertAlmostEqual(r["poids_g"], 30.0 * 1.10, places=6)
                self.assertEqual((r["type"], r["machine"]), ("resine", ""))
                self.assertIn("ChiTuBox", r["format"])

    def test_chitubox_sans_parametres_d_impression(self):
        r = c.lire_fichier_trancheur(self.fichier("p.cbddlp", _chitubox(magique=0x12FD0019, avec_parametres=False)))
        self.assertAlmostEqual(r["heures"], 1.5)
        self.assertIsNone(r["poids_g"])
        self.assertTrue(any("Poids non trouvé" in n for n in r["notes"]))

    def test_chitubox_invalide(self):
        for nom, contenu in (("a.ctb", _chitubox(magique=0xDEADBEEF)), ("b.ctb", b"\x86\x00\xfd\x12"), ("c.photon", b"")):
            with self.subTest(fichier=nom), self.assertRaises(ValueError):
                c.lire_fichier_trancheur(self.fichier(nom, contenu))

    # ---- Elegoo / Phrozen GOO
    def test_goo_poids_du_fichier(self):
        r = c.lire_fichier_trancheur(self.fichier("p.goo", _goo()))
        self.assertAlmostEqual(r["heures"], 2.0, places=9)
        self.assertAlmostEqual(r["poids_g"], 27.5)
        self.assertEqual((r["machine"], r["type"]), ("Elegoo Saturn 3 Ultra", "resine"))
        self.assertIn("GOO", r["format"])

    def test_goo_poids_deduit_du_volume(self):
        r = c.lire_fichier_trancheur(self.fichier("p.goo", _goo(grammes=0.0)))
        self.assertAlmostEqual(r["poids_g"], 25.0 * 1.10, places=6)             # 25 000 mm³ = 25 ml
        r = c.lire_fichier_trancheur(self.fichier("p.prz", _goo()))
        self.assertAlmostEqual(r["poids_g"], 27.5)

    def test_goo_invalide(self):
        corrompu = bytearray(_goo())
        corrompu[4:12] = b"XXXXXXXX"
        for nom, contenu in (("a.goo", bytes(corrompu)), ("b.goo", b"V3.0" + bytes(50)), ("c.goo", _goo()[:300])):
            with self.subTest(fichier=nom), self.assertRaises(ValueError):
                c.lire_fichier_trancheur(self.fichier(nom, contenu))

    # ---- PrusaSlicer SL1
    def faire_sl1(self, nom, config="printTime = 7200.5\nusedMaterial = 33.3\nprinterModel = SL1\n", nom_ini="config.ini"):
        chemin = self.chemin(nom)
        with zipfile.ZipFile(chemin, "w") as z:
            z.writestr("layer0.png", b"x")
            if config is not None:
                z.writestr(nom_ini, config)
        return chemin

    def test_sl1(self):
        r = c.lire_fichier_trancheur(self.faire_sl1("p.sl1"))
        self.assertAlmostEqual(r["heures"], 7200.5 / 3600, places=9)
        self.assertAlmostEqual(r["poids_g"], 33.3 * 1.10, places=6)
        self.assertEqual((r["machine"], r["type"]), ("SL1", "resine"))
        self.assertEqual(c.lire_fichier_trancheur(self.faire_sl1("p.sl1s"))["type"], "resine")

    def test_sl1_invalide(self):
        self.faire_sl1("sans_config.sl1", config=None)
        self.ecrire("pas_zip.sl1", "texte")
        for nom in ("sans_config.sl1", "pas_zip.sl1"):
            with self.subTest(fichier=nom), self.assertRaises(ValueError):
                c.lire_fichier_trancheur(self.chemin(nom))
        with self.assertRaises(ValueError):                              # config.ini sans les clés utiles
            c.lire_fichier_trancheur(self.faire_sl1("vide.sl1", config="layerHeight = 0.05\n"))

    # ---- détection et choix du format
    def test_detection_par_le_contenu(self):
        cas = {"anycubic": self.fichier("inconnu.bin", _anycubic()),
               "chitubox": self.fichier("inconnu.dat", _chitubox()),
               "goo": self.fichier("sans_extension", _goo()),
               "sl1": self.faire_sl1("archive.zip"),
               "3mf": None,
               "gcode": self.ecrire("note.log", "; total filament weight [g] : 5\n")}
        chemin = self.chemin("projet.zip")
        with zipfile.ZipFile(chemin, "w") as z:
            z.writestr("Metadata/slice_info.config", SLICE_UNE)
        cas["3mf"] = chemin
        for attendu, fichier in cas.items():
            with self.subTest(attendu=attendu):
                self.assertEqual(c.detecter_format(fichier), attendu)
                c.lire_fichier_trancheur(fichier)                           # et il se lit sans erreur

    def test_detection_par_l_extension(self):
        for extension, attendu in ((".pmx2", "anycubic"), (".PWMX", "anycubic"), (".ctb", "chitubox"), (".goo", "goo"),
                                   (".sl1", "sl1"), (".3mf", "3mf"), (".gcode", "gcode"), (".gco", "gcode")):
            self.assertEqual(c.detecter_format(self.ecrire("fichier" + extension, "x")), attendu, extension)

    def test_format_impose(self):
        chemin = self.fichier("piece.txt", _chitubox())                      # extension trompeuse
        self.assertEqual(c.detecter_format(chemin), "gcode")
        self.assertAlmostEqual(c.lire_fichier_trancheur(chemin, format_="chitubox")["heures"], 1.5)
        with self.assertRaises(ValueError):
            c.lire_fichier_trancheur(chemin, format_="inconnu")
        with self.assertRaises(ValueError):                                  # le lecteur choisi refuse un autre format
            c.lire_fichier_trancheur(self.fichier("p.goo", _goo()), format_="chitubox")

    def test_formats_non_pris_en_charge(self):
        for extension, mot in ((".bgcode", "binaire"), (".phz", "PHZ"), (".fdg", "FDG"), (".cws", "CWS"), (".zcode", "ZCode")):
            with self.subTest(extension=extension), self.assertRaises(ValueError) as e:
                c.lire_fichier_trancheur(self.ecrire("piece" + extension, "x"))
            self.assertIn(mot, str(e.exception))

    def test_type_et_machine_des_fichiers_fdm(self):
        r = c.lire_fichier_trancheur(self.ecrire("b.gcode", BAMBU))
        self.assertEqual((r["type"], r["machine"]), ("fdm", ""))
        r = c.lire_fichier_trancheur(self.faire_3mf_simple())
        self.assertEqual(r["type"], "fdm")

    def faire_3mf_simple(self):
        chemin = self.chemin("p.3mf")
        with zipfile.ZipFile(chemin, "w") as z:
            z.writestr("Metadata/slice_info.config", SLICE_UNE)
        return chemin

    def test_filtres_de_la_boite_ouvrir(self):
        resine = c.filtres_import("resine")
        fdm = c.filtres_import("fdm")
        self.assertEqual(resine[0][0], "Tous les fichiers Résine")
        self.assertEqual(fdm[0][0], "Tous les fichiers FDM")
        for extension in ("*.pmx2", "*.pwmx", "*.ctb", "*.cbddlp", "*.goo", "*.sl1"):
            self.assertIn(extension, resine[0][1])
        self.assertNotIn("*.gcode", resine[0][1])
        self.assertIn("*.gcode", fdm[0][1])
        self.assertIn("*.3mf", fdm[0][1])
        self.assertIn("Tous les fichiers FDM", [f[0] for f in resine])               # l'autre type reste proposé
        noms = [f[0] for f in resine]
        for attendu in ("Anycubic Photon Workshop (résine)", "ChiTuBox : CTB, CBDDLP, Photon (résine)",
                        "Elegoo / Phrozen GOO (résine)", "G-code (FDM)"):
            self.assertIn(attendu, noms)
        self.assertEqual(resine[-1], ("Tous les fichiers", "*.*"))
        self.assertEqual(c.filtres_import(None)[0][0], "Tous les fichiers FDM")
        self.assertEqual(len({f[0] for f in resine}), len(resine), "pas de libellé en double")

    def test_correspondance_du_nom_de_machine(self):
        c._appliquer(deux_imprimantes_par_type())
        self.assertEqual(c.imprimante_correspondante("Photon Mono X2", "resine"), "Anycubic Photon Mono X2")
        self.assertEqual(c.imprimante_correspondante("ANYCUBIC PHOTON MONO X2"), "Anycubic Photon Mono X2")
        self.assertEqual(c.imprimante_correspondante("Anycubic Photon Mono X2 (2024)", "resine"), "Anycubic Photon Mono X2")
        self.assertIsNone(c.imprimante_correspondante("Photon Mono X2", "fdm"), "le type doit correspondre")
        self.assertIsNone(c.imprimante_correspondante("Elegoo Saturn 4", "resine"))
        self.assertIsNone(c.imprimante_correspondante(""))
        self.assertIsNone(c.imprimante_correspondante("X"))


# ============================================================ interface : imprimantes et fichiers de résine
class TestInterfaceImprimantes(InterfaceBase):
    def ajouter_imprimante(self, nom, type_, puissance, cout, prix="", duree="", entretien=""):
        """Ajoute une imprimante par l'onglet Options, puis enregistre les options."""
        a = self.a
        for variable, valeur in (("imp_nom", nom), ("imp_type", type_), ("imp_puissance", puissance),
                                 ("imp_cout", cout), ("imp_prix", prix), ("imp_duree", duree),
                                 ("imp_entretien", entretien)):
            a[variable].set(str(valeur))
        a["ajouter_imp"]()
        a["enregistrer"]()

    def test_la_liste_suit_le_type_du_materiau(self):
        cb = self.a["cb_imprimante"]
        self.assertEqual(cb.valeurs["values"], ["Imprimante FDM"])
        self.v["matiere"].set("Résine standard")
        self.assertEqual(cb.valeurs["values"], ["Imprimante résine"])
        self.assertEqual(self.v["imprimante"].get(), "Imprimante résine")
        self.v["matiere"].set("PETG")
        self.assertEqual(self.v["imprimante"].get(), "Imprimante FDM")

    def test_ajouter_deux_imprimantes_puis_choisir_pour_chaque_ligne(self):
        self.ajouter_imprimante("Bambu X1C", "FDM", 200, "0,6")
        self.ajouter_imprimante("Anycubic Photon Mono X2", "Résine", 90, "0,4")
        self.assertEqual(self.tk.dernier("erreur"), None)
        self.assertEqual(c.imprimantes_du_type("fdm"), ["Imprimante FDM", "Bambu X1C"])
        self.assertEqual(self.a["cb_imprimante"].valeurs["values"], ["Imprimante FDM", "Bambu X1C"])

        self.saisir(designation="Sur Bambu", quantite=1, poids=100, h=3, prepa=0, finitions=0)
        self.v["imprimante"].set("Bambu X1C")
        self.a["ajouter"]()
        self.v["designation"].set("Sur la FDM de base")
        self.v["imprimante"].set("Imprimante FDM")
        self.a["ajouter"]()
        self.saisir(designation="Sur la résine", matiere="Résine standard", quantite=1, poids=30, h=2, prepa=0, finitions=0)
        self.v["imprimante"].set("Anycubic Photon Mono X2")
        self.a["ajouter"]()

        self.assertEqual([l[2] for l in self.table], ["Bambu X1C", "Imprimante FDM", "Anycubic Photon Mono X2"])
        self.assertEqual([l["imprimante"] for l in self.a["lignes"]],
                         ["Bambu X1C", "Imprimante FDM", "Anycubic Photon Mono X2"])
        bambu, base = self.a["lignes"][0], self.a["lignes"][1]
        self.assertGreater(bambu["cout_revient"], base["cout_revient"])
        self.assertAlmostEqual(bambu["detail"]["Usure machine"], 3 * 0.6, places=9)
        self.assertAlmostEqual(base["detail"]["Usure machine"], 3 * 0.3, places=9)

        self.tk.fichier_a_enregistrer = self.chemin("interne.csv")
        self.a["exporter"](True)
        with open(self.chemin("interne.csv"), encoding="utf-8-sig", newline="") as f:
            rangees = list(csv.reader(f, delimiter=";"))
        self.assertEqual([r[2] for r in rangees if r and r[0] in ("Sur Bambu", "Sur la FDM de base", "Sur la résine")],
                         ["Bambu X1C", "Imprimante FDM", "Anycubic Photon Mono X2"])

    def test_le_detail_des_couts_suit_l_imprimante(self):
        self.ajouter_imprimante("Bambu X1C", "FDM", 200, "0,6")
        self.saisir(quantite=1, poids=100, h=3, prepa=0, finitions=0)
        avant = next(l for l in self.detail if l[0] == "Usure machine")[1]
        self.v["imprimante"].set("Bambu X1C")
        apres = next(l for l in self.detail if l[0] == "Usure machine")[1]
        self.assertEqual((avant, apres), ("0.90 €", "1.80 €"))

    def test_modifier_une_ligne_recharge_son_imprimante(self):
        self.ajouter_imprimante("Bambu X1C", "FDM", 200, "0,6")
        self.saisir(designation="A")
        self.v["imprimante"].set("Bambu X1C")
        self.a["ajouter"]()
        self.v["imprimante"].set("Imprimante FDM")
        self.v["designation"].set("B")
        self.a["ajouter"]()
        self.selectionner(0)
        self.a["modifier"]()
        self.assertEqual(self.v["imprimante"].get(), "Bambu X1C")
        self.v["imprimante"].set("Imprimante FDM")
        self.a["mettre_a_jour"]()
        self.assertEqual([l[2] for l in self.table], ["Imprimante FDM", "Imprimante FDM"])

    def test_imprimante_supprimee_signalee_au_rechargement(self):
        self.ajouter_imprimante("Bambu X1C", "FDM", 200, "0,6")
        self.saisir(designation="A")
        self.v["imprimante"].set("Bambu X1C")
        self.a["ajouter"]()
        self.a["tab_imp"].selection_courante = [list(self.a["imp_edit"]).index("Bambu X1C")]
        self.a["supprimer_imp"]()
        self.tk.reponse_oui = True
        self.a["enregistrer"]()
        self.assertNotIn("Bambu X1C", c.IMPRIMANTES)
        self.assertEqual(self.table[0][2], "Bambu X1C", "la ligne garde son imprimante et son prix")
        self.selectionner(0)
        self.a["modifier"]()
        self.assertIn("n'existe plus", self.tk.dernier("info")[2])
        self.assertEqual(self.v["imprimante"].get(), "Imprimante FDM")

    def test_devis_enregistre_conserve_l_imprimante(self):
        self.ajouter_imprimante("Bambu X1C", "FDM", 200, "0,6")
        self.saisir(designation="A")
        self.v["imprimante"].set("Bambu X1C")
        self.a["ajouter"]()
        self.tk.fichier_a_enregistrer = self.chemin("d.json")
        self.a["enregistrer_devis"]()
        self.tk.reponse_oui = True
        self.a["vider"]()
        self.tk.fichier_a_ouvrir = self.chemin("d.json")
        self.a["ouvrir_devis"]()
        self.assertEqual(self.table[0][2], "Bambu X1C")

    # ---- options : l'onglet Imprimantes
    def test_selection_d_une_imprimante_remplit_les_champs(self):
        a = self.a
        a["tab_imp"].selection_courante = [0]
        a["tab_imp"].evenements["<<TreeviewSelect>>"]()
        self.assertEqual((a["imp_nom"].get(), a["imp_type"].get(), a["imp_puissance"].get(), a["imp_prix"].get(),
                          a["imp_duree"].get(), a["imp_entretien"].get(), a["imp_cout"].get()),
                         ("Imprimante FDM", "FDM", "120", "600", "4000", "600", "0,3"))

    def test_renommer_ou_modifier_une_imprimante(self):
        a = self.a
        a["tab_imp"].selection_courante = [0]
        a["tab_imp"].evenements["<<TreeviewSelect>>"]()
        a["imp_puissance"].set("150")
        a["ajouter_imp"]()                                           # même nom : modification
        self.assertEqual(len(a["imp_edit"]), 2)
        self.assertEqual(a["imp_edit"]["Imprimante FDM"]["puissance_w"], 150)
        a["imp_nom"].set("Ender 3")
        a["ajouter_imp"]()                                           # nouveau nom : nouvelle imprimante
        self.assertEqual(list(a["imp_edit"]), ["Imprimante FDM", "Imprimante résine", "Ender 3"])
        a["enregistrer"]()
        self.assertEqual(c.imprimantes_du_type("fdm"), ["Imprimante FDM", "Ender 3"])
        self.assertEqual(a["tab_imp"].lignes[2], ("Ender 3", "FDM", "150 W", "0,3 €/h"))

    def test_imprimante_invalide_refusee(self):
        a = self.a
        n = len(a["imp_edit"])
        for nom, type_, puissance, cout in (("", "FDM", "100", "1"), ("X", "", "100", "1"), ("X", "FDM", "abc", "1"),
                                            ("X", "FDM", "100", "-1"), ("X", "FDM", "-5", "1")):
            for variable, valeur in (("imp_nom", nom), ("imp_type", type_), ("imp_puissance", puissance), ("imp_cout", cout)):
                a[variable].set(valeur)
            a["ajouter_imp"]()
            self.assertEqual(self.tk.dernier()[0], "erreur", (nom, type_, puissance, cout))
        self.assertEqual(len(a["imp_edit"]), n)

    def test_supprimer_la_derniere_imprimante_d_un_type_utilise_est_refuse(self):
        a = self.a
        a["tab_imp"].selection_courante = [list(a["imp_edit"]).index("Imprimante résine")]
        a["supprimer_imp"]()
        a["enregistrer"]()
        self.assertEqual(self.tk.dernier()[0], "erreur")
        self.assertIn("Aucune imprimante de type Résine", self.tk.dernier()[2])
        self.assertIn("Imprimante résine", c.IMPRIMANTES, "rien n'est modifié après un refus")

    # ---- import de fichiers de résine
    def test_import_d_un_fichier_pmx2(self):
        self.ajouter_imprimante("Anycubic Photon Mono X2", "Résine", 90, "0,4")
        self.saisir(designation="P", quantite=3, poids=99, h=9)                  # matériau PLA au départ
        self.tk.fichier_a_ouvrir = self.ecrire("piece.pmx2", _anycubic(), binaire=True)
        self.a["importer_trancheur"]()
        self.assertEqual(self.v["matiere"].get(), "Résine standard", "un fichier de résine bascule sur un matériau résine")
        self.assertEqual(self.v["imprimante"].get(), "Anycubic Photon Mono X2", "l'imprimante est reconnue par son nom")
        self.assertEqual(self.v["poids"].get(), "53,35")
        self.assertEqual((self.v["h"].get(), self.v["min"].get(), self.v["sec"].get()), ("3", "25", "0"))
        self.assertEqual(self.v["quantite"].get(), "3", "les autres champs ne bougent pas")
        message = self.tk.dernier("info")[2]
        for attendu in ("Anycubic Photon Workshop", "Matériau sélectionné : Résine standard",
                        "Imprimante du fichier : Photon Mono X2 → « Anycubic Photon Mono X2 » sélectionnée",
                        "Poids : 53,35 g", "Durée : 3:25:00", "Poids calculé : volume 48,5 ml", "plateau"):
            self.assertIn(attendu, message)

    def test_import_resine_machine_inconnue(self):
        self.tk.fichier_a_ouvrir = self.ecrire("piece.pmx2", _anycubic(machine="Machine Inconnue 9000"), binaire=True)
        self.a["importer_trancheur"]()
        self.assertEqual(self.v["imprimante"].get(), "Imprimante résine")
        self.assertIn("absente de tes imprimantes", self.tk.dernier("info")[2])

    def test_import_fdm_depuis_un_materiau_resine(self):
        self.v["matiere"].set("Résine standard")
        self.tk.fichier_a_ouvrir = self.ecrire("b.gcode", BAMBU)
        self.a["importer_trancheur"]()
        self.assertEqual(self.v["matiere"].get(), "PLA")
        self.assertEqual(self.v["poids"].get(), "21,34")

    def test_import_ctb_goo_sl1(self):
        cas = (("p.ctb", _chitubox(), ("1", "30", "0"), "33"),
               ("p.goo", _goo(), ("2", "0", "0"), "27,5"))
        for nom, contenu, duree, poids in cas:
            with self.subTest(fichier=nom):
                self.v["matiere"].set("PLA")
                self.tk.fichier_a_ouvrir = self.ecrire(nom, contenu, binaire=True)
                self.a["importer_trancheur"]()
                self.assertEqual(self.v["matiere"].get(), "Résine standard")
                self.assertEqual((self.v["h"].get(), self.v["min"].get(), self.v["sec"].get()), duree)
                self.assertEqual(self.v["poids"].get(), poids)

    def test_fichier_de_resine_invalide(self):
        self.saisir(poids=77, h=3)
        self.tk.fichier_a_ouvrir = self.ecrire("p.ctb", "pas un vrai fichier")
        self.a["importer_trancheur"]()
        self.assertEqual(self.tk.dernier()[0], "erreur")
        self.assertIn("ChiTuBox", self.tk.dernier()[2])
        self.assertEqual((self.v["poids"].get(), self.v["h"].get()), ("77", "3"))

    def test_la_boite_d_import_propose_les_formats_du_materiau(self):
        self.a["importer_trancheur"]()                                     # annulée (aucun fichier choisi)
        self.assertEqual(self.tk.filtres[0][0], "Tous les fichiers FDM")
        self.assertIn("*.gcode", self.tk.filtres[0][1])
        self.v["matiere"].set("Résine standard")
        self.a["importer_trancheur"]()
        self.assertEqual(self.tk.filtres[0][0], "Tous les fichiers Résine")
        for extension in ("*.pmx2", "*.pwmx", "*.ctb", "*.goo", "*.sl1"):
            self.assertIn(extension, self.tk.filtres[0][1])
        self.assertIn("Anycubic Photon Workshop (résine)", [f[0] for f in self.tk.filtres])
        self.assertEqual(self.tk.filtres[-1], ("Tous les fichiers", "*.*"))

    def test_la_densite_des_options_change_le_poids_importe(self):
        self.a["opt"]["DENSITE_RESINE"].set("1,2")
        self.a["enregistrer"]()
        self.assertEqual(c.DENSITE_RESINE, 1.2)
        self.tk.fichier_a_ouvrir = self.ecrire("piece.pmx2", _anycubic(), binaire=True)
        self.a["importer_trancheur"]()
        self.assertEqual(self.v["poids"].get(), "58,2")


# ============================================================ console : imprimantes et fichiers de résine
class TestConsoleImprimantes(ConsoleBase):
    def test_choix_de_l_imprimante(self):
        c._appliquer(deux_imprimantes_par_type())
        sortie = self.cli(["", "Support", "pla", "", "bam", "1", "100", "3", "0", "0", "0", "n", "n", "", "n", "n", "n", "n"])
        self.assertIn("Imprimantes : Imprimante FDM, Bambu X1C", sortie)
        self.assertIn("Imprimante [Imprimante FDM]", sortie)
        self.assertIn("imprimante : Bambu X1C", sortie)
        attendu = c.calculer_ligne("x", "PLA", 1, 100, 3, 0, 0, imprimante="Bambu X1C")
        self.assertIn(f"TOTAL DEVIS HT : {attendu['total']:.2f} €", sortie)

    def test_imprimante_par_defaut_si_reponse_vide(self):
        c._appliquer(deux_imprimantes_par_type())
        sortie = self.cli(["", "Support", "pla", "", "", "1", "100", "3", "0", "0", "0", "n", "n", "", "n", "n", "n", "n"])
        self.assertIn("imprimante : Imprimante FDM", sortie)

    def test_pas_de_question_avec_une_seule_imprimante_par_type(self):
        sortie = self.cli(["", "Support", "pla", "", "1", "100", "3", "0", "0", "0", "n", "n", "", "n", "n", "n", "n"])
        self.assertNotIn("Imprimantes :", sortie)
        self.assertIn("imprimante : Imprimante FDM", sortie)

    def test_export_interne_indique_l_imprimante(self):
        c._appliquer(deux_imprimantes_par_type())
        self.cli(["", "Support", "pla", "", "bam", "1", "100", "3", "0", "0", "0", "n", "n", "", "o", "Mme Martin",
                  "n", "n", "n"])
        with open(f"interne_{date.today():%Y%m%d}.csv", encoding="utf-8-sig") as f:
            texte = f.read()
        self.assertIn("Désignation;Matériau;Imprimante;Quantité", texte)
        self.assertIn("Support;PLA;Bambu X1C;1;", texte)

    def test_fichier_de_resine_en_console(self):
        c._appliquer(deux_imprimantes_par_type())
        fichier = self.ecrire("piece.pmx2", _anycubic(), binaire=True)
        sortie = self.cli(["", "Pièce", "pla", fichier, "", "2", "", "", "10", "5", "0", "n", "n", "", "n", "n", "n", "n"])
        self.assertIn("Fichier lu : Anycubic Photon Workshop", sortie)
        self.assertIn("Matériau sélectionné : Résine standard", sortie)
        self.assertIn("Imprimante du fichier : Photon Mono X2 → « Anycubic Photon Mono X2 »", sortie)
        self.assertIn("(g) [53.35]", sortie)
        self.assertIn("[3:25:00]", sortie)
        attendu = c.calculer_ligne("x", "Résine standard", 2, 53.35, 12300 / 3600, 10, 5, 0,
                                   imprimante="Anycubic Photon Mono X2")
        self.assertIn(f"TOTAL DEVIS HT : {attendu['total']:.2f} €", sortie)
        self.assertIn("imprimante : Anycubic Photon Mono X2", sortie)


# ============================================================ remises : case « appliquer », remise exceptionnelle, trimestres
class TestRemises(BaseTest):
    def test_appliquer_les_remises_catalogue(self):
        avec = c.calculer_ligne("x", "PLA", 10, 500, 5, 10, 5)
        sans = c.calculer_ligne("x", "PLA", 10, 500, 5, 10, 5, appliquer_remises=False)
        self.assertEqual((avec["remise"], avec["prix_unitaire"], avec["appliquer_remises"]), (0.10, 9.0, True))
        self.assertEqual((sans["remise"], sans["prix_unitaire"], sans["appliquer_remises"]), (0.0, 10.0, False))
        self.assertEqual(sans["prix_unitaire"], sans["prix_catalogue"])
        self.assertEqual(sans["total"], 100.0)

    def test_appliquer_les_remises_cout_reel(self):
        c._appliquer({"REMISES_REEL": [[10, 0.10]]})
        avec = c.calculer_ligne("x", "Résine standard", 10, 100, 3, 10, 5)
        sans = c.calculer_ligne("x", "Résine standard", 10, 100, 3, 10, 5, appliquer_remises=False)
        self.assertEqual(avec["remise"], 0.10)
        self.assertEqual(sans["remise"], 0.0)
        self.assertLess(avec["prix_unitaire"], sans["prix_unitaire"])
        self.assertEqual(sans["prix_unitaire"], sans["prix_catalogue"])

    def test_la_case_ne_change_rien_sans_palier(self):
        a = c.calculer_ligne("x", "PLA", 2, 100, 2, 10, 5)
        b = c.calculer_ligne("x", "PLA", 2, 100, 2, 10, 5, appliquer_remises=False)
        self.assertEqual(a["prix_unitaire"], b["prix_unitaire"])

    def test_libelle_du_mode_cout_reel(self):
        self.assertEqual(c.MODES_PRIX["reel"], "Coût réel + remises")
        self.assertEqual(c.MODES_PRIX["catalogue"], "Catalogue + remises")

    # ---- remise exceptionnelle sur le total du devis
    def lignes(self):
        return [self.ligne("PLA", 10, 500, 5),
                self.ligne("Résine standard", 2, 40, 3, nature="services", plateforme=True)]

    def test_remise_exceptionnelle_totaux(self):
        lignes = self.lignes()
        base = c.montants_devis(lignes)
        m = c.montants_devis(lignes, 0.10)
        self.assertAlmostEqual(m["ht_brut"], base["ht"], places=9)
        self.assertAlmostEqual(m["remise_montant"], base["ht"] * 0.10, places=9)
        self.assertAlmostEqual(m["ht"], base["ht"] * 0.90, places=9)
        self.assertAlmostEqual(m["remise"], 0.10, places=12)
        self.assertEqual(base["remise"], 0)
        self.assertEqual(base["remise_montant"], 0)
        self.assertAlmostEqual(m["par_nature"]["marchandises"], lignes[0]["total"] * 0.9, places=9)
        self.assertAlmostEqual(m["par_nature"]["services"], lignes[1]["total"] * 0.9, places=9)
        self.assertAlmostEqual(sum(m["par_nature"].values()), m["ht"], places=9)

    def test_remise_exceptionnelle_et_tva(self):
        c._appliquer({"TAUX_TVA": 0.20})
        m = c.montants_devis([self.ligne("PLA", 10, 500, 5)], 0.10)
        self.assertEqual((m["ht_brut"], m["ht"]), (90.0, 81.0))
        self.assertEqual(m["tva"], 16.2, "la TVA est calculée sur le total après remise")
        self.assertAlmostEqual(m["ttc"], 97.2, places=9)

    def test_remise_exceptionnelle_benefice(self):
        """Les cotisations et la commission baissent avec le prix : le bénéfice baisse moins que le chiffre d'affaires."""
        l = self.ligne("PLA", 10, 500, 5)
        self.assertAlmostEqual(c.montants_devis([l])["benefice"], l["benefice_total"], places=9)
        self.assertAlmostEqual(c.montants_devis([l], 0.10)["benefice"], 10 * (0.9 * (9 - 9 * 0.123) - 3.265), places=6)
        l2 = self.ligne("Résine standard", 2, 40, 3, nature="services", plateforme=True)
        f = 0.8
        prix = l2["prix_unitaire"] * f
        attendu = 2 * (prix - l2["cout_revient"] - prix * c.COTISATIONS_SERVICES - prix * c.COMMISSION)
        self.assertAlmostEqual(c.montants_devis([l2], 0.2)["benefice"], attendu, places=9)

    def test_remise_exceptionnelle_peut_faire_passer_a_perte(self):
        self.assertLess(c.montants_devis([self.ligne("PLA", 10, 500, 5)], 0.90)["benefice"], 0)

    def test_remise_exceptionnelle_invalide(self):
        for mauvaise in (-0.01, 1, 1.5, "abc", None):
            with self.subTest(remise=mauvaise), self.assertRaises((ValueError, TypeError)):
                c.montants_devis(self.lignes(), mauvaise)
        self.assertEqual(c.valider_remise_exceptionnelle("0.25"), 0.25)
        self.assertEqual(c.valider_remise_exceptionnelle(0), 0.0)

    def test_csv_avec_remise_exceptionnelle(self):
        lignes = self.lignes()
        c.exporter_csv(self.chemin("d.csv"), lignes, "X", remise_exceptionnelle=0.10)
        texte = self.lire("d.csv")
        m = c.montants_devis(lignes, 0.10)
        for attendu in (f"TOTAL HT avant remise;;;;;;;{c._eur(m['ht_brut'])}",
                        f"Remise exceptionnelle (10 %);;;;;;;-{c._eur(m['remise_montant'])}",
                        f"TOTAL HT;;;;;;;{c._eur(m['ht'])}"):
            self.assertIn(attendu, texte)
        self.assertLess(texte.index("avant remise"), texte.index("Remise exceptionnelle"))
        self.assertLess(texte.index("Remise exceptionnelle"), texte.index("TOTAL HT;"))

    def test_csv_sans_remise_exceptionnelle_inchange(self):
        c.exporter_csv(self.chemin("d.csv"), self.lignes())
        texte = self.lire("d.csv")
        self.assertNotIn("avant remise", texte)
        self.assertNotIn("Remise exceptionnelle", texte)

    def test_csv_avec_remise_et_tva(self):
        c._appliquer({"TAUX_TVA": 0.20})
        c.exporter_csv(self.chemin("d.csv"), [self.ligne("PLA", 10, 500, 5)], remise_exceptionnelle=0.10)
        texte = self.lire("d.csv")
        for attendu in ("TOTAL HT avant remise;;;;;;;90,00", "Remise exceptionnelle (10 %);;;;;;;-9,00",
                        "TOTAL HT;;;;;;;81,00", "TVA (20 %);;;;;;;16,20", "TOTAL TTC;;;;;;;97,20"):
            self.assertIn(attendu, texte)

    def test_csv_interne_avec_remise(self):
        lignes = [self.ligne("PLA", 10, 500, 5)]
        c.exporter_csv(self.chemin("i.csv"), lignes, interne=True, remise_exceptionnelle=0.10)
        self.assertIn(f"BÉNÉFICE NET TOTAL;;;;;;;{c._eur(c.montants_devis(lignes, 0.10)['benefice'])}", self.lire("i.csv"))
        self.assertIn("Remise exceptionnelle (10 %)", self.lire("i.csv"))

    def test_csv_remise_invalide_refusee(self):
        with self.assertRaises(ValueError):
            c.exporter_csv(self.chemin("d.csv"), self.lignes(), remise_exceptionnelle=1.2)

    def test_html_avec_remise_exceptionnelle(self):
        page = c.generer_devis_html([self.ligne("PLA", 10, 500, 5)], "X", numero="DEV-1", remise_exceptionnelle=0.10)
        for attendu in ("Total HT avant remise", "Remise exceptionnelle (10 %)", c.eur_fr(9.0), c.eur_fr(81.0)):
            self.assertIn(attendu, page)
        self.assertIn("−" + c.eur_fr(9.0), page)
        self.assertLess(page.index("avant remise"), page.index("Remise exceptionnelle"))
        sans = c.generer_devis_html([self.ligne("PLA", 10, 500, 5)], "X", numero="DEV-1")
        self.assertNotIn("avant remise", sans)
        self.assertNotIn("Remise exceptionnelle", sans)

    def test_html_remise_avec_tva(self):
        c._appliquer({"TAUX_TVA": 0.20})
        page = c.generer_devis_html([self.ligne("PLA", 10, 500, 5)], remise_exceptionnelle=0.10)
        self.assertIn(c.eur_fr(97.2), page)
        self.assertIn("Total TTC", page)
        self.assertEqual(page.count("class=\"fort\""), 1)

    def test_devis_enregistre_conserve_la_remise(self):
        c.sauver_devis(self.chemin("d.json"), self.lignes(), "X", {"remise_exceptionnelle": 0.125})
        client, lignes, meta = c.charger_devis(self.chemin("d.json"))
        self.assertEqual(meta["remise_exceptionnelle"], 0.125)

    def test_ancien_devis_sans_remise_exceptionnelle_ni_case(self):
        c.sauver_devis(self.chemin("d.json"), [self.ligne("PLA", 10, 500, 5)])
        with open(self.chemin("d.json"), encoding="utf-8") as f:
            brut = json.load(f)
        brut.pop("remise_exceptionnelle")
        brut["lignes"][0].pop("appliquer_remises", None)
        brut["lignes"][0]["entrees"].pop("appliquer_remises", None)
        self.ecrire("ancien.json", json.dumps(brut))
        _, lignes, meta = c.charger_devis(self.chemin("ancien.json"))
        self.assertEqual(meta["remise_exceptionnelle"], 0.0)
        self.assertIs(lignes[0]["appliquer_remises"], True)
        self.assertIs(lignes[0]["entrees"]["appliquer_remises"], True)

    def test_devis_enregistre_remise_invalide(self):
        with self.assertRaises(ValueError):
            c.sauver_devis(self.chemin("d.json"), self.lignes(), "X", {"remise_exceptionnelle": 1.5})
        c.sauver_devis(self.chemin("ok.json"), self.lignes(), "X")
        for valeur in (1.5, -0.2, "abc"):
            with open(self.chemin("ok.json"), encoding="utf-8") as f:
                brut = json.load(f)
            brut["remise_exceptionnelle"] = valeur
            self.ecrire("mauvais.json", json.dumps(brut))
            with self.subTest(valeur=valeur), self.assertRaises(ValueError) as e:
                c.charger_devis(self.chemin("mauvais.json"))
            self.assertIn("remise exceptionnelle", str(e.exception))

    def test_la_case_est_enregistree_avec_la_ligne(self):
        l = self.ligne("PLA", 10, 500, 5, appliquer_remises=False)
        c.sauver_devis(self.chemin("d.json"), [l])
        relue = c.charger_devis(self.chemin("d.json"))[1][0]
        self.assertIs(relue["appliquer_remises"], False)
        self.assertEqual(c.calculer_ligne(**relue["entrees"])["prix_unitaire"], 10.0)


class TestTrimestres(BaseTest):
    def donnees(self):
        d = c._donnees_vides()
        for jour, nature, montant in (("2026-01-15", "marchandises", 100), ("2026-03-31", "services", 50),
                                      ("2026-04-01", "marchandises", 200), ("2026-06-30", "marchandises", 25),
                                      ("2026-08-20", "services", 300), ("2026-12-31", "marchandises", 400),
                                      ("2025-11-05", "marchandises", 999)):
            c.ajouter_vente(d, jour, "C", "x", nature, montant)
        return d

    def test_trimestre_de(self):
        attendu = {"2026-01-01": 1, "2026-03-31": 1, "2026-04-01": 2, "2026-06-30": 2, "2026-07-01": 3,
                   "2026-09-30": 3, "2026-10-01": 4, "2026-12-31": 4}
        for jour, trimestre in attendu.items():
            self.assertEqual(c.trimestre_de(jour), trimestre, jour)

    def test_libelles_des_trimestres(self):
        self.assertEqual(list(c.TRIMESTRES), [1, 2, 3, 4])
        self.assertEqual(c.TRIMESTRES[1], "T1 (janv.–mars)")
        self.assertEqual(c.TRIMESTRES[4], "T4 (oct.–déc.)")

    def test_ventes_d_un_trimestre(self):
        d = self.donnees()
        self.assertEqual([v["montant_ht"] for v in c.ventes_periode(d, 2026, 2)], [200, 25])
        self.assertEqual([v["montant_ht"] for v in c.ventes_periode(d, 2026, 3)], [300])
        self.assertEqual(len(c.ventes_periode(d, 2026)), 6)
        self.assertEqual(len(c.ventes_periode(d, 2026, None)), 6)
        self.assertEqual(c.ventes_periode(d, 2024, 1), [])
        self.assertEqual([v["montant_ht"] for v in c.ventes_periode(d, 2025, 4)], [999])

    def test_chiffre_d_affaires_par_trimestre(self):
        d = self.donnees()
        t = c.ca_par_trimestre(c.ventes_annee(d, 2026))
        self.assertEqual(list(t), [1, 2, 3, 4])
        self.assertEqual(t[1], {"total": 150.0, "marchandises": 100.0, "services": 50.0, "nombre": 2})
        self.assertEqual(t[2]["total"], 225.0)
        self.assertEqual(t[3], {"total": 300.0, "marchandises": 0.0, "services": 300.0, "nombre": 1})
        self.assertEqual(t[4]["marchandises"], 400.0)
        annuel = c.ca_annee(c.ventes_annee(d, 2026))
        self.assertAlmostEqual(sum(x["total"] for x in t.values()), annuel["total"])
        self.assertEqual(sum(x["nombre"] for x in t.values()), annuel["nombre"])

    def test_trimestres_sans_vente(self):
        t = c.ca_par_trimestre([])
        self.assertEqual({x["total"] for x in t.values()}, {0.0})
        self.assertEqual({x["nombre"] for x in t.values()}, {0})

    def test_export_csv_du_journal_avec_trimestres(self):
        c.exporter_journal_csv(self.chemin("j.csv"), self.donnees(), 2026)
        texte = self.lire("j.csv")
        for attendu in ("CA par trimestre;Ventes;Marchandises (€);Services (€);CA mixte (€)",
                        "T1 (janv.–mars);2;100,00;50,00;150,00", "T2 (avr.–juin);2;225,00;0,00;225,00",
                        "T3 (juil.–sept.);1;0,00;300,00;300,00", "T4 (oct.–déc.);1;400,00;0,00;400,00",
                        "CA mixte HT;;;;1075,00"):
            self.assertIn(attendu, texte)

    def test_libelles_ca_mixte(self):
        for _, libelle, _ in c.PARAMS_SEUILS:
            self.assertNotIn("CA total", libelle)
        titres = [b["nom"] for b in c.suivi_seuils({"total": 0.0, "marchandises": 0.0, "services": 0.0, "nombre": 0})]
        self.assertEqual(titres[0], "Plafond micro-entreprise – CA mixte")
        self.assertEqual(titres[2], "Franchise de TVA – CA mixte")
        self.assertTrue(all("CA total" not in t for t in titres))
        self.assertTrue(any("CA mixte" in libelle for _, libelle, _ in c.PARAMS_SEUILS))

    def test_console_journal_affiche_les_trimestres(self):
        c.sauver_donnees(self.donnees())
        annee = date.today().year
        courant = c._donnees_vides()
        c.ajouter_vente(courant, f"{annee}-02-10", "A", "x", "marchandises", 120)
        c.ajouter_vente(courant, f"{annee}-11-03", "B", "y", "services", 80)
        c.sauver_donnees(courant)
        sortie = io.StringIO()
        with mock.patch.object(sys, "argv", ["calcul_prix_3d.py", "--journal"]), contextlib.redirect_stdout(sortie):
            c.main()                                                          # option --journal : année en cours
        texte = sortie.getvalue()
        self.assertIn("CA par trimestre :", texte)
        self.assertIn("- T1 (janv.–mars) : 120,00\u00a0€", texte)
        self.assertIn("- T4 (oct.–déc.) : 80,00\u00a0€", texte)
        sortie = io.StringIO()
        with contextlib.redirect_stdout(sortie):
            c.afficher_suivi_console(self.donnees(), 2026)
        texte = sortie.getvalue()
        for attendu in ("CA mixte HT : 1\u00a0075,00\u00a0€", "CA par trimestre :", "- T1 (janv.–mars) : 150,00\u00a0€",
                        "- T3 (juil.–sept.) : 300,00\u00a0€", "– 2 vente(s)"):
            self.assertIn(attendu, texte)


# ============================================================ interface : remises et trimestres
class TestInterfaceRemises(InterfaceBase):
    def test_la_case_des_remises(self):
        a = self.a
        self.assertIs(a["appliquer_remises"].get(), True)
        self.saisir(designation="Avec", quantite=10, poids=500, h=5)
        self.assertNotIn("remises désactivées", a["apercu"].get())
        a["ajouter"]()
        a["appliquer_remises"].set(False)
        self.assertIn("(remises désactivées)", a["apercu"].get())
        self.v["designation"].set("Sans")
        a["ajouter"]()
        self.assertEqual(self.table[0][4:7], ("9.00 €", "-10 %", "90.00 €"))
        self.assertEqual(self.table[1][4:7], ("10.00 €", "", "100.00 €"))
        self.assertEqual([l["appliquer_remises"] for l in a["lignes"]], [True, False])
        self.assertIs(a["lignes"][1]["entrees"]["appliquer_remises"], False)

    def test_la_case_suit_la_ligne_modifiee(self):
        a = self.a
        self.saisir(quantite=10, poids=500, h=5)
        a["appliquer_remises"].set(False)
        a["ajouter"]()
        a["appliquer_remises"].set(True)
        self.selectionner(0)
        a["modifier"]()
        self.assertIs(a["appliquer_remises"].get(), False, "la case reprend l'état de la ligne chargée")
        a["appliquer_remises"].set(True)
        a["mettre_a_jour"]()
        self.assertEqual(self.table[0][5], "-10 %")

    def test_la_case_agit_aussi_sur_le_tableau_cout_reel(self):
        c._appliquer({"REMISES_REEL": [[10, 0.10]]})
        a = self.a
        self.saisir(matiere="Résine standard", quantite=10, poids=100, h=3)
        a["ajouter"]()
        a["appliquer_remises"].set(False)
        a["ajouter"]()
        self.assertEqual(self.table[0][5], "-10 %")
        self.assertEqual(self.table[1][5], "")
        self.assertLess(a["lignes"][0]["prix_unitaire"], a["lignes"][1]["prix_unitaire"])

    def test_la_case_ne_change_pas_les_autres_champs(self):
        self.saisir(quantite=10, poids=500, h=5)
        avant = self.a["apercu"].get()
        self.a["appliquer_remises"].set(False)
        self.assertNotEqual(self.a["apercu"].get(), avant)
        self.a["appliquer_remises"].set(True)
        self.assertEqual(self.a["apercu"].get(), avant)

    # ---- remise exceptionnelle
    def devis_de_90_euros(self):
        self.ajouter(designation="Supports", quantite=10, poids=500, h=5)           # 90,00 € HT

    def test_remise_exceptionnelle_dans_les_totaux(self):
        self.devis_de_90_euros()
        a = self.a
        self.assertEqual(a["remise_exc"].get(), "0")
        self.assertNotIn("avant remise", a["total_txt"].get())
        a["remise_exc"].set("10")
        texte = a["total_txt"].get()
        for attendu in ("Total HT avant remise : 90.00 €", "Remise exceptionnelle (10 %) : -9.00 €", "Total HT : 81.00 €",
                        "Bénéfice net : 38.39 €"):
            self.assertIn(attendu, texte)
        self.assertEqual(self.table[0][6], "90.00 €", "les lignes gardent leur prix : la remise porte sur le total")
        a["remise_exc"].set("0")
        self.assertEqual(a["total_txt"].get(), "Total HT : 90.00 €   ·   Bénéfice net : 46.28 €")

    def test_remise_exceptionnelle_virgule_et_decimales(self):
        self.devis_de_90_euros()
        self.a["remise_exc"].set("12,5")
        self.assertIn("Remise exceptionnelle (12,5 %) : -11.25 €", self.a["total_txt"].get())
        self.assertIn("Total HT : 78.75 €", self.a["total_txt"].get())

    def test_remise_exceptionnelle_avec_tva(self):
        c._appliquer({"TAUX_TVA": 0.20})
        self.devis_de_90_euros()
        self.a["remise_exc"].set("10")
        texte = self.a["total_txt"].get()
        self.assertIn("Total HT : 81.00 €   ·   TVA 20 % : 16.20 €   ·   Total TTC : 97.20 €", texte)

    def test_remise_exceptionnelle_mise_a_jour_en_direct(self):
        self.a["remise_exc"].set("10")
        self.assertEqual(self.a["total_txt"].get(), "Devis vide")
        self.devis_de_90_euros()
        self.assertIn("Total HT : 81.00 €", self.a["total_txt"].get(), "une ligne ajoutée tient compte de la remise saisie")

    def test_remise_exceptionnelle_invalide(self):
        self.devis_de_90_euros()
        a = self.a
        for mauvaise in ("abc", "100", "-5", "150"):
            with self.subTest(valeur=mauvaise):
                a["remise_exc"].set(mauvaise)
                self.assertIn("Remise exceptionnelle invalide", a["total_txt"].get())
                self.assertIn("Total HT : 90.00 €", a["total_txt"].get(), "la remise invalide est ignorée à l'affichage")
                for action in (lambda: a["exporter"](False), a["enregistrer_devis"], a["devis_imprimable"],
                               a["bouton_ajouter_devis_au_journal"]):
                    self.tk.fichier_a_enregistrer = self.chemin("ne_doit_pas_exister")
                    avant = len(self.tk.messages)
                    action()
                    self.assertEqual(self.tk.messages[avant][0], "erreur")
                    self.assertIn("remise exceptionnelle", self.tk.messages[avant][2])
                self.assertFalse(os.path.exists(self.chemin("ne_doit_pas_exister")))
        self.assertEqual(c.charger_donnees()["ventes"], [])
        a["remise_exc"].set("99,9")
        self.assertNotIn("invalide", a["total_txt"].get())

    def test_remise_exceptionnelle_dans_les_exports_csv(self):
        self.devis_de_90_euros()
        self.a["remise_exc"].set("10")
        self.tk.fichier_a_enregistrer = self.chemin("client.csv")
        self.a["exporter"](False)
        self.tk.fichier_a_enregistrer = self.chemin("interne.csv")
        self.a["exporter"](True)
        client = self.lire("client.csv")
        for attendu in ("TOTAL HT avant remise;;;;;;;90,00", "Remise exceptionnelle (10 %);;;;;;;-9,00", "TOTAL HT;;;;;;;81,00"):
            self.assertIn(attendu, client)
        self.assertIn("BÉNÉFICE NET TOTAL;;;;;;;38,39", self.lire("interne.csv"))

    def test_remise_exceptionnelle_dans_le_devis_imprimable(self):
        self.devis_de_90_euros()
        self.a["remise_exc"].set("10")
        self.tk.fichier_a_enregistrer = self.chemin("d.html")
        self.a["devis_imprimable"]()
        page = self.lire("d.html")
        for attendu in ("Total HT avant remise", "Remise exceptionnelle (10 %)", c.eur_fr(81.0)):
            self.assertIn(attendu, page)

    def test_remise_exceptionnelle_enregistree_avec_le_devis(self):
        self.devis_de_90_euros()
        self.a["remise_exc"].set("7,5")
        self.tk.fichier_a_enregistrer = self.chemin("d.json")
        self.a["enregistrer_devis"]()
        self.assertEqual(c.charger_devis(self.chemin("d.json"))[2]["remise_exceptionnelle"], 0.075)
        self.tk.reponse_oui = True
        self.a["vider"]()
        self.assertEqual(self.a["remise_exc"].get(), "0", "« Tout vider » remet la remise à zéro")
        self.tk.fichier_a_ouvrir = self.chemin("d.json")
        self.a["ouvrir_devis"]()
        self.assertEqual(self.a["remise_exc"].get(), "7,5")
        self.assertIn("Remise exceptionnelle (7,5 %)", self.a["total_txt"].get())

    def test_remise_exceptionnelle_dans_le_journal(self):
        self.ajouter(designation="Objets", quantite=10, poids=500, h=5)
        self.ajouter(designation="Sur plan", matiere="Résine standard", quantite=1, poids=30, h=2,
                     nature="Prestation de services")
        a = self.a
        a["remise_exc"].set("10")
        a["vente_date"].set("15/06/2026")
        brut = c.montants_devis(a["lignes"])["par_nature"]
        a["bouton_ajouter_devis_au_journal"]()
        montants = {v["nature"]: v["montant_ht"] for v in c.charger_donnees()["ventes"]}
        self.assertEqual(montants, {"marchandises": round(brut["marchandises"] * 0.9, 2),
                                    "services": round(brut["services"] * 0.9, 2)})

    # ---- CA trimestriel et période
    def ajouter_ventes_de_2026(self):
        a = self.a
        for jour, nature, montant in (("2026-01-15", "marchandises", 100), ("2026-03-31", "services", 50),
                                      ("2026-04-01", "marchandises", 200), ("2026-06-30", "marchandises", 25),
                                      ("2026-08-20", "services", 300), ("2026-12-31", "marchandises", 400)):
            c.ajouter_vente(a["donnees"], jour, f"Client {jour[5:7]}", "x", nature, montant)
        a["annee"].set("2026")
        a["maj_suivi"]()

    def test_tableau_du_ca_trimestriel(self):
        self.ajouter_ventes_de_2026()
        lignes = self.a["tab_trim"].lignes
        self.assertEqual(len(lignes), 5)
        self.assertEqual(lignes[0], ("T1 (janv.–mars)", 2, c.eur_fr(100), c.eur_fr(50), c.eur_fr(150)))
        self.assertEqual(lignes[1], ("T2 (avr.–juin)", 2, c.eur_fr(225), c.eur_fr(0), c.eur_fr(225)))
        self.assertEqual(lignes[2], ("T3 (juil.–sept.)", 1, c.eur_fr(0), c.eur_fr(300), c.eur_fr(300)))
        self.assertEqual(lignes[3], ("T4 (oct.–déc.)", 1, c.eur_fr(400), c.eur_fr(0), c.eur_fr(400)))
        self.assertEqual(lignes[4], ("Année 2026", 6, c.eur_fr(725), c.eur_fr(350), c.eur_fr(1075)))
        self.assertIn("fort", self.a["tab_trim"].etiquettes[4], "la ligne de l'année est en gras")

    def test_choix_de_la_periode(self):
        a = self.a
        self.ajouter_ventes_de_2026()
        self.assertEqual(len(a["tab_ventes"].lignes), 6)
        self.assertIn(f"CA mixte 2026 : {c.eur_fr(1075)} HT (6 vente(s))", a["resume_txt"].get())
        a["periode"].set("T2 (avr.–juin)")
        self.assertEqual([l[1] for l in a["tab_ventes"].lignes], ["Client 04", "Client 06"])
        self.assertIn(f"CA mixte T2 (avr.–juin) 2026 : {c.eur_fr(225)} HT (2 vente(s))", a["resume_txt"].get())
        self.assertIn(f"marchandises {c.eur_fr(225)}", a["resume_txt"].get())
        self.assertEqual(len(a["tab_trim"].lignes), 5, "le tableau trimestriel montre toujours toute l'année")
        a["periode"].set("T3 (juil.–sept.)")
        self.assertEqual([l[1] for l in a["tab_ventes"].lignes], ["Client 08"])
        a["periode"].set("Année entière")
        self.assertEqual(len(a["tab_ventes"].lignes), 6)

    def test_les_seuils_restent_annuels(self):
        a = self.a
        self.ajouter_ventes_de_2026()
        a["periode"].set("T2 (avr.–juin)")
        self.assertAlmostEqual(a["barres"][0]["barre"]["value"], 1075 / 203100 * 100)
        self.assertIn(f"{c.eur_fr(1075)} / {c.eur_fr(203100)}", a["barres"][0]["detail"].get())

    def test_changer_d_annee_garde_la_periode(self):
        a = self.a
        self.ajouter_ventes_de_2026()
        c.ajouter_vente(a["donnees"], "2025-05-10", "Ancien", "x", "services", 80)
        a["periode"].set("T2 (avr.–juin)")
        a["annee"].set("2025")
        a["maj_suivi"]()
        self.assertEqual([l[1] for l in a["tab_ventes"].lignes], ["Ancien"])
        self.assertEqual(a["tab_trim"].lignes[1][4], c.eur_fr(80))
        self.assertEqual(a["tab_trim"].lignes[0][4], c.eur_fr(0))

    def test_trimestres_sans_vente(self):
        self.a["maj_suivi"]()
        self.assertEqual(len(self.a["tab_trim"].lignes), 5)
        self.assertEqual({l[1] for l in self.a["tab_trim"].lignes}, {0})

    def test_la_combobox_de_periode_propose_les_trimestres(self):
        self.assertEqual(self.a["PERIODE_ANNEE"], "Année entière")
        self.assertEqual(self.a["periode"].get(), "Année entière")
        self.assertEqual(self.a["trimestre_choisi"](), None)
        self.a["periode"].set("T4 (oct.–déc.)")
        self.assertEqual(self.a["trimestre_choisi"](), 4)

    def test_libelles_renommes_dans_l_interface(self):
        self.a["maj_suivi"]()
        self.assertEqual(self.a["barres"][0]["titre"].get(), "Plafond micro-entreprise – CA mixte")
        self.assertEqual(self.a["barres"][2]["titre"].get(), "Franchise de TVA – CA mixte")
        self.assertEqual(self.a["rem_reel"]["tab"].lignes, [])
        self.assertEqual(self.a["mat_edit"]["Résine standard"][2], "reel")
        self.assertEqual(self.a["tab_mat"].lignes[5][3], "Coût réel + remises")


# ============================================================ console : remises
class TestConsoleRemises(ConsoleBase):
    def test_remise_exceptionnelle_en_console(self):
        sortie = self.cli(["", "Support", "pla", "", "10", "500", "5", "10", "5", "0", "n", "n", "10",
                           "o", "M. Dupont", "n", "o", "15/06/2026", "o"])
        self.assertIn("Remise exceptionnelle sur le total du devis, en % (0 = aucune) [0]", sortie)
        self.assertIn("TOTAL DEVIS HT AVANT REMISE : 90.00 €", sortie)
        self.assertIn("Remise exceptionnelle (10 %) : -9.00 €", sortie)
        self.assertIn("TOTAL DEVIS HT : 81.00 €", sortie)
        with open(f"devis_{date.today():%Y%m%d}.csv", encoding="utf-8-sig") as f:
            self.assertIn("TOTAL HT;;;;;;;81,00", f.read())
        self.assertEqual(c.charger_donnees()["ventes"][0]["montant_ht"], 81.0)
        client, lignes, meta = c.charger_devis(f"devis_{date.today():%Y%m%d}.json")
        self.assertEqual(meta["remise_exceptionnelle"], 0.1)

    def test_remise_exceptionnelle_invalide_en_console(self):
        sortie = self.cli(["", "Support", "pla", "", "10", "500", "5", "10", "5", "0", "n", "n", "150",
                           "n", "n", "n", "n"])
        self.assertIn("comprise entre 0 et 99 %", sortie)
        self.assertIn("TOTAL DEVIS HT : 90.00 €", sortie)
        self.assertNotIn("AVANT REMISE", sortie)

    def test_remise_exceptionnelle_virgule_en_console(self):
        sortie = self.cli(["", "Support", "pla", "", "10", "500", "5", "10", "5", "0", "n", "n", "12,5",
                           "n", "n", "n", "n"])
        self.assertIn("Remise exceptionnelle (12,5 %) : -11.25 €", sortie)

    def test_reprise_d_un_devis_avec_remise(self):
        c.sauver_devis(self.chemin("d.json"), [self.ligne("PLA", 10, 500, 5)], "M. Dupont", {"remise_exceptionnelle": 0.10})
        sortie = self.cli([self.chemin("d.json"), "Autre", "pla", "", "1", "50", "2", "10", "5", "0", "n", "n", "",
                           "n", "n", "n", "o"])
        self.assertIn("en % (0 = aucune) [10]", sortie, "la remise du devis repris est proposée par défaut")
        self.assertIn("Remise exceptionnelle (10 %)", sortie)
        _, _, meta = c.charger_devis(f"devis_{date.today():%Y%m%d}.json")
        self.assertEqual(meta["remise_exceptionnelle"], 0.1)

    def test_remises_par_quantite_desactivees_en_console(self):
        avec = self.cli(["", "P", "pla", "", "10", "500", "5", "10", "5", "0", "n", "n", "", "n", "n", "n", "n"])
        sans = self.cli(["", "P", "pla", "", "10", "500", "5", "10", "5", "0",
                         "o", "", "", "", "n", "n",            # options avancées : nature, plateaux, conception, plateforme, remises
                         "n", "",                              # pas d'autre ligne ; remise exceptionnelle : aucune
                         "n", "n", "n", "n"])
        self.assertIn("TOTAL DEVIS HT : 90.00 €", avec)
        self.assertIn("Appliquer les remises par quantité ? (o/n) [o]", sans)
        self.assertIn("TOTAL DEVIS HT : 100.00 €", sans)


if __name__ == "__main__":
    unittest.main(verbosity=2)
