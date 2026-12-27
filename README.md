# NICO TRADING BOT — simulation hebdomadaire

**Aucun ordre réel, aucun accès courtier.** Portefeuille expérimental de 20 000 €.
Objectif de travail : +20 % par an, ni rendement anticipé ni garanti.

## Règles V6 expérimentales

- S&P 500, Nasdaq-100, CAC 40 uniquement, actions et trois ETF de ces indices.
- Bougies hebdomadaires terminées : OHLCV, MM20/MM40, RSI14, MACD, ATR14.
- Actions : technique 35 %, fondamentaux 35 %, consensus 15 %, momentum relatif 15 %.
  Score indisponible si composante requise absente. Achats à partir de 80/100
  et tendance haussière confirmée. Avant prise de bénéfices : sortie sous 55
  ou sous MM40, ou au stop.
- ETF : note provisoire spécifique (70 % technique / 30 % momentum), à compléter
  avec frais, liquidité et suivi d'indice. Proxies d'indices à valider.
- 20 lignes maximum, 1 000 € par ligne maximum (frais inclus), risque initial estimé de 100 €
  et risque cumulé prévu de 400 €, 5 % de liquidités minimum. Coupe-circuit à
  -10 % depuis un sommet. Ces paramètres sont des hypothèses de test.
- Potentiel graphique strictement supérieur à 20 % : objectif basé sur la
  première résistance significative (sommets confirmés des 104 dernières
  semaines) ou projection de la hauteur d'une consolidation de 20 semaines
  après cassure, plafonnée par une résistance. Sans objectif mesurable, pas
  d'achat. Le filtre est à nouveau vérifié au prix d'ouverture. Une projection
  ne constitue ni une probabilité ni une échéance garantie.
