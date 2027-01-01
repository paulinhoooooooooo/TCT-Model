# -*- coding: utf-8 -*-
"""
modeles_range.py — Ranges, touches et modèles d'accumulation / distribution
===========================================================================

Règles du fondateur (voir docs/REGLES.md) :

Gros mouvement
  * Hausse ou baisse, en une ou plusieurs vagues, qui se termine sur un point du Zig Zag : on la mesure
    depuis l'extrême opposé atteint depuis la dernière fois que le prix était à ce niveau (ex. LMT en D :
    haut du 02/03/2026 à 683,27 -> bas du 06/05/2026 à 494,00). Elle est « grosse » à partir de 3 fois
    un mouvement habituel de l'actif (taille médiane de ses 20 derniers mouvements de Zig Zag).

Range
  * Deux ranges sont suivis séparément pour chaque gros mouvement : celui « après » le mouvement
    (ci-dessous) et celui de sa « dernière jambe » (du dernier creux du Zig Zag au sommet qui termine le
    mouvement, ou l'inverse), validé lui aussi au retour au 0,5.
  * Seul le PREMIER range après un gros mouvement est suivi. Après un range cassé (clôture au-delà de
    -0,3 ou 1,3), le mouvement suivant n'est mesuré qu'à partir de la cassure : dans une tendance, il faut
    un nouveau gros mouvement pour former le range suivant. Un range terminé par ses 3 touches ne coupe
    pas la mesure. Il part du point où le gros mouvement se
    termine (1 après une baisse, 0 après une hausse) et va jusqu'à l'extrême de la première réaction.
    Niveaux du retracement de Fibonacci : 0 = haut, 1 = bas, 0,5 = milieu, extensions -0,3 et 1,3.
  * Le range de départ doit faire au moins 10 % de rendement entre son bas et son haut (haut / bas - 1).
    Plus petit, il n'est pas validé ; il le deviendra si la réaction s'agrandit assez.
  * Le range n'est validé que si le prix revient au 0,5 après l'extrême de la réaction. Pendant le
    repli, un petit creux (ou sommet) intermédiaire ne change rien ; si la réaction repart plus loin
    que son extrême, le range s'agrandit (il garde son point de départ).
  * Une fois validé, le range est gardé jusqu'à sa mort : les petits mouvements intérieurs ne créent
    pas de nouveau range. Après sa mort, on attend le gros mouvement suivant.
  * Zone de déviation : entre 0 et -0,3 (au-dessus du haut) et entre 1 et 1,3 (sous le bas). Une
    bougie qui ouvre ou clôture au-delà de -0,3 ou de 1,3 tue le range (17/12/2026 ; avant : la clôture
    seulement) ; une mèche au-delà ne le tue pas. Tant que le prix est en déviation, le range ne bouge
    pas ; quand une bougie clôture de nouveau dans le range, le haut (ou le bas) est étendu au point
    extrême atteint pendant la déviation et tous les niveaux sont recalculés.

Touches
  * Le haut et le bas qui forment le range sont la 1re touche de chaque côté ; les deux côtés sont
    suivis en parallèle (haut = distribution, bas = accumulation).
  * Après un retour au milieu, une nouvelle touche a lieu quand le prix atteint (mèche ou clôture)
    la zone d'offre (ou de demande), le niveau de liquidité, ou le haut (ou le bas) du range.
  * ALERTE : 2e touche puis retour au milieu. Sans retour au milieu, pas d'alerte.
  * 3e touche : le modèle de ce côté est complet (plus de touche comptée de ce côté) ; le range continue pour
    l'autre côté. Il s'arrête quand les deux côtés sont complets, ou sur une clôture au-delà de -0,3 / 1,3.

Zone d'offre / de demande (cherchée de l'unité de temps du range vers le 5 min)
  * Distribution : la bougie verte avant la baisse, au sommet, avec une mèche haute d'au moins 40 % de
    la bougie ; zone = du haut de la mèche à la clôture. Accumulation : la bougie rouge avant la
    hausse, au creux, avec une mèche basse d'au moins 40 % ; zone = du bas de la mèche à la clôture.

Zone et liquidité suivent le range
  * Elles appartiennent à l'extrême du range : en haut pour une distribution, en bas pour une
    accumulation. Quand le haut (ou le bas) se décale, elles sont recalculées sur le nouveau point, au
    retour au milieu qui suit (la jambe de la liquidité va du nouveau point à ce retour).

Niveau de liquidité (même cascade d'unités de temps)
  * Sur la jambe du Zig Zag entre la touche et le retour au milieu : le premier sommet intermédiaire
    (distribution), qui doit se trouver entre 0 et 0,25 ; ou le premier creux intermédiaire
    (accumulation), entre 0,75 et 1 (0,5 du 21/12/2026 au 01/01/2027 : LIMITE_LIQUIDITE). Jambe droite ou
    point trop éloigné : unité de temps inférieure.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np
import pandas as pd

from zigzag import Pivot, zigzag

EXTENSION = 0.3          # niveaux -0,3 et 1,3
# Retour au 0,5 par la mèche (essai du 17/12/2026, cas PEPE) : après la 2e touche, le retour au 0,5 compte dès
# qu'une mèche l'atteint, même si le Zig Zag ne le dessine pas ; mesuré par rapport au range décalé, dès la
# bougie du nouvel extrême ; dans la bougie de la touche elle-même, l'unité plus petite dit si la mèche vient
# après le sommet (ou le creux). Activé le 17/12/2026 après l'essai sur l'historique (comparer_vues.py
# --essai retour, 535 actifs) : 13 540 3e touches à l'heure au lieu de 10 920, gain moyen +0,37 R au lieu
# de +0,34 R (objectif : l'autre côté du range).
RETOUR_PAR_MECHE = True
# Règle des 2 bougies (essai du 20/12/2026, backtest seulement : le scanner ne l'utilise pas) : le modèle doit être
# tracé par le Zig Zag « 2 bougies ». DEUX_BOUGIES_RETOUR : après la 2e touche, le retour au 0,5 ne compte qu'une
# fois le point de la 2e touche validé par le Zig Zag (2 bougies de hausse de suite pour une accumulation), et si la
# jambe qui en part atteint le 0,5. DEUX_BOUGIES_TOUCHE3 : la 3e touche ne compte que si la jambe qui descend dans
# la zone est validée par le Zig Zag (son sommet suivi de 2 bougies de baisse de suite) : une seule bougie qui
# plonge dans la zone ne suffit pas. Les deux peuvent être essayées séparément ou ensemble (21/12/2026) ;
# regle_par_fil() les change pour un seul fil (plusieurs essais en parallèle dans le backtest).
DEUX_BOUGIES_RETOUR = False
DEUX_BOUGIES_TOUCHE3 = False
# Zone et liquidité de la 3e touche (cas KEYS 3D ; activé le 30/12/2026 après le backtest sur 10 ans : gains inchangés) :
# PLUS_BAS_2E_TOUCHE : la zone et la liquidité de la 3e touche partent du point le plus bas (haut pour une distribution)
#   entre la 2e touche et le retour au 0,5, même sans point du Zig Zag. Avant : le point du Zig Zag qui a décalé le
#   range, même si le prix est descendu plus bas ensuite (KEYS : 257,93 le 05/11 au lieu de 255,24 le 25/11).
# ZONE_DEPUIS_LA_VUE : la zone est cherchée à partir de la vue du range, puis en descendant vue par vue (3D, 2D, D,
#   4h…). Avant : à partir du D pour un range 2D, 3D ou 5D, et W puis D pour un range W.
# LIQUIDITE_DEPUIS_LA_VUE : pareil pour la liquidité (essayé, pas retenu : elle se cherche toujours à partir du D).
PLUS_BAS_2E_TOUCHE = True
ZONE_DEPUIS_LA_VUE = True
LIQUIDITE_DEPUIS_LA_VUE = False
# NIVEAUX_RANGE_DEVIE (essai du 30/12/2026, cas WYNN ; pas activé) : la 2e touche est passée sous le bas (au-dessus du
#   haut) et le prix est revenu au 0,5 mesuré depuis ce nouvel extrême. La jambe de la liquidité s'arrête à CE retour au
#   0,5, et les limites 0,25 et 0,5 se mesurent sur ce range. Avant, tant que l'extrême n'était pas validé par le Zig Zag,
#   la jambe allait jusqu'au 0,5 de l'ancien range, plus loin : un creux fait après le retour au 0,5 comptait.
NIVEAUX_RANGE_DEVIE = False
_REGLE_FIL = threading.local()


def regle_par_fil(retour: Optional[bool] = None, touche3: Optional[bool] = None,
                  liquidite: Optional[float] = None, plus_bas: Optional[bool] = None,
                  zone_vue: Optional[bool] = None, liquidite_vue: Optional[bool] = None,
                  devie: Optional[bool] = None, bos_depuis: Optional[str] = None,
                  liquidite_ut_min: Optional[str] = None, bos_vue: Optional[bool] = None,
                  zone_limite: Optional[float] = None, bougie_plate: Optional[float] = None,
                  malus_zone: Optional[bool] = None, malus: Optional[bool] = None,
                  bos_suivi: Optional[bool] = None) -> None:
    """Règles d'essai pour le fil en cours (None : celles du module) : 2 bougies pour le retour au 0,5 et pour la
    3e touche, limite de la liquidité visée par la 3e touche (LIMITE_LIQUIDITE), zone et liquidité prises au point le
    plus bas de la 2e touche (PLUS_BAS_2E_TOUCHE), cherchées depuis la vue du range (*_DEPUIS_LA_VUE)."""
    _REGLE_FIL.retour, _REGLE_FIL.touche3, _REGLE_FIL.liquidite = retour, touche3, liquidite
    _REGLE_FIL.plus_bas, _REGLE_FIL.zone_vue, _REGLE_FIL.liquidite_vue = plus_bas, zone_vue, liquidite_vue
    _REGLE_FIL.devie, _REGLE_FIL.bos_depuis, _REGLE_FIL.liquidite_ut_min = devie, bos_depuis, liquidite_ut_min
    _REGLE_FIL.bos_vue, _REGLE_FIL.zone_limite, _REGLE_FIL.bougie_plate = bos_vue, zone_limite, bougie_plate
    _REGLE_FIL.malus_zone, _REGLE_FIL.malus, _REGLE_FIL.bos_suivi = malus_zone, malus, bos_suivi


def regle_des_niveaux() -> tuple[bool, bool, bool]:
    """(plus bas de la 2e touche, zone depuis la vue du range, liquidité depuis la vue du range) : règles du fil,
    sinon celles du module."""
    return tuple(d if (v := getattr(_REGLE_FIL, k, None)) is None else v
                 for k, d in (("plus_bas", PLUS_BAS_2E_TOUCHE), ("zone_vue", ZONE_DEPUIS_LA_VUE),
                              ("liquidite_vue", LIQUIDITE_DEPUIS_LA_VUE)))


def niveaux_du_range_devie() -> bool:
    """NIVEAUX_RANGE_DEVIE : règle du fil, sinon celle du module."""
    v = getattr(_REGLE_FIL, "devie", None)
    return NIVEAUX_RANGE_DEVIE if v is None else v


def cascade_de_la_liquidite(cascade: list) -> list:
    """La cascade arrêtée à LIQUIDITE_UT_MIN (ou à la règle du fil)."""
    v = getattr(_REGLE_FIL, "liquidite_ut_min", None) or LIQUIDITE_UT_MIN
    return cascade[:cascade.index(v) + 1] if v in cascade else cascade


def cascade_du_bos(ut: str) -> list:
    """Unités de temps où le BOS est cherché, de la plus grande à la plus petite (BOS_DEPUIS, BOS_DEPUIS_LA_VUE, ou
    règle du fil)."""
    m = getattr(_REGLE_FIL, "bos_vue", None)
    vues = CASCADES_BOS_VUE if (BOS_DEPUIS_LA_VUE if m is None else m) else CASCADES_BOS
    c = vues.get(ut, CASCADES_BOS["D"])
    v = getattr(_REGLE_FIL, "bos_depuis", None) or BOS_DEPUIS
    return c[c.index(v):] if v in c else c


def limite_liquidite() -> float:
    """Jusqu'où la liquidité de la 3e touche peut aller, depuis l'extrême : 0,25 = le quart du range
    côté touche ; celle du fil, sinon celle du module."""
    v = getattr(_REGLE_FIL, "liquidite", None)
    return LIMITE_LIQUIDITE if v is None else v


def _plat(cote: str) -> dict:
    """Bougies presque plates (BOUGIE_PLATE, ou règle du fil) dans la recherche de la liquidité et du BOS : vertes pour
    une accumulation, rouges pour une distribution. Le Zig Zag des ranges ne change pas."""
    v = getattr(_REGLE_FIL, "bougie_plate", None)
    v = BOUGIE_PLATE if v is None else v
    return {"plat": v, "couleur_plat": 1 if cote == "bas" else -1} if v else {}


def malus_zone() -> bool:
    """MALUS_ZONE : règle du fil, sinon celle du module."""
    v = getattr(_REGLE_FIL, "malus_zone", None)
    return MALUS_ZONE if v is None else v


def malus() -> bool:
    """Un point de note en moins quand la cible est au-delà du 0,25 : oui, sauf règle du fil (essai du 01/01/2027)."""
    return getattr(_REGLE_FIL, "malus", None) is not False


def bos_suivi() -> bool:
    """BOS_SUIVI : règle du fil, sinon celle du module."""
    v = getattr(_REGLE_FIL, "bos_suivi", None)
    return BOS_SUIVI if v is None else v


def limite_zone() -> float:
    """Jusqu'où la zone de la 3e touche peut aller, depuis l'extrême (LIMITE_ZONE, ou règle du fil)."""
    v = getattr(_REGLE_FIL, "zone_limite", None)
    return LIMITE_ZONE if v is None else v


def niveau_cote(haut: float, bas: float, cote: str, fraction: float) -> float:
    """Niveau à `fraction` du range depuis l'extrême du côté : 0,25 → 0,25 sous le haut (distribution), 0,25
    au-dessus du bas (accumulation)."""
    return haut - fraction * (haut - bas) if cote == "haut" else bas + fraction * (haut - bas)


def regle_deux_bougies() -> tuple[bool, bool]:
    """(retour au 0,5, 3e touche) : la règle des 2 bougies s'applique-t-elle ? Celle du fil, sinon celle du module."""
    r, t = getattr(_REGLE_FIL, "retour", None), getattr(_REGLE_FIL, "touche3", None)
    return (DEUX_BOUGIES_RETOUR if r is None else r), (DEUX_BOUGIES_TOUCHE3 if t is None else t)
