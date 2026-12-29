# -*- coding: utf-8 -*-
"""
methode_simple.py — Ranges de la méthode du 17/12/2026 (sans BOS)
==================================================================

Règles de l'utilisateur (voir docs/REGLES.md, « Changement du 17/12/2026 ») :

  1. Une baisse (ou une hausse) de plus de 10 % depuis le point le plus haut (ou le plus bas), pas
     forcément en un seul trait du Zig Zag : depuis l'extrême opposé atteint depuis la dernière fois que
     le prix était à ce niveau.
  2. Le premier creux le plus bas de cette baisse où le prix rebondit (même sans BOS) est le bas du
     range ; le haut est le sommet du rebond. (Hausse : le sommet le plus haut, puis le creux du repli.)
  3. Le range n'existe que si le prix revient au 0,5 après le rebond (sur le repli qui suit le sommet du
     rebond). Si le prix repart au-delà du rebond sans être revenu au 0,5 : pas de range.
  4. Vue : on part de la vue où le range a été trouvé et on monte (2D, 3D, 5D, W, M) tant que le premier
     range reste visible sur le Zig Zag de la vue (le bas, puis le sommet du rebond, puis un nouveau
     creux : 2 bougies de suite dans un sens, 2 dans l'autre, puis encore 2 dans le premier sens). À la
     première vue où il disparaît, on reste sur celle d'en dessous (UI : le range disparaît en 2D, la vue
     est D).
  4 bis. Recherche (17/12/2026, 2e changement) : les ranges se cherchent sur le Zig Zag de chaque vue,
     D, 2D, 3D, 5D et W, pas seulement en D. Un range peut n'exister qu'à partir du 2D : sur IREN, en D,
     un petit rebond (04/08/26, 42,24) coupe la hausse du 29/07 (28,93) au 12/08 (49,19) ; en 2D, ce
     rebond disparaît et le range 28,93 → 49,19 apparaît.
  4 ter. Un range par premier point ET par rebond (17/12/2026, 3e changement) : deux ranges qui partent du
     même creux (ou sommet) mais vont à un rebond différent s'affichent tous les deux, chacun sur sa vue.
     ANET : creux 135,13 → 177,48 en D (mort le 05/08/26) et 135,13 → 217,41 en 5D (vivant). Deux rebonds
     à moins de 2 % de la hauteur du range l'un de l'autre sont le même sommet (MEME_SOMMET).
  5. Ensuite, sur cette vue, les règles habituelles du range (touches, déviations, décalage à la 2e
     touche, mort quand le corps d'une bougie sort de la déviation : modeles_range._vie).
"""

from __future__ import annotations

from typing import Callable, Optional

import numpy as np
import pandas as pd

import modeles_range as mr
from zigzag import Pivot, zigzag

MOUVEMENT_MIN_PCT = 0.10     # baisse (ou hausse) de plus de 10 % avant le range
VUES = ("D", "2D", "3D", "5D", "W", "M")
VUES_RECHERCHE = ("D", "2D", "3D", "5D", "W")   # vues où l'on cherche les ranges (17/12/2026)
# Vues plus petites que le D (29/12/2026) : cherchées après les autres, pour ne rien changer aux ranges déjà trouvés
# à partir du D ; un range du 4h monte ensuite de vue comme les autres (4h, 8h, D, 2D…). 8h : cryptos seulement (une
# séance de bourse dure 6 h 30 : en 8h, une action a une bougie par jour, la même qu'en D).
VUES_FINES = ("4h", "8h")
ORDRE_VUES = VUES_FINES + VUES
JOURS_VUE = {"2D": 2, "3D": 3, "5D": 5}
RECUL = 500                  # bougies D : ranges dont le bas (ou le haut) est dans les ~2 dernières années
TYPES = {"bas": "baisse", "haut": "hausse"}
MEME_SOMMET = 0.02           # deux rebonds à moins de 2 % de la hauteur du range : même sommet, même range
COLONNES = ["start", "end", "open", "high", "low", "close"]


# =============================================================================
# Bougies des vues 2D, 3D, 5D et M (à partir des bougies D)
# =============================================================================