- Vente partielle unique de la moitié des titres (arrondie à l'entier inférieur)
  au premier seuil atteint : objectif chartiste ou +20 % net des frais simulés
  en EUR, hors impôts. Deux titres minimum à l'entrée. Le reste est conservé
  avec un stop relevé au seuil de rentabilité frais inclus si possible, puis
  un stop suiveur hebdomadaire de 2 ATR qui ne baisse jamais. Avant la vente
  partielle, les sorties de tendance/score restent actives.
- Après au moins 91 jours d'historique, si le rendement glissant du trimestre
  atteint au moins 4,66 % (équivalent géométrique de +20 %/an), une ligne
  supplémentaire peut être ouverte pour chaque 1 000 € de bénéfices admissibles
  (minimum entre bénéfices nets réalisés cumulés et gain global du portefeuille).
  Maximum 5 lignes bonus, hypothèse prudente de test ; elles ne sont jamais
  obligatoires. Si le seuil n'est plus atteint, pas de nouveaux achats au-delà
  de la limite ; aucune liquidation mécanique des lignes existantes.
- 503 cotations S&P 500, 101 Nasdaq-100, 40 CAC 40 ; 86 doubles appartenances :
  558 cotations actions uniques (555 émetteurs) et 3 ETF (561 instruments en tout).
  Un ticker n'est analysé qu'une fois ; une seule ligne par émetteur identifié
  (CIK identique pour Alphabet, Fox et News Corp). Les positions déjà détenues
  hors du nouvel univers continuent d'être suivies, mais ne sont pas rachetées.
- Instantané de composition du 18/12/2026, consulté le 20/12/2026 :
  listes S&P 500 et Nasdaq-100 sur Wikipedia (source secondaire, respect de
  l'attribution CC BY-SA 4.0, liste Nasdaq datée du 22/10), CAC 40 vérifié auprès
  d'Euronext au 18/12 ; changements annoncés de S&P DJI et Nasdaq appliqués à
  leur date d'effet du 21/12. Sources, noms, secteurs, ISIN connus dans
  site/data/universe.json. Les ISIN non vérifiés ne sont pas inventés.
  L'instantané est à réviser régulièrement (aucune actualisation automatique
  des compositions à ce stade) ; au-delà de 45 jours, blocage des nouveaux
  achats. La couverture technique doit dépasser ou égaler 85 % de chaque
  indice, et les 3 références être disponibles, sinon aucun nouvel achat.
- Téléchargement OHLCV par lots de 40, quatre threads ; analyse de chaque
  cotation disponible, fondamentaux/consensus uniquement pour les candidats
  pouvant atteindre le score requis et les positions ouvertes. Pas de score
  complet inventé pour les autres. Pour une double appartenance, Nasdaq-100
  est la référence prioritaire ; SPY, QQQ et ^FCHI comme références locales
  (CAC prix hors dividendes). PSP5.PA, PUST.PA, CACC.PA sont les ETF suivis ;
  proxies EUR SPY5.PA, CNDX.AS, ^FCHI. L'indice et la couverture sont affichés.
  Les identités et descriptions détaillées restent disponibles pour les titres
  déjà documentés ; pour les autres, secteur/activité et lien de source.
- Frais simulés : 0,1 % par ordre. Quantité réduite à l'ouverture si nécessaire.
  Gaps, change et liquidité peuvent entraîner une perte supérieure au stop.

## Déroulement

Samedi 07:00 UTC : le moteur fige le plan à partir des bougies terminées.
Lundi après la clôture : il simule les ordres du plan au prix d'ouverture
disponible, sans réévaluer les scores. En l'absence de cotation, pas
d'exécution fictive ; les ordres du lundi ne sont pas reportés automatiquement.
Du lundi au vendredi 22:30 UTC : simulation des stops et des objectifs
avec hauts/bas journaliers et ouverture (gap) et valorisation. Si stop et
objectif sont touchés dans une même séance sans ordre chronologique connu,
le stop est prioritaire. Après prise partielle en séance, le nouveau stop
s’applique à la séance suivante. Il ne s'agit **pas de surveillance intraday**.
Le plan est sauvegardé dans plan.json. Les ordres et les valorisations sont
dans portfolio.json ; les rapports du site sont dans site/data/latest.json.

## Données

Yahoo Finance via yfinance (accès, qualité et conditions à vérifier avant activation).
Les cours de comptabilisation USD sont convertis en EUR, au dernier taux FX
journalier antérieur à la séance pour l'ouverture et les stops, et au taux
journalier disponible pour la valorisation. C'est une approximation, pas un
taux de transaction intraday. Pas de calcul si devise inattendue ou FX absent.
Les données fondamentales du samedi ne sont pas réinterprétées lundi.

Le fichier consensus.json accepte des informations Zonebourse légitimement
obtenues, sous la forme suivante (exemple fictif, pas une recommandation) :

```json
{"EXEMPLE.PA":{"source":"Zonebourse","date":"2026-12-18","currency":"EUR","target":100,"rating":2.0}}
```

Rating 1 (achat fort) à 5 (vente forte). Une saisie non datée ou périmée
n'est pas considérée comme preuve ; repli sur consensus Yahoo si disponible
avec au moins trois analystes, sinon données manquantes. La source est affichée.
Aucune intégration automatique Zonebourse et aucune donnée sous licence copiée.

## Tests hors ligne

```bash
pip install -r requirements.txt
python -m unittest -v
python run.py weekend --demo
python run.py daily --demo
```

La démonstration utilise un jeu de données synthétique, isolé du vrai
portefeuille et du rapport publié (portfolio_demo.json, plan_demo.json,
site/data/latest_demo.json). La branche develop et les PR ne publient pas
le site. Pour le lancement réel du simulateur, attendre la validation des
données et un samedi complet. Un portefeuille hérité sans devise explicite
et contenant déjà des transactions requiert une migration, jamais une remise à zéro.

## Limites à traiter avant activation

- Vérifier le flux Yahoo, les calendriers et les droits des données / consensus,
  les cotations brutes et ajustées, le change, les heures et jours fériés.
- Améliorer les ETF (qualité/frais/indice), la couverture sectorielle, le calendrier des résultats,
  le spread/slippage et la gestion des incidents de téléchargement.
- Ajouter backtest historique sans biais de regard vers le futur,
  données fondamentales datées, comparatifs de rendement en EUR,
  une véritable validation hors échantillon et un historique suffisant.
- Le test de 3 mois demeure un premier test, pas une preuve de performance.

## Backtest exploratoire (isolé du portefeuille)

```bash
python backtest.py --demo --start 2021-01-01 --end 2025-12-31
python backtest.py --yahoo --start 2021-01-01 --end 2025-12-31
```

La première commande utilise uniquement des données générées. La seconde
télécharge les prix pour une recherche personnelle (vérifier les droits de
Yahoo / yfinance). Le calcul strict exige **tous** les historiques et benchmarks ; il échoue si un historique est incomplet. En diagnostic optionnel `--allow-partial`, les titres incohérents sont exclus et listés, avec couverture minimale 70 %, régions conservées et benchmarks principaux obligatoires. Ce résultat partiel ne vaut pas validation de la stratégie. Les
cours ne sont pas publiés. Le rapport JSON contient uniquement les agrégats :
rendement total et annualisé, drawdown, frais, transactions clôturées, exposition
moyenne, performances annuelles et comparatifs indiciels EUR.

**Le diagnostic par défaut n'est pas le backtest de la stratégie combinée.**
Il utilise, sur les actions et ETF, technique 70 % et momentum relatif 30 %
pour tester les seules données historiques disponibles. Il ne réutilise jamais les
fondamentaux ou objectifs de cours d'aujourd'hui dans le passé.
Pour tester les pondérations V5 actions 35/35/15/15, il faut ajouter
`--scores archives.json`, avec des notes datées telles qu'elles étaient
effectivement connaissables à cette date, par exemple (format fictif) :

```json
[{"ticker":"EXEMPLE.PA","available_date":"2022-01-14",
  "fundamental":70,"consensus":65,"source":"historique autorisé"}]
```

Une note future, manquante ou âgée de plus de 30 jours n'est jamais utilisée.
L'option `--csv dossier` accepte aussi des fichiers CSV issus d'une source
autorisée, nommés par symbole (ex. AAPL.csv, EURUSD=X.csv), avec colonnes
Date, Open, High, Low, Close, Volume et des prix ajustés cohérents.

Le diagnostic PR utilise --universe indices (liste V5 actuelle, jamais assimilée aux compositions historiques réelles). Les modes base/expanded reproduisent les anciens univers, avec les références V5. Les agrégats historiques utilisent une précomputation causale hebdomadaire et un téléchargement par lots.
Le test 2021–2025 est fixé avant examen des résultats : pas de réglage a
posteriori. L'univers actuel génère un biais de survivance. Les unités ajustées
ne sont pas des prix effectivement exécutables et les frais/spreads/dividendes,
calendriers et change restent des simplifications. Les benchmarks sont des
proxies buy-and-hold 100 % investis, sans frais. Le backtest simule des stops
avec des bougies journalières, ne prédit pas les rendements futurs, n'engage
aucun argent et ne met pas à jour le portefeuille ni le site.

### Fiches des titres et décisions
Les onglets Lundi et Titres ouvrent une fiche (nom, ISIN, activité, source,
score, motif enregistré, objectif graphique et critères techniques chiffrés à la date du plan).
Le journal distingue ventes partielles et ventes totales. Le portefeuille
affiche les lignes restantes, le stop et la capacité trimestrielle.
Les ordres hebdomadaires restent visibles après la simulation du lundi.
Le graphique est en bougies hebdomadaires indexées base 100 avec MM20/MM40.
Il ne publie par défaut **aucune série historique réelle** : les droits
de republication de la source doivent d'abord être vérifiés. Le mode démo
isolé affiche les séries synthétiques. Le rapport réel propose un lien
vers le graphique externe. L'export intégré est prévu via
`NICO_ALLOW_CHART_PUBLICATION=1` uniquement après validation des droits.

### Entrée progressive et contexte macro
Le portefeuille de départ contient 20 000 EUR en espèces, aucune position.
Premier achat : au maximum un, puis au plus deux par semaine (et seulement
si les scores, la tendance, les limites de risque et la trésorerie le permettent).
Pour chaque titre, son indice/proxy de référence est filtré : sous MM40
ou données manquantes, aucune entrée ; tendance mixte, un achat au plus
dans la semaine ; tendance haussière, jusqu'à deux si macro favorable.
Les ventes et stops restent indépendants de ces restrictions.
La macro est un **instantané automatique du jour** (BLS, BCE/Eurostat, Fed et
BEA via FRED) : inflation annuelle, taux de chômage, taux monétaire et croissance
annuelle du PIB réel pour les USA et la zone euro. Les indicateurs présentent
la période et leur source. Variations calculées sur trois mois (PIB : un trimestre).
Seuils expérimentaux : inflation négative ou >= 3 % en accélération d'au moins
0,5 point, chômage +0,3 point, taux +0,25 point, PIB annuel négatif.
Deux alertes dans une région classent la macro globale défavorable. Contexte
favorable uniquement si les huit indicateurs sont disponibles, cohérents et
sans alerte, avec inflation 0–3,5 %, PIB positif. Sinon neutre (ou défavorable).
Le mode manuel (`macro_context.json`, date ISO, status, source HTTPS, summary)
peut seulement rendre le filtre plus prudent. Analyse de l'actualité et
calendrier économique non encore intégrés. Sans archives macro réellement
disponibles à chaque date, le backtest reste en régime prudent (au plus un achat).
Les données révisables du jour ne sont jamais utilisées dans un rejeu historique.
Tester les sources : `python macro.py`.


### Validation de l'application mobile
Le job PR scan_diagnostic vérifie la couverture de l'univers réel sans exécution ni publication. Le job PR mobile_preview exécute smoke_ui.py sur Chromium, viewport 390 px,
avec un ordre et une macro synthétiques, clairement séparés du mode normal.
Il ne publie ni données historiques réelles ni portefeuille opérationnel.
Un test sur Safari/iPhone physique reste nécessaire.

## V6 — diagnostic des filtres et préparation du test fictif

Le premier motif de rejet est compté une seule fois par titre et par semaine :
indice, tendance, absence d'objectif graphique, potentiel insuffisant, note
absente/insuffisante, taille/risque ou admissible. Le scanner distingue le
préfiltre (plafond théorique de note) et les notes complètes des seuls candidats.
Le diagnostic historique ajoute les nombres de semaines avec candidats, avec
plan d'achat, avec candidats mais sans plan ; il compare les achats planifiés
et effectivement simulés. Cela permet d'analyser la faible exposition avant
de modifier les règles. Aucun abaissement du potentiel de +20 % ni du risque.

Le résultat V5 de référence 2021–2025 (526/561 instruments, technique et
momentum uniquement) : +4,01 % cumulés, +0,79 % annualisé, drawdown -2,32 %,
exposition moyenne 5,4 %. Biais de survivance, exclusions et absence
d'archives macro/fondamentales : ce n'est pas une validation. V6 partage
la séquence d'ouvertures Europe puis USA entre le moteur quotidien et le
backtest et évite un double arrondi des frais lors du dimensionnement.

Le lancement automatique reste bloqué tant que la variable de dépôt GitHub
NICO_PAPER_TRADING_ENABLED ne vaut pas exactement true. Ne l'activer qu'après
validation des sources et droits de republication, choix du samedi de départ
et accord sur trois mois de simulation. Le site GitHub Pages existant n'est
pas modifié par les diagnostics de PR. Pas de connexion à un courtier.

### Comparaison taille des lignes et détention

`python backtest.py --yahoo --universe indices --allow-partial --size-comparison`
compare 1 000 € / 20 lignes, 2 000 € / 10, 2 500 € / 8 et 4 000 € / 5,
avec risque de 100 € par ligne et 400 € cumulé inchangé. Les limites de
capital et les frais peuvent réduire le montant effectivement investi.
Un cinquième scénario (2 000 €, 10 lignes) ne resserre le stop qu'après
la première prise de bénéfices ; stop initial et autres sorties conservés.
Les signaux utilisent les mêmes historiques, mis en cache en mémoire uniquement.
Pas de durée maximale ni de liquidation forcée au 31 décembre. Les performances
par année civile et durées de détention réelles du rejeu sont mesurées.
Le moteur opérationnel conserve les paramètres V5 jusqu'à décision explicite.
Les variantes ne sont ni optimisées ni validées hors échantillon.

### Recherche d'une exposition plus importante (sans objectif garanti)

`--research-comparison` ajoute six scénarios expérimentaux aux cinq
comparaisons de taille : 2 000 € et risques 150 €/ligne, 800 € cumulés ;
2 500 € et risques 200 €/ligne, 1 000 € cumulés ; puis deux sensibilités
à une cadence favorable de deux entrées hebdomadaires (risques 150/800,
avec et sans stop suiveur avant objectif). Ce sont des budgets théoriques,
pas des pertes maximales garanties : gaps et variations de change peuvent
les dépasser. La cadence favorable est hypothétique car on n'a pas
d'archives macro point-in-time. Aucun scénario n'est activé en production.
Le rapport mesure exposition moyenne/maximale, part des séances au-dessus
de 50 %, taille réelle des achats, durée de détention, rendement par année
civile et drawdown. L'objectif de 20 % reste un critère d'étude, non un
seuil auquel optimiser les paramètres a posteriori.

Le dixième scénario teste des consolidations confirmées de 13, 20 et
26 semaines, avec le même seuil de potentiel strictement supérieur à 20 %.
Si plusieurs projections sont possibles, la plus proche est retenue ;
aucune résistance historique intermédiaire n'est ignorée. Cette variante
reste exclusivement dans la recherche historique et les paramètres de
production conservent les bases de 20 semaines.

Le onzième scénario teste en plus une reprise confirmée après repli :
MM20 ascendante au-dessus de MM40, reconquête de MM20 après clôture
en dessous, RSI 45–70 en hausse, histogramme MACD en amélioration.
La note technique expérimentale valorise cette reconquête et l'amélioration
du MACD (pondérations 40/20/15/15/10). Le filtre d'objectif graphique
strictement supérieur à 20 %, les contrôles de risque et les sorties
sont conservés. Le scénario n'est jamais utilisé dans le scanner live.

## Recherche encadrée (assouplir les filtres sans se tromper soi-même)

`research.py` teste neuf variantes fixées à l'avance (score d'entrée, objectif graphique minimal),
calibrage 2021-2023 puis validation 2024-2025. Le choix se fait sur le calibrage seul ; la validation
n'est lue qu'ensuite. Lancement : Actions → « Recherche NICO » → Run workflow. Les agrégats sont publiés sur
la branche `research-results`. Rien ne modifie le moteur réel : un réglage n'est changé qu'à la main, après lecture.


