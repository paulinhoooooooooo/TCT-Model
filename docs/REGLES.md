# Règles du scanner : modèles d'accumulation et de distribution

Chaque nuit, le scanner passe en revue le **S&P 500 et les 20 premières cryptos** (hors monnaies
stables). Il cherche les ranges de **4h à W** (voir la règle 38 ; avant le 29/12/2026 : D minimum). Depuis le 18/11/2026, il ne t'envoie sur le téléphone (ntfy)
que les modèles **après une forte baisse** (voir « Ajouts du 16/11/2026 »). Les autres modèles restent
dans le rapport, sans notification.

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

### 3. Le range : un range par jambe du Zig Zag
- **Chaque jambe du Zig Zag forme son range**, entre ses deux points. Des ranges vivent donc dans des
  ranges (schémas du 10/11/2026) : chacun est suivi pour lui-même.
- **Validation** : le prix doit revenir au 0,5 du range (une mèche suffit) après son deuxième point,
  sans être allé plus loin que ce point avant.
- **Taille** : un range compte à partir de **10 %** entre son bas et son haut, **extension comprise**.
  Les jambes sont suivies dès 5 %, car une jambe de 7 % peut atteindre 10 % par une déviation.
- **Zone de déviation** : entre 0 et -0,3 au-dessus du haut, entre 1 et 1,3 sous le bas.
  - Tant que le prix est en déviation, le range ne bouge pas.
  - Quand une bougie clôture de nouveau dans le range, le haut (ou le bas) est étendu au point extrême
    atteint pendant la déviation.
- **Mort** : une clôture au-delà de -0,3 ou de 1,3 de **ce** range. Une même bougie peut tuer plusieurs
  ranges imbriqués.
- **Ranges récents seulement** : jambes finies depuis moins de ≈ 2 ans en D, 1 an en 4h.
- **Gros mouvement** (au moins 3 fois un mouvement habituel) : signalé quand la jambe part de la fin d'un
  gros mouvement (« après gros mouvement ») ou le termine (« dernière jambe d'un gros mouvement »).

### 4. Les touches
- Le haut et le bas qui forment le range sont la **1re touche** de chaque côté. Les deux côtés sont
  suivis en parallèle : en haut pour une **distribution**, en bas pour une **accumulation**.
- Après un **retour au milieu**, il y a une nouvelle touche quand le prix atteint, avec une mèche ou
  une clôture, l'un de ces niveaux (le plus proche du milieu compte) :
  - la **zone d'offre** (ou de demande) ;
  - le **niveau de liquidité** ;
  - le haut (ou le bas) du range, ou au-delà, ce qui décale le range.
- **ALERTE** : 2e touche, puis retour au milieu, sans que le range soit mort entre-temps.
- **3e touche : le modèle de ce côté est complet** (plus de touche comptée de ce côté). Le range continue
  pour l'autre côté : le prix doit partir vers lui (choix du 16/11/2026). Le range s'arrête quand les deux
  côtés sont complets, ou sur une clôture au-delà de -0,3 / 1,3.
- Dates des touches : le point extrême de la touche (plus haut ou plus bas atteint avant le retour au milieu).
- La notification garde un côté à 2 touches + retour au milieu si l'autre côté n'a qu'une touche, ou s'il a
  déjà complété son modèle.
  On attend ensuite le gros mouvement suivant.

### 5. La zone d'offre / de demande
On cherche la zone de la 1re touche en partant de l'unité de temps du range, puis en descendant
(D → 4h → 1h → 30 min → 15 min → 5 min). On ne descend que si on ne trouve pas.

- **Règle du 02/12/2026 (FVG)** : la bougie 1 est la bougie de l'extrême (la plus basse pour une demande,
  la plus haute pour une offre). Il faut un **FVG entre la bougie 1 et la bougie 3** (la 2e après) : le bas
  de la 3 au-dessus du haut de la 1 (demande), ou le haut de la 3 sous le bas de la 1 (offre).
