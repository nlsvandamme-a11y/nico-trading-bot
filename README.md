# NICO TRADING BOT — simulation hebdomadaire

**Aucun ordre réel, aucun accès courtier.** Portefeuille expérimental de 20 000 €.
Objectif de travail : +20 % par an, ni rendement anticipé ni garanti.

## Règles V3 expérimentales

- Europe + États-Unis, actions et ETF.
- Bougies hebdomadaires terminées : OHLCV, MM20/MM40, RSI14, MACD, ATR14.
- Actions : technique 35 %, fondamentaux 35 %, consensus 15 %, momentum relatif 15 %.
  Score indisponible si composante requise absente. Achats à partir de 80/100
  et tendance haussière confirmée. Sortie sous 55 ou sous MM40, ou au stop.
- ETF : note provisoire spécifique (70 % technique / 30 % momentum), à compléter
  avec frais, liquidité et suivi d'indice. Proxies d'indices à valider.
- 8 lignes maximum, 2 500 € par ligne maximum, risque initial estimé de 100 €
  et risque cumulé prévu de 400 €, 5 % de liquidités minimum. Coupe-circuit à
  -10 % depuis un sommet. Ces paramètres sont des hypothèses de test.
- Frais simulés : 0,1 % par ordre. Quantité réduite à l'ouverture si nécessaire.
  Gaps, change et liquidité peuvent entraîner une perte supérieure au stop.

## Déroulement

Samedi 07:00 UTC : le moteur fige le plan à partir des bougies terminées.
Lundi après la clôture : il simule les ordres du plan au prix d'ouverture
disponible, sans réévaluer les scores. En l'absence de cotation, pas
d'exécution fictive ; les ordres du lundi ne sont pas reportés automatiquement.
Du lundi au vendredi 22:30 UTC : simulation des stops avec plus bas journalier
et ouverture (gap) et valorisation. Il ne s'agit **pas de surveillance intraday**.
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
Pour tester les pondérations V3 actions 35/35/15/15, il faut ajouter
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

Le test 2021–2025 est fixé avant examen des résultats : pas de réglage a
posteriori. L'univers actuel génère un biais de survivance. Les unités ajustées
ne sont pas des prix effectivement exécutables et les frais/spreads/dividendes,
calendriers et change restent des simplifications. Les benchmarks sont des
proxies buy-and-hold 100 % investis, sans frais. Le backtest simule des stops
avec des bougies journalières, ne prédit pas les rendements futurs, n'engage
aucun argent et ne met pas à jour le portefeuille ni le site.

### Fiches des titres et décisions
Les onglets Lundi et Titres ouvrent une fiche (nom, ISIN, activité, source,
score, motif enregistré et critères techniques chiffrés à la date du plan).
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
Le job PR mobile_preview exécute smoke_ui.py sur Chromium, viewport 390 px,
avec un ordre et une macro synthétiques, clairement séparés du mode normal.
Il ne publie ni données historiques réelles ni portefeuille opérationnel.
Un test sur Safari/iPhone physique reste nécessaire.