## Test prospectif World + actions (PR 17, stratégie hybride)

Compte **fictif isolé** de 20 000 €, démarrage lors du premier plan week-end,
91 jours calendaires, avec témoin buy-and-hold du même fonds DCAM.PA
(ISIN FR001400U5Q4). La page `site/world.html` compare capital, écarts,
allocation, frais, drawdowns, positions et transactions. Aucune connexion courtier.
Le compte antérieur reste inchangé.

- Le scénario retenu en recherche (CW8 sur 2018–30/11/2026) a donné +14,98 %
  annualisé et −32,96 % de repli maximal contre +12,12 % / −33,38 % pour
  l'ETF seul. Ce résultat exploratoire ne constitue pas une prévision.
- Portefeuille prospectif : DCAM pour ETF de réserve et témoin, ordres titres
  au lundi après plan week-end, une nouvelle entrée par semaine, quatre lignes,
  budget 25 % de la valorisation plafonné à 7 500 €, moitié en indice mixte.
  RSI > 60, filtre mensuel strict, score ≥80 (proxy 65/15 renormalisé), objectif
  graphique >10 %, stop initial min(2 ATR, 10 %), demi-sortie à +10 % net
  des frais ou objectif, puis suivi ATR hebdomadaire.
- Le seuil global de repli de 10 % suspend les nouvelles entrées actions,
  **ne liquide pas l'ETF** et ne plafonne pas les pertes. Sans levier.