MORT_SUR_CORPS = True    # 17/12/2026 : le range meurt quand le corps (ouverture ou clôture) sort de la déviation
# Le niveau de liquidité visé par la 3e touche est dans le quart du range côté touche (entre 0 et 0,25, ou 0,75 et 1),
# comme la zone, depuis le 01/01/2027 ; plus loin, on descend d'unité de temps. Du 21/12/2026 au 31/12/2026 il pouvait
# aller jusqu'au 0,5. Backtest sur 10 ans : 34,2 % de réussite et +11,39 € par trade au lieu de 33,1 % et +9,94 €.
LIMITE_LIQUIDITE = 0.25
# Le BOS, lui, peut aller jusqu'au 0,5 (21/12/2026) : il est trouvé plus souvent sur une grande unité (1h, 4h) que
# collé au 3e point en 5 min, et il réussit plus souvent (43 % au lieu de 31 %).
LIMITE_BOS = 0.5
# Essai du 01/01/2027 (Q) : après un nouveau plus bas, le nouveau BOS est cherché jusqu'à la vue du BOS déjà trouvé, et
# c'est le 1er sommet plus bas que lui qui compte. Q : BOS 109,74 (1h, 22/12) ; au plus bas du 30/12, le 3h donne 109,75,
# pas plus bas ; avec l'essai on descend jusqu'au 1h : 109,02. Éteint : on s'arrête à la 1re vue qui a un sommet.
BOS_SUIVI = False
BOS_DEPUIS_LA_VUE = False   # essai du 30/12/2026 (JBL) : BOS cherché à partir de la vue du range (2D, puis D, 4h…)
LIQUIDITE_UT_MIN = None  # essai du 30/12/2026 : « 1h » = pas de liquidité cherchée sous le 1h ; None : jusqu'au 5 min
MALUS_ZONE = True        # essai du 31/12/2026 : False = pas de point en moins quand la cible au-delà du 0,25 est la zone
BOUGIE_PLATE = 0.0       # essai du 30/12/2026 (JBL) : 0.02 = sous 0,02 % de mouvement, une bougie ne compte pas contre le modèle
BOS_DEPUIS = None        # essai du 30/12/2026 (WYNN) : « 15m » = BOS cherché à partir du 15 min ; None : de la plus grande vue
MECHE_MIN = 0.40         # mèche de rejet : au moins 40 % de la hauteur de la bougie
TOUCHES_ALERTE = 2       # alerte à la 2e touche suivie d'un retour au milieu
BAISSE_FORTE = 0.20      # alerte « après forte baisse » : baisse d'au moins 20 % en structure baissière (30 % jusqu'au 09/12/2026)
TOUCHES_MODELE = 3       # modèle complet à la 3e touche (de ce côté ; l'autre côté continue)
MOUVEMENT_MIN = 3.0      # gros mouvement : au moins 3 fois un mouvement habituel
NB_MOUVEMENTS = 20       # mouvement habituel : médiane des 20 derniers mouvements du Zig Zag
RECUL_MAX = 250          # bougies : recul maximal pour trouver le début d'un gros mouvement
RANGE_MIN = 0.10         # un range compte à partir de 10 % entre son bas et son haut (extension comprise)
JAMBE_MIN = 0.05         # jambes suivies dès 5 % : une jambe de 7 % peut atteindre 10 % par une déviation
RECUL_JAMBES = {"W": 156, "D": 500, "4h": 1500}   # jambes récentes seulement (≈ 3 ans, 2 ans, 1 an)