- La zone est **toute la bougie 1**, de son bas à son haut. Sans FVG, on descend d'unité de temps ; sans
  FVG nulle part, pas de zone (la touche se mesure alors à la liquidité ou à l'extrême).
- Exemple : SMCI, 2e touche du 23/03/26. En D : bougie 1 = 23/03 (19,48 – 22,14), bougie 3 = 25/03 (bas
  22,57) : FVG, zone 19,48 – 22,14. (Ancienne règle, remplacée : mèche d'au moins 40 %.)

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
| Unités de temps du range | D seulement (W retiré le 11/11/2026, 4h retiré le 02/12/2026) ; les unités plus courtes servent aux zones et à la liquidité |
| Petits ranges à l'intérieur | Des ranges dans des ranges : chaque jambe du Zig Zag est un range (10/11/2026) |
| Quels ranges | Toutes les jambes ; le gros mouvement est seulement signalé |
| Gros mouvement | Au moins 3 fois un mouvement habituel de l'actif |
| Durée maximale | Aucune (tu juges sur les alertes) |
| Taille du range de départ | Au moins 10 % entre son bas et son haut |
| 1re touche | Le haut et le bas du range comptent ; les deux côtés sont suivis |
| Décalage | Décaler sur la mèche et recalculer tous les niveaux |
| Mèche « importante » | Au moins 40 % de la hauteur de la bougie |
| Notification de la nuit | Depuis le 18/11/2026 : seulement l'alerte « après forte baisse ». Avant : ranges valides d'au moins 10 % avec 2 touches d'un côté suivies d'un retour au milieu et 1 touche de l'autre ; nom entre parenthèses ; 🆕 pour ceux qui n'étaient pas dans la liste de la veille |
| Tri (11/11/2026) | Actions : accumulations seulement ; cryptos : accumulations et distributions |
| Présentation (11/11/2026) | Tous les modèles, un message par unité de temps, le D en haut du téléphone ; chaque ligne donne le range par ses deux points du Zig Zag (pas le haut ou le bas étendu) et la date de la 2e touche : « TSLA (Tesla) · distribution · range : haut 15/07/26 09h30 → bas 29/07/26 13h30 · 2e touche en haut le 02/11/26 09h30 » |

## Précisions ajoutées (à valider)

- **« Revenir dans le range » = une clôture dans le range** (sous l'ancien haut, ou au-dessus de
  l'ancien bas). Une bougie qui sort et clôture dedans étend donc le range tout de suite.
- **Données comme ton TradingView** : actions ajustées des dividendes (ton graphique J&J l'est),
  séance de New York 9 h 30 - 16 h, barres 1h et 4h ancrées sur 9 h 30. Pour la crypto, les journées
  et les semaines commencent à 0 h UTC.
- **Seules les bougies terminées comptent.** Une alerte en D attend donc la clôture du jour.
- **Alertes envoyées** : celles des 5 derniers jours, une seule fois chacune, et seulement si le range
  est encore vivant.
- Les cours crypto viennent d'Alpaca (paires en dollars). Les mèches peuvent différer un peu de
  celles d'une autre plateforme (Binance, Coinbase).

## À revoir ensemble

- **Le retour au milieu entre chaque touche** : tu voulais qu'on en reparle. Pour l'instant, il faut
  un retour au 0,5 après chaque touche, et la 2e touche suivie d'un retour au milieu déclenche l'alerte.
- Les 3e touches sont comptées dans le rapport, mais elles n'envoient pas d'alerte.
- **Volume d'alertes.** Sans la règle du gros mouvement, le passage complet du 08/11/2026 trouvait
  104 alertes sur 5 jours ; la sélection actuelle (2 touches d'un côté + retour au milieu, 1 de l'autre,
  10 % minimum) est plus stricte.

## Ajouts du 16/11/2026

- **Extension du range seulement sur un point du Zig Zag.** Une déviation (entre 0 et -0,3, ou entre 1 et 1,3)
  n'étend le haut (ou le bas) que si son extrême est un point du Zig Zag, une fois ce point validé. Une simple
  mèche en déviation ne déplace rien, et la limite -0,3 / 1,3 reste celle du range (cas de BTC en mars 2026 :
  le range meurt sur la clôture du 16/03/26).
- **Alerte « après forte baisse »** (notification à part, en haut du téléphone), vue D :
  - une baisse d'au moins 20 % (30 % jusqu'au 09/12/2026) avec des sommets et des creux de plus en plus bas sur le Zig Zag ;
  - le range est la jambe nette qui part du plus bas (du plus bas au sommet suivant), sans BOS obligatoire ;
  - 2 touches d'un côté suivies d'un retour au 0,5, 3e touche pas encore faite ;
  - cryptos : accumulation et distribution ; actions : accumulation seulement ; 🆕 pour les nouveaux.

## Changement du 18/11/2026

- **Notification : seulement l'alerte « après forte baisse ».** Les autres modèles (D et 4h) ne sont plus
  envoyés sur le téléphone ; ils restent dans le rapport (`rapport_ranges.md`, `ranges.csv`). S'il n'y a
  aucun modèle après forte baisse, rien n'est envoyé. L'alerte d'échec du passage reste envoyée.
- **Un seul décalage par côté, par la 2e touche.** Le haut (ou le bas) ne se décale qu'une fois : sur le point
  du Zig Zag de la 2e touche de ce côté (entre la 2e touche et le retour au milieu qui la suit). Une déviation
  plus tard (3e touche, ou côté déjà complet) ne déplace plus rien : la limite -0,3 / 1,3 reste fixe et une
  clôture au-delà tue le range (cas de DOGE : bas jamais décalé, range mort le 10/11/26).

## Changement du 01/12/2026

- **2e touche au même prix que la 1re ou au-delà** (tweet de cycle insider du 23/11) : plus haute ou au même
  prix en haut, plus basse ou au même prix en bas. Entrer dans la zone d'offre / de demande ou toucher la
  liquidité ne suffit plus pour la 2e touche ; ça compte toujours pour la 3e.
- **Espace temps 2/3 - 1/3** (même tweet) : la 3e touche arrive en général deux fois plus vite après la 2e que
  la 2e après la 1re. Un modèle qui attend sa 3e touche est retiré quand l'attente depuis la 2e touche dépasse
  l'écart entre la 1re et la 2e (au-delà de 1/2 - 1/2). Comptage en bougies, de point extrême à point extrême
  (colonnes `*_ecart_touches_12`, `*_attente_3e`, `*_trop_tard` de `ranges.csv`).

## Changement du 09/12/2026

- **Note sur 5 pour chaque modèle qui attend sa 3e touche.** On garde la tolérance de temps (le modèle reste
  jusqu'à ce que l'attente dépasse l'écart 1re → 2e touche), mais chaque modèle a une note :
  - **chance d'aller chercher la 3e touche dans le temps qui reste** : le prix à atteindre est celui de la 3e
    touche (haut de la zone de demande / bas de la zone d'offre, liquidité ou extrême, le plus proche du
    milieu) ; le temps qui reste va jusqu'à l'écart 1re → 2e touche ; on suppose que le prix bouge au hasard
    avec sa volatilité habituelle (écart-type des variations de clôture des 20 dernières bougies). Chance
    × 5, arrondie ;
  - **un point de moins quand le 1/3 est dépassé** : la 3e touche ne peut plus arriver dans la moitié de
    l'écart 1re → 2e (espace temps 2/3 - 1/3).
  - Exemple, KEYS au 09/12/2026 : 1re touche le 05/11, 2e le 25/11 (14 bougies), 8 bougies d'attente, il en
    reste 6 ; cours 295 au-dessus du 0,5, 3e touche à 270–275, volatilité 4 % par bougie : chance environ
    35–48 %, 2/5, moins 1 pour le 1/3 dépassé : **1/5**.
  - Dans la notification « après forte baisse », les meilleures notes sont en haut. Colonnes de `ranges.csv` :
    `*_cible_3e`, `*_bougies_restantes`, `*_volatilite`, `*_chance_3e`, `*_note`.
- **Forte baisse à partir de 20 %** (au lieu de 30 %) : du plus haut au plus bas de la baisse, sommets et
  creux de plus en plus bas sur le Zig Zag.

## Changement du 10/12/2026 (adopté le 11/12/2026)

- **BOS obligatoire, à la place de la forte baisse, pour la notification.** Un modèle n'est envoyé que si son
  range est validé par un BOS :
  - accumulation : après le point bas du range (1re touche en bas), le prix passe en mèche au-dessus du
    dernier sommet du Zig Zag d'avant ce point bas, à n'importe quel moment (pas forcément au premier point
    en haut du range) ;
  - distribution (cryptos) : l'inverse, sous le dernier creux d'avant le point haut du range ;
  - le range peut être celui du BOS (du bas jusqu'au sommet qui casse) ou un range d'avant (dernière jambe
    de la baisse) ; tous les ranges encore valides (vivants, 3e touche pas faite) sont gardés, même anciens
    (exemple : NOG, bas du 09/04/25, BOS le 10/06/25 au-dessus du sommet du 26/03/25 à 27,80).
  - Colonnes `bos_haussier_le` et `bos_baissier_le` de `ranges.csv`. La note sur 5 reste.
- **Euro Stoxx 50 ajouté, par ses cotations de New York** (liste `scanner/donnees/euro_stoxx_50_us.csv`,
  composition de septembre 2026, à revoir chaque septembre) : les 13 sociétés aussi cotées au NYSE ou au
  Nasdaq (ASML, SAP, TotalEnergies, Sanofi, Santander, BBVA, ING, Ferrari, Eni, Nokia, AB InBev, Argenx,
  Deutsche Bank). Cours Alpaca en dollars, traités comme les actions US (accumulations seulement) ; le
  graphique en euros peut un peu différer (change). Les 37 autres n'ont pas de source gratuite fiable
  (Stooq demande une clé qu'on n'a pas pu obtenir).

## Changement du 11/12/2026

- **Notification plus courte** : une puce par entreprise, avec seulement le bas et le haut du range (dates) et
  la note, « distribution » ajouté quand c'en est une (cryptos), 🆕 pour les nouveaux.
- **Couleur des bougies du Zig Zag** : verte ou rouge selon la clôture de la veille (règle du fondateur), pas
  selon l'ouverture. Une bougie rouge peut donc clôturer en haut de son corps (ETN le 25/11/2026 : ouverture
  en gap à 305,61, clôture à 317,81, −0,46 % sur la veille) : pour la mort d'un range, seule la clôture compte.

## Changement du 17/12/2026 : méthode sans BOS

La notification ne contient plus que les modèles de cette méthode (`scanner/methode_simple.py`). Les
ranges des anciennes règles restent dans le rapport et dans `ranges.csv`.

1. **Baisse (ou hausse) de plus de 10 %** depuis le point le plus haut (ou le plus bas), pas forcément en un
   seul trait du Zig Zag : depuis l'extrême opposé atteint depuis la dernière fois que le prix était à ce
   niveau (250 bougies D au plus).
2. **Range** : du premier creux le plus bas de la baisse, là où le prix rebondit (même sans BOS), jusqu'au
   sommet de ce rebond (point suivant du Zig Zag D). Pour une hausse : du sommet le plus haut au creux du
   repli.
3. **Retour au 0,5** obligatoire sur le repli qui suit le rebond. Si le prix repart au-delà du rebond sans
   être revenu au 0,5, il n'y a pas de range.
4. **Vue** : on part du D et on monte (2D, 3D, 5D, W, M) tant que le premier range reste visible sur le Zig
   Zag de la vue (le bas, le sommet du rebond juste après, puis un nouveau creux : 2 bougies de suite dans
   un sens, 2 dans l'autre, puis encore 2 dans le premier sens). À la première vue où il disparaît, on reste
   sur celle d'en dessous, même s'il réapparaît plus haut. Exemple : UI, bas du 09/06/26 (539,97), rebond du
   15/06/26 (608,11), après −51 % depuis le 21/04/26 : perdu en 2D, la vue est D.
   - Bougies 2D, 3D, 5D : séances de suite comptées depuis la 1re séance de l'historique (actions), jours
     calendaires depuis le 01/01/1970 (cryptos). Le découpage de TradingView peut être décalé d'un jour.
5. **Suite du range** sur cette vue : règles habituelles (touches avec retour au 0,5, 2e touche égale ou
   au-delà de la 1re, décalage à la 2e touche, 3e touche = modèle complet de ce côté, l'autre côté reste
   suivi).
6. **Mort du range** (toutes les règles) : quand le **corps** d'une bougie (ouverture ou clôture) sort de la
   déviation (-0,3 / 1,3). Une mèche au-delà ne tue pas le range (AOS en W, semaine du 21/07/25 : mèche à
   74,81 au-dessus de la déviation 72,19, corps dedans). DE en D le 25/11/26 : ouverture à 588, sous la
   déviation 603,14 : range mort, même si la clôture (641,02) revient dans le range.
7. **Notification** : « Baisse/hausse de 10 % », une puce par modèle, avec la vue quand ce n'est pas le D
   (« · vue W »), le bas et le haut du range, la note. Actions : accumulations seulement ; cryptos : les deux.
   État : `liste_methode` dans `etat_ranges.json` (pour les 🆕).

### Ajout du 17/12/2026 : recherche sur chaque vue, de D à W

8. **Recherche** : les ranges se cherchent sur le Zig Zag de chaque vue, **D, 2D, 3D, 5D et W**, pas
   seulement en D (même recul dans le temps, ~2 ans). Ensuite, on monte de vue à partir de celle où le
   range a été trouvé (point 4). Exemple : IREN, hausse du 29/07/26 (28,93) au 12/08/26 (49,19), après une
   baisse de −34 % : en D, un petit rebond (04/08/26, 42,24) coupe la hausse et le range n'existe pas ; en
   2D, ce rebond disparaît et le range 28,93 → 49,19 apparaît.
9. **Un seul range par point de départ** : un bas (ou un haut) déjà pris par un range sur une vue plus petite
   ne refait pas un range sur une vue plus haute avec un rebond plus grand (règle de l'UI : le range de ce
   bas a disparu sur cette vue, on reste sur celle d'en dessous). Les vues se lisent dans l'ordre D, 2D, 3D,
   5D, W.

### Essais sur l'historique du 17/12/2026 (`scanner/comparer_vues.py`)

535 actifs (S&P 500 et Euro Stoxx depuis 2016, 20 cryptos depuis 2021). Pour chaque 3e touche à l'heure :
le prix va-t-il à l'autre côté du range avant que le range meure de ce côté ? Gain en R : entrée au côté
touché, arrêt à la déviation (0,3), objectif l'autre côté (+3,33 R). Sans frais, sans zone ni liquidité.

10. **Vue des touches : on garde la vue la plus haute** où le range reste visible (règle du point 4). Compter
    les touches sur la vue où le range est trouvé donne moins : +0,23 R par trade au lieu de +0,34 R
    (+0,16 R au lieu de +0,39 R sur les ranges où les deux vues diffèrent). IREN (short du 22/09/26, vu en 2D
    mais pas en 3D) est une exception.
11. **Retour au 0,5 par la mèche** (cas PEPE, `modeles_range.RETOUR_PAR_MECHE`, activé) : après la 2e touche,
    le retour au 0,5 compte dès qu'une mèche l'atteint, même si le Zig Zag n'y dessine pas de point.
    - Quand la 2e touche sort en déviation puis revient dans le range, le 0,5 se mesure tout de suite sur le
      range décalé jusqu'à l'extrême de la mèche, sans attendre que le Zig Zag valide le point (le décalage
      officiel, lui, attend toujours cette validation).
    - Dans la bougie même de la touche, l'unité plus petite (D, puis 4h) dit si la mèche vient après le
      sommet (ou le creux) ; sans cours plus fins, elle ne compte pas.
    - Exemple : PEPE, 2e touche le 29/10/26 (0,00000568), mèche du 30/10 à 0,00000431 sous le 0,5
      (0,00000444) ; le Zig Zag D ne la dessine pas (il cherche le creux à partir des bougies rouges du 01 et
      du 02/11). 3e touche le 10/11.
    - Essai : 13 540 3e touches à l'heure au lieu de 10 920, +0,37 R par trade au lieu de +0,34 R.
12. **Règle du temps confirmée** : 3e touche à l'heure +0,34 R, trop tard +0,24 R. **Actions : achats
    seulement, confirmé** : côté bas +0,72 R, côté haut +0,06 R.

### Ajout du 17/12/2026 : même creux, autre sommet

13. **Un range par creux ET par sommet** : deux ranges qui partent du même creux (ou du même sommet) mais
    vont à un rebond différent s'affichent tous les deux, chacun sur sa vue. Avant, seul celui de la plus
    petite vue était gardé.
    - Exemple : ANET, creux 135,13 (11/05/26). En D, range jusqu'à 177,48, mort le 05/08/26. En 5D, range
      jusqu'à 217,41, encore vivant : il n'était pas affiché.
    - Deux rebonds à moins de 2 % de la hauteur du range l'un de l'autre comptent comme le même sommet
      (`methode_simple.MEME_SOMMET`) : un seul range.
    - Le même range retrouvé sur une vue plus haute (même creux, même sommet) reste affiché une seule fois.
    - Essai local sur 28 actions : 36 modèles au lieu de 23.
    - Deux ranges partis de points différents qui finissent avec le même haut et le même bas (après
      décalage) s'affichent tous les deux (choix du 17/12/2026 ; EXC, ECHO, MPWR, PANW).

### Ajout du 17/12/2026 : zone et liquidité dans le quart du range

14. **La zone (ou la liquidité) qui compte pour la 3e touche est dans le quart du range côté touche** :
    entre le bas et 0,25 du bas (la moitié de la moitié basse), ou entre le haut et 0,25 du haut.
    Une zone qui dépasse ce quart ne compte pas ; la 3e touche doit alors aller jusqu'au bas (ou au haut),
    ou à une liquidité dans le quart (`modeles_range.QUART_SEUIL`). Avant : la zone devait seulement rester
    du bon côté du 0,5 ; la liquidité était déjà limitée au quart.
    - Exemple : ECHO 3D, range 79,60 – 100,90, quart du bas à 84,93. La zone de demande 79,60 – 86,58
      dépasse le quart : la cible de la 3e touche devient le bas (79,60), la note passe de 4/5 à 2/5.

### Correction du 17/12/2026 : cours comme sur TradingView

15. **Cours des actions ajustés des divisions et des dividendes, pas des scissions**
    (`scanner_ranges.AJUSTEMENT = "split,dividend"`), comme le graphique TradingView de l'utilisateur.
    - Avant (« all »), la scission de SKYD du 14/10/26 multipliait tous ses cours d'avant par 0,76 : le bas
      du 07/10/26 tombait à 6,60 au lieu de 8,65, et la notification montrait un faux range « bas 07/10/26 →
      haut 14/10/26 ».
    - Sans les dividendes, JNJ était décalé de 0,5 % : bas du 13/10/26 à 245,17 au lieu de 243,95.
    - Vérification : workflow « Ranges — vérifier des cours » (`scanner/verifier_cours.py`).
16. **Une touche se date au point du Zig Zag « 2 bougies »** qui termine sa jambe (le plus haut ou le plus
    bas jusqu'au retour au 0,5), pas à la 1re bougie qui atteint le niveau. JNJ 3D : la 3e touche du haut
    est le 16/11/26 ; le 29/10 n'est qu'une bougie qui touche, sans point du Zig Zag. La règle du temps
    (3e touche à l'heure) se mesure entre ces points.

### Changement du 17/12/2026 : bonus de rendement dans la note

17. **La note reste celle du 01/12/2026** : chance d'aller chercher la 3e touche dans le temps qui reste
    (écart 1re → 2e touche), selon la distance en % et la volatilité de l'actif, sur 5 ; un point de moins
    quand la 3e touche ne peut plus arriver dans le 1/3 (espace temps 2/3 - 1/3).
    - **+0,5 point si le range fait au moins 30 %** d'une extrémité à l'autre, quel que soit l'actif
      (`scanner_ranges.GAIN_INTERESSANT`). La note va donc jusqu'à 5,5.
    - Une note calée sur l'historique (4,5 points pour la chance d'aller au bout) a été essayée le même
      jour puis abandonnée : on garde le calcul d'avant.

### Ajouts du 18/12/2026 : 3e touche faite, notification à partir de 3/5

18. **Un modèle dont la 3e touche est faite reste affiché tant que le prix n'est pas reparti au-delà du
    0,25** de son côté (la moitié de la moitié du range : bas + 25 % de la hauteur pour une accumulation,
    haut − 25 % pour une distribution ; mèches, `scanner_ranges.repasse_le_quart`). La 3e touche doit être
    arrivée à l'heure (avant la fin de l'écart 1re → 2e touche).
    - Sa note est **5/5** (la cible est atteinte), 4/5 si la touche est arrivée après le 1/3 du temps,
      + 0,5 si le range fait au moins 30 %. La ligne indique « 3e touche faite le … ».
    - Avant : le modèle sortait de la liste dès la 3e touche, donc le 5/5 n'arrivait presque jamais
      (0,7 % des cas dans l'essai sur l'historique).
19. **La notification ne garde que les modèles notés au moins 3/5** (`NOTE_MIN_NOTIF`). Les autres ne sont
    envoyés que le jour où leur note change (« note 2/5 (hier 1/5) ») ; les notes de la veille sont gardées
    dans l'état (`notes_methode`). Tous restent dans le rapport.
20. **La notification est découpée en plusieurs messages** quand tout ne tient pas dans un seul (limite de
    ntfy : environ 3 700 octets par message), pour recevoir tous les modèles à 3/5 ou plus
    (`scanner_ranges.messages_methode`). Meilleures notes d'abord ; titres « (1/4) », « (2/4) »… ; légende et
    lien du rapport à la fin du 1er. Les messages sont envoyés à l'envers pour que le 1er soit en haut du
    téléphone. Exemple du 18/12/2026 : 115 modèles en 4 messages.
21. **Notification à partir de 4/5** (18/12/2026, au lieu de 3/5) : `NOTE_MIN_NOTIF = 4`. Les modèles sous
    4/5 ne sont envoyés que le jour où leur note change ; tous restent dans le rapport. Sur l'historique, les
    modèles à 4/5 ou plus vont au bout 35 % du temps, contre 22 % à 3/5. Le 18/12/2026 : 83 modèles au lieu
    de 115.

### Correction du 18/12/2026 : bougies 2D, 3D, 5D comme TradingView ; date de la 3e touche

22. **Les bougies de 2, 3 et 5 jours partent de la 1re séance de chaque année** (1er janvier pour les
    cryptos) et sont coupées au 31 décembre, comme TradingView (article « How bars are built »). Avant,
    elles étaient comptées depuis le début de l'historique téléchargé : décalées d'un ou deux jours, avec
    un Zig Zag parfois différent. Exemple AXON 3D : le haut est dans la bougie du 01/08/25 (avant : 04/08/25).
    La date affichée est celle du début de la bougie, comme sur le graphique.
23. **« 3e touche faite le … » donne le point du Zig Zag** (le plus bas de la jambe jusqu'au retour au 0,5),
    comme la règle 16, et c'est lui qui compte pour l'heure et la note. AXON 3D : 19/11/26 (avant : 25/09/26,
    la 1re bougie entrée dans la zone).
24. **3e point plus bas que le 2e : pas affiché si le cours est à plus de 15 % au-dessus de ce 3e point**
    (`scanner_ranges.SL_MAX`, 18/12/2026). Le stop se place sous le 3e point : au-delà de 15 %, il serait
    trop loin pour entrer. Pour une distribution (cryptos) : 3e point plus haut que le 2e et cours à plus
    de 15 % en dessous. Si le 3e point est plus haut que le 2e (plus bas pour une distribution), la règle ne
    s'applique pas. Exemple : AXON 3D, 2e point 339,01, 3e point 289,69, cours 391,94 (+35 %) : caché.
    Le rapport garde l'information (`bas_sl_trop_loin`).
25. **Cours actuel = dernière clôture D**, même pour une vue plus haute (18/12/2026). Avant, en W (ou 2D,
    3D, 5D), le scanner prenait la clôture de la dernière bougie terminée de la vue : jusqu'à une semaine
    de retard. Le retour au-delà du 0,25 après la 3e touche se vérifie aussi sur les bougies D récentes.
    Exemple BE W : 3e touche le 11/12/26 sur la liquidité à 173,10 (1h), 0,25 à 178,25. La semaine
    terminée clôturait à 175,94 (note 5,5/5), mais le 16/12 le cours était à 192,02 : modèle terminé.

### Règle du 18/12/2026 : BOS après la prise de liquidité

26. **BOS de la 3e touche** (`modeles_range.niveau_bos`). Entre la 2e touche et la prise de liquidité (1re
    bougie qui atteint la cible de la 3e touche), le BOS est le **dernier creux** du Zig Zag avant la prise
    (dernier sommet pour une distribution), après le point le plus haut de cette jambe. **Remplacé le 19/12/2026
    (règle 29)** : c'est maintenant le sommet le plus bas après le sommet le plus haut. Comme pour la
    liquidité : rien dans la vue, on descend (W, D, 4h, 1h, 30 min, 15 min, 5 min). Il n'est pas limité au 0,25.
    - **Cassé dès qu'une mèche le dépasse** après la prise (pour la bougie de la prise : sa clôture). La
      cassure fixe le 3e point (le plus bas entre la touche et la cassure).
    - **Avant la cassure** : le modèle reste affiché (« BOS 182,10 »), sauf règle 24.
    - **Après la cassure** (« BOS cassé le 14/12 »), ou si aucun BOS n'est trouvé : caché si le cours est à
      plus de 15 % au-dessus du **point du stop** = le 2e point, ou le 3e s'il est plus bas (en dessous du
      plus haut des deux pour une distribution).
    - **Le 0,25 ne sert plus qu'à la liquidité** : la règle 18 (modèle retiré quand le prix repasse le
      0,25) est supprimée.
    Exemple BE W : 2e touche 136,88 (25/11), prise de la liquidité 173,10 le 11/12 (plus bas 170,91). En W et
    en D, pas de creux entre les deux ; en 4h, dernier creux 182,10 (08/12) = BOS. Mèche au-dessus le 14/12
    (186,50) : BOS cassé. Stop sous le 2e point (136,88) : au-delà de 157,41 il est trop loin ; cours 192,02 :
    caché.
27. **Le BOS suit le nouveau plus bas (19/12/2026).** Si la liquidité est prise et que le prix va chercher
    plus bas (la zone de demande) sans casser le BOS, le BOS est recalculé jusqu'à ce nouveau plus bas (règle 29),
    s'il est plus proche (jusqu'au nouveau plus haut pour une distribution). D'abord dans
    l'unité où le BOS a été trouvé, puis sur les bougies D.
28. **Essai du 19/12/2026 : deux notifications à comparer** (remplacé le soir même par la règle 34), modèles à 4/5 ou plus seulement.
    - **Version A, 3 étapes.** 👀 en approche : 3e touche pas encore faite. 🎯 zone touchée : la zone
      (liquidité, zone de demande ou bas du range) est touchée et le BOS n'est pas encore cassé ; il doit
      casser avant la fin du temps (2e touche + écart entre la 1re et la 2e touche), sinon le modèle est
      retiré. ✅ BOS cassé = 3e touche validée : annoncé une seule fois (cassure de moins de 3 jours), puis
      retiré.
    - **Version B, prévenir avant la zone.** Seulement les modèles qui attendent leur 3e touche et dont le
      cours est à moins de 5 % de la cible (la 1re zone que le prix rencontre : la liquidité, sinon la zone
      de demande, sinon le bas du range). Une fois la zone touchée, le modèle n'est plus envoyé.
29. **BOS qui déclenche l'achat (19/12/2026)** (`modeles_range.bos_dans_la_jambe`, `chercher_bos`). Entre la 2e
    touche et le 3e point, on prend le **sommet le plus haut** du Zig Zag ; puis, entre ce sommet et le 3e point,
    le **sommet le plus bas, sous le 0,25 du range** : c'est le BOS (avant : le dernier creux). Distribution : le
    creux le plus bas, puis le creux le plus haut après lui, au-dessus du 0,25 côté haut.
    - Pas de tel sommet dans la vue : on descend d'unité de temps, **W, D, 4h, 3h, 2h, 1h, 30 min, 15 min,
      5 min** (le 3h et le 2h seulement pour le BOS ; la liquidité et la zone gardent W, D, 4h, 1h…).
    - 3e point = la prise de liquidité. S'il n'y a de BOS dans aucune unité à ce moment-là : le plus bas de la
      bougie de la 3e touche.
    - Si le prix va plus bas sans casser le BOS, ce nouveau plus bas devient le 3e point et le BOS est recherché
      à nouveau dans toute la cascade ; on le garde s'il est plus proche.
    - Cassé dès qu'une mèche le dépasse, comme avant.
    Exemple DHI (range W 129,96 → 169,70, 0,25 à 139,90) : 2e touche 129,95 (14/10), sommet le plus haut 161,10
    (05/11). À la prise de liquidité (15/12) : rien sous 139,90 en W, D, 4h, 3h ni 2h ; en 1h, 137,34. Nouveau
    plus bas le 17/12 (128,79) : en 2h, sommet 133,76 (16/12) = BOS (avant : creux 140,50 du 19/11).
30. **Vue M : modèle retiré (19/12/2026).** Si le range est encore visible en vue M (la vue la plus haute où son
    trait du Zig Zag existe est le mensuel), il est trop long : il n'est ni dans les notifications ni dans la
    liste des modèles du rapport (il reste dans ranges.csv). Exemple : SYK (vue M) n'est plus envoyé.
31. **Zone de demande (ou d'offre) à partir de la vue du range, sous le 0,25 (19/12/2026)**
    (`modeles_range.zone_offre_demande`). On part de la vue du range (W pour un range W ; D pour 2D, 3D, 5D) :
    bougie 1 = la plus basse de la touche, FVG avec la bougie 3, zone = toute la bougie 1. La zone doit être
    **sous le 0,25 du range** (au-dessus du 0,25 côté haut pour une offre) ; sinon, ou sans FVG, on descend
    d'unité de temps (W, D, 4h, 1h…). Avant : en W, la bougie 3 n'était pas chargée, on partait donc du D ; et
    une zone qui dépassait le 0,25 était simplement ignorée, sans descendre.
    Exemple PHM W (0,25 à 115,05) : FVG en W, zone 106,91 – 115,10, qui dépasse le 0,25 de 5 centimes ; en D,
    zone 106,91 – 109,74 (14/10) : c'est elle qui compte.
32. **Zone et liquidité de la 2e touche (19/12/2026)** (`modeles_range._vie`). La 3e touche vise la zone et la
    liquidité de la **2e touche**, plus celles de la 1re. Au retour au 0,5 qui suit la 2e touche, elles sont
    recalculées : bougie 1 = la plus basse (ou la plus haute) de la 2e touche, jusqu'à ce retour ; liquidité =
    1er creux (ou sommet) intermédiaire de la jambe 2e touche → retour au 0,5. Mêmes règles qu'avant (FVG,
    cascade, sous le 0,25). Avant : seulement si la 2e touche décalait le bas (ou le haut) du range.
    Exemple ARES 3D (range 121,00 – 140,34, 0,25 à 125,84) : 2e touche le 16/12 (119,34). Zone de la 1re touche
    121,00 – 123,97 (20/11), traversée par la 2e ; zone de la 2e : 119,34 – 122,43 (D, 16/12, FVG avec le
    18/12) ; liquidité : 125,30 (1h, 17/12). Cible de la 3e touche : 125,30 (avant : 123,97).
33. **Vue 45 min dans la recherche du BOS (19/12/2026)** (`modeles_range.CASCADES_BOS`). Ordre : W, D, 4h, 3h,
    2h, 1h, **45 min**, 30 min, 15 min, 5 min. Bougies 45 min comme TradingView : depuis 9 h 30 pour les actions
    (la dernière, 15 h 30 → 16 h, ne dure que 30 min) ; depuis 0 h UTC pour les cryptos (faites à partir du
    15 min de Binance, qui n'a pas de 45 min).
    Exemple APO 5D (0,25 à 117,80) : rien sous le 0,25 en D, 4h, 3h, 2h ni 1h ; en 45 min, BOS 107,86 (15/12),
    cassé le 17/12 (avant : 108,29 en 30 min, cassé le même jour).
34. **Notification de la nuit : 🎯 à R:R 3 ou plus, et 👀 (19/12/2026, soir)** (`version_a`, `rr_du_modele`).
    Modèles à 4/5 ou plus seulement.
    - 🎯 **zone touchée, BOS pas encore cassé** : envoyé seulement si le **R:R est d'au moins 3**. R:R = gain /
      risque, avec entrée au BOS, stop au point du stop (2e point, ou 3e s'il est plus bas), objectif l'autre côté
      du range (le haut pour une accumulation). Sans BOS trouvé, pas de R:R : pas envoyé.
    - 👀 **zone bientôt touchée** (3e touche pas encore faite) : envoyé (pas encore de BOS, donc pas de R:R).
    - ✅ BOS cassé et version B : plus envoyés.
    Backtest du 19/12/2026 (117 actifs au hasard sur 535, 2 ans, 244 trades, `backtest_rr.py`) : R:R ≥ 3 : 47 %
    de réussite, +1,13 R par trade ; R:R ≥ 2 : 43 %, +0,79 R ; entre 2 et 3 seulement : 34 %, +0,13 R. Stop :
    sous le plus bas des 2e et 3e points (sous le 2e point seul, ou sous le 3e seul, c'est moins bon).
35. **Stop sous le 3e point, limite de 15 % mesurée au BOS, 3e point suivi chaque jour (21 et 22/12/2026)**
    (`point_du_stop`, `sl_trop_loin`, `point3_a_jour`). Remplace la règle 24 et le « point du stop » des règles
    26 et 34.
    - Le stop se place sous le **3e point**, même s'il est plus haut que le 2e (21/12/2026).
    - Modèle caché si le **BOS** (le prix d'entrée) ou le cours est à plus de 15 % au-dessus du stop. Avant : le
      cours seulement, alors que le backtest mesurait déjà au BOS. Exemple LINK 3D : cours 7,70, stop 6,71
      (14,7 %), mais BOS 9,72 (45 %) : caché.
    - Si le prix va plus bas pendant la bougie en cours de la vue (W, 5D, 3D, 2D), avant la cassure du BOS et le
      retour au 0,5, ce plus bas devient le 3e point le jour même. Exemple DHI W : 127,78 le 21/12 (avant :
      128,79 jusqu'à la fin de la semaine), R:R 6,5 au lieu de 8.
36. **🎯 : gain visé d'au plus 50 % (22/12/2026)** (`GAIN_MAX`, `version_a`). Mesuré du BOS à l'objectif (l'autre
    côté du range). Au-dessus, le modèle n'est pas envoyé ; si un autre range de l'actif a la même 3e touche et
    vise moins de 50 %, c'est lui qui est envoyé. Les 👀 ne sont pas concernés (pas encore de BOS).
    Backtest (536 actifs, 2 ans, R:R ≥ 3) : aucun trade gagné au-dessus de 50 % (1 trade ; 4 dans le backtest
    d'avant), gain total inchangé (+2 251 $ contre +2 212 $). Exemple LINK 3D : 9,72 → 23,73 (+144 %) : pas envoyé.
37. **Notification : une fiche par action (22/12/2026)** (`fiche`, `gras`). Le nom en gras, l'entreprise et la note
    sur une ligne ; la vue, le range, la 3e touche, le BOS et le R:R sur la suivante ; une ligne vide entre les
    fiches. Une fiche n'est jamais coupée entre deux messages. Le gras est fait de lettres Unicode, lisibles sur
    tous les téléphones (un nom copié-collé depuis la notification peut donc ne pas être trouvé ailleurs).
38. **Vues 4h et 8h ajoutées (29/12/2026)** (`methode_simple.VUES_FINES`, `scanner_ranges.caler_sur_le_jour`). Les
    ranges se cherchent toujours en D, 2D, 3D, 5D et W ; ensuite aussi en 4h, et en 8h pour les cryptos. Un range
    trouvé en 4h monte de vue comme les autres (4h → 8h → D → 2D…) tant qu'il reste visible. Les ranges trouvés à
    partir du D ne changent pas.
    - 8h : cryptos seulement. Une séance de bourse dure 6 h 30 : en 8h, une action a une bougie par jour, comme en D.
    - Historique : 200 jours pour les actions, 1 an pour les cryptos.
    - Actions : le plus haut et le plus bas des bougies 4h d'une séance sont ceux de la bougie D (sinon un écart d'un
      centime compterait deux fois le même range).
    - Pas encore testé sur l'historique (le 4h avait été retiré le 02/12/2026).
39. **Zone et liquidité au point le plus bas, zone cherchée depuis la vue du range (30/12/2026)**
    (`modeles_range.PLUS_BAS_2E_TOUCHE`, `ZONE_DEPUIS_LA_VUE`). Complète les règles 31 et 32.
    - **Point le plus bas** : si le prix fait un plus bas avant le retour au 0,5, même sans point du Zig Zag, c'est
      ce point qui donne la zone de demande et la liquidité (le plus haut pour une distribution). La liquidité est
      le 1er creux du Zig Zag entre ce point et le retour au 0,5. Avant : le point du Zig Zag qui avait décalé le
      range. Le bas (ou le haut) du range ne change pas.
    - **Zone depuis la vue du range** : W, 5D, 3D, 2D, D, 4h… Avant : à partir du D pour un range 2D, 3D ou 5D.
      Bougie de n jours : celle qui contient le point le plus bas. La liquidité se cherche toujours à partir du D.
    - Exemple KEYS 3D : zone 255,24 – 279,06 (2D, bougie des 25 et 27/11, FVG avec celle du 02/12) et liquidité
      279,58 (D, 07/12). Avant : zone 257,93 – 260,81 (5m, 05/11) et liquidité 255,24.
    - Backtest sur 10 ans (536 actifs, R:R ≥ 3, gain visé ≤ 50 %, stop au 3e point, 1 % de risque sur 2 000 €) :
      32,3 % de réussite et +8,62 € par trade sur 2 424 trades, contre 32,4 % et +8,71 € sur 2 335 : pareil. S&P
      SmallCap 600 : +5,91 € contre +5,64 €, pareil aussi.
40. **Liquidité de la 3e touche limitée au 0,25 (01/01/2027)** (`modeles_range.LIMITE_LIQUIDITE`). Le creux (ou le
    sommet) doit être dans le quart du range côté touche, comme la zone ; plus loin, on descend d'unité de temps. S'il
    n'y a rien, la 3e touche vise la zone, sinon le bas (ou le haut) du range. Avant (du 21/12 au 31/12/2026) : jusqu'au
    0,5, avec un point de note en moins au-delà du 0,25.
    - Le **BOS** n'est pas concerné : il peut toujours aller jusqu'au 0,5 (`LIMITE_BOS`).
    - Backtest sur 10 ans (note ≥ 4, R:R ≥ 3, gain visé ≤ 50 %, stop au 3e point, 1 % de risque sur 2 000 €) : 34,2 %
      de réussite et +11,39 € par trade sur 1 897 trades, contre 33,1 % et +9,94 € sur 2 082. S&P SmallCap 600 : 30,9 %
      et +5,66 € contre 29,9 % et +4,98 €.
41. **Case « BOS touché hier » (01/01/2027)** (`bos_touches`, `suite_du_bos`, `fiche_bos_touche`). Entre 🎯 et 👀 : les
    trades dont une mèche a touché le BOS pendant une séance terminée depuis la notification d'avant (une seule fois : le
    samedi pour le vendredi).
    - Les 🎯 de la veille (gardés dans `etat_ranges.json`, « cibles »), même si le prix a refait un plus bas ensuite. Exemple
      Q : BOS 109,74 touché le 24/12 à 15h30, puis 107,11 le même jour.
    - Les modèles cassés qui n'étaient pas dans 🎯 la veille (3e touche et BOS le même jour), avec les mêmes filtres (note
      ≥ 4, R:R ≥ 3, gain visé ≤ 50 %) : « pas dans 🎯 hier ».
    - Ensuite, d'après le 5 min : stop touché, objectif atteint, ou gain depuis le BOS au dernier cours.
