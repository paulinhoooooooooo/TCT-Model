# Règles du scanner : modèles d'accumulation et de distribution

Chaque nuit, le scanner passe en revue le **S&P 500 et les 20 premières cryptos** (hors monnaies
stables). Il cherche les ranges en **W, D et 4h**. Il t'envoie une notification sur le téléphone (ntfy)
dès qu'un range a fait **2 touches du même côté, suivies d'un retour au milieu**. Sans retour au
milieu, il n'envoie rien.

| Fichier | Rôle |
|---|---|
| [`scanner/zigzag.py`](../scanner/zigzag.py) | Ton Zig Zag « 2 bougies », recodé à l'identique ([`tradingview/zigzag_2_bougies.pine`](../tradingview/zigzag_2_bougies.pine)) |
| [`scanner/modeles_range.py`](../scanner/modeles_range.py) | Ranges, décalages, mort, zones d'offre / de demande, liquidité, touches, alertes |
| [`scanner/scanner_ranges.py`](../scanner/scanner_ranges.py) | Univers, cours Alpaca, rapport, notification |
| [`.github/workflows/scanner_ranges.yml`](../.github/workflows/scanner_ranges.yml) | Passage de nuit sur GitHub, rapport déposé sur la branche `ranges-rapport` |

```bash
python scanner/scanner_ranges.py --symboles JNJ,AAPL,BTC/USD   # quelques actifs (≈ 1 min)
python scanner/scanner_ranges.py                               # tout l'univers
```

Résultats dans `outputs/ranges/` :
- `rapport_ranges.md` : alertes, 2e touches en attente du retour au milieu, modèles en cours ;
- `ranges.csv` : tous les ranges vivants, avec leurs niveaux, zones, liquidités et touches ;
- `etat_ranges.json` : les alertes déjà envoyées, pour ne jamais envoyer deux fois la même.

> Repérage automatique de tes règles, à vérifier sur le graphique. Ce n'est pas un conseil
> d'investissement.

## Tes règles, telles que le scanner les applique

### 1. Les hauts et les bas
Le scanner utilise ton Zig Zag « 2 bougies » avec ses réglages par défaut :
- bougie **verte** si son rendement (clôture ÷ clôture précédente − 1), arrondi à 2 décimales, vaut
  0,00 % ou plus ; **rouge** s'il est négatif (pas de bougie neutre) ;
- 2 bougies consécutives pour valider ;
- pivot au plus haut ou au plus bas de la phase, sur les mèches ;
- bougies intérieures ou englobées de même couleur ignorées.

Il a été vérifié sur J&J en journalier : il trouve les mêmes sommets et creux que sur ta capture
TradingView (244,6 / 231,4 / 241,6 / 233,0 / … / 281,1 / 260,7 / 273,7 / 251,2 / 282,0).

Un pivot n'est utilisé qu'à partir de la bougie qui l'a validé, comme sur le graphique en direct.

### 2. Le gros mouvement
- C'est une hausse ou une baisse, en une ou plusieurs vagues, qui se termine sur un point du Zig Zag.
- On la mesure depuis l'extrême opposé atteint depuis la dernière fois que le prix est allé plus loin
  que ce point, en remontant 250 bougies au plus.
- Elle est **grosse** à partir de **3 fois un mouvement habituel** de l'actif, dans la même unité de
  temps. Le mouvement habituel est la taille médiane de ses 20 derniers mouvements de Zig Zag.
- Exemple (ta capture) : LMT en D, baisse du haut du 02/03/2026 (683,27) au bas du 06/05/2026
  (494,00), soit −27,7 % ou 4,9 fois un mouvement habituel (38,76 $).

