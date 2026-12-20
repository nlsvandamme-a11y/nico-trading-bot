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