CASCADES = {
    "W": ["W", "D", "4h", "1h", "30m", "15m", "5m"],
    "D": ["D", "4h", "1h", "30m", "15m", "5m"],
    "4h": ["4h", "1h", "30m", "15m", "5m"],
}
# vues de la méthode du 17/12/2026 : liquidité cherchée à partir du D (la zone aussi jusqu'au 29/12/2026)
CASCADES.update({ut: ["D", "4h", "1h", "30m", "15m", "5m"] for ut in ("2D", "3D", "5D")})
CASCADES["M"] = ["W", "D", "4h", "1h", "30m", "15m", "5m"]
CASCADES["8h"] = ["8h", "4h", "1h", "30m", "15m", "5m"]          # vue 8h, cryptos (29/12/2026)
# Zone (30/12/2026) : à partir de la vue du range, puis vue par vue (W, 5D, 3D, 2D, D, 4h…)
_DESCENTE = ["W", "5D", "3D", "2D", "D", "4h", "1h", "30m", "15m", "5m"]
CASCADES_VUE = {ut: _DESCENTE[_DESCENTE.index(ut):] if ut in _DESCENTE else c for ut, c in CASCADES.items()}
NON_ALIGNEES = ("5D", "3D", "2D")   # ces bougies peuvent commencer avant la bougie de la vue du dessus
# BOS de la 3e touche (19/12/2026) : on passe aussi par le 3h et le 2h (après le 4h, avant le 1h), et par le
# 45 min (après le 1h, avant le 30 min)
_EN_PLUS_BOS = {"4h": ("3h", "2h"), "1h": ("45m",)}
CASCADES_BOS, CASCADES_BOS_VUE = ({ut: [u for x in c for u in (x,) + _EN_PLUS_BOS.get(x, ())] for ut, c in t.items()}
                                  for t in (CASCADES, CASCADES_VUE))
COTES = ("haut", "bas")
QUART_SEUIL = 0.25    # zone et liquidité de la 3e touche : dans le quart du range côté touche
LIMITE_ZONE = QUART_SEUIL   # essai du 30/12/2026 (JBL) : 0.5 = zone jusqu'au 0,5, comme la liquidité
MODELE = {"haut": "distribution", "bas": "accumulation"}

# barres(ut, debut, fin) -> DataFrame [start, end, open, high, low, close] (horodatages UTC),
# bougies terminées dont le début est dans [debut, fin)
SourceBarres = Callable[[str, pd.Timestamp, pd.Timestamp], pd.DataFrame]


# =============================================================================
# Structures
# =============================================================================

@dataclass
class Zone:
    ut: str
    bas: float
    haut: float
    debut: pd.Timestamp   # bougie de la zone


@dataclass
class Liquidite:
    ut: str
    prix: float
    debut: pd.Timestamp   # bougie du point intermédiaire


@dataclass
class Bos:
    """BOS d'une 3e touche (19/12/2026) : entre la 2e touche et le 3e point, le sommet le plus bas après le sommet le
    plus haut (accumulation) ; le creux le plus haut après le creux le plus bas (distribution)."""
    ut: str
    prix: float
    debut: pd.Timestamp   # bougie du sommet (ou du creux)
    prise: pd.Timestamp   # bougie (dans l'unité `ut`) où la cible de la 3e touche est atteinte
    casse: Optional[pd.Timestamp] = None   # 1re bougie dont la mèche casse le BOS après la prise
    vu_jusqu_a: Optional[pd.Timestamp] = None   # fin de la dernière bougie regardée dans l'unité `ut`
    extreme: float = float("nan")         # point le plus bas (haut) atteint depuis la prise, sans cassure


@dataclass
class Seuil:
    """Ce qui compte comme une nouvelle touche d'un côté du range."""
    zone: Optional[Zone] = None
    liquidite: Optional[Liquidite] = None

    def prix(self, cote: str, extreme: float, milieu: float) -> float:
        """Prix à atteindre (mèche ou clôture) : le plus proche du milieu parmi zone, liquidité et
        extrême, sans sortir du quart du range côté touche (17/12/2026) : entre le bas et 0,25 du bas
        (la moitié de la moitié basse), ou entre le haut et 0,25 du haut. Une zone qui dépasse ce quart
        ne compte pas (avant : elle devait seulement rester du bon côté du milieu)."""
        def dedans(p: float, fraction: float) -> bool:
            borne = extreme + 2 * fraction * (milieu - extreme)      # 0,25 du range côté touche (0,5 : le milieu)
            return p >= borne if cote == "haut" else p <= borne

        prix = [extreme]
        if self.zone is not None and dedans(self.zone.bas if cote == "haut" else self.zone.haut, limite_zone()):
            prix.append(self.zone.bas if cote == "haut" else self.zone.haut)
        if self.liquidite is not None and dedans(self.liquidite.prix, max(QUART_SEUIL, limite_liquidite())):
            prix.append(self.liquidite.prix)
        return min(prix) if cote == "haut" else max(prix)


@dataclass
class Mouvement:
    """Mouvement qui se termine sur un pivot du Zig Zag."""
    debut: int            # bougie de l'extrême opposé où il commence
    prix_debut: float
    fin: int              # bougie du pivot où il se termine
    prix_fin: float
    habituel: float       # taille médiane des derniers mouvements du Zig Zag

    @property
    def amplitude(self) -> float:
        return abs(self.prix_fin - self.prix_debut)

    @property
    def fois(self) -> float:
        return self.amplitude / self.habituel if self.habituel > 0 else 0.0

    @property
    def pourcent(self) -> float:
        return 100.0 * (self.prix_fin - self.prix_debut) / self.prix_debut


@dataclass
class Cote:
    touches: int = 1
    arme: bool = True                      # un retour au milieu a eu lieu depuis la dernière touche
    barres_touches: list = field(default_factory=list)
    alerte: Optional[int] = None           # bougie du retour au milieu qui suit la 2e touche
    complet: Optional[int] = None          # bougie de la 3e touche : modèle complet de ce côté
    seuil: Optional[Seuil] = None
    devie: Optional[float] = None          # extrême de la 2e touche, pas encore validé par le Zig Zag (NIVEAUX_RANGE_DEVIE)
    point2: Optional[int] = None           # règle des 2 bougies : bougie du point du Zig Zag de la 2e touche


@dataclass
class RangeTCT:
    a: Pivot                    # début de l'impulsion
    b: Pivot                    # fin de l'impulsion (dernier point avant le retour au milieu)
    milieu_atteint: int         # 1re bougie revenue au 0,5 après b
    validation: int             # max(milieu_atteint, validation du pivot b)
    croisement_a: int           # 1re bougie après a qui a franchi le 0,5 (jambe de la touche de a)
    haut0: float
    bas0: float
    haut: float = np.nan
    bas: float = np.nan
    mort: Optional[int] = None
    sens_mort: Optional[str] = None
    cotes: dict = field(default_factory=dict)
    evenements: list = field(default_factory=list)
    mouvement: Optional[Mouvement] = None   # gros mouvement juste avant le range
    barre_haut: int = -1                    # bougie du haut actuel (après extension)
    barre_bas: int = -1                     # bougie du bas actuel
    type_range: str = "apres"               # « apres » (après le gros mouvement) ou « jambe »
    vues: tuple = ()                        # vues où le trait du Zig Zag (premier point → rebond) existe
    bos_debut: Optional[bool] = None        # le range débute par un BOS ? (essai 18/12/2026)

    @property
    def vivant(self) -> bool:
        return self.mort is None

    @property
    def taille(self) -> float:
        """Rendement entre le bas et le haut actuels du range (extension comprise) : 0,10 = 10 %."""
        return self.haut / self.bas - 1 if self.bas > 0 else 0.0

    def cote_extreme(self, cote: str) -> Pivot:
        """Pivot qui forme la 1re touche de ce côté."""
        return self.b if (self.b.type == cote) else self.a

    def jambe(self, cote: str) -> tuple[int, int]:
        """(bougie de la 1re touche, bougie du retour au milieu qui suit) de ce côté."""
        if self.b.type == cote:
            return self.b.barre, self.milieu_atteint
        return self.a.barre, self.croisement_a


def niveaux(haut: float, bas: float) -> dict:
    h = haut - bas
    return {"0": haut, "0.25": haut - 0.25 * h, "0.5": haut - 0.5 * h, "0.75": haut - 0.75 * h, "1": bas,
            "-0.3": haut + EXTENSION * h, "1.3": bas - EXTENSION * h}


# =============================================================================
# Détection des ranges sur une unité de temps
# =============================================================================

def _au_dela(p: Pivot, ref: Pivot) -> bool:
    return p.prix > ref.prix if p.type == "haut" else p.prix < ref.prix