def bougies_n_jours(jour: pd.DataFrame, n: int, crypto: bool, fuseau: str = "America/New_York") -> pd.DataFrame:
    """Bougies de n jours, comme TradingView (18/12/2026) : comptées depuis la 1re séance de chaque année
    (actions) ou depuis le 1er janvier (cryptos, jours calendaires), et coupées en fin d'année (la dernière
    bougie de l'année peut avoir moins de n jours). Avant : comptées depuis la 1re séance de l'historique,
    ce qui décalait les bougies d'un ou deux jours par rapport au graphique (AXON 3D : haut daté du 04/08/25
    au lieu du 01/08/25). La dernière bougie, si elle n'a pas encore ses n jours et que l'année n'est pas
    finie, reçoit une fin dans le futur : elle n'est pas terminée."""
    if jour.empty:
        return pd.DataFrame(columns=COLONNES)
    t = jour["start"].dt.tz_convert("UTC" if crypto else fuseau)
    annee = t.dt.year
    rang = (t.dt.dayofyear - 1) if crypto else annee.groupby(annee).cumcount()
    cle = (annee * 1000 + rang // n).to_numpy()
    g = jour.assign(_g=cle).groupby("_g", sort=True)
    out = g.agg(start=("start", "first"), end=("end", "max"), open=("open", "first"), high=("high", "max"),
                low=("low", "min"), close=("close", "last"), taille=("close", "size")).reset_index(drop=True)
    if len(out) and out["taille"].iloc[-1] < n:
        k = out.index[-1]
        an = out.at[k, "start"].tz_convert("UTC" if crypto else fuseau).year
        if crypto:
            fin = min(out.at[k, "start"] + pd.Timedelta(days=n), pd.Timestamp(f"{an + 1}-01-01", tz="UTC"))
        else:
            fin = min(out.at[k, "end"] + pd.Timedelta(days=n - int(out.at[k, "taille"])),
                      pd.Timestamp(f"{an}-12-31 16:00", tz=fuseau).tz_convert(out.at[k, "end"].tz))
        out.at[k, "end"] = max(fin, out.at[k, "end"])
    return out[COLONNES]


def bougies_mois(jour: pd.DataFrame, crypto: bool, fuseau: str = "America/New_York") -> pd.DataFrame:
    """Bougies mensuelles. Le mois en cours reçoit pour fin le début du mois suivant (pas terminé)."""
    if jour.empty:
        return pd.DataFrame(columns=COLONNES)
    ref = jour["start"] if crypto else jour["start"].dt.tz_convert(fuseau)
    mois = ref.dt.tz_localize(None).dt.to_period("M")
    g = jour.assign(_m=mois.to_numpy()).groupby("_m", sort=True)
    out = g.agg(start=("start", "first"), end=("end", "max"), open=("open", "first"), high=("high", "max"),
                low=("low", "min"), close=("close", "last")).reset_index()
    if len(out):
        dernier = out.index[-1]
        suivant = (out.at[dernier, "_m"] + 1).to_timestamp().tz_localize("UTC")
        out.at[dernier, "end"] = max(out.at[dernier, "end"], suivant)
    return out[COLONNES]


# =============================================================================
# Détection sur le Zig Zag d'une vue
# =============================================================================

def depart_du_mouvement(p: Pivot, h: np.ndarray, l: np.ndarray, recul: int = mr.RECUL_MAX) -> Optional[tuple[int, float]]:
    """Début de la baisse qui finit au creux p : le plus haut atteint depuis la dernière fois que le prix
    était plus bas que p (sur `recul` bougies au plus) ; ou l'inverse pour une hausse. (bougie, prix)."""
    j = p.barre - 1
    limite = max(0, p.barre - recul)
    if p.type == "bas":
        while j >= limite and l[j] >= p.prix:
            j -= 1
        if j + 1 >= p.barre:
            return None
        d = j + 1 + int(np.argmax(h[j + 1:p.barre]))
        return d, float(h[d])
    while j >= limite and h[j] <= p.prix:
        j -= 1
    if j + 1 >= p.barre:
        return None
    d = j + 1 + int(np.argmin(l[j + 1:p.barre]))
    return d, float(l[d])


def candidats(df: pd.DataFrame, pivots: list[Pivot], recul: int = RECUL,
              mouvement_min: float = MOUVEMENT_MIN_PCT, jambe_min: float = mr.JAMBE_MIN,
              recul_mouvement: int = mr.RECUL_MAX) -> list[tuple]:
    """Ranges de la méthode sur le Zig Zag d'une vue : [(premier point, sommet (ou creux) du rebond,
    (bougie, prix) du début du mouvement, baisse ou hausse)]. `recul` et `recul_mouvement` sont comptés
    en bougies de cette vue.

    Premier point : un creux du Zig Zag, plus bas point d'une baisse de plus de `mouvement_min` (depuis le
    plus haut atteint depuis la dernière fois que le prix était à ce niveau) ; ou l'inverse pour une
    hausse. Le range est retenu quand le prix revient au 0,5 après le rebond."""
    h, l = df["high"].to_numpy(float), df["low"].to_numpy(float)
    n = len(h)
    out = []
    for k, p in enumerate(pivots):
        if p.barre < n - recul or k + 1 >= len(pivots):
            continue
        mv = depart_du_mouvement(p, h, l, recul_mouvement)
        if mv is None or mv[1] <= 0:
            continue
        ampleur = (1 - p.prix / mv[1]) if p.type == "bas" else (p.prix / mv[1] - 1)
        if ampleur < mouvement_min:
            continue
        r = pivots[k + 1]                           # sommet (ou creux) du rebond
        mid = (p.prix + r.prix) / 2
        valide = False
        for t in range(r.barre + 1, n):
            if (r.type == "haut" and h[t] > r.prix) or (r.type == "bas" and l[t] < r.prix):
                break                               # le rebond repart plus loin sans retour au 0,5 : pas de range
            if (r.type == "haut" and l[t] <= mid) or (r.type == "bas" and h[t] >= mid):
                valide = True                       # retour au 0,5
                break
        if not valide or abs(r.prix / p.prix - 1) < jambe_min:
            continue
        out.append((p, r, mv, ampleur))
    return out


# =============================================================================
# Vue et suivi du range
# =============================================================================

def _meme_prix(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(abs(a), abs(b), 1.0)


def nouveau_range(vus: dict, a: Pivot, b: Pivot) -> bool:
    """Un range par premier point et par rebond. `vus` : {(type, prix du premier point): [rebonds gardés]},
    mis à jour ici. False : ce range (même premier point, rebond à moins de MEME_SOMMET de la hauteur d'un
    rebond déjà gardé) a déjà été trouvé sur une vue plus petite."""
    rebonds = vus.setdefault((a.type, a.prix), [])
    if any(abs(b.prix - r) <= MEME_SOMMET * abs(b.prix - a.prix) for r in rebonds):
        return False
    rebonds.append(b.prix)
    return True


def vues_du_trait(pivots: dict, a: Pivot, b: Pivot) -> tuple:
    """Vues (4h → M) où le Zig Zag a le même trait que le range : le premier point puis le rebond, au même
    prix (18/12/2026, pour mesurer si un trait vu sur plusieurs vues est plus fiable)."""
    out = []
    for ut in ORDRE_VUES:
        pv = pivots.get(ut) or []
        if any(pv[i].type == a.type and _meme_prix(pv[i].prix, a.prix) and pv[i + 1].type == b.type
               and _meme_prix(pv[i + 1].prix, b.prix) for i in range(len(pv) - 1)):
            out.append(ut)
    return tuple(out)


def debute_par_un_bos(pivots: list[Pivot], a: Pivot, b: Pivot) -> Optional[bool]:
    """Le range débute-t-il par un BOS (essai du 18/12/2026, HRL W) ? Son point haut (le premier point pour une
    hausse, le rebond pour une baisse) dépasse le dernier sommet du Zig Zag de la vue d'avant lui. Vaut pour
    tout le range (les deux côtés). HRL W : 19,93 → 23,97, le sommet 23,97 ne dépasse pas le sommet d'avant
    (29,54) : pas de BOS ; 25,16 (23/02/26) dépasse 23,97 : BOS. None : pas de sommet avant."""
    point = a if a.type == "haut" else b
    avant = [p for p in pivots if p.type == "haut" and p.barre < point.barre]
    if not avant:
        return None
    return point.prix > avant[-1].prix


def choisir_vue(series: dict, pivots: dict, a: Pivot, b: Pivot, depart: str = "D") -> tuple[str, Pivot, Pivot]:
    """Vue la plus haute (4h → 8h → D → 2D → 3D → 5D → W → M), à partir de la vue `depart` où le range a été
    trouvé, où le premier range reste visible sur le Zig Zag : le premier point, le sommet (ou creux) du
    rebond juste après, puis un nouveau point. On s'arrête à la première vue où il disparaît. Renvoie
    (vue, premier point, rebond) sur cette vue."""
    choix = (depart, a, b)
    for ut in ORDRE_VUES[ORDRE_VUES.index(depart) + 1:]:
        if ut in VUES_FINES and ut not in pivots:
            continue                               # pas de 8h pour une action : du 4h on passe au D
        pv = pivots.get(ut)
        if not pv or series.get(ut) is None or len(series[ut]) < 10:
            break
        trouve = None
        for i in range(len(pv) - 2):
            if (pv[i].type == a.type and _meme_prix(pv[i].prix, a.prix) and pv[i + 1].type == b.type
                    and _meme_prix(pv[i + 1].prix, b.prix)):
                trouve = (pv[i], pv[i + 1])
                break
        if trouve is None:
            break
        choix = (ut, *trouve)
    return choix


def ordre_depuis(vue: pd.DataFrame, *petites: Optional[pd.DataFrame]) -> Callable[[str, int, float], Optional[bool]]:
    """ordre(cote, bougie, niveau) : dans la bougie `bougie` de `vue`, la mèche atteint-elle `niveau` après
    l'extrême de la bougie (le plus haut pour le côté haut, le plus bas pour le côté bas) ? On regarde les
    bougies d'une unité plus petite (`petites`, de la plus grande à la plus petite : D puis 4h) ; si
    l'extrême et le niveau tombent dans la même petite bougie, on passe à l'unité suivante. None : on ne
    sait pas (pas de cours assez fins)."""
    def ordre(cote: str, barre: int, niveau: float) -> Optional[bool]:
        return _ordre(cote, vue["start"].iloc[barre], vue["end"].iloc[barre], niveau, petites)
    return ordre


def _ordre(cote: str, debut, fin, niveau: float, petites: tuple) -> Optional[bool]:
    if not petites:
        return None
    p, reste = petites[0], petites[1:]
    if p is None or len(p) == 0:
        return _ordre(cote, debut, fin, niveau, reste)
    x = p[(p["start"] >= debut) & (p["start"] < fin)]
    if len(x) == 0:
        return _ordre(cote, debut, fin, niveau, reste)
    hi, lo = x["high"].to_numpy(float), x["low"].to_numpy(float)
    if cote == "haut":
        e = int(np.argmax(hi))
        apres, meme = bool((lo[e + 1:] <= niveau).any()), lo[e] <= niveau
    else:
        e = int(np.argmin(lo))
        apres, meme = bool((hi[e + 1:] >= niveau).any()), hi[e] >= niveau
    if apres:
        return True
    if meme:
        return _ordre(cote, x["start"].iloc[e], x["end"].iloc[e], niveau, reste)
    return False


def range_sur_vue(df: pd.DataFrame, pivots: list[Pivot], a: Pivot, b: Pivot, type_range: str,
                  seuils: Optional[Callable[[mr.RangeTCT], Optional[dict]]] = None,
                  recalcul: Optional[Callable] = None,
                  ordre: Optional[Callable[[str, int, float], Optional[bool]]] = None,
                  retour_meche: Optional[bool] = None) -> Optional[mr.RangeTCT]:
    """Rejoue le range (premier point a, rebond b) sur la vue choisie, avec les règles habituelles.
    `ordre` et `retour_meche` : retour au 0,5 par la mèche (modeles_range.RETOUR_PAR_MECHE)."""
    o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    n = len(c)
    haut0, bas0 = max(a.prix, b.prix), min(a.prix, b.prix)
    mid = (haut0 + bas0) / 2
    j = None
    for t in range(b.barre + 1, n):
        if (b.type == "haut" and h[t] > b.prix) or (b.type == "bas" and l[t] < b.prix):
            return None
        if (b.type == "haut" and l[t] <= mid) or (b.type == "bas" and h[t] >= mid):
            j = t
            break
    if j is None:
        return None
    v = max(j, b.confirme)
    croise = a.barre + 1
    while croise < b.barre and not ((a.type == "bas" and h[croise] >= mid) or (a.type == "haut" and l[croise] <= mid)):
        croise += 1
    k = next((i for i, q in enumerate(pivots) if q.barre == a.barre and q.type == a.type), None)
    mv = mr.mouvement_vers(pivots, k, h, l) if k is not None else None
    rng = mr.RangeTCT(a=a, b=b, milieu_atteint=j, validation=v, croisement_a=croise, haut0=haut0, bas0=bas0,
                      mouvement=mv, type_range=type_range)
    mr._vie(rng, o, h, l, c, None, pivots=pivots, ordre=ordre, retour_meche=retour_meche)
    if rng.mort is not None and rng.mort <= v:
        return None                                # mort avant d'être validé
    if seuils is not None:
        s_ = seuils(rng)
        if s_:
            mr._vie(rng, o, h, l, c, s_, recalcul, pivots=pivots, ordre=ordre, retour_meche=retour_meche)
    return rng


def petites_unites(series: dict, ut: str) -> tuple:
    """Unités plus petites qu'une vue, pour l'ordre dans une bougie : D puis 4h (4h seulement pour le D et le 8h,
    rien pour le 4h)."""
    if ut == "4h":
        return ()
    return (series.get("4h"),) if ut in ("8h", "D") else (series.get("D"), series.get("4h"))


def ranges_methode(series: dict, seuils_vue: Optional[Callable] = None,
                   recalcul_vue: Optional[Callable] = None, recul: int = RECUL,
                   fines: tuple = ()) -> list[tuple[str, mr.RangeTCT, float]]:
    """Tous les ranges de la méthode pour un actif : [(vue, range, baisse ou hausse avant le range)].
    `series` : {vue: bougies terminées}. `seuils_vue(vue, df)` et `recalcul_vue(vue, df)` renvoient les
    fonctions de zone et de liquidité de chaque vue (None : sans zone ni liquidité).

    Les ranges se cherchent sur chaque vue de VUES_RECHERCHE (D d'abord), puis on monte de vue à partir
    de celle-ci. `recul` est compté en bougies D et ramené à chaque vue (même durée). Un même range
    trouvé sur plusieurs vues n'est gardé qu'une fois, sur la vue choisie à partir de la plus petite où il
    a été trouvé : s'il disparaît en 3D puis réapparaît en W, il reste en 2D (règle de l'UI). Même range :
    même premier point et même rebond (nouveau_range). Une vue plus haute qui relie le même bas à un
    autre rebond donne un 2e range, affiché lui aussi (ANET, 17/12/2026).

    `fines` (VUES_FINES pour le scanner depuis le 29/12/2026) : vues plus petites que le D, cherchées à la fin."""
    d = series["D"]
    if len(d) < 30:
        return []
    pivots = {}
    for ut, x in series.items():
        if (ut in VUES or ut in fines) and x is not None and len(x) >= 10:
            pivots[ut] = zigzag(x["high"].to_numpy(float), x["low"].to_numpy(float), x["close"].to_numpy(float),
                                x["open"].to_numpy(float))
    out = []
    vus: dict = {}
    for ut0 in VUES_RECHERCHE + tuple(fines):
        x = series.get(ut0)
        if x is None or ut0 not in pivots:
            continue
        # bougies de la vue par bougie D (4h et 8h : historique plus court, on compte sur la même période)
        f = len(x) / (max(1, int((d["start"] >= x["start"].iloc[0]).sum())) if ut0 in fines else len(d))
        for a, b, _mv, ampleur in candidats(x, pivots[ut0], max(10, round(recul * f)),
                                            recul_mouvement=max(10, round(mr.RECUL_MAX * f))):
            if not nouveau_range(vus, a, b):
                continue
            ut, a_ut, b_ut = choisir_vue(series, pivots, a, b, ut0)
            df = series[ut]
            rng = range_sur_vue(df, pivots[ut], a_ut, b_ut, TYPES[a.type],
                                seuils_vue(ut, df) if seuils_vue else None,
                                recalcul_vue(ut, df) if recalcul_vue else None,
                                ordre_depuis(df, *petites_unites(series, ut)))
            if rng is not None:
                rng.vues = vues_du_trait(pivots, a, b)
                rng.bos_debut = debute_par_un_bos(pivots[ut], a_ut, b_ut)
                out.append((ut, rng, ampleur))
    return out