- Différences par rapport au rejeu : DCAM au lieu de CW8, historique glissant
  de trois ans, couverture par indice ≥85 % et composition récente exigées.
  Aucune note fondamentale/consensus ni macro dans ce test. L'instantané
  d'univers est à actualiser au plus tard tous les 45 jours ; les nouvelles
  entrées sont sinon suspendues. Le capital théorique reste un compte EUR
  unique, pas des enveloppes réelles PEA/CTO. Données ajustées, change journalier,
  frais de 0,1 %, pas de fiscalité, spread, dividendes cash distincts ni délai
  de règlement. Les jours fériés sont filtrés selon XPAR/XNYS ; les ordres du
  lundi ne sont pas reportés et une cotation attendue manquante bloque la séance.
- Une séance manquante doit être rejouée **dans l'ordre** avant la suivante
  (uniquement avec le plan original). Ne jamais utiliser un nouveau plan
  pour une séance passée. Une erreur de données ne produit pas de performance
  fictive. La simulation ne continue pas après 91 jours sans nouvelle décision.

### Activation : remplacée par le mode privé gratuit

L'ancien workflow Yahoo et la variable `NICO_WORLD_PAPER_ENABLED` ne doivent
plus être utilisés. Voir le protocole « NICO World : installation gratuite et
privée » ci-dessous. Trois mois testent le fonctionnement, pas la preuve de
surperformance. Le compte existant reste inchangé.

