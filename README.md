# TCT-Model : scanner des modèles d'accumulation et de distribution

Chaque nuit, le scanner passe en revue le **S&P 500 et les 20 premières cryptos** (hors monnaies
stables, cours Binance). Chaque jambe du Zig Zag forme un range (des ranges dans des ranges), en
**D et 4h**. Il envoie sur le téléphone (ntfy) les ranges **valides d'au moins 10 %** qui ont fait
**2 touches d'un côté suivies d'un retour au milieu, et 1 touche de l'autre** (accumulations seulement pour les actions, accumulations et distributions pour les cryptos), avec le nom de l'action
ou de la crypto entre parenthèses et 🆕 devant ceux qui n'étaient pas dans la liste de la veille.

Règles complètes : [`docs/REGLES.md`](docs/REGLES.md).

| Fichier | Rôle |
|---|---|
| [`scanner/zigzag.py`](scanner/zigzag.py) | Zig Zag « 2 bougies » recodé à l'identique de l'indicateur Pine ([`tradingview/zigzag_2_bougies.pine`](tradingview/zigzag_2_bougies.pine)) |
| [`tradingview/bougies_2D_3D.pine`](tradingview/bougies_2D_3D.pine) · [`tradingview/bougies_nD_zigzag.pine`](tradingview/bougies_nD_zigzag.pine) | Bougies 2D / 3D sur la version gratuite de TradingView (graphique en D), seules ou avec le Zig Zag « 2 bougies » calculé dessus |
| [`scanner/modeles_range.py`](scanner/modeles_range.py) | Ranges (validation au 0,5, décalages, mort au-delà de -0,3 / 1,3), zones d'offre / de demande et liquidité cherchées du D au 5 min, touches, alertes |
| [`scanner/scanner_ranges.py`](scanner/scanner_ranges.py) | Univers, cours Alpaca, rapport, notification |
| [`scanner/alpaca.py`](scanner/alpaca.py) · [`scanner/notifier.py`](scanner/notifier.py) | Accès aux cours Alpaca ; notifications ntfy |
| [`.github/workflows/scanner_ranges.yml`](.github/workflows/scanner_ranges.yml) | Passage de nuit sur GitHub ; rapport déposé sur la branche `ranges-rapport` |
| [`tests/`](tests/) | Tests du Zig Zag, des ranges, des touches, des alertes et du rapport |

## Mise en route

1. **Clés Alpaca** : un compte d'essai gratuit (« Paper ») sur https://alpaca.markets donne
   l'identifiant et le secret de l'API.
2. **ntfy** : installer l'application ntfy (iPhone / Android) et s'abonner à un sujet au nom long et
   secret. Le nom du sujet n'est jamais écrit dans le dépôt.
3. **Secrets GitHub** : dans *Settings → Secrets and variables → Actions*, créer
   `ALPACA_API_KEY_ID`, `ALPACA_API_SECRET_KEY` et `NTFY_TOPIC`.
4. Le passage de nuit démarre tout seul. Pour le lancer tout de suite : onglet *Actions* →
   « Ranges — scanner de nuit » → *Run workflow*.

Le passage complet prend environ 25 minutes pour 522 actifs. Le rapport du jour se trouve sur la
branche `ranges-rapport`, dans `rapport_ranges.md`, et le lien est dans chaque notification.

## Sur sa machine

```bash
pip install -r requirements.txt
python -m pytest -q                                                 # tests
python scanner/scanner_ranges.py --symboles JNJ,AAPL,BTC/USD        # quelques actifs (≈ 1 min)
python scanner/scanner_ranges.py                                    # tout l'univers (≈ 25 min)
```

Résultats dans `outputs/ranges/` :
- `rapport_ranges.md` : alertes, 2e touches en attente du retour au milieu, modèles en cours ;
- `ranges.csv` : tous les ranges vivants ;
- `etat_ranges.json` : alertes déjà envoyées.

> Repérage automatique des règles, à vérifier sur le graphique. Ce n'est pas un conseil
> d'investissement.