def mouvement_vers(pivots: list[Pivot], k: int, h: np.ndarray, l: np.ndarray,
                   recul: int = RECUL_MAX, nb: int = NB_MOUVEMENTS, depuis: int = 0) -> Optional[Mouvement]:
    """Mouvement (une ou plusieurs vagues) qui se termine sur le pivot pivots[k].

    Début : l'extrême opposé (plus haut pour un creux, plus bas pour un sommet) atteint depuis la
    dernière bougie où le prix est allé plus loin que le pivot, sur `recul` bougies au plus et pas avant
    la bougie `depuis` (la mort du range précédent : un nouveau range exige un nouveau mouvement). Le pivot est
    donc le point le plus bas (ou le plus haut) de tout le mouvement. Mouvement habituel : médiane des
    `nb` mouvements du Zig Zag qui précèdent (pivots déjà validés, aucune information future)."""
    p = pivots[k]
    if k < 5:
        return None
    legs = [abs(pivots[m + 1].prix - pivots[m].prix) for m in range(max(0, k - nb), k)]
    j = p.barre - 1
    limite = max(0, p.barre - recul, depuis)
    if p.type == "bas":
        while j >= limite and l[j] >= p.prix:   # une mèche égale fait partie du même creux
            j -= 1
        if j + 1 >= p.barre:
            return None
        d = j + 1 + int(np.argmax(h[j + 1:p.barre]))
        prix_debut = float(h[d])
    else:
        while j >= limite and h[j] <= p.prix:
            j -= 1
        if j + 1 >= p.barre:
            return None
        d = j + 1 + int(np.argmin(l[j + 1:p.barre]))
        prix_debut = float(l[d])
    return Mouvement(debut=d, prix_debut=prix_debut, fin=p.barre, prix_fin=p.prix,
                     habituel=float(np.median(legs)))


def detecter_ranges(df: pd.DataFrame, pivots: Optional[list[Pivot]] = None,
                    seuils: Optional[Callable[[RangeTCT], dict]] = None,
                    mouvement_min: Optional[float] = MOUVEMENT_MIN,
                    range_min: Optional[float] = RANGE_MIN,
                    recalcul: Optional[Callable[[str, int, int, float, float], "Seuil"]] = None,
                    type_range: str = "apres") -> list[RangeTCT]:
    """Ranges successifs de la série (le dernier peut être encore vivant).

    `mouvement_min` : seuls les premiers ranges après un mouvement d'au moins `mouvement_min` fois un
    mouvement habituel sont formés ; None : un range peut naître de n'importe quel mouvement.
    `range_min` : rendement minimal entre le bas et le haut du range de départ (0,10 = 10 %) ; None : aucun.
    `type_range` (avec `mouvement_min`) : « apres » = range qui part de la fin du gros mouvement jusqu'à
    l'extrême de la première réaction ; « jambe » = dernière jambe du Zig Zag qui termine le gros mouvement
    (du dernier creux au sommet, ou du dernier sommet au creux).
    `seuils(range)` (facultatif) renvoie {"haut": Seuil, "bas": Seuil} pour un range ; sans lui, une
    touche n'a lieu qu'au haut ou au bas du range. `recalcul(cote, barre_extreme, barre_milieu, haut,
    bas)` (facultatif) recalcule la zone et la liquidité d'un côté quand son extrême s'est décalé."""
    o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    n = len(c)
    if pivots is None:
        pivots = zigzag(h, l, c, o)
    ranges: list[RangeTCT] = []
    p_idx = 0
    dernier: Optional[Pivot] = None
    ancre: Optional[Pivot] = None           # fin du dernier gros mouvement (point de départ du range)
    ancre_mv: Optional[Mouvement] = None
    cand: Optional[tuple[Pivot, Pivot]] = None
    scan = 0
    milieu_j: Optional[int] = None
    perime = False
    mort_a = -1
    cassure_a = -1          # dernière mort par cassure : le gros mouvement suivant se mesure après elle
    i = 0
    while i < n:
        while p_idx < len(pivots) and pivots[p_idx].confirme <= i:
            p = pivots[p_idx]
            k_p = p_idx
            p_idx += 1
            precedent, dernier = dernier, p
            if p.confirme <= mort_a or precedent is None:
                continue
            nouveau = None
            if mouvement_min is not None:
                mv = mouvement_vers(pivots, k_p, h, l, depuis=max(cassure_a, 0))
                if mv is not None and mv.fois >= mouvement_min:
                    ancre, ancre_mv = p, mv          # un gros mouvement se termine ici
                    if type_range == "jambe":
                        nouveau = (precedent, p)      # sa dernière jambe forme le range
                    else:
                        cand, milieu_j, perime = None, None, False
                        continue
                elif ancre is None or type_range == "jambe":
                    continue
                elif cand is None:
                    if p.type != ancre.type:
                        nouveau = (ancre, p)          # première réaction après le gros mouvement
                elif p.type == cand[1].type and (perime or _au_dela(p, cand[1])):
                    nouveau = (ancre, p)              # la réaction va plus loin : le range s'agrandit
            elif cand is None or perime:
                # pas de mouvement en attente, ou son extrême a été dépassé sans nouveau pivot plus loin :
                # la dernière jambe du Zig Zag devient le mouvement en attente
                nouveau = (precedent, p)
            else:
                a, b = cand
                if p.type == b.type and _au_dela(p, b):
                    nouveau = (precedent, p)      # nouvel extrême : la dernière jambe devient l'impulsion
                elif p.type == a.type and _au_dela(p, a):
                    nouveau = (b, p)              # impulsion inverse
            if nouveau is not None:
                cand = nouveau
                scan, milieu_j, perime = cand[1].barre + 1, None, False

        trop_petit = (cand is not None and range_min is not None
                      and max(cand[0].prix, cand[1].prix) / min(cand[0].prix, cand[1].prix) - 1 < range_min)
        if cand is not None and milieu_j is None and not perime and not trop_petit:
            a, b = cand
            mid = (a.prix + b.prix) / 2
            while scan <= i:
                k = scan
                scan += 1
                if (b.type == "haut" and h[k] > b.prix) or (b.type == "bas" and l[k] < b.prix):
                    perime = True                 # l'extrême est dépassé : on attend le pivot suivant
                    break
                if (b.type == "haut" and l[k] <= mid) or (b.type == "bas" and h[k] >= mid):
                    milieu_j = k
                    break

        if cand is not None and milieu_j is not None and i >= cand[1].confirme:
            a, b = cand
            mid = (a.prix + b.prix) / 2
            croise = a.barre + 1
            while croise < b.barre and not ((a.type == "bas" and h[croise] >= mid) or
                                            (a.type == "haut" and l[croise] <= mid)):
                croise += 1
            haut0, bas0 = max(a.prix, b.prix), min(a.prix, b.prix)
            rng = RangeTCT(a=a, b=b, milieu_atteint=milieu_j, validation=i, croisement_a=croise,
                           haut0=haut0, bas0=bas0, mouvement=ancre_mv if mouvement_min is not None else None,
                           type_range=type_range)
            ancre, ancre_mv = None, None              # seul le premier range après le mouvement compte
            _vie(rng, o, h, l, c, None, pivots=pivots)
            if seuils is not None and (rng.mort is None or rng.mort > rng.validation):
                s = seuils(rng)                   # None : range sans intérêt (mort depuis longtemps)
                if s:
                    _vie(rng, o, h, l, c, s, recalcul, pivots=pivots)
            cand, milieu_j = None, None
            if rng.mort is not None and rng.mort <= rng.validation:
                # mort avant même d'être visible (pivot validé tard) : pas de range
                mort_a = rng.mort
                i = rng.mort + 1
                continue
            ranges.append(rng)
            if rng.mort is None:
                break
            mort_a = rng.mort
            if rng.sens_mort in ("haut", "bas"):  # cassure (et non modèles complets)
                cassure_a = rng.mort
            i = rng.mort + 1
            continue
        i += 1
    return ranges