Tests : `python -m unittest test_world_paper -v` ; aperçu mobile :
`pip install playwright && playwright install chromium && python smoke_world.py`.

## NICO World : installation gratuite et privée (janvier 2027)

Le flux prospectif n'utilise plus Yahoo Finance. L'ancien robot V8 et ses
fichiers demeurent distincts. **Ne pas réactiver son ancienne variable.**

1. Créer soi-même les comptes **Twelve Data Basic** (US/Forex, 800 crédits/jour,
   8/minute) et **EODHD Free** (Europe/DCAM, 20 appels/jour, historique 1 an),
   accepter leurs conditions de recherche/simulation individuelle et vérifier
   que le compte autorise l'usage privé. Aucune offre payante ni moyen de paiement.
2. Dans Settings → Secrets and variables → Actions → New repository secret,
   enregistrer `TWELVE_DATA_KEY`, `EODHD_KEY` et `NICO_PRIVATE_PASSWORD`.
   Pour le dernier, créer un mot de passe aléatoire **au moins 24 caractères**
   dans un gestionnaire de mots de passe et le conserver. Ne jamais le poster
   dans une issue, une PR, un fichier, un chat, ni partager l'accès. Ce n'est
   pas un mot de passe du courtier. Le chargement du tableau sur GitHub Pages
   ne renvoie pas le mot de passe: le déchiffrement se fait sur l'appareil.
