# Calculateur de prix, de devis et de ventes – impressions 3D

Programme Python pour un micro-entrepreneur de l'impression 3D (FDM et résine, avec **plusieurs imprimantes**). Il permet de :

- **calculer le prix de revente** d'une pièce ou d'un lot, en tenant compte de la matière, de l'électricité, de l'usure de l'imprimante choisie, des consommables, du temps de travail, des cotisations, d'une éventuelle commission de plateforme et de la marge souhaitée ;
- **préparer des devis** (modifiables, enregistrables, exportables en CSV, imprimables en HTML/PDF avec numéro, date et validité) ;
- **tenir un journal des ventes** et suivre le chiffre d'affaires de l'année par rapport aux **plafonds de la micro-entreprise** et aux **seuils de franchise de TVA**.

Il s'utilise avec une **interface graphique** (onglets *Devis*, *Ventes* et *Options*) ou en **mode console**. Aucune bibliothèque externe n'est nécessaire.

> ⚠️ Toutes les valeurs fournies (prix des matières, consommation des machines, taux horaires, cotisations, commission…) sont des **exemples**. Il faut les adapter à sa propre situation dans l'onglet *Options*.

## Sommaire

1. [Fonctionnalités](#fonctionnalités)
2. [Les fichiers](#les-fichiers)
3. [Installation et lancement](#installation-et-lancement)
4. [Prise en main rapide](#prise-en-main-rapide)
5. [L'onglet Devis](#longlet-devis)
6. [L'onglet Ventes](#longlet-ventes)
7. [L'onglet Options](#longlet-options)
8. [Comment le prix est calculé](#comment-le-prix-est-calculé)
9. [Les réglages par défaut](#les-réglages-par-défaut)
10. [Les fichiers produits](#les-fichiers-produits)
11. [La TVA](#la-tva)
12. [La version console](#la-version-console)
13. [Les tests automatiques](#les-tests-automatiques)
14. [Questions fréquentes](#questions-fréquentes)
15. [Structure du code](#structure-du-code)
16. [Avertissement](#avertissement)

## Fonctionnalités

**Calcul du prix**

- Coût de revient et prix de vente HT par pièce, avec bénéfice net, marge et alertes (vente à perte, marge faible).
- **Détail des coûts** affiché en direct dans l'interface : chaque poste en € et en % du prix de vente.
- Saisie **par lot** (poids et durée tels que le trancheur les affiche, durée en heures, minutes et secondes) et **nombre de plateaux**.
- **Plusieurs matériaux**, chacun avec son prix au kg et son **mode de prix** (*Catalogue + remises* ou *Coût réel + remises*).
- **Plusieurs imprimantes** (FDM et résine), chacune avec ses caractéristiques (puissance, coût machine…). Chaque ligne de devis choisit l'imprimante utilisée, et **l'export interne l'indique**.
- **Deux tableaux de remises par quantité** : un par mode de prix. Une case « **Appliquer les remises par quantité** » permet de les désactiver ligne par ligne.
- **Remise exceptionnelle** (en %) appliquée au **total du devis**.
- **Aide au calcul du coût horaire machine** : prix de la machine, durée de vie, entretien.
- **Temps de conception** séparé de la préparation, avec son propre taux horaire.
- **Consommables** comptés automatiquement (alcool, gants, filtres, film du bac…).
- **Commission de plateforme** (en %) pour les ventes en ligne.
- **Nature de l'activité** par ligne (vente de marchandises ou prestation de services) : taux de cotisations adapté.

**Devis**

- Devis multi-lignes ; **modification d'une ligne** (double-clic) ; **enregistrement et réouverture** d'un devis.
- **Import du poids et de la durée** depuis un fichier du trancheur, **en FDM comme en résine** : G-code, `.3mf`, **Anycubic Photon Workshop (`.pmx2`, `.pwmx`…)**, ChiTuBox (`.ctb`, `.cbddlp`, `.photon`), Elegoo/Phrozen (`.goo`), PrusaSlicer SLA (`.sl1`). Le **format se choisit** dans la boîte d'ouverture ; le matériau et l'imprimante sont reconnus d'après le fichier quand c'est possible.
- Exports **CSV** (devis client, export interne avec coûts et bénéfices).
- **Devis imprimable** en HTML (à imprimer ou à enregistrer en PDF) : nom, SIRET, adresse, numéro, date, durée de validité.
- **TVA réglable** ; à 0, la mention « TVA non applicable, art. 293 B du CGI » reste sur le devis.

**Suivi de l'activité**

- **Journal des ventes** avec chiffre d'affaires cumulé par année et **par trimestre**.
- **Suivi des seuils** : plafonds de la micro-entreprise et franchise de TVA, avec alertes.

**Qualité**

- **Tests automatiques** (246) pour modifier le code sans risque.
- Réglages modifiables dans l'interface et enregistrés automatiquement.

## Les fichiers

| Fichier | Rôle |
|---|---|
| `calcul_prix_3d.py` | Le programme (un seul fichier) |
| `test_calcul_prix_3d.py` | Les tests automatiques |
| `README.md` | Ce document |
| `reglages_prix_3d.json` | *Créé par le programme* : réglages modifiés dans l'onglet Options |
| `journal_ventes_prix_3d.json` | *Créé par le programme* : journal des ventes et compteur des numéros de devis |

Les deux fichiers `.json` sont créés à côté du programme. Ils sont lisibles et sauvegardables (une simple copie suffit).

## Installation et lancement

**Prérequis** : Python 3 (testé avec Python 3.12). Le programme n'utilise que la bibliothèque standard : rien à installer avec `pip`.

1. Placer `calcul_prix_3d.py` dans un dossier.
2. Lancer :

```bash
python calcul_prix_3d.py             # interface graphique
python calcul_prix_3d.py --cli       # version console
python calcul_prix_3d.py --journal   # chiffre d'affaires de l'année et suivi des seuils
```

Sous Windows, si `python` n'est pas reconnu : `py calcul_prix_3d.py`.

L'interface graphique utilise **tkinter**, normalement inclus avec Python :

| Système | Si la fenêtre ne s'ouvre pas |
|---|---|
| Windows | Réinstaller Python depuis python.org en gardant cochée l'option *tcl/tk and IDLE* |
| Raspberry Pi / Linux | `sudo apt install python3-tk` |
| macOS | `brew install python-tk` |

Si tkinter est absent, le programme bascule tout seul en mode console.

## Prise en main rapide

1. Ouvrir l'onglet **Options** et renseigner ses propres valeurs : prix des matières, coût des machines, taux horaires, cotisations, marge, informations de l'entreprise. Cliquer sur **Enregistrer les options**.
2. Dans l'onglet **Devis**, choisir le matériau et saisir le poids et la durée du plateau (ou cliquer sur **Importer depuis le trancheur…**). Le prix et le détail des coûts s'affichent en direct.
3. Cliquer sur **Ajouter au devis**, puis répéter pour chaque ligne.
4. Saisir le client, puis cliquer sur **Devis imprimable (HTML)…** pour obtenir un devis numéroté, ou sur **Enregistrer le devis…** pour le rouvrir plus tard.
5. Une fois la vente conclue, cliquer sur **Ajouter le devis au journal des ventes** : l'onglet **Ventes** met à jour le chiffre d'affaires et les seuils.

## L'onglet Devis

### Le formulaire d'une ligne

Chaque **ligne** du devis correspond à un lot de pièces identiques (ou à une seule pièce).

| Champ | Signification |
|---|---|
| **Désignation** | Nom de la pièce, repris dans le devis |
| **Matériau** | Choisi dans la liste (le type FDM ou résine en découle, ainsi que le mode de prix) |
| **Imprimante** | Imprimante utilisée, parmi celles du **même type que le matériau** (la liste suit le matériau choisi). Elle fixe la puissance et le coût machine du calcul, et figure dans l'export interne. |
| **Nature de l'activité** | *Vente de marchandises* ou *Prestation de services* : détermine le taux de cotisations et la catégorie dans le journal |
| **Quantité (pièces)** | Nombre de pièces du lot (par exemple le nombre d'objets imprimés) |
| **Nombre de plateaux** | Nombre de plateaux nécessaires pour tout le lot |
| **Poids total du lot (g)** | Poids de matière pour **tout le lot**, tous plateaux confondus |
| **Durée totale du lot** | Durée d'impression de **tout le lot**, en heures, minutes et secondes |
| **Préparation par plateau (min)** | Temps de préparation (tranchage, réglages, mise en route…) **pour chaque plateau** |
| **Conception du lot (min)** | Temps de conception / modélisation, compté **une seule fois** pour le lot, avec son propre taux horaire |
| **Finitions par pièce (min)** | Temps de finitions **par pièce** (supports, lavage, ponçage, emballage…) |
| **Frais supp. par pièce (€)** | Autres frais par pièce (visserie, etc.) |
| **Vente via une plateforme** | Case à cocher : applique la commission de la plateforme (réglée dans les options) |
| **Appliquer les remises par quantité** | Case à cocher (cochée par défaut) : décochée, la ligne est vendue **sans remise par quantité** (voir [Les remises par quantité et exceptionnelle](#les-remises-par-quantité-et-exceptionnelle)) |

Le poids, la durée et la conception concernent le lot entier ; le programme les répartit sur la quantité. La préparation et les consommables « par plateau » sont multipliés par le nombre de plateaux.

> En résine, le temps d'un plateau ne dépend pas du nombre d'objets : saisir la durée du plateau (par exemple 3 h) et le poids total correspondant. Le coût par pièce diminue alors naturellement quand le plateau se remplit.

### L'aperçu et le détail des coûts

Sous le formulaire, un **aperçu** indique le coût de revient, le prix de vente, le total et le bénéfice net, avec une alerte si la vente est à perte ou si la marge est faible.

Le cadre **Détail des coûts d'une pièce** décompose le prix de vente HT. Exemple (5 pièces en résine, 50 g, 3 h, préparation 10 min, finitions 5 min, conception 30 min, prestation de services, vente via plateforme) :

| Poste | € / pièce | % du prix |
|---|---|---|
| Matière | 0,44 € | 3,3 % |
| Électricité | 0,01 € | 0,1 % |
| Usure machine | 0,30 € | 2,2 % |
| Consommables | 0,17 € | 1,3 % |
| Finitions | 1,25 € | 9,3 % |
| Préparation | 0,50 € | 3,7 % |
| Conception | 2,00 € | 14,8 % |
| Frais fixes | 0,50 € | 3,7 % |
| **Coût de revient** | **5,17 €** | **38,3 %** |
| Cotisations (21,2 %) | 2,86 € | 21,2 % |
| Commission plateforme (10 %) | 1,35 € | 10,0 % |
| **Bénéfice net** | **4,12 €** | **30,5 %** |
| **Prix de vente HT** | **13,50 €** | **100 %** |

Les postes à 0 € (consommables, conception…) ne sont pas affichés. Ce tableau montre d'un coup d'œil ce qui pèse le plus dans le prix.

### Les remises par quantité et exceptionnelle

Deux sortes de remises coexistent dans l'onglet *Devis* :

| Remise | Où se règle-t-elle ? | Sur quoi porte-t-elle ? |
|---|---|---|
| **Par quantité** | Tableaux de l'onglet *Options > Remises* | **Chaque ligne**, d'après sa quantité. La case « Appliquer les remises par quantité » la désactive ligne par ligne. |
| **Exceptionnelle** | Champ « Remise exceptionnelle (%) » sous le tableau du devis | Le **total du devis** |

**La case « Appliquer les remises par quantité ».** Décochée, la ligne est vendue sans aucune remise par quantité, qu'elle soit en mode *Catalogue + remises* ou *Coût réel + remises* : le prix est alors le prix « plein » (voir [Comment le prix est calculé](#comment-le-prix-est-calculé)). L'aperçu indique « (remises désactivées) ». L'état de la case est enregistré avec la ligne, rechargé par *Modifier la ligne* et conservé dans le devis enregistré.

**La remise exceptionnelle.** Saisie en pourcentage (de 0 à 99 %, la virgule est acceptée), elle s'applique au **total du devis** : les lignes gardent leur prix, et le total affiche le détail. Exemple avec un devis de 90,00 € HT et 10 % de remise :

```
Total HT avant remise : 90.00 €   ·   Remise exceptionnelle (10 %) : -9.00 €
Total HT : 81.00 €   ·   Bénéfice net : 38.39 €
```

- La **TVA** (si elle est activée) est calculée sur le total **après** remise.
- Le **bénéfice net** baisse moins que le chiffre d'affaires, car les cotisations (et la commission de plateforme) baissent avec le prix. Si la remise est trop forte, le total signale « ⚠ vente à perte ».
- Une valeur invalide (texte, négative, 100 % ou plus) est signalée et ignorée à l'affichage ; l'enregistrement, les exports, le devis imprimable et l'ajout au journal sont **refusés** avec un message tant qu'elle n'est pas corrigée.
- La remise figure dans le **devis client en CSV** (lignes « TOTAL HT avant remise », « Remise exceptionnelle » puis « TOTAL HT »), l'**export interne**, le **devis imprimable**, le **devis enregistré** (elle est restaurée à la réouverture) et le **journal des ventes** (montant après remise). « Tout vider » la remet à 0.

### Les boutons

| Bouton | Rôle |
|---|---|
| **Ajouter au devis** | Ajoute la ligne au tableau |
| **Modifier la ligne** / **Mettre à jour la ligne** | Modifient une ligne déjà ajoutée (voir ci-dessous) |
| **Supprimer la sélection** / **Tout vider** | Retirent des lignes |
| **Importer depuis le trancheur…** | Pré-remplit le poids et la durée (voir ci-dessous) |
| **Ouvrir un devis…** / **Enregistrer le devis…** | Rouvrent ou sauvegardent le devis |
| **Devis imprimable (HTML)…** | Génère le devis numéroté à imprimer |
| **Exporter le devis (CSV client)** / **Export interne (avec coûts)** | Créent les fichiers CSV |
| **Ajouter le devis au journal des ventes** | Enregistre la vente dans l'onglet Ventes |

Les champs **Client** et **Adresse du client** (facultatifs) sont repris dans les exports, le devis imprimable et le devis enregistré.

### Modifier une ligne

1. Sélectionner la ligne dans le tableau, puis cliquer sur **Modifier la ligne** (ou double-cliquer dessus) : sa saisie d'origine est rechargée dans le formulaire.
2. Changer les champs voulus.
3. Cliquer sur **Mettre à jour la ligne** : la ligne est recalculée et remplacée à sa place.

Un message sous l'aperçu rappelle quelle ligne est en cours de modification. Cliquer sur **Ajouter au devis** à ce moment-là ajoute une **copie** (pratique pour déduire une variante) et met fin à la modification. Supprimer une ligne ou vider le devis annule aussi la modification en cours.

### Enregistrer et rouvrir un devis

- **Enregistrer le devis…** crée un fichier `.json` (par défaut `devis_AAAAMMJJ.json`) contenant les lignes, leurs prix, le client, son adresse et le numéro du devis s'il en a un.
- **Ouvrir un devis…** le recharge. Si un devis est en cours, une confirmation est demandée avant de le remplacer. Les devis enregistrés avec une version plus ancienne du programme se rouvrent normalement.
- Les **prix enregistrés sont conservés** : un devis envoyé à un client ne change pas parce que les options ont évolué depuis. Si c'est le cas, le programme le signale et propose de **recalculer** avec les options actuelles (« Non » garde les prix enregistrés).
- Chaque ligne garde sa **saisie d'origine** : elle reste modifiable après réouverture. Si son matériau a été supprimé entre-temps, le programme le signale et en sélectionne un autre dans le formulaire.
- Le **taux de TVA** n'est pas figé dans le fichier : il suit les options au moment de l'affichage et de l'export.

### Importer depuis le trancheur

Le bouton **Importer depuis le trancheur…** lit un fichier exporté par le logiciel de tranchage et pré-remplit **Poids total du lot** et **Durée totale du lot**. Il fonctionne pour la FDM comme pour la résine.

**Choisir le format de fichier.** La boîte de dialogue propose, dans cet ordre :

1. *Tous les fichiers* du **type du matériau sélectionné** (« Tous les fichiers Résine » si un matériau résine est choisi, « Tous les fichiers FDM » sinon) ;
2. *Tous les fichiers* de l'autre type ;
3. **chaque format séparément** (Anycubic Photon Workshop, ChiTuBox, Elegoo / Phrozen GOO, PrusaSlicer SLA, G-code, 3mf) ;
4. *Tous les fichiers*.

Le programme reconnaît de toute façon le format d'un fichier à son extension, puis, à défaut, à son contenu.

| Machine / logiciel | Extensions | Ce qui est lu |
|---|---|---|
| **FDM** – Bambu Studio, OrcaSlicer | `.gcode`, `.3mf` tranché (souvent `.gcode.3mf`) | Durée totale estimée et poids de filament (plusieurs plaques additionnées) |
| **FDM** – PrusaSlicer, SuperSlicer | `.gcode` | Durée estimée (jours, heures, minutes, secondes) et poids de filament (plusieurs filaments additionnés) |
| **FDM** – Cura | `.gcode` | Durée ; poids **estimé** à partir de la longueur de filament (1,75 mm, 1,24 g/cm³ : PLA), signalé par un message |
| **Résine** – Anycubic Photon Workshop | `.pmx2` (Photon Mono X2), `.pwmx`, `.pwma`, `.pwmb`, `.pwms`, `.pwmo`, `.pm3`, `.pm3m`, `.pm3r`, `.pm3n`, `.pm4n`, `.pm5`, `.pm5s`, `.pmsq`, `.px6s`, `.pws`, `.pw0`, `.pwx`, `.dlp`, `.dl2p` | Durée d'impression, volume de résine, nom de la machine |
| **Résine** – ChiTuBox et machines compatibles | `.ctb`, `.cbddlp`, `.photon` | Durée d'impression, volume de résine |
| **Résine** – Elegoo / Phrozen | `.goo`, `.prz` | Durée d'impression, poids (ou volume), nom de la machine |
| **Résine** – PrusaSlicer SLA | `.sl1`, `.sl1s` | Durée d'impression, volume de résine utilisé |

**Ce que fait l'import, en plus de remplir le poids et la durée :**

- **Matériau** : si le fichier est de l'autre type que le matériau sélectionné (un `.pmx2` alors que du PLA est choisi), le premier matériau du bon type est sélectionné et le message l'indique.
- **Imprimante** : quand le fichier contient le nom de la machine (Anycubic, GOO, SL1), le programme cherche l'imprimante de vos options qui porte ce nom (« Photon Mono X2 » correspond à « Anycubic Photon Mono X2 ») et la sélectionne. Sinon, il le signale : la machine est à ajouter dans *Options > Imprimantes*.
- **Poids en résine** : les fichiers de résine donnent un **volume** (ml). Le poids est calculé avec la **densité de la résine** réglée dans *Options > Général* (1,10 g/ml par défaut, à ajuster d'après la fiche de la résine), car le logiciel de tranchage utilise sa propre densité ; le poids écrit dans le fichier est rappelé dans le message. Si le fichier ne donne que le poids, celui-ci est utilisé.

À savoir :

- Les valeurs sont celles du **plateau entier** : vérifier que la **quantité** et le **nombre de plateaux** correspondent à ce qui est imprimé.
- La **durée** est l'estimation du logiciel de tranchage. Selon la version du logiciel, certains champs peuvent être absents : le programme le dit et il suffit de saisir la valeur manquante à la main.
- Un `.3mf` doit avoir été **tranché** (exporter la plaque tranchée) : un simple projet non tranché ne contient ni durée ni poids.
- Seuls l'en-tête (résine) ou le début et la fin (G-code) du fichier sont lus : l'import est instantané, même pour un très gros fichier.
- **Non pris en charge** : `.phz`, `.fdg`, `.cws`, `.zcode` et le G-code binaire `.bgcode`. Le programme l'indique ; exporter dans un format pris en charge (par exemple `.ctb` ou `.cbddlp`) ou saisir à la main.
- Les lecteurs de fichiers de résine suivent les spécifications publiées des formats. Ils sont testés avec des fichiers minimaux fabriqués d'après ces spécifications : si un fichier réel est mal lu, le signaler.

### Le devis imprimable

**Devis imprimable (HTML)…** crée une page web autonome contenant :

- les informations de l'entreprise : nom, SIRET, adresse, contact (à renseigner dans *Options > Général*) ;
- le **numéro du devis**, la **date d'émission** et la **date limite de validité** (30 jours par défaut, réglable) ;
- le client et son adresse, les lignes (désignation, matériau, quantité, prix unitaire HT, remise, total HT) ;
- le total HT (avec, le cas échéant, le total avant remise et la **remise exceptionnelle**), et si la TVA est supérieure à 0 la TVA et le total TTC ; sinon la mention « TVA non applicable » ;
- les conditions (paiement, délai…) et un encadré « Bon pour accord ».

Le fichier s'ouvre dans le navigateur. **Pour obtenir un PDF** : bouton *Imprimer / Enregistrer en PDF* de la page, puis choisir « Enregistrer au format PDF » comme imprimante.

Numérotation :

- Le numéro a la forme `DEV-2026-0001` (préfixe réglable) et **repart de 1 chaque année**.
- Il n'est **consommé qu'au moment où le fichier est enregistré** : annuler la boîte de dialogue ne gaspille pas de numéro.
- Régénérer le devis imprimable d'un même devis **garde le même numéro**. Un nouveau devis (après *Tout vider*) reçoit le numéro suivant.
- Le numéro est enregistré avec le devis (`.json`) et, si le devis est ajouté au journal des ventes, avec la vente. Le compteur est dans `journal_ventes_prix_3d.json`.

> Les informations obligatoires sur un devis ou une facture dépendent de la situation de chacun : vérifier auprès de l'administration ou d'un expert-comptable. Ce programme produit un devis, pas une facture.

## L'onglet Ventes

### Le journal

Le journal enregistre les ventes (montants **HT encaissés**) : date, client, libellé, nature, montant, numéro de devis éventuel. Il est sauvegardé automatiquement dans `journal_ventes_prix_3d.json`.

- **Ajouter une vente** : saisir la date (JJ/MM/AAAA), le client, le libellé, la nature et le montant HT, puis cliquer sur **Ajouter la vente**.
- **Ajouter le devis en cours** : le bouton de l'onglet *Devis* enregistre le total HT du devis à la date saisie dans l'onglet *Ventes*. Si le devis mélange marchandises et services, il est **réparti en deux ventes** (une par nature). Si le devis a déjà été ajouté au journal, une confirmation est demandée.
- **Supprimer la sélection** : retire des ventes du journal (après confirmation).
- **Exporter le journal (CSV)** : exporte les ventes de l'année affichée avec le **CA par trimestre** et le suivi des seuils.
- Le champ **Année** permet de consulter une autre année, et la liste **Période** de n'afficher dans le journal que les ventes d'un trimestre.

### Le CA trimestriel

Sous le journal, le tableau **CA trimestriel (HT)** donne, pour l'année affichée, le chiffre d'affaires de chaque trimestre civil, avec une ligne de total pour l'année :

| Trimestre | Ventes | Marchandises | Services | CA mixte |
|---|---|---|---|---|
| T1 (janv.–mars) | 2 | 100,00 € | 50,00 € | 150,00 € |
| T2 (avr.–juin) | 2 | 225,00 € | 0,00 € | 225,00 € |
| T3 (juil.–sept.) | 1 | 0,00 € | 300,00 € | 300,00 € |
| T4 (oct.–déc.) | 1 | 400,00 € | 0,00 € | 400,00 € |
| **Année 2026** | **6** | **725,00 €** | **350,00 €** | **1 075,00 €** |

Le **CA mixte** est le chiffre d'affaires de toutes les natures confondues (marchandises + services).

La liste **Période** (*Année entière*, *T1*, *T2*, *T3*, *T4*) filtre le tableau des ventes et le résumé en gras au-dessus : « CA mixte T2 (avr.–juin) 2026 : 225,00 € HT (2 vente(s)) ». Elle ne change pas le tableau trimestriel, qui montre toujours toute l'année, ni les barres de seuils, qui restent **annuelles** (les plafonds et seuils de franchise de TVA s'apprécient sur l'année). Le CA trimestriel est aussi affiché par `python calcul_prix_3d.py --journal` et exporté avec le journal (CSV).

### Le suivi des seuils

Pour l'année affichée, quatre barres comparent le chiffre d'affaires aux seuils :

| Barre | CA comparé | Seuil par défaut |
|---|---|---|
| Plafond micro-entreprise – CA mixte | CA mixte (marchandises + services) | 203 100 € |
| Plafond micro-entreprise – prestations de services | Part de services | 83 600 € |
| Franchise de TVA – CA mixte | CA mixte | 85 000 € (seuil majoré : 93 500 €) |
| Franchise de TVA – prestations de services | Part de services | 37 500 € (seuil majoré : 41 250 €) |

Chaque barre indique le chiffre d'affaires, le seuil, la part atteinte et le reste disponible, avec un code couleur :

| Couleur | Signification |
|---|---|
| Vert | Moins de 80 % du seuil |
| Orange | À partir de 80 % du seuil (réglable), ou seuil de base de la TVA dépassé mais seuil majoré non atteint |
| Rouge | Plafond ou seuil majoré dépassé |

> Les valeurs par défaut correspondent aux plafonds de la micro-entreprise pour 2026-2028 et aux seuils de franchise de TVA 2026. Ces montants sont **révisés régulièrement** : les vérifier sur impots.gouv.fr et urssaf.fr, et les modifier dans *Options > Seuils*. Le suivi est **indicatif** : il se base uniquement sur les ventes saisies et ne remplace ni la déclaration de chiffre d'affaires ni un conseil comptable. Les règles de dépassement (date d'assujettissement à la TVA, sortie du régime micro…) sont à vérifier.

En activité mixte, le CA mixte (marchandises + services) et la part de services sont suivis séparément, d'où les deux séries de barres. Le suivi est aussi disponible en console : `python calcul_prix_3d.py --journal`.

## L'onglet Options

Les options sont réparties en cinq sous-onglets. **Enregistrer les options** vérifie toutes les valeurs, les applique et les sauvegarde dans `reglages_prix_3d.json`. En cas de valeur incohérente (nombre invalide, cotisations + marge + commission ≥ 100 %, seuil majoré inférieur au seuil de base…), un message l'explique et rien n'est modifié. Si le devis en cours contient des lignes, le programme propose de les **recalculer** avec les nouvelles options. **Rétablir les valeurs d'origine** remet les réglages du début du fichier, **sauf les informations de l'entreprise**, qui sont conservées.

### Général

- Les **paramètres généraux** : prix du kWh, taux horaires (préparation/finitions et conception), perte de matière, frais fixes, densité de la résine, cotisations (marchandises et services), commission de la plateforme, marge visée, seuil d'alerte de marge, prix minimum, arrondi, taux de TVA, validité des devis. Les pourcentages se saisissent en % (par exemple `12,3`, pas `0,123`).
- **Mon entreprise** : nom, SIRET, adresse, contact, préfixe du numéro de devis, conditions, et la mention affichée quand la TVA est à 0.

### Imprimantes et consommables

**Imprimantes.** La liste contient toutes les imprimantes, FDM et résine. Chacune a :

| Champ | Rôle |
|---|---|
| Nom | Nom affiché dans le devis et dans l'export interne (par exemple « Bambu X1C », « Anycubic Photon Mono X2 ») |
| Type | FDM ou Résine : une ligne de devis ne peut utiliser qu'une imprimante du même type que son matériau |
| Puissance moyenne (W) | Sert au calcul de l'électricité |
| Prix, durée de vie (h), entretien sur la durée de vie (€) | Servent à calculer le coût machine |
| Coût machine (€/h) | Coût horaire utilisé dans les calculs (usure de l'imprimante) |

```
coût machine (€/h) = (prix de l'imprimante + entretien sur sa durée de vie) ÷ durée de vie (h)
```

Exemple : une imprimante à 600 €, utilisable 4 000 h, avec 600 € d'entretien (buses, plateau, courroies…) coûte (600 + 600) ÷ 4 000 = **0,30 €/h**. Le bouton **Calculer le coût machine** remplit le coût machine ; il peut aussi se saisir à la main.

- **Ajouter une imprimante** : saisir son nom et ses caractéristiques, puis **Ajouter / modifier l'imprimante**, puis **Enregistrer les options**.
- **Modifier une imprimante** : la sélectionner dans la liste, changer les champs, puis **Ajouter / modifier l'imprimante** (avec le même nom). Avec un autre nom, une nouvelle imprimante est créée (utile pour **renommer** : créer sous le nouveau nom, puis supprimer l'ancienne).
- **Supprimer** : **Supprimer l'imprimante**. Il faut garder **au moins une imprimante pour chaque type de matériau** existant (sinon l'enregistrement est refusé avec un message).
- Dans l'onglet *Devis*, la liste **Imprimante** propose les imprimantes du type du matériau choisi ; par défaut, la première. L'imprimante est reprise dans le devis enregistré et dans l'**export interne** (colonne « Imprimante »), pas sur le devis client.

**Consommables** : une liste de consommables, comptés automatiquement pour les matériaux du type concerné (FDM ou résine). Chacun a un coût et une base de calcul :

| Base | Signification | Exemple |
|---|---|---|
| par plateau | Coût pour chaque plateau imprimé | Alcool de lavage, gants, filtres |
| par heure d'impression | Coût par heure de machine | Film du bac (FEP), écran |
| par kg de matière | Coût proportionnel à la matière utilisée | Additif, produit de traitement |

Un consommable se modifie en le sélectionnant dans la liste, en changeant ses champs, puis en cliquant sur **Ajouter / modifier le consommable**.

### Matériaux

Chaque matériau a un **type** (FDM ou résine), un **prix au kg** et un **mode de prix** (voir [Comment le prix est calculé](#comment-le-prix-est-calculé)). Ajout, modification (sélectionner la ligne, changer les champs, **Ajouter / modifier le matériau**) et suppression.

### Remises

**Deux tableaux de remises par quantité**, indépendants :

- **Mode « Catalogue + remises »** : remises appliquées sur le prix d'une pièce seule (5 %, 10 %, 15 % par défaut).
- **Mode « Coût réel + remises »** : remises appliquées sur le prix calculé d'après le coût réel du lot. Ce tableau est **vide par défaut** : aucune remise tant qu'aucun palier n'est ajouté.

Dans l'onglet *Devis*, la case « Appliquer les remises par quantité » désactive ces remises (les deux tableaux) pour une ligne.

### Seuils

Les plafonds de la micro-entreprise, les seuils de franchise de TVA (de base et majorés) et le pourcentage d'alerte utilisés par le suivi de l'onglet Ventes.

## Comment le prix est calculé

### 1. Le coût de revient par pièce

Pour un lot de *N* pièces sur *P* plateaux :

| Poste | Calcul |
|---|---|
| Matière | `poids total / N` × prix au kg × (1 + perte de matière) |
| Électricité | puissance (kW) × `durée totale / N` × prix du kWh |
| Usure machine | `durée totale / N` × coût machine (€/h) |
| Consommables | par heure : coût × `durée totale / N` · par kg : coût × `poids total / N` · par plateau : coût × `P / N` |
| Finitions | minutes de finitions / 60 × taux horaire |
| Préparation | minutes par plateau × `P` / 60 × taux horaire / `N` |
| Conception | minutes de conception / 60 × taux de conception / `N` |
| Frais fixes | frais fixes par pièce + frais supplémentaires saisis |

**Coût de revient = somme de ces postes.**

### 2. Le prix de vente

Le prix est calculé pour que, **une fois les cotisations (et la commission éventuelle) payées**, il reste la marge visée :

```
prix = coût / (1 − cotisations − marge − commission)
```

Le taux de cotisations dépend de la **nature** de la ligne (marchandises ou services). La commission ne s'applique que si la case « Vente via une plateforme » est cochée. Le prix est ensuite arrondi au multiple supérieur (0,50 € par défaut) et ne descend jamais sous le **prix minimum**.

Deux modes existent, réglables matériau par matériau :

- **Coût réel + remises** : la formule s'applique au **coût réel du lot** (préparation, conception et consommables par plateau répartis sur les *N* pièces). Toute l'économie liée au lot est répercutée dans le prix, puis les remises du tableau « Coût réel + remises » éventuel sont appliquées. C'est le mode adapté à la **résine**.
- **Catalogue + remises** : le prix « catalogue » est celui d'**une pièce seule** (préparation et conception non réparties). La **remise par quantité** du tableau « Catalogue » est ensuite appliquée dessus. C'est le mode adapté à la **FDM**, où le temps croît avec le nombre de pièces.

### 3. Le bénéfice

```
cotisations  = prix × taux de cotisations
commission   = prix × taux de commission   (si plateforme)
bénéfice net = prix − coût de revient − cotisations − commission
marge nette  = bénéfice net / prix
```

Une alerte s'affiche si le bénéfice est négatif (« Vente à perte ») ou si la marge passe sous le seuil d'alerte (10 % par défaut), par exemple après une forte remise.

### 4. La remise exceptionnelle

Elle s'applique **après** le calcul des lignes, au total du devis : `total HT après remise = total HT × (1 − remise)`. La TVA est calculée sur ce total. Pour le bénéfice, chaque ligne est recalculée avec le prix remisé : les cotisations et la commission diminuent avec le prix.

```
bénéfice de la ligne = quantité × [ (1 − remise) × (prix − cotisations − commission) − coût de revient ]
```

Exemple (10 supports en PLA à 9,00 €) : 90,00 € HT, bénéfice net 46,28 € ; avec 10 % de remise exceptionnelle : 81,00 € HT, bénéfice net 38,39 €.

### Exemples (réglages par défaut)

**FDM, mode catalogue** : 10 supports en PLA, 500 g et 5 h pour le plateau, 10 min de préparation, 5 min de finitions par pièce.

| Coût de revient | Prix catalogue | Remise (10 pièces) | Prix de vente | Total | Bénéfice net total |
|---|---|---|---|---|---|
| 3,27 € / pièce | 10,00 € | −10 % | **9,00 €** / pièce | 90,00 € | 46,28 € |

**Résine, mode coût réel + remises** : objets de 10 g, plateau de 3 h quelle que soit la quantité, un plateau, 10 min de préparation, 5 min de finitions par pièce, consommables par défaut.

| Quantité | Poids total | Coût de revient / pièce | Prix de vente / pièce | Marge nette | Total |
|---|---|---|---|---|---|
| 1 | 10 g | 7,09 € | 12,50 € | 31 % | 12,50 € |
| 5 | 50 g | 3,17 € | 5,50 € | 30 % | 27,50 € |
| 10 | 100 g | 2,68 € | 5,00 € | 34 % | 50,00 € |
| 20 | 200 g | 2,44 € | 4,50 € | 34 % | 90,00 € |

Avec un palier de −10 % à partir de 10 pièces dans le tableau « Coût réel + remises », le prix de 10 pièces passe de 5,00 € à 4,50 € (marge nette : 28 %).

**Commission de plateforme** : le même lot de 5 pièces en prestation de services (voir le tableau du détail des coûts) est vendu 11,00 € la pièce en vente directe et 13,50 € la pièce via une plateforme à 10 % de commission, pour conserver la même marge.

## Les réglages par défaut

Ce sont des **exemples** à adapter dans l'onglet *Options*.

### Paramètres généraux

| Paramètre | Défaut |
|---|---|
| Prix du kWh | 0,25 € |
| Taux horaire (préparation, finitions) | 15 €/h |
| Taux horaire de conception | 20 €/h |
| Perte de matière / échecs | 10 % |
| Frais fixes par pièce | 0,50 € |
| Densité de la résine | 1,10 g/ml |
| Cotisations – vente de marchandises | 12,3 % |
| Cotisations – prestations de services | 21,2 % |
| Commission de la plateforme | 10 % |
| Marge nette visée | 30 % |
| Seuil d'alerte de marge | 10 % |
| Prix minimum par pièce | 3,00 € |
| Arrondi du prix | 0,50 € |
| Taux de TVA | 0 % (non applicable) |
| Validité des devis | 30 jours |

Les taux de cotisations indiqués correspondent à la vente de marchandises et aux prestations de services BIC ; ils varient selon l'activité (les professions libérales ont d'autres taux) et sont à vérifier sur autoentrepreneur.urssaf.fr.

### Seuils (onglet Seuils)

| Seuil | Défaut |
|---|---|
| Plafond micro – CA mixte | 203 100 € |
| Plafond micro – services | 83 600 € |
| Franchise TVA – CA mixte (base / majoré) | 85 000 € / 93 500 € |
| Franchise TVA – services (base / majoré) | 37 500 € / 41 250 € |
| Alerte à partir de | 80 % du seuil |

### Imprimantes

| Nom | Type | Puissance | Prix | Durée de vie | Entretien | Coût machine |
|---|---|---|---|---|---|---|
| Imprimante FDM | FDM | 120 W | 600 € | 4 000 h | 600 € | 0,30 €/h |
| Imprimante résine | Résine | 60 W | 500 € | 2 000 h | 500 € | 0,50 €/h |

Ces deux imprimantes d'exemple sont à renommer ou à remplacer par les vôtres (*Options > Imprimantes et consommables*).

### Consommables

| Consommable | Type | Coût | Base |
|---|---|---|---|
| Alcool isopropylique (lavage) | Résine | 0,50 € | par plateau |
| Gants et papier absorbant | Résine | 0,20 € | par plateau |
| Filtres à résine | Résine | 0,10 € | par plateau |
| Film du bac (FEP) | Résine | 0,02 € | par heure d'impression |

### Matériaux

| Matériau | Type | Prix au kg | Mode de prix |
|---|---|---|---|
| PLA | FDM | 20 € | Catalogue + remises |
| PETG | FDM | 22 € | Catalogue + remises |
| ABS | FDM | 22 € | Catalogue + remises |
| ASA | FDM | 28 € | Catalogue + remises |
| TPU (flexible) | FDM | 30 € | Catalogue + remises |
| Résine standard | Résine | 40 € | Coût réel + remises |
| Résine ABS-like | Résine | 45 € | Coût réel + remises |
| Résine flexible | Résine | 60 € | Coût réel + remises |

### Remises par quantité

| À partir de | Mode « Catalogue + remises » | Mode « Coût réel + remises » |
|---|---|---|
| 5 pièces | 5 % | – |
| 10 pièces | 10 % | – |
| 25 pièces | 15 % | – |

### Où sont enregistrés les réglages ?

Dans **`reglages_prix_3d.json`**, créé à côté du script lors du premier enregistrement et rechargé à chaque lancement, y compris en mode console. Il peut aussi se modifier à la main. **Supprimer ce fichier** ramène les valeurs d'origine (celles écrites en haut de `calcul_prix_3d.py`). Un fichier illisible est simplement ignoré, et un fichier écrit par une version plus ancienne se charge normalement.

## Les fichiers produits

Les fichiers CSV utilisent le séparateur `;` et l'encodage UTF-8 : ils s'ouvrent directement dans Excel ou LibreOffice.

| Fichier | Contenu |
|---|---|
| `devis_AAAAMMJJ.csv` | **Devis client** : désignation, matériau, quantité, poids du lot, durée du lot (h:min:s), prix unitaire HT, remise, total HT. Ni coûts ni bénéfices. Si une remise exceptionnelle est saisie, les lignes « TOTAL HT avant remise » et « Remise exceptionnelle » précèdent le total. |
| `interne_AAAAMMJJ.csv` | **Export interne** : mêmes colonnes, plus **l'imprimante utilisée** (3ᵉ colonne), coût de revient, cotisations, commission, bénéfice unitaire et total, mode de prix, nature. À garder pour soi. |
| `DEV-AAAA-NNNN.html` | **Devis imprimable** |
| `devis_AAAAMMJJ.json` | **Devis enregistré**, à rouvrir dans le programme |
| `journal_ventes_AAAA.csv` | **Journal des ventes** de l'année avec le CA par trimestre et le suivi des seuils |

Extrait d'un devis client en CSV :

```
Devis;08/12/2026
Client;M. Dupont

Désignation;Matériau;Quantité;Poids du lot (g);Durée du lot (h:min:s);Prix unitaire HT (€);Remise;Total HT (€)
Support mural;PLA;10;500,00;5:00:00;9,00;10 %;90,00
Boîtier;Résine standard;1;30,00;2:15:00;17,50;;17,50

TOTAL HT;;;;;;;107,50
TVA non applicable, art. 293 B du CGI
```

## La TVA

Les prix calculés sont toujours **hors taxes (HT)**.

- **Taux à 0** (par défaut) : le devis affiche le total HT et la mention « TVA non applicable, art. 293 B du CGI » (texte modifiable dans *Options > Général*).
- **Taux supérieur à 0** : la mention disparaît et le devis affiche trois lignes, *Total HT*, *TVA (20 %)* et *Total TTC*. Dans l'interface, le total et l'aperçu indiquent aussi le prix TTC.

La TVA est calculée sur le **total du devis** (et non ligne par ligne) pour éviter les écarts d'arrondi, après la remise exceptionnelle éventuelle. Les cotisations restent calculées sur le prix HT. En cas d'assujettissement à la TVA, penser à saisir les prix d'achat des matières **hors taxes** et à mettre à jour le journal des ventes (montants HT). Le suivi de la franchise de TVA de l'onglet *Ventes* aide à repérer l'approche des seuils.

## La version console

```bash
python calcul_prix_3d.py --cli
```

Le programme propose d'abord de **reprendre un devis enregistré** (chemin du fichier `.json`, ou Entrée pour un nouveau devis). Il pose ensuite, pour chaque ligne :

- la désignation et le matériau ;
- l'invite « Fichier du trancheur » pour **pré-remplir le poids et la durée** (un `.gcode`, `.3mf`, `.pmx2`, `.pwmx`, `.ctb`, `.goo`, `.sl1`… ; le format est reconnu automatiquement, et le matériau ainsi que l'imprimante du fichier sont sélectionnés quand c'est possible ; Entrée pour saisir à la main) ;
- le choix de l'**imprimante**, quand plusieurs imprimantes existent pour le type du matériau (taper le début de son nom, ou Entrée pour celle proposée) ;
- la quantité, le poids total, la durée totale, la préparation par plateau, les finitions et les frais ;
- « Options avancées » : nature, nombre de plateaux, conception, plateforme, application des remises par quantité.

Il affiche le détail des coûts par pièce, puis propose successivement d'**exporter en CSV**, de **générer le devis imprimable** (HTML), d'**ajouter le devis au journal des ventes** et d'**enregistrer le devis**. Les fichiers sont créés dans le dossier courant.

La durée se tape comme le trancheur l'affiche :

| Saisie | Signification |
|---|---|
| `2:30:15` | 2 h 30 min 15 s |
| `2h30m` ou `2h 30m` | 2 h 30 min |
| `45m`, `90s` | 45 minutes, 90 secondes |
| `2,5` ou `2.5` | 2,5 heures (durée décimale) |

Après la dernière ligne, le programme demande la **remise exceptionnelle** sur le total du devis, en % (0 = aucune).

`python calcul_prix_3d.py --journal` affiche le chiffre d'affaires de l'année en cours, **par trimestre**, et le suivi des seuils, sans ouvrir de fenêtre.

## Les tests automatiques

Le fichier `test_calcul_prix_3d.py` contient **246 tests** qui vérifient le programme. Ils permettent de modifier le code sans risque : après un changement, il suffit de les relancer pour savoir si quelque chose a cassé.

```bash
python -m unittest -v test_calcul_prix_3d     # avec le détail
python test_calcul_prix_3d.py                 # ou simplement
```

Aucune installation n'est nécessaire (bibliothèque standard uniquement). Les tests durent moins d'une seconde.

**Ce qui est vérifié**

| Domaine | Exemples |
|---|---|
| Calculs | Chaque poste de coût, plateaux, conception, consommables, commission, nature, modes de prix, deux tableaux de remises, prix minimum, alertes, décomposition du prix |
| Réglages | Validation de chaque règle, application sans modification en cas de refus, sauvegarde, anciens fichiers, fichier abîmé |
| Devis | Enregistrement, réouverture, devis d'anciennes versions, fichiers invalides |
| Import trancheur | Bambu Studio, OrcaSlicer, PrusaSlicer, Cura, `.3mf`, gros fichiers, formats refusés |
| Fichiers de résine | `.pmx2` et famille Anycubic, ChiTuBox (`.ctb`, `.cbddlp`, `.photon`), GOO, SL1 : valeurs lues, champs absents, fichiers invalides, détection par l'extension et par le contenu, choix du format, filtres de la boîte d'ouverture, reconnaissance de l'imprimante |
| Imprimantes | Choix de l'imprimante par ligne, coût selon l'imprimante, type compatible, export interne, devis enregistrés, anciens fichiers de réglages |
| Exports | CSV client et interne, devis HTML (contenu, TVA, échappement du texte saisi) |
| Journal | Ajout, suppression, années, **trimestres**, seuils et états, numérotation des devis, journal illisible |
| Remises | Case « appliquer les remises » (les deux modes), remise exceptionnelle (totaux, TVA, bénéfice, CSV, HTML, devis enregistré, journal, valeurs invalides) |
| Interface | Tous les onglets et boutons, simulés sans fenêtre : devis, modifier, importer, devis imprimable, ventes, options |
| Console | Sessions complètes avec réponses prévues, option `--journal` |

**Isolation** : chaque test travaille dans un dossier temporaire et repart des valeurs d'origine. Les réglages et le journal réels ne sont jamais touchés.

**Interface** : un faux `tkinter` simule les widgets, les boîtes de dialogue et les sélections de fichiers. Les tests vérifient la logique de l'interface, mais pas son apparence (taille des fenêtres, alignements) : celle-ci se contrôle en lançant le programme.

**Fichiers de résine** : les tests fabriquent de petits fichiers `.pmx2`, `.ctb`, `.goo`, `.sl1`… d'après les spécifications publiées des formats (projet UVtools). Ce ne sont pas des fichiers réels : un fichier réel mal lu est à signaler.

**Ajouter un test** : copier un test existant de la classe concernée, par exemple pour vérifier un nouveau calcul :

```python
def test_mon_calcul(self):
    r = c.calculer_ligne("x", "PLA", 10, 500, 5, 10, 5)
    self.assertEqual(r["prix_unitaire"], 9.0)
```

## Questions fréquentes

**Les prix de mon devis n'ont pas changé après avoir modifié les options.**
Les lignes déjà présentes gardent leur prix tant que le recalcul proposé à l'enregistrement des options n'est pas accepté. Les nouvelles lignes utilisent toujours les options actuelles.

**Que saisir quand je change la quantité ?**
Le poids et la durée du **plateau réel**. En FDM, les deux augmentent généralement avec le nombre de pièces. En résine, seule la durée reste (à peu près) identique, mais le poids augmente.

**Un lot réparti sur plusieurs plateaux ?**
Saisir le **nombre de plateaux**, le poids total et la durée totale de tous les plateaux. La préparation (par plateau) et les consommables « par plateau » sont automatiquement multipliés par le nombre de plateaux.

**Pourquoi le prix baisse-t-il autant en résine quand la quantité augmente ?**
Parce que le plateau dure aussi longtemps pour 1 objet que pour 20. En mode *Coût réel + remises*, toute l'économie est répercutée dans le prix. Pour en garder une partie, relever le prix minimum ou la marge visée, repasser le matériau en *Catalogue + remises*, ou utiliser le tableau de remises « Coût réel » pour accorder des remises plus fines.

**Comment accorder un geste commercial à un client ?**
Deux possibilités : la **remise exceptionnelle** (en %) sous le tableau du devis, qui s'applique au total, ou, pour une seule ligne, la case « Appliquer les remises par quantité » décochée pour retirer une remise automatique. Voir [Les remises par quantité et exceptionnelle](#les-remises-par-quantité-et-exceptionnelle).

**Où voir mon chiffre d'affaires par trimestre ?**
Dans l'onglet *Ventes*, le tableau « CA trimestriel (HT) » détaille l'année affichée trimestre par trimestre ; la liste « Période » filtre aussi le journal. La même information est disponible en console (`--journal`) et dans l'export CSV du journal.

**Une pièce est vendue au prix minimum alors que son coût est bien plus bas.**
C'est le rôle du prix minimum (3 € par défaut). Il se règle dans *Options > Général*.

**Comment vendre sur Etsy ou une autre plateforme ?**
Régler le pourcentage de commission dans *Options > Général* (il doit inclure les frais de transaction et de paiement), puis cocher « Vente via une plateforme » sur les lignes concernées. Le prix est relevé pour conserver la marge visée.

**Où est enregistré un devis ?**
Là où le choisit la boîte de dialogue « Enregistrer le devis… » (par défaut `devis_AAAAMMJJ.json`). Il se rouvre avec « Ouvrir un devis… » ou, en console, en indiquant son chemin au démarrage.

**Le fichier de mon trancheur n'est pas reconnu, ou le poids est faux.**
Le message indique ce qui manque. Vérifier qu'il s'agit d'un fichier exporté par le logiciel de tranchage dans un [format pris en charge](#importer-depuis-le-trancheur) (G-code texte, `.3mf` tranché, `.pmx2`/`.pwmx`…, `.ctb`/`.cbddlp`, `.goo`, `.sl1`), puis saisir à la main ce qui n'a pas été trouvé. Pour Cura, le poids est une estimation basée sur du PLA 1,75 mm. En résine, le poids dépend de la **densité** réglée dans *Options > Général*.

**Comment ajouter une deuxième imprimante ?**
*Options > Imprimantes et consommables* : saisir son nom, son type et ses caractéristiques, **Ajouter / modifier l'imprimante**, puis **Enregistrer les options**. Elle apparaît ensuite dans la liste « Imprimante » de l'onglet *Devis* pour les matériaux du même type, et dans l'export interne.

**Le poids lu dans mon fichier de résine ne correspond pas à celui de mon logiciel.**
Le programme convertit le **volume** en poids avec la densité de ses options (1,10 g/ml par défaut), alors que le logiciel de tranchage utilise sa propre densité. Régler la densité de sa résine dans *Options > Général* ; le message d'import rappelle le poids indiqué par le fichier.

**Le journal des ventes est devenu illisible.**
Au lancement, un fichier illisible est mis de côté sous le nom `journal_ventes_prix_3d.json.illisible` (il n'est jamais écrasé) et un journal vide est utilisé. Le fichier mis de côté peut être réparé à la main (c'est du JSON) puis renommé.

**Faut-il sauvegarder le journal ?**
Oui, comme tout fichier important : copier régulièrement `journal_ventes_prix_3d.json` et `reglages_prix_3d.json` ailleurs.

**Virgule ou point pour les décimales ?**
Les deux sont acceptés.

**Un fichier CSV s'affiche mal dans Excel.**
L'ouvrir avec l'import de données en choisissant le séparateur `;` et l'encodage UTF-8.

**La fenêtre est trop grande pour mon écran.**
Réduire la taille de police de Windows, ou le signaler : la mise en page de l'onglet *Devis* peut être compactée.

## Structure du code

Tout tient dans un seul fichier, `calcul_prix_3d.py` :

| Partie | Rôle |
|---|---|
| Valeurs d'origine (début du fichier) | Modes de prix, matériaux, imprimantes, consommables, remises, paramètres, seuils, entreprise, formats de fichiers |
| `_etat`, `_appliquer`, `charger_reglages`, `sauver_reglages` | Lecture, validation et sauvegarde des réglages (fichier JSON) |
| `cout_horaire_machine` | Aide au calcul du coût horaire d'une imprimante |
| `imprimante_pour`, `imprimantes_du_type` | Choix et contrôle de l'imprimante utilisée par une ligne |
| `calculer_ligne` | Cœur du calcul : coûts, prix, remises, cotisations, commission, bénéfice, alertes |
| `decomposition_prix` | Détail des coûts affiché dans l'interface |
| `montants_devis`, `valider_remise_exceptionnelle` | Totaux HT, TVA, TTC, bénéfice et répartition par nature, après la remise exceptionnelle |
| `lire_duree`, `formater_duree` | Conversion des durées (`2:30:15` ⇄ heures décimales) |
| `exporter_csv` | Export du devis client ou interne |
| `sauver_devis`, `charger_devis` | Enregistrement et relecture d'un devis (fichier JSON) |
| `lire_fichier_trancheur`, `detecter_format`, `filtres_import` | Import du poids et de la durée : détection du format, filtres de la boîte d'ouverture |
| `analyser_gcode`, `_lire_3mf` | Lecteurs FDM (G-code texte, `.3mf` tranché) |
| `_lire_anycubic`, `_lire_chitubox`, `_lire_goo`, `_lire_sl1`, `_resultat_resine` | Lecteurs de fichiers de résine (en-têtes binaires, archive SL1) et conversion du volume en poids |
| `imprimante_correspondante` | Reconnaissance de l'imprimante d'après le nom de machine lu dans un fichier |
| `charger_donnees`, `sauver_donnees`, `ajouter_vente`, `ca_annee`, `suivi_seuils` | Journal des ventes et suivi des seuils |
| `trimestre_de`, `ventes_periode`, `ca_par_trimestre` | CA trimestriel |
| `numero_devis` | Numérotation des devis |
| `generer_devis_html` | Devis imprimable |
| `lancer_gui` | Interface graphique (onglets Devis, Ventes, Options) |
| `lancer_cli`, `main` | Version console et point d'entrée |

Pour changer une règle de calcul (arrondi, postes de coût, formule du prix), la fonction à modifier est `calculer_ligne` (et `_couts` pour les postes). Relancer ensuite les tests.

## Avertissement

Ce programme est un **outil d'aide au chiffrage et au suivi**. Les taux de cotisations et de TVA, les plafonds et seuils de chiffre d'affaires, les règles de dépassement ainsi que les mentions obligatoires sur un devis dépendent de la situation de chacun et évoluent : à vérifier auprès de l'URSSAF, de l'administration fiscale (impots.gouv.fr) ou d'un expert-comptable. Les résultats ne remplacent pas un conseil comptable ou fiscal.