def ranges_par_jambe(df: pd.DataFrame, pivots: Optional[list[Pivot]] = None,
                     seuils: Optional[Callable[[RangeTCT], dict]] = None,
                     recalcul: Optional[Callable[[str, int, int, float, float], "Seuil"]] = None,
                     jambe_min: float = JAMBE_MIN, recul: Optional[int] = None,
                     mouvement_min: float = MOUVEMENT_MIN) -> list[RangeTCT]:
    """Un range par jambe du Zig Zag (entre ses deux points), comme sur les schémas du fondateur : des
    ranges vivent dans des ranges, chacun est suivi pour lui-même.

      * jambe d'au moins `jambe_min` (5 %) : une jambe de 7 % peut atteindre 10 % par une déviation ;
      * validé au retour à son 0,5 après son deuxième point (sans dépasser ce point avant) ;
      * puis déviation, extension, mort, touches et alertes propres à ce range (_vie) ;
      * `recul` : seules les jambes qui finissent dans les `recul` dernières bougies sont suivies.
    `type_range` signale un gros mouvement : « apres » si la jambe part de la fin d'un gros mouvement,
    « jambe » si elle termine un gros mouvement (« apres+jambe » si les deux)."""
    o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    n = len(c)
    if pivots is None:
        pivots = zigzag(h, l, c, o)
    debut = 0 if recul is None else n - recul
    out: list[RangeTCT] = []
    for k in range(len(pivots) - 1):
        a, b = pivots[k], pivots[k + 1]
        if b.barre < debut or a.type == b.type:
            continue
        haut0, bas0 = max(a.prix, b.prix), min(a.prix, b.prix)
        if bas0 <= 0 or haut0 / bas0 - 1 < jambe_min:
            continue
        mid = (haut0 + bas0) / 2
        j = None
        for t in range(b.barre + 1, n):
            if (b.type == "haut" and h[t] > b.prix) or (b.type == "bas" and l[t] < b.prix):
                break                              # la jambe continue : pas (encore) de range
            if (b.type == "haut" and l[t] <= mid) or (b.type == "bas" and h[t] >= mid):
                j = t
                break
        if j is None:
            continue
        v = max(j, b.confirme)
        croise = a.barre + 1
        while croise < b.barre and not ((a.type == "bas" and h[croise] >= mid) or
                                        (a.type == "haut" and l[croise] <= mid)):
            croise += 1
        mv_a = mouvement_vers(pivots, k, h, l)
        mv_b = mouvement_vers(pivots, k + 1, h, l)
        gros_a = mv_a is not None and mv_a.fois >= mouvement_min
        gros_b = mv_b is not None and mv_b.fois >= mouvement_min
        type_range = "+".join(t for t, g in (("apres", gros_a), ("jambe", gros_b)) if g)
        rng = RangeTCT(a=a, b=b, milieu_atteint=j, validation=v, croisement_a=croise, haut0=haut0, bas0=bas0,
                       mouvement=mv_a if gros_a else (mv_b if gros_b else None), type_range=type_range)
        _vie(rng, o, h, l, c, None, pivots=pivots)
        if rng.mort is not None and rng.mort <= v:
            continue                               # mort avant d'être validé
        if seuils is not None:
            s_ = seuils(rng)                       # None : range sans intérêt (mort depuis longtemps)
            if s_:
                _vie(rng, o, h, l, c, s_, recalcul, pivots=pivots)
        out.append(rng)
    return out


def creux_apres_forte_baisse(pivots: list, c: np.ndarray, baisse_min: float = BAISSE_FORTE,
                             recul: Optional[int] = None, bos: bool = False) -> dict:
    """Plus bas d'une forte baisse en structure baissière (sommets et creux de plus en plus bas sur le Zig
    Zag), et jambe nette qui en part (le point suivant du Zig Zag : le range va du plus bas à ce sommet).
    Avec bos=True, une clôture doit aussi passer au-dessus du dernier sommet avant le plus bas pendant cette
    jambe. Renvoie {bougie du plus bas : (plus haut de la baisse, plus bas, sommet, baisse)}."""
    n = len(c)
    out = {}
    for i, bas in enumerate(pivots):
        if bas.type != "bas" or i < 3 or i + 1 >= len(pivots) or (recul is not None and bas.barre < n - recul):
            continue
        h1, b1, h2 = pivots[i - 1], pivots[i - 2], pivots[i - 3]
        if not (bas.prix < b1.prix and h1.prix < h2.prix):
            continue
        k = i - 1                                   # on remonte la baisse tant qu'elle est propre
        while k - 2 >= 0 and pivots[k - 2].prix > pivots[k].prix and pivots[k - 1].prix > pivots[k + 1].prix:
            k -= 2
        baisse = 1 - bas.prix / pivots[k].prix
        if baisse < baisse_min:
            continue
        sommet = pivots[i + 1]
        if bos and not (c[bas.barre + 1:sommet.barre + 1] > h1.prix).any():
            continue
        out[bas.barre] = (pivots[k], bas, sommet, baisse)
    return out


def bos_du_range(rng: RangeTCT, pivots: list, high: np.ndarray, low: np.ndarray, cote: str) -> Optional[int]:
    """BOS qui valide le range (10/12/2026) : bougie du BOS, ou None.

    Accumulation (cote « bas ») : après le point bas du range (sa 1re touche en bas), le prix dépasse en mèche,
    à n'importe quel moment, le dernier sommet du Zig Zag d'avant ce point bas. Ce n'est pas forcément le
    premier point en haut. Le range peut être celui du BOS (du bas jusqu'au sommet qui casse) ou un range
    d'avant (dernière jambe de la baisse). Distribution : l'inverse avec les creux."""
    point = rng.cote_extreme(cote)
    autre = "haut" if cote == "bas" else "bas"
    avant = [q for q in pivots if q.type == autre and q.barre < point.barre]
    if not avant:
        return None
    ref = avant[-1].prix
    for j in range(point.barre + 1, len(high)):
        if (cote == "bas" and high[j] > ref) or (cote == "haut" and low[j] < ref):
            return j
    return None