### 3. Le range
- **Deux ranges sont suivis séparément pour chaque gros mouvement** :
  - le range **« après le mouvement »** : de la fin du gros mouvement à l'extrême de la première
    réaction (détails ci-dessous) ;
  - le range **« dernière jambe »** : la dernière jambe du Zig Zag qui termine le gros mouvement, du
    dernier creux au sommet (ou du dernier sommet au creux), validé au retour au 0,5.
  Les deux suivent ensuite les mêmes règles : 10 % minimum, zone de déviation, touches, modèle complet
  à la 3e touche. Exemple NEE en W : « après le mouvement » = 97,30 → 74,41 ; « dernière jambe » = du
  dernier creux avant 97,30 jusqu'à 97,30.
- **Seul le premier range après un gros mouvement est suivi.** Le range part du point où le gros
  mouvement se termine : le 1 après une baisse, le 0 après une hausse. Il va jusqu'à l'extrême de la
  première réaction. Le retracement de Fibonacci donne 0 (haut), 0,5 (milieu), 1 (bas), -0,3 et 1,3.
- **Taille minimale** : le range de départ doit faire au moins **10 %** de rendement entre son bas et
  son haut (haut ÷ bas − 1). Plus petit, il n'est pas validé ; il le deviendra si la réaction repart
  plus loin et atteint les 10 %.
- **Validation** : le prix doit revenir au 0,5 (une mèche suffit) après l'extrême de la réaction.
  Sinon le range n'existe pas.
- **Pendant le repli**, un petit creux (ou sommet) intermédiaire ne change rien. Si la réaction repart
  plus loin que son extrême, le range s'agrandit et garde son point de départ.
- **Si la réaction est elle-même un gros mouvement** (3 fois un mouvement habituel), c'est elle qui
  devient le gros mouvement : le range partira de son extrême.
- **Un seul range à la fois par unité de temps** : une fois validé, on le garde jusqu'à sa mort. Les
  petits mouvements à l'intérieur ne créent pas de nouveau range. Après sa mort, on attend le gros
  mouvement suivant, **mesuré seulement à partir de cette mort** : dans une tendance, chaque nouveau
  sommet ne compte pas comme la fin du même gros mouvement, il faut un nouveau gros mouvement.
- Exemple LMT en D : premier range du bas du 06/05 (494,00) au haut de la réaction du 11/06 (547,60),
  validé le 18/06 au retour au milieu.
- **Zone de déviation** : entre 0 et -0,3 au-dessus du haut, entre 1 et 1,3 sous le bas.
  - Tant que le prix est en déviation, le range **ne bouge pas**.
  - Quand une bougie **clôture de nouveau dans le range**, le haut (ou le bas) est étendu au point
    extrême atteint pendant la déviation, et tous les niveaux sont recalculés.
  - Une mèche au-delà de -0,3 avec une clôture qui reste en deçà ne tue pas le range.
- **Mort** : une clôture au-delà de -0,3 ou de 1,3.

### 4. Les touches
- Le haut et le bas qui forment le range sont la **1re touche** de chaque côté. Les deux côtés sont
  suivis en parallèle : en haut pour une **distribution**, en bas pour une **accumulation**.
- Après un **retour au milieu**, il y a une nouvelle touche quand le prix atteint, avec une mèche ou
  une clôture, l'un de ces niveaux (le plus proche du milieu compte) :
  - la **zone d'offre** (ou de demande) ;
  - le **niveau de liquidité** ;
  - le haut (ou le bas) du range, ou au-delà, ce qui décale le range.
- **ALERTE** : 2e touche, puis retour au milieu, sans que le range soit mort entre-temps.
- **3e touche : le modèle est complet** et le range s'arrête (le prix doit partir de l'autre côté).
  On attend ensuite le gros mouvement suivant.

### 5. La zone d'offre / de demande
On cherche la zone de la 1re touche en partant de l'unité de temps du range, puis en descendant
(W → D → 4h → 1h → 30 min → 15 min → 5 min). On ne descend que si on ne trouve pas.

- **Distribution** : on prend la bougie verte de l'extrême, ou à défaut la bougie verte juste avant.
  Elle doit avoir une mèche haute d'au moins **40 %** de sa hauteur. La zone va du haut de la mèche
  à la clôture.
