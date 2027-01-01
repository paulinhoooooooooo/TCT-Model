# -*- coding: utf-8 -*-
"""
backtest_bos.py — Essai sur l'historique : où placer le BOS de la 3e touche (01/01/2027, cas Q)
================================================================================================

Mêmes ranges, zones, liquidités et 3es touches que le scanner ; seul le BOS change. Actions seulement (accumulations).

  - « actuel »      : 1er sommet trouvé en descendant depuis la vue D (range 2D, 3D, 5D) ou la vue du range ;
  - « premier »     : la même chose en partant toujours de la vue du range ;
  - « premier-025 » : idem, mais le sommet doit être sous le 0,25 du range (sinon on descend) ;
  - « meme-vue »    : après un nouveau plus bas, on descend jusqu'à la vue du BOS déjà trouvé (Q : 109,02) ;
  - « dernier-X »   : le sommet le plus bas de toutes les vues, de celle du range jusqu'à X (1h, 30m, 15m ou 5m) : le
                      dernier BOS formé ;
  - « …-3pc »       : chaque règle, mais le BOS doit être à au moins 3 % au-dessus du point bas : un sommet plus proche ne
                      compte pas. « dernier-X » : on remonte alors à une vue plus haute, dont le sommet est plus haut ;
                      les autres règles prennent le sommet suivant de la même vue, sinon descendent.

Suivi en bougies de 5 min, de la prise de la cible à la sortie. Le suivi en bougies D de backtest_rr.py ne voit pas un BOS
cassé puis un nouveau plus bas dans la même journée : avec un BOS de petite vue, il oublierait des trades perdus.
À chaque nouveau plus bas, le BOS est recherché (et gardé s'il est plus bas) avec les seuls sommets déjà validés à ce
moment-là. Entrée au BOS (ou à l'ouverture si elle est au-dessus), stop sous le 3e point, objectif en haut du range.

Reprise (colonne « essai » : 2, 3…) : le BOS est cassé, puis le prix refait un plus bas avant le 0,5 et dans le temps. Le modèle
repart avec un sommet que le prix n'a pas dépassé depuis qu'il s'est formé (Q : 109,74 du 22/12 touché le 24/12, puis
sommet du 28/12 à 109,75, jamais touché).

Deux façons de suivre :
  - en direct : le BOS change dès qu'un nouveau sommet compte ;
  - « -matin » : l'ordre est posé chaque matin avec le BOS et le stop connus à la clôture de la veille, et ne bouge pas de
    la journée, comme avec la notification du scanner.

« precis-X » (et « precis-X-matin ») : le BOS actuel, suivi en 5 min, avec les zones et liquidités de la règle X de
backtest_rr.py.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd

import modeles_range as mr
import scanner_ranges as sr
from zigzag import zigzag

CINQ_MIN = 5 * 60 * 10 ** 9
JOUR = 86400 * 10 ** 9
CONTEXTE = 30                       # bougies avant la 2e touche, comme modeles_range.chercher_bos
ESSAIS = 5                          # entrées au plus sur un même modèle

# nom : (vue de départ = celle du range, limite dans le range, méthode, plus petite vue, écart minimum avec le point bas)
_BASE = {"bos-actuel": (False, 0.5, "premier", "5m"), "bos-premier": (True, 0.5, "premier", "5m"),
         "bos-premier-025": (True, 0.25, "premier", "5m"), "bos-meme-vue": (False, 0.5, "meme-vue", "5m"),
         "bos-dernier-1h": (True, 0.5, "dernier", "1h"), "bos-dernier-30m": (True, 0.5, "dernier", "30m"),
         "bos-dernier-15m": (True, 0.5, "dernier", "15m"), "bos-dernier-5m": (True, 0.5, "dernier", "5m")}
REGLES_BOS = {n + x + s: v + (ecart,) for s in ("", "-matin") for x, ecart in (("", 0.0), ("-3pc", 0.03)) for n, v in _BASE.items()}
PRECIS = {f"precis-{g}{s}": g for g in ("liquidite-0.5", "zone-0.5", "sans-limite", "range-devie-0.25") for s in ("", "-matin")}


def _ns(s) -> np.ndarray:
    return pd.to_datetime(s, utc=True).dt.tz_localize(None).to_numpy("datetime64[ns]").astype("int64")


def _t(x) -> int:
    return int(np.datetime64(pd.Timestamp(x).tz_convert("UTC").tz_localize(None), "ns").astype("int64"))


def _iso(ns: int) -> str:
    return pd.Timestamp(int(ns), tz="UTC").isoformat()


class Cours:
    """Bougies de 5 min d'une action (toute la période) et bougies de chaque vue, en tableaux."""

    def __init__(self, actif: "sr.Actif", cinq: pd.DataFrame):
        self.actif, self.cinq, self._vues = actif, cinq, {}
        self.t = _ns(cinq["t"])
        self.o, self.h, self.l, self.c = (cinq[x].to_numpy(float) for x in ("open", "high", "low", "close"))
        # séance de chaque bougie (la séance de New York tient dans un jour UTC), et 1re bougie de chaque séance
        self.seance = np.cumsum(np.r_[0, np.diff(self.t // JOUR) != 0]) if len(self.t) else np.array([], int)
        self.debuts = np.flatnonzero(np.r_[True, np.diff(self.seance) != 0]) if len(self.t) else np.array([], int)

    def vue(self, ut: str) -> tuple:
        if ut not in self._vues:
            df = (sr.terminees(sr.agreger(self.cinq, sr.MINUTES[ut], True), self.actif.maintenant) if ut in sr.MINUTES
                  else self.actif.serie(ut))
            self._vues[ut] = (_ns(df["start"]), _ns(df["end"]), *(df[x].to_numpy(float) for x in ("open", "high", "low", "close")))
        return self._vues[ut]


class Sommets:
    """Sommets du Zig Zag d'une vue après la 2e touche. Un pivot ne dépend que des bougies jusqu'à sa validation : un seul
    calcul sert à toutes les dates."""

    def __init__(self, cours: Cours, ut: str, debut2: int, fin2: int, fin: int):
        st, en, o, h, l, c = cours.vue(ut)
        self.ut, self.st, self.en, self.k2 = ut, st, en, None
        a, b = np.searchsorted(st, [debut2, fin2])
        if a >= b:
            return
        self.k2 = k2 = int(a + np.argmin(l[a:b]))
        d, n = max(int(np.searchsorted(st, debut2 - 10 * JOUR)), k2 - CONTEXTE), int(np.searchsorted(st, fin))
        piv = [p for p in zigzag(h[d:n], l[d:n], c[d:n], o[d:n], **mr._plat("bas")) if p.type == "haut" and p.barre + d > k2]
        self.barre = np.array([p.barre + d for p in piv], int)
        self.conf = np.array([p.confirme + d for p in piv], int)
        self.prix = np.array([p.prix for p in piv], float)
        # 1re bougie de 5 min, après celle du sommet, dont la mèche atteint son prix (la fin des cours s'il n'y en a pas)
        suite = np.searchsorted(cours.t, en[self.barre])
        m = int(np.searchsorted(cours.t, fin))
        self.franchi = np.array([next((i + x for x in [_premier(cours.h[i:m] >= q)] if x is not None), len(cours.t))
                                 for i, q in zip(suite, self.prix)], int)

    def barre_du(self, t: int) -> int:
        return int(np.searchsorted(self.st, t, side="right")) - 1

    def valide_plus_tard(self, t_bas: int, maintenant: int) -> Optional[int]:
        """Fin de la bougie du plus bas, si elle valide un sommet qu'on ne connaît pas encore."""
        if self.k2 is None:
            return None
        kp = self.barre_du(t_bas)
        return int(self.en[kp]) if self.en[kp] > maintenant and ((self.conf == kp) & (self.barre < kp)).any() else None

    def bos(self, t_bas: int, maintenant: int, limite: float, mini: float = 0.0,
            i_connu: Optional[int] = None) -> Optional[tuple]:
        """Règle du 19/12/2026 (modeles_range.bos_dans_la_jambe) : sommet le plus haut entre la 2e touche et le 3e point
        (le plus bas, à `t_bas`), puis sommet le plus bas après lui, entre `mini` et `limite`. (prix, vue, début de la
        bougie). `i_connu` (reprise) : sans les sommets déjà dépassés avant cette bougie de 5 min."""
        if self.k2 is None:
            return None
        kp = self.barre_du(t_bas)
        ok = np.flatnonzero((self.barre < kp) & (self.conf <= kp) & (self.en[self.conf] <= maintenant)) if len(self.barre) else []
        if not len(ok):
            return None
        top = self.barre[ok[np.argmax(self.prix[ok])]]
        ok = ok[(self.barre[ok] > top) & (self.prix[ok] <= limite) & (self.prix[ok] >= mini)]
        if i_connu is not None:
            ok = ok[self.franchi[ok] >= i_connu]
        if not len(ok):
            return None
        k = ok[::-1][np.argmin(self.prix[ok][::-1])]                # à prix égal, le plus récent
        return float(self.prix[k]), self.ut, int(self.st[self.barre[k]])


def choisir(methode: str, cascade: list, trouves: dict, actuel: Optional[tuple], mini: float = 0.0) -> Optional[tuple]:
    """BOS donné par la règle, parmi les sommets `trouves` ({vue: (prix, vue, date)}) ; `actuel` : le BOS déjà trouvé ;
    « dernier » : le plus bas des sommets à partir de `mini`, un par vue."""
    vus = [trouves[u] for u in cascade if trouves.get(u) is not None]
    if methode == "dernier":
        return min((x for x in vus if x[0] >= mini), key=lambda x: x[0], default=None)
    if methode == "meme-vue" and actuel is not None:
        plus_haut = cascade[:cascade.index(actuel[1]) + 1]
        return next((x for x in vus if x[1] in plus_haut and x[0] < actuel[0]), None)
    return vus[0] if vus else None


def _premier(masque: np.ndarray) -> Optional[int]:
    return int(np.argmax(masque)) if masque.any() else None


def _cassure(cours: Cours, debut: int, fin: int, bos: float, plus_bas: float) -> Optional[tuple]:
    """1re bougie de [debut, fin) dont la mèche atteint le BOS : (bougie, plus bas à ce moment, stop touché aussitôt). Si la
    bougie fait aussi un nouveau plus bas : bougie verte ouverte sous le BOS = d'abord le bas, puis le BOS ; sinon le BOS
    d'abord, et le stop est touché dans la même bougie."""
    k = _premier(cours.h[debut:fin] >= bos)
    if k is None:
        return None
    k += debut
    if cours.l[k] < plus_bas:
        if cours.c[k] >= cours.o[k] and cours.o[k] < bos:
            return k, float(cours.l[k]), False
        return k, plus_bas, True
    return k, plus_bas, False


def suivre_en_direct(cours: Cours, etats: list, i_fin: int, regle: tuple, cascade: list,
                     depart: Optional[int] = None) -> Optional[dict]:
    """Entrée d'une règle, le BOS étant refait dès qu'on en sait plus. `etats` : [(1re bougie où l'état est connu, bougie
    du plus bas, {(limite, écart, reprise): {vue: BOS}})]. `depart` : bougie où le stop de l'entrée d'avant est touché
    (reprise)."""
    _, limite, methode, _, ecart = regle
    cle = (limite, 0.0 if methode == "dernier" else ecart, depart is not None)
    bos = None
    for n, (i0, i_bas, trouves) in enumerate(etats):
        if depart is not None and i0 <= depart:
            continue
        r = choisir(methode, cascade, trouves[cle], bos, float(cours.l[i_bas]) * (1 + ecart))
        if r is not None and (bos is None or r[0] < bos[0]):
            bos = r
        i1 = etats[n + 1][0] if n + 1 < len(etats) else i_fin
        if bos is None or i1 <= i0:
            continue
        x = _cassure(cours, i0, i1, bos[0], float(cours.l[i_bas]))
        if x is not None:
            return {"k": x[0], "bos": bos, "p3": x[1], "i_bas": x[0] if x[1] < cours.l[i_bas] else i_bas, "touche": x[2]}
    return None


def suivre_au_matin(cours: Cours, etats: list, i_fin: int, regle: tuple, cascade: list,
                    depart: Optional[int] = None) -> Optional[dict]:
    """Entrée d'une règle quand le BOS et le stop sont refaits une fois par jour, sur les séances terminées, comme le
    scanner : l'ordre est posé le matin et ne bouge pas de la journée. Modèle caché (pas d'ordre) si le BOS est déjà cassé :
    le jour de la 3e touche, par une mèche après le plus bas ; ensuite, par la clôture du jour du nouveau plus bas.
    `depart` : bougie où le stop de l'entrée d'avant est touché (reprise à partir du lendemain)."""
    _, limite, methode, _, ecart = regle
    cle = (limite, 0.0 if methode == "dernier" else ecart, depart is not None)
    bos, vu, premier = None, None, depart is None
    for s in range(cours.seance[etats[0][1] if depart is None else depart] + 1, cours.seance[-1] + 1):
        j0, j1 = int(cours.debuts[s]), int(cours.debuts[s + 1]) if s + 1 < len(cours.debuts) else len(cours.t)
        if j0 >= i_fin:
            return None
        etat = [x for x in etats if x[0] <= j0][-1]
        if etat is not vu:
            r = choisir(methode, cascade, etat[2][cle], bos, float(cours.l[etat[1]]) * (1 + ecart))
            if r is not None and (bos is None or r[0] < bos[0]):
                bos = r
                if (cours.h[etat[1] + 1:j0].max(initial=-np.inf) if premier else cours.c[j0 - 1]) >= bos[0]:
                    return None
            vu = etat
        if bos is None:
            continue
        premier = False
        x = _cassure(cours, j0, min(j1, i_fin), bos[0], float(cours.l[etat[1]]))
        if x is not None:                                            # le stop reste celui du matin
            return {"k": x[0], "bos": bos, "p3": float(cours.l[etat[1]]), "i_bas": etat[1], "touche": x[2]}
    return None


def entrees(suivre, cours: Cours, etats: list, i_fin: int, regle: tuple, cascade: list) -> list:
    """Toutes les entrées d'un modèle : la première, puis une reprise à chaque stop touché avant la fin du modèle."""
    liste, depart = [], None
    while len(liste) < ESSAIS and (x := suivre(cours, etats, i_fin, regle, cascade, depart)) is not None:
        liste.append(x)
        j = 0 if x["touche"] else _premier(cours.l[x["k"] + 1:i_fin] < x["p3"])
        if j is None:
            break
        depart = x["k"] if x["touche"] else x["k"] + 1 + j
    return liste


def etats_du_bos(cours: Cours, vues: dict, i_prise: int, i_fin: int, limites: dict, ecarts: set) -> list:
    """Ce qu'on sait à chaque nouveau plus bas à partir de la prise, et à la fin de la bougie de ce plus bas quand elle
    valide un sommet."""
    bas = cours.l[i_prise:i_fin]
    creux = i_prise + np.flatnonzero(np.r_[True, bas[1:] < np.minimum.accumulate(bas)[:-1]])
    etats = []
    for n, i in enumerate(creux):
        suivant = creux[n + 1] if n + 1 < len(creux) else i_fin
        t_bas, connu = int(cours.t[i]), int(cours.t[i]) + CINQ_MIN
        quand = {(i + 1, connu)}
        for v in vues.values():
            f = v.valide_plus_tard(t_bas, connu)
            if f is not None and (k := int(np.searchsorted(cours.t, f))) <= suivant and k < i_fin:
                quand.add((k, f))
        for k, m in sorted(quand):
            etats.append((k, int(i), {(lim, e, rep): {u: v.bos(t_bas, m, prix, float(cours.l[i]) * (1 + e), k if rep else None)
                                                         for u, v in vues.items()}
                                       for lim, prix in limites.items() for e in ecarts for rep in (False, True)}))
    return etats


def trades_bos(actif: "sr.Actif", ln: dict, regles: tuple, cours: Cours, note_min: float) -> dict:
    """{règle: [trades]} pour une ligne du rapport (un range) : mêmes filtres que backtest_rr.trades_de_la_ligne (à l'heure,
    note, stop à 15 % au plus), vérifiés avec ce qu'on sait au moment de la cassure."""
    out: dict = {}
    ut = ln["ut"]
    e, attente, c_ts = ln.get("bas_ecart_touches_12"), ln.get("bas_attente_3e"), ln.get("bas_touche3_ts")
    if ut == sr.VUE_TROP_LONGUE or ln["bas_touches"] < 3 or c_ts is None or any(x is None or pd.isna(x) for x in (e, attente)):
        return out
    df = actif.serie(ut)
    b2 = len(df) - 1 - int(attente)
    st, en = _ns(df["start"]), _ns(df["end"])
    haut, bas = float(ln.get("bas_range_haut", ln["haut"])), float(ln.get("bas_range_bas", ln["bas"]))
    milieu = (haut + bas) / 2
    zb, zh, lq = (ln.get(f"bas_{x}", np.nan) for x in ("zone_bas", "zone_haut", "liquidite"))
    cible3 = mr.Seuil(zone=None if pd.isna(zh) else mr.Zone("", zb, zh, None),
                      liquidite=None if pd.isna(lq) else mr.Liquidite("", lq, None)).prix("bas", bas, milieu)
    c = int(np.searchsorted(st, _t(c_ts)))
    i3, i3f = (int(x) for x in np.searchsorted(cours.t, [st[c], en[c]]))
    if i3 >= i3f:
        return out
    k = _premier(cours.l[i3:i3f] <= cible3)
    i_prise = i3 + (k if k is not None else int(np.argmin(cours.l[i3:i3f])))
    limite_temps = b2 + int(e)                                       # dernière bougie de la vue où le BOS peut casser
    i_fin = int(np.searchsorted(cours.t, en[limite_temps])) if limite_temps < len(en) else len(cours.t)
    k = _premier(cours.h[i_prise + 1:i_fin] >= milieu)               # retour au 0,5 : le modèle est joué
    i_fin = i_fin if k is None else i_prise + 2 + k
    if i_fin <= i_prise + 1:
        return out
    cascades = {d: (mr.CASCADES_BOS_VUE if d else mr.CASCADES_BOS).get(ut, mr.CASCADES_BOS["D"]) for d in (False, True)}
    fin = int(cours.t[i_fin - 1]) + CINQ_MIN
    vues = {u: Sommets(cours, u, int(st[b2]), int(en[b2]), fin) for u in dict.fromkeys(cascades[True] + cascades[False])}
    etats = etats_du_bos(cours, vues, i_prise, i_fin, {x: bas + x * (haut - bas) for x in (0.25, 0.5)},
                         {0.0} | {REGLES_BOS[g][4] for g in regles})
    cible, p2 = float(ln["range_haut_prix"]), float(ln["bas_touche2_prix"])
    for nom in dict.fromkeys(g.removesuffix("-matin") for g in regles):
        regle = REGLES_BOS[nom]
        cascade = cascades[regle[0]]
        cascade = cascade[:cascade.index(regle[3]) + 1]
        for g, f in ((nom, suivre_en_direct), (nom + "-matin", suivre_au_matin)):
            for essai, x in enumerate(entrees(f, cours, etats, i_fin, regle, cascade) if g in regles else (), 1):
                t = _trade(actif, ln, cours, x, st, b2, e, (haut, bas, zh, cible3, cible, p2), note_min)
                if t is not None:
                    out.setdefault(g, []).append({**t, "essai": essai, "prise_a": _iso(cours.t[i_prise])})
    return out


def _trade(actif: "sr.Actif", ln: dict, cours: Cours, x: dict, st: np.ndarray, b2: int, e: float,
           prix: tuple, note_min: float) -> Optional[dict]:
    """Une entrée avec ses niveaux et ses sorties, ou None si elle ne passe pas les filtres."""
    haut, bas, zh, cible3, cible, p2 = prix
    k, p3, (bos, bos_ut, bos_le) = x["k"], x["p3"], x["bos"]
    b3 = int(np.searchsorted(st, cours.t[x["i_bas"]], side="right")) - 1
    note = max(0.0, sr.note_touche_faite(e, b3 - b2, ln["bas_gain"]) - sr.malus_cible("bas", cible3, haut, bas, zh))
    if not note >= note_min or not p3 < bos < cible or bos / p3 - 1 > sr.SL_MAX:
        return None
    entree = max(bos, float(cours.o[k]))
    t = {"actif": ln["actif"], "classe": ln["classe"], "ut": ln["ut"], "cote": "bas", "range": sr._range_txt(ln), "bos": bos,
         "bos_ut": bos_ut, "casse": pd.Timestamp(int(cours.t[k]), tz="UTC").tz_convert(sr.NY).date().isoformat(),
         "p2": p2, "p3": p3, "cible": cible, "entree": entree, "note": note, "cible3": cible3,
         "cible3_pos": (cible3 - bas) / (haut - bas), "bos_pos": (bos - bas) / (haut - bas), "bos_le": _iso(bos_le),
         "casse_a": _iso(cours.t[k]), "p3_a": _iso(cours.t[x["i_bas"]])}
    for s, sl in (("", min(p2, p3)), ("_2e", p2), ("_3e", p3)):
        t.update(_sortie(cours, k, bos, entree, sl, cible, x["touche"] and s == "_3e", s))
    t["rr_reel"] = (cible - entree) / (entree - t["stop"]) if entree > t["stop"] else np.nan
    t["r_reel"] = t["rr_reel"] if t["issue"] == "gagné" else -1.0 if t["issue"] == "perdu" else np.nan
    return t


def _sortie(cours: Cours, k: int, bos: float, entree: float, sl: float, cible: float, touche: bool, s: str) -> dict:
    """Objectif ou stop en premier, en 5 min, à partir de la bougie qui suit l'entrée (dans celle de l'entrée, seul
    l'objectif compte, ou le stop si `touche`) ; les deux dans la même bougie = perdu ; ouverture sous le stop = sortie à
    l'ouverture."""
    if not sl < min(bos, entree):
        return {f"stop{s}": sl, f"rr{s}": np.nan, f"issue{s}": "stop au-delà de l'entrée", f"sortie{s}": np.nan,
                f"risque{s}": np.nan, f"jours{s}": np.nan, f"r{s}": np.nan}
    issue, j, prix = "en cours", None, np.nan
    if touche:
        issue, j, prix = "perdu", k, sl
    elif cours.h[k] >= cible:
        issue, j, prix = "gagné", k, cible
    else:
        a, b = _premier(cours.l[k + 1:] < sl), _premier(cours.h[k + 1:] >= cible)
        if a is not None and (b is None or a <= b):
            issue, j = "perdu", k + 1 + a
            prix = min(float(cours.o[j]), sl)
        elif b is not None:
            issue, j, prix = "gagné", k + 1 + b, cible
    rr = (cible - bos) / (bos - sl)
    return {f"stop{s}": sl, f"rr{s}": rr, f"issue{s}": issue, f"sortie{s}": prix, f"risque{s}": bos / sl - 1,
            f"jours{s}": int(cours.seance[j] - cours.seance[k]) if j is not None else np.nan,
            f"r{s}": rr if issue == "gagné" else -1.0 if issue == "perdu" else np.nan}