def _vie(rng: RangeTCT, o, h, l, c, seuils: Optional[dict],
         recalcul: Optional[Callable[[str, int, int, float, float], "Seuil"]] = None,
         pivots: Optional[list] = None,
         ordre: Optional[Callable[[str, int, float], Optional[bool]]] = None,
         retour_meche: Optional[bool] = None) -> None:
    """Rejoue le range bougie par bougie depuis le retour au milieu : décalages, mort, touches, alertes.
    Avec `pivots` (Zig Zag), une déviation n'étend le range que si son extrême est un point du Zig Zag,
    une fois ce point validé ; une simple mèche en déviation ne déplace rien. Chaque côté ne se décale
    qu'une fois, par sa 2e touche ; ensuite la limite -0,3 / 1,3 ne bouge plus.

    `retour_meche` (défaut : RETOUR_PAR_MECHE) : retour au 0,5 compté aussi sur les bougies entre le
    nouvel extrême et le décalage, et dans la bougie même d'une touche quand `ordre(cote, bougie, niveau)`
    dit que la mèche a atteint `niveau` après l'extrême de cette bougie (unité plus petite ; None : on ne
    sait pas, pas compté)."""
    if retour_meche is None:
        retour_meche = RETOUR_PAR_MECHE
    r2, t2 = regle_deux_bougies() if pivots is not None else (False, False)   # règle des 2 bougies (essai)
    plus_bas = regle_des_niveaux()[0]                                         # 30/12/2026
    devie = niveaux_du_range_devie()
    haut, bas = rng.haut0, rng.bas0
    cotes = {k: Cote(seuil=(seuils or {}).get(k)) for k in COTES}
    for k in COTES:
        cotes[k].barres_touches.append(rng.cote_extreme(k).barre)
    ev = [{"type": "validation", "barre": rng.validation}]
    mort = sens = None
    barre_extreme = {k: rng.cote_extreme(k).barre for k in COTES}   # bougie du haut / du bas actuel
    a_recalculer = {k: False for k in COTES}

    def point_de_la_touche(k: str, debut: int, fin: int) -> int:
        """Bougie la plus haute (côté haut) ou la plus basse (côté bas) de debut à fin ; la 1re si égalité."""
        seg = h[debut:fin + 1] if k == "haut" else l[debut:fin + 1]
        return debut + int(np.argmax(seg) if k == "haut" else np.argmin(seg))

    def armer(k: str, i: int) -> None:
        """Retour au milieu du côté k à la bougie i : la touche suivante pourra compter."""
        s = cotes[k]
        s.arme = True
        ev.append({"type": "retour_milieu", "barre": i, "cote": k, "n": s.touches})
        if recalcul is not None and (a_recalculer[k] or s.touches == TOUCHES_ALERTE):
            # Zone et liquidité de la 2e touche (19/12/2026) : ce sont elles que vise la 3e touche, plus celles
            # de la 1re. Bougie du point extrême de la 2e touche (le nouveau haut ou bas si le côté s'est
            # décalé), jambe jusqu'à ce retour au milieu.
            j = (barre_extreme[k] if a_recalculer[k] and not (plus_bas and s.touches == TOUCHES_ALERTE)
                 else point_de_la_touche(k, s.barres_touches[-1], i))
            s.devie = provisoire(k) if devie else None
            s.seuil = recalcul(k, j, i, haut if k == "bas" or s.devie is None else s.devie,
                               bas if k == "haut" or s.devie is None else s.devie)
            a_recalculer[k] = False
            ev.append({"type": "seuil_recalcule", "barre": i, "cote": k})
        if s.touches == TOUCHES_ALERTE and s.alerte is None:
            s.alerte = i
            ev.append({"type": "alerte", "barre": i, "cote": k})

    prov_ext = {"haut": None, "bas": None}          # (prix, bougie) : mèche de la déviation revenue dans le range

    def provisoire(k: str) -> Optional[float]:
        """Extrême de la mèche de déviation de la 2e touche, une fois le prix revenu dans le range, tant que le
        décalage n'est pas fait : le retour au 0,5 se mesure déjà sur ce range décalé (retour par la mèche).
        Connu dès la bougie du retour dans le range (sans attendre le Zig Zag : rien du futur)."""
        a, s = prov_ext[k], cotes[k]
        if not retour_meche or a is None or decale[k] or s.touches != 2 or s.barres_touches[1] > a[1]:
            return None
        return a[0]

    def revenu(k: str, j: int, i: int, niveau: float) -> bool:
        """Le prix a-t-il touché `niveau` après l'extrême de la bougie j, avant la bougie i ?"""
        atteint = (lambda t: l[t] <= niveau) if k == "haut" else (lambda t: h[t] >= niveau)
        if any(atteint(t) for t in range(j + 1, i)):
            return True
        return bool(atteint(j) and ordre is not None and ordre(k, j, niveau))

    # Zone de déviation (entre 0 et -0,3, ou entre 1 et 1,3) : le range ne bouge pas tant que le prix
    # n'est pas revenu dedans. Clôture au-delà de -0,3 (ou 1,3) : range mort. Clôture revenue dans le
    # range : le haut (ou le bas) est étendu au point extrême atteint pendant la déviation.
    deviation = {"haut": None, "bas": None}          # (prix extrême, bougie, début) de la déviation en cours
    points = None if pivots is None else {k: [p for p in pivots if p.type == k] for k in COTES}
    attente = {"haut": None, "bas": None}            # extension en attente de la validation du point
    decale = {"haut": False, "bas": False}           # le côté a déjà été décalé (une fois au plus)
    for i in range(rng.milieu_atteint + 1, len(c)):
        hauteur = haut - bas
        # Mort (17/12/2026) : le corps de la bougie (ouverture ou clôture) sort de la déviation ; une simple
        # mèche au-delà de -0,3 (ou 1,3) ne tue pas le range. Avant : la clôture seulement.
        corps_haut, corps_bas = (max(o[i], c[i]), min(o[i], c[i])) if MORT_SUR_CORPS else (c[i], c[i])
        if corps_haut > haut + EXTENSION * hauteur or corps_bas < bas - EXTENSION * hauteur:
            mort, sens = i, ("haut" if corps_haut > haut + EXTENSION * hauteur else "bas")
            ev.append({"type": "mort", "barre": i, "cote": sens})
            break
        if h[i] > haut and (deviation["haut"] is None or h[i] > deviation["haut"][0]):
            deviation["haut"] = (h[i], i, i if deviation["haut"] is None else deviation["haut"][2])
        if l[i] < bas and (deviation["bas"] is None or l[i] < deviation["bas"][0]):
            deviation["bas"] = (l[i], i, i if deviation["bas"] is None else deviation["bas"][2])
        for k in COTES:
            dev = deviation[k]
            if dev is not None and ((k == "haut" and c[i] <= haut) or (k == "bas" and c[i] >= bas)):
                deviation[k] = None                              # retour dans le range
                if retour_meche and (prov_ext[k] is None or (dev[0] > prov_ext[k][0] if k == "haut"
                                                             else dev[0] < prov_ext[k][0])):
                    prov_ext[k] = (dev[0], dev[1])
                if points is None:
                    attente[k] = (dev[0], dev[1], i)
                else:                                            # un point du Zig Zag dans la déviation ?
                    p = next((q for q in points[k] if dev[2] <= q.barre <= i), None)
                    if p is not None:
                        attente[k] = (p.prix, p.barre, max(i, p.confirme))
            if attente[k] is not None and i >= attente[k][2]:   # extension (point validé)
                prix, j, _ = attente[k]
                attente[k] = None
                # Un seul décalage par côté, et seulement par la 2e touche (18/11/2026) : le point doit se
                # trouver entre la 2e touche et le retour au milieu qui la suit.
                s2 = cotes[k]
                deuxieme = (len(s2.barres_touches) >= 2 and s2.barres_touches[1] <= j
                            and (s2.alerte is None or j <= s2.alerte))
                if decale[k] or not deuxieme:
                    continue
                if (k == "haut" and prix > haut) or (k == "bas" and prix < bas):
                    decale[k] = True
                    s2.devie = None
                    if k == "haut":
                        haut = prix
                    else:
                        bas = prix
                    barre_extreme[k] = j
                    a_recalculer[k] = True
                    ev.append({"type": "decalage", "barre": i, "cote": k, "prix": prix})
                    if retour_meche and cotes[k].complet is None:
                        if (not cotes[k].arme and not (r2 and cotes[k].touches == 2)
                                and revenu(k, j, i, (haut + bas) / 2)):
                            armer(k, i)           # retour au 0,5 du range décalé, avant sa validation
                        elif cotes[k].arme and recalcul is not None:
                            # déjà revenu au 0,5 (mesuré sur le range décalé) : zone et liquidité du nouvel extrême
                            j = barre_extreme[k]
                            if plus_bas and s2.alerte is not None:
                                j = point_de_la_touche(k, s2.barres_touches[1], s2.alerte)
                            cotes[k].seuil = recalcul(k, j, i, haut, bas)
                            a_recalculer[k] = False
                            ev.append({"type": "seuil_recalcule", "barre": i, "cote": k})
        mid = (haut + bas) / 2
        for k in COTES:
            s = cotes[k]
            if s.complet is not None:
                continue                     # modèle complet de ce côté : plus de touche comptée
            prov = provisoire(k)
            mid_k = mid if prov is None else ((prov + bas) / 2 if k == "haut" else (haut + prov) / 2)
            extreme = haut if k == "haut" else bas
            if s.touches == 2 and ((r2 and not s.arme) or (t2 and s.arme)):
                if _deux_bougies(k, s, i, mid_k, mid, extreme, points, pivots, h, l, ordre):
                    if s.arme:
                        s.touches += 1
                        s.arme = False
                        s.barres_touches.append(i)
                        ev.append({"type": "touche", "barre": i, "cote": k, "n": s.touches})
                        s.complet = i
                        ev.append({"type": "modele_complet", "barre": i, "cote": k})
                        if all(cotes[x].complet is not None for x in COTES):
                            mort, sens = i, "modèles complets"
                            break
                    else:
                        armer(k, i)
                continue
            if s.arme:
                if s.touches == 1:
                    # 2e touche : au même prix que la 1re ou au-delà (plus haute en haut, plus basse en bas),
                    # la zone et la liquidité ne suffisent pas (01/12/2026)
                    cible = extreme
                elif s.devie is not None:             # niveaux mesurés sur le range dévié
                    cible = s.seuil.prix(k, s.devie, ((s.devie + bas) if k == "haut" else (haut + s.devie)) / 2)
                else:
                    cible = s.seuil.prix(k, extreme, mid) if s.seuil else extreme
                if (k == "haut" and h[i] >= cible) or (k == "bas" and l[i] <= cible):
                    s.touches += 1
                    s.arme = False
                    s.barres_touches.append(i)
                    ev.append({"type": "touche", "barre": i, "cote": k, "n": s.touches})
                    if s.touches >= TOUCHES_MODELE:
                        # modèle complet de ce côté : le prix doit partir de l'autre côté, qui reste suivi
                        s.complet = i
                        ev.append({"type": "modele_complet", "barre": i, "cote": k})
                        if all(cotes[x].complet is not None for x in COTES):
                            mort, sens = i, "modèles complets"
                            break
                    elif retour_meche and not r2:
                        prov = provisoire(k)
                        m = mid if prov is None else ((prov + bas) / 2 if k == "haut" else (haut + prov) / 2)
                        if revenu(k, i, i, m):
                            armer(k, i)           # la même bougie revient au 0,5 après la touche
            elif (k == "haut" and l[i] <= mid_k) or (k == "bas" and h[i] >= mid_k):
                armer(k, i)
        if mort is not None:                 # les deux côtés sont complets : le range s'arrête
            break
    rng.haut, rng.bas, rng.mort, rng.sens_mort = haut, bas, mort, sens
    rng.barre_haut, rng.barre_bas = barre_extreme["haut"], barre_extreme["bas"]
    rng.cotes, rng.evenements = cotes, ev


def _deux_bougies(k: str, s: Cote, i: int, mid_k: float, mid: float, extreme: float, points: dict, pivots: list,
                  h: np.ndarray, l: np.ndarray, ordre: Optional[Callable] = None) -> bool:
    """Règle des 2 bougies (DEUX_BOUGIES_RETOUR / _TOUCHE3), côté k après sa 2e touche, à la bougie i. Pas encore revenu au 0,5 :
    vrai si le point du Zig Zag de la 2e touche (creux pour le bas) est validé à la bougie i au plus tard (2 bougies
    de hausse de suite) et si le prix a atteint le 0,5 depuis ce point. Revenu au 0,5 : vrai si le dernier sommet
    du Zig Zag validé depuis (2 bougies de baisse de suite) est suivi d'une bougie qui atteint la zone (ou la
    liquidité, ou le bas) : la jambe qui touche la zone est tracée par le Zig Zag."""
    autre = "bas" if k == "haut" else "haut"
    h, l = np.asarray(h, float), np.asarray(l, float)
    if not s.arme:
        p = next((q for q in points[k] if q.barre >= s.barres_touches[1] and q.confirme <= i), None)
        if p is None:
            return False
        seg = l[p.barre + 1:i + 1] <= mid_k if k == "haut" else h[p.barre + 1:i + 1] >= mid_k
        meme = (ordre is not None and (l[p.barre] <= mid_k if k == "haut" else h[p.barre] >= mid_k)
                and bool(ordre(k, p.barre, mid_k)))
        if seg.any() or meme:
            s.point2 = p.barre
            return True
        return False
    cible = s.seuil.prix(k, extreme, mid) if s.seuil else extreme
    depuis = s.point2 if s.point2 is not None else s.barres_touches[1]
    q = None
    for x in pivots:                                 # dernier point validé du Zig Zag depuis la 2e touche
        if x.barre > depuis and x.confirme <= i and (q is None or x.confirme >= q.confirme):
            q = x
    if q is None or q.type != autre:                 # le Zig Zag doit être dans la jambe vers la zone
        return False
    debut = max(q.barre + 1, s.alerte if s.alerte is not None else 0)
    seg = h[debut:i + 1] >= cible if k == "haut" else l[debut:i + 1] <= cible
    return bool(seg.any())