3. Dans Actions → NICO World + actions (simulation privée gratuite) → Run workflow,
   mode `diagnostic`. Le diagnostic contrôle DCAM, CAC 40, SPY, QQQ et EUR/USD.
   Consulter le résultat dans l'application avec le mot de passe. Il ne valide
   pas à lui seul tous les titres. Si réussi, ajouter la variable de dépôt
   `NICO_FREE_PAPER_ENABLED=true` (pas un secret) pour activer les horaires.
   Sans cette variable, aucun traitement automatique. Pour suspendre, la mettre
   à `false`. Le test officiel ne peut commencer avant le plan de la semaine du 01/01/2027.
   Pour tester dès le lundi 28/12, lancer manuellement « weekend » dimanche
   27/12 après diagnostic réussi et activation. Si le plan ne peut être figé
   dimanche, aucun ordre rétroactif : collecte et contrôle des flux en rodage.
4. Du lundi au jeudi avant départ, amorçage des historiques européens. Vendredi
   après la clôture, samedi, dimanche : collecte EODHD répartie; dimanche, gel du
   plan et scan US dans les limites de l'API (environ 75 minutes). La collecte
   du vendredi et du samedi peut être incomplète; le plan n'utilise que des
   séances arrêtées à la date prévue. Quota volontairement partagé par toutes les
   opérations. Ne pas utiliser en parallèle la même clé pour un autre système.
   Rodage du 28/12/2026 au 03/01/2027, avec son propre portefeuille virtuel.
   Lundi 04/01/2027 = première séance officielle possible, si DCAM et données valides.
   Le portefeuille officiel et son ETF témoin repartent de 20 000 € chacun,
   sans positions, résultats ou plans du rodage. Seuls historiques et quotas
   des fournisseurs sont conservés. Le rapport chiffré archive le bilan du rodage.