- **Accumulation** : on prend la bougie rouge de l'extrême, ou à défaut la bougie rouge juste avant.
  Elle doit avoir une mèche basse d'au moins 40 %. La zone va du bas de la mèche à la clôture.

### 6. Zone et liquidité suivent le haut (ou le bas) du range
- Elles appartiennent toujours à l'extrême du range : en haut pour une distribution, en bas pour une
  accumulation.
- Quand le haut (ou le bas) se décale, elles sont recalculées sur le nouveau point au retour au milieu
  qui suit. La jambe de la liquidité va alors du nouveau point jusqu'à ce retour.
- Exemple WM en 4h : le haut passe de 241,47 à 247,40 le 05/11. La zone devient 241,93–247,40 (4h) et
  la liquidité 242,90 (15 min), soit 0,20 du range.

### 7. Le niveau de liquidité
On prend la jambe du Zig Zag entre la 1re touche et le retour au milieu, avec la même cascade
d'unités de temps.
- **Distribution** : premier sommet intermédiaire après la touche. Il doit être entre 0 et 0,25.
- **Accumulation** : premier creux intermédiaire après la touche. Il doit être entre 0,75 et 1.

Si la jambe est droite (aucun point intermédiaire) ou si le point est trop près du milieu, on passe
à l'unité de temps inférieure. Plus l'unité de temps est haute, plus le niveau est solide : le
rapport indique où il a été trouvé.

## Tes choix (questions du 08/11/2026)

| Question | Réponse |
|---|---|
| Actifs | S&P 500 + top 20 crypto |
| Unités de temps du range | W, D et 4h, chacune à part |
| Petits ranges à l'intérieur | Garder le grand range jusqu'à sa mort |
| Quels ranges | Le premier range après un gros mouvement, qui arrive juste avant le range |
| Gros mouvement | Au moins 3 fois un mouvement habituel de l'actif |
| Durée maximale | Aucune (tu juges sur les alertes) |
| Taille du range de départ | Au moins 10 % entre son bas et son haut |
| 1re touche | Le haut et le bas du range comptent ; les deux côtés sont suivis |
| Décalage | Décaler sur la mèche et recalculer tous les niveaux |
| Mèche « importante » | Au moins 40 % de la hauteur de la bougie |
| Notification de la nuit | Liste des modèles en cours (au moins 2 touches d'un côté), nom entre parenthèses, 🆕 pour ceux qui n'étaient pas dans la liste de la veille ; 🔔 alerte (2 touches + retour au milieu), ⏳ touche en cours |

## Précisions ajoutées (à valider)

- **« Revenir dans le range » = une clôture dans le range** (sous l'ancien haut, ou au-dessus de
  l'ancien bas). Une bougie qui sort et clôture dedans étend donc le range tout de suite.
- **Données comme ton TradingView** : actions ajustées des dividendes (ton graphique J&J l'est),
  séance de New York 9 h 30 - 16 h, barres 1h et 4h ancrées sur 9 h 30. Pour la crypto, les journées
  et les semaines commencent à 0 h UTC.
- **Seules les bougies terminées comptent.** Une alerte en W peut donc attendre la clôture de la semaine.
- **Alertes envoyées** : celles des 5 derniers jours, une seule fois chacune, et seulement si le range
  est encore vivant.
- Les cours crypto viennent d'Alpaca (paires en dollars). Les mèches peuvent différer un peu de
  celles d'une autre plateforme (Binance, Coinbase).

## À revoir ensemble

- **Le retour au milieu entre chaque touche** : tu voulais qu'on en reparle. Pour l'instant, il faut
  un retour au 0,5 après chaque touche, et la 2e touche suivie d'un retour au milieu déclenche l'alerte.
- Les 3e touches sont comptées dans le rapport, mais elles n'envoient pas d'alerte.
- **Volume d'alertes.** Sans la règle du gros mouvement, le passage complet du 08/11/2026 trouvait
  104 alertes sur 5 jours. La règle du premier range après un gros mouvement en garde beaucoup moins.