# =============================================================================
# Zones d'offre / de demande et niveaux de liquidité (cascade d'unités de temps)
# =============================================================================

def _position_extreme(df: pd.DataFrame, debut: pd.Timestamp, fin: pd.Timestamp, cote: str) -> Optional[int]:
    """Position (dans df) de la bougie la plus haute (ou la plus basse) parmi celles qui commencent
    dans [debut, fin) ; en cas d'égalité, la première."""
    masque = ((df["start"] >= debut) & (df["start"] < fin)).to_numpy()
    if not masque.any():
        return None
    pos = np.flatnonzero(masque)
    valeurs = df["high"].to_numpy(float)[pos] if cote == "haut" else df["low"].to_numpy(float)[pos]
    k = int(np.argmax(valeurs)) if cote == "haut" else int(np.argmin(valeurs))
    return int(pos[k])


# pour voir les 2 bougies suivantes
APRES_BOUGIE_1 = {"M": pd.Timedelta(days=100), "W": pd.Timedelta(days=22), "5D": pd.Timedelta(days=22),
                  "3D": pd.Timedelta(days=16), "2D": pd.Timedelta(days=12)}
AVANT_BOUGIE_1 = pd.Timedelta(days=12)     # une bougie 5D peut commencer jusqu'à 4 séances avant la vue du dessus


def _bougie_du_point(barres: "SourceBarres", df: pd.DataFrame, debut: pd.Timestamp, fin: pd.Timestamp,
                     cote: str) -> Optional[int]:
    """Position dans `df` (bougies 5D, 3D ou 2D) de celle qui contient le point extrême de [debut, fin) : elle peut
    commencer avant `debut`, les bougies de n jours ne sont pas alignées entre elles."""
    d = barres("D", debut, fin)
    if d is None or d.empty:
        return None
    d = d.reset_index(drop=True)
    quand = d.at[_position_extreme(d, debut, fin, cote), "start"]
    avant = np.flatnonzero((df["start"] <= quand).to_numpy())
    return int(avant[-1]) if len(avant) and df["end"].iat[avant[-1]] > quand else None


def zone_offre_demande(barres: SourceBarres, cascade: list[str], cote: str, debut: pd.Timestamp,
                       fin: pd.Timestamp, meche_min: float = MECHE_MIN,
                       apres: pd.Timedelta = pd.Timedelta(days=6), limite: Optional[float] = None) -> Optional[Zone]:
    """Zone d'offre (cote="haut") ou de demande (cote="bas") de la touche située dans la bougie
    [debut, fin) de l'unité de temps du range (règle du 02/12/2026) :
      * bougie 1 = la bougie de l'extrême (la plus basse pour une demande, la plus haute pour une offre) ;
      * il faut un FVG entre la bougie 1 et la bougie 3 (la 2e après) : bas de la 3 au-dessus du haut de
        la 1 (demande), haut de la 3 sous le bas de la 1 (offre) ;
      * la zone est toute la bougie 1, d'une extrémité à l'autre (du bas au haut) ;
      * elle doit être sous le 0,25 du range (`limite` ; au-dessus pour une offre), 19/12/2026.
    Sans FVG, ou zone qui dépasse le 0,25, on descend d'unité de temps. On part de la vue du range (W compris :
    avant le 19/12, la bougie 3 n'était pas chargée en W, on partait donc du D). `meche_min` n'est plus utilisé
    (ancienne règle des 40 %)."""
    for ut in cascade:
        libre = ut in NON_ALIGNEES                 # bougies de n jours : la bougie 1 peut commencer avant `debut`
        df = barres(ut, debut - AVANT_BOUGIE_1 if libre else debut,
                    fin + max(apres, APRES_BOUGIE_1.get(ut, apres)))              # la bougie 1 et les 2 suivantes
        if df is None or df.empty:
            continue
        df = df.reset_index(drop=True)
        k = (_bougie_du_point(barres, df, debut, fin, cote) if libre
             else _position_extreme(df, debut, fin, cote))
        if k is None or k + 2 >= len(df):
            continue
        h1, l1 = float(df.at[k, "high"]), float(df.at[k, "low"])
        h3, l3 = float(df.at[k + 2, "high"]), float(df.at[k + 2, "low"])
        if (cote == "bas" and l3 > h1) or (cote == "haut" and h3 < l1):
            if limite is not None and ((cote == "bas" and h1 > limite) or (cote == "haut" and l1 < limite)):
                continue                           # zone qui dépasse le 0,25 : unité de temps inférieure
            return Zone(ut, bas=l1, haut=h1, debut=df.at[k, "start"])
    return None


def niveau_liquidite(barres: SourceBarres, cascade: list[str], cote: str, debut: pd.Timestamp,
                     fin: pd.Timestamp, fin_jambe: pd.Timestamp, milieu: float, limite: float,
                     contexte: int = 30) -> Optional[Liquidite]:
    """Premier sommet intermédiaire (cote="haut") ou premier creux intermédiaire (cote="bas") de la
    jambe qui part de la touche (bougie [debut, fin) de l'unité de temps du range) jusqu'au retour
    au milieu (au plus tard dans la bougie qui finit à `fin_jambe`). Il doit être au-delà de `limite`
    (0,25 ou 0,75), sinon on descend d'unité de temps."""
    for ut in cascade:
        df = barres(ut, debut - pd.Timedelta(days=10), fin_jambe)
        if df is None or df.empty:
            continue
        df = df.reset_index(drop=True)
        if ut in NON_ALIGNEES:                     # rien après le retour au milieu (bougie pas finie à ce moment)
            df = df[df["end"] <= fin_jambe]
            k = _bougie_du_point(barres, df, debut, fin, cote) if len(df) else None
        else:
            k = _position_extreme(df, debut, fin, cote)
        if k is None:
            continue
        hi, lo, cl = (df[x].to_numpy(float) for x in ("high", "low", "close"))
        e = k + 1
        while e < len(df) and not ((cote == "haut" and lo[e] <= milieu) or (cote == "bas" and hi[e] >= milieu)):
            e += 1
        e = min(e, len(df) - 1)
        d = max(0, k - contexte)
        piv = zigzag(hi[d:e + 1], lo[d:e + 1], cl[d:e + 1], df["open"].to_numpy(float)[d:e + 1], **_plat(cote))
        apres = [p for p in piv if p.barre + d > k]
        oppose = "bas" if cote == "haut" else "haut"
        vu_oppose = False
        trouve = None
        for p in apres:
            if p.type == oppose:
                vu_oppose = True
            elif vu_oppose and p.type == cote:
                trouve = p
                break
        if trouve is None:
            continue                               # jambe droite : unité de temps inférieure
        if (cote == "haut" and trouve.prix >= limite) or (cote == "bas" and trouve.prix <= limite):
            return Liquidite(ut, prix=trouve.prix, debut=df.at[trouve.barre + d, "start"])
    return None


def bos_dans_la_jambe(piv: list, d: int, k2: int, kp: int, cote: str, limite: Optional[float] = None):
    """BOS d'une 3e touche (règle du 19/12/2026) : entre la 2e touche (barre k2) et le 3e point (barre kp), on prend
    le sommet le plus haut ; puis, entre ce sommet et le 3e point, le sommet le plus bas : c'est le BOS (accumulation).
    Pour une distribution : le creux le plus bas, puis le creux le plus haut après lui. Parmi les pivots `piv` d'un
    Zig Zag calculé à partir de la barre d, confirmés au plus tard à kp ; à prix égal, le plus récent. Le BOS doit
    être sous `limite` (0,5 du range depuis le 21/12/2026, 0,25 avant ; au-dessus pour une distribution). None s'il n'y a pas de tel sommet
    après le plus haut : on descend d'unité de temps."""
    oppose = "haut" if cote == "bas" else "bas"
    sommets = [p for p in piv if k2 < p.barre + d < kp and p.confirme + d <= kp and p.type == oppose]
    if not sommets:
        return None
    bas = cote == "bas"
    top = max(sommets, key=lambda p: (p.prix if bas else -p.prix, -p.barre))
    apres = [p for p in sommets if p.barre > top.barre
             and (limite is None or (p.prix <= limite if bas else p.prix >= limite))]
    if not apres:
        return None
    return min(apres, key=lambda p: (p.prix if bas else -p.prix, -p.barre))