5. Mêmes filtres de sélection et seuil de couverture par indice 85 %, pas de
   signal inventé. Si la profondeur d'historique (53 semaines minimum, objectif
   technique pouvant utiliser jusqu'à 104) n'est pas atteinte, les titres
   concernés ne sont pas analysés. Depuis le 27/12/2026, le contrôle des entrées
   est indépendant par indice : couverture ≥85 % et référence disponible pour
   l'indice primaire (Nasdaq-100 prioritaire en cas de double appartenance).
   Un indice indisponible n'empêche plus les autres. Le seuil de repli global,
   la fraîcheur de l'univers et les règles de sortie demeurent inchangés.
   Aucun plan déjà figé n'est recalculé. Cette variante n'a pas été validée par
   le backtest historique présenté. EODHD ne fournit qu'un an gratuitement :
   stockage progressif des historiques dans un état chiffré, recouvrement contrôlé.
   Twelve Data ajuste les splits, pas automatiquement tous les dividendes :
   la simulation prospective avec ces sources n'est pas une reproduction exacte
   du backtest. Le changement de fournisseur devra être quantifié sur un test séparé.
   Si composition de l'univers trop ancienne (45 jours), entrées suspendues;
   actualiser la liste sourcée périodiquement. Si une séance échoue, relancer
   `daily` avec la date manquante, dans l'ordre et avec le plan original.
6. Deux fichiers seulement sont enregistrés par le workflow : `world_private.enc.json`
   (historique Europe, état du moteur et quotas) et `site/data/world_private.json`
   (tableau privé). Chiffrement AES-256-GCM, dérivation PBKDF2-SHA256 600 000 tours,
   sels et nonces aléatoires. Le dépôt Pages est public : seul le texte chiffré
   y est accessible. Ne pas rendre les données ni résultats lisibles à un tiers;
   pas d'artefact de données de marché, pas de cotes en logs. Garder la clé de
   déchiffrement privée et robuste. Si le mot de passe est perdu, la simulation
   chiffrée ne peut être restaurée. Ne jamais le changer sans procédure de migration.
   Le site public conserve uniquement l'état initial et les anciens comparatifs,
   aucun nouveau cours ni résultat clair. Le tableau est déverrouillé en mémoire
   sur ton iPhone; il se verrouille en fermant/rechargeant la page. Les sources
   ne sont appelées que par Actions et les clés API ne sont jamais dans le JS.

Les clés et le mot de passe sont nécessaires avant la validation réelle. Les
unit tests et le test mobile utilisent exclusivement des données synthétiques.
Les plans gratuits peuvent changer; l'autonomie dépend de leur couverture et
contrôles. Inutile de déposer des fonds ou de connecter un courtier.