class Fenetres:
    """Bougies de chaque unité de temps entre `debut` et `fin_max`, chargées une seule fois ; `(ut, fin)` donne
    celles qui commencent avant `fin`. Si la fenêtre entière est refusée (trop longue pour une unité fine), on
    redemande à chaque fois jusqu'à `fin`."""

    def __init__(self, barres: SourceBarres, debut: pd.Timestamp, fin_max: pd.Timestamp):
        self.barres, self.debut, self.fin_max, self.cache = barres, debut, fin_max, {}

    def __call__(self, ut: str, fin: pd.Timestamp) -> Optional[pd.DataFrame]:
        if ut not in self.cache:
            df = self.barres(ut, self.debut, self.fin_max)
            self.cache[ut] = None if df is None else df.reset_index(drop=True)
        df = self.cache[ut]
        if df is None or df.empty:
            df = self.barres(ut, self.debut, fin)
            return None if df is None else df.reset_index(drop=True)
        return df[df["start"] < fin]


def chercher_bos(fenetres: Fenetres, cascade: list[str], cote: str, debut2: pd.Timestamp, fin2: pd.Timestamp,
                 debut3: pd.Timestamp, fin: pd.Timestamp, cible: Optional[float] = None, contexte: int = 30,
                 limite: Optional[float] = None) -> Optional[tuple]:
    """BOS avec le 3e point = la 1re bougie de [debut3, fin) qui atteint `cible` (la prise de liquidité), ou, sans
    cible (ou si elle n'est pas atteinte), la bougie la plus basse (haute) de [debut3, fin). On part de la plus
    grande unité de la cascade et on descend tant qu'il n'y a pas de sommet sous la limite (bos_dans_la_jambe).
    Renvoie (ut, bougies, barre du 3e point, barre du BOS, prix du BOS) ou None."""
    for ut in cascade:
        df = fenetres(ut, fin)
        if df is None or df.empty:
            continue
        k2 = _position_extreme(df, debut2, fin2, cote)
        st = df["start"]
        hi, lo, cl, op = (df[x].to_numpy(float) for x in ("high", "low", "close", "open"))
        dans = ((st >= debut3) & (st < fin)).to_numpy()
        if k2 is None or not dans.any():
            continue
        atteint = dans & ((lo <= cible) if cote == "bas" else (hi >= cible)) if cible is not None else None
        kp = (int(np.flatnonzero(atteint)[0]) if atteint is not None and atteint.any()
              else _position_extreme(df, debut3, fin, cote))
        if kp is None or kp <= k2:
            continue
        d = max(0, k2 - contexte)
        piv = zigzag(hi[d:kp + 1], lo[d:kp + 1], cl[d:kp + 1], op[d:kp + 1], **_plat(cote))
        b = bos_dans_la_jambe(piv, d, k2, kp, cote, limite)
        if b is not None:
            return ut, df, kp, b.barre + d, b.prix
    return None


def suivre_le_bos(bos: "Bos", df: pd.DataFrame, depart: int, cote: str,
                  rechercher: Callable[..., Optional[tuple]], cascade: Optional[list] = None) -> "Bos":
    """Suit le BOS sur les bougies `df` à partir de la barre `depart` (modifie `bos`) : cassé dès qu'une mèche le
    dépasse. Si le prix va plus bas (plus haut pour une distribution) sans le casser, ce nouveau plus bas devient le
    3e point : le BOS est recherché à nouveau dans toute la cascade (`rechercher(fin de la bougie)`), et gardé s'il
    est plus proche (19/12/2026). Pour la bougie du nouveau plus bas, c'est sa clôture qui compte (on ne sait pas
    si sa mèche vient avant ou après). `cascade` : vues de la recherche, pour l'essai BOS_SUIVI."""
    bas = cote == "bas"
    hi, lo, cl = (df[x].to_numpy(float) for x in ("high", "low", "close"))
    for j in range(depart, len(df)):
        if (lo[j] < bos.extreme) if bas else (hi[j] > bos.extreme):
            bos.extreme, bos.prise = (lo[j] if bas else hi[j]), df["start"].iat[j]
            if cascade and bos.ut in cascade and bos_suivi():
                r = next((x for u in cascade[:cascade.index(bos.ut) + 1] if (x := rechercher(df["end"].iat[j], [u])) is not None
                          and ((x[4] < bos.prix) if bas else (x[4] > bos.prix))), None)
            else:
                r = rechercher(df["end"].iat[j])
            if r is not None and ((r[4] < bos.prix) if bas else (r[4] > bos.prix)):
                ut, dfb, _, kb, prix = r
                bos.ut, bos.prix, bos.debut = ut, prix, dfb["start"].iat[kb]
            if (cl[j] >= bos.prix) if bas else (cl[j] <= bos.prix):
                bos.casse = df["start"].iat[j]
                return bos
            continue
        if (hi[j] >= bos.prix) if bas else (lo[j] <= bos.prix):
            bos.casse = df["start"].iat[j]
            return bos
    return bos


def niveau_bos(barres: SourceBarres, cascade: list[str], cote: str, debut2: pd.Timestamp, fin2: pd.Timestamp,
               debut3: pd.Timestamp, fin3: pd.Timestamp, cible: float, contexte: int = 30,
               limite: Optional[float] = None) -> Optional[Bos]:
    """BOS d'une 3e touche (18/12/2026 ; règle du 19/12/2026). Entre la 2e touche (bougie [debut2, fin2) de la vue)
    et le 3e point (la prise de liquidité : 1re bougie de [debut3, fin3) qui atteint `cible`), le sommet le plus
    haut ; puis, entre lui et le 3e point, le sommet le plus bas sous la limite (`limite`, 0,5 du range) (l'inverse avec
    les creux pour une distribution ; avant le 19/12 : le dernier creux). Rien dans une unité de temps : on
    descend. Rien dans aucune unité au moment de la prise : 3e point = le plus bas de [debut3, fin3).

    Le BOS est cassé dès qu'une mèche le dépasse après le 3e point (pour la bougie du 3e point elle-même : sa
    clôture) ; `casse` regarde jusqu'à `fin3`. Si le prix va plus bas avant la cassure, le BOS est recherché à
    nouveau jusqu'à ce nouveau plus bas (suivre_le_bos)."""
    fen = Fenetres(barres, debut2 - pd.Timedelta(days=10), fin3)
    r = (chercher_bos(fen, cascade, cote, debut2, fin2, debut3, fin3, cible, contexte, limite)
         or chercher_bos(fen, cascade, cote, debut2, fin2, debut3, fin3, None, contexte, limite))
    if r is None:
        return None
    ut, df, kp, kb, prix = r
    bas = cote == "bas"
    bos = Bos(ut, prix=prix, debut=df["start"].iat[kb], prise=df["start"].iat[kp], vu_jusqu_a=df["end"].iat[-1],
              extreme=float(df["low"].iat[kp] if bas else df["high"].iat[kp]))
    if (float(df["close"].iat[kp]) >= prix) if bas else (float(df["close"].iat[kp]) <= prix):
        bos.casse = df["start"].iat[kp]
        return bos
    return suivre_le_bos(bos, df, kp + 1, cote, lambda fin, c=cascade: chercher_bos(fen, c, cote, debut2, fin2, debut3,
                                                                                   fin, None, contexte, limite), cascade)


def seuil_cote(df: pd.DataFrame, ut: str, barres: SourceBarres, cote: str, barre_extreme: int,
               barre_milieu: int, haut: float, bas: float, meche_min: float = MECHE_MIN) -> Seuil:
    """Zone et liquidité d'un côté du range : autour de la bougie de son extrême (le haut pour une
    distribution, le bas pour une accumulation), sur la jambe qui va jusqu'au retour au milieu.
    La liquidité doit être entre 0 et 0,25 (ou 0,75 et 1) du range (haut, bas)."""
    _, zone_vue, liquidite_vue = regle_des_niveaux()
    niv = niveaux(haut, bas)
    debut, fin = df.at[barre_extreme, "start"], df.at[barre_extreme, "end"]
    fin_jambe = df.at[min(barre_milieu, len(df) - 1), "end"]
    limite = niveau_cote(haut, bas, cote, limite_zone())
    zone = zone_offre_demande(barres, (CASCADES_VUE if zone_vue else CASCADES)[ut], cote, debut, fin, meche_min,
                              limite=limite)
    liq = niveau_liquidite(barres, cascade_de_la_liquidite((CASCADES_VUE if liquidite_vue else CASCADES)[ut]), cote, debut, fin, fin_jambe, niv["0.5"],
                           niveau_cote(haut, bas, cote, limite_liquidite()))
    return Seuil(zone=zone, liquidite=liq)


def seuils_du_range(rng: RangeTCT, df: pd.DataFrame, ut: str, barres: SourceBarres,
                    meche_min: float = MECHE_MIN) -> dict:
    """{"haut": Seuil, "bas": Seuil} : zone et liquidité de la 1re touche de chaque côté (remplacées par celles
    de la 2e touche à son retour au milieu, voir `_vie`)."""
    out = {}
    for cote in COTES:
        barre_touche, barre_milieu = rng.jambe(cote)
        out[cote] = seuil_cote(df, ut, barres, cote, barre_touche, barre_milieu, rng.haut0, rng.bas0, meche_min)
    return out
