# -*- coding: utf-8 -*-
"""
comparer_vues.py — Essais sur l'historique de deux façons de suivre les ranges (17/12/2026)
==========================================================================================

Méthode sans BOS (methode_simple.py) : chaque range est cherché sur les vues D, 2D, 3D, 5D et W.

  --essai vues   : compter les touches sur la vue la plus haute où le range reste visible (règle actuelle)
                   ou sur la vue où le range a été trouvé (la plus petite) ;
  --essai retour : retour au 0,5 actuel, ou par la mèche (modeles_range.RETOUR_PAR_MECHE, cas PEPE) :
                   mesuré sur le range décalé dès le retour dans le range, et dans la bougie même de la
                   touche grâce à l'unité plus petite (D, puis 4h pour les cryptos ; pas de 4h sur 10 ans
                   pour les actions).

Pour chaque 3e touche à l'heure (attente 2e → 3e touche ≤ écart 1re → 2e), on regarde la suite sur la
même vue : le prix va-t-il au 0,5, puis de l'autre côté du range, avant que le range meure de ce côté
(corps d'une bougie au-delà de -0,3 ou 1,3) ? Une bougie qui fait les deux compte comme perdue.
Pas de zone ni de liquidité ici (pas de cours intraday) : la 3e touche doit atteindre l'extrême.

Gain en R : entrée au niveau du côté touché, arrêt à la déviation (0,3 de la hauteur), objectif au 0,5
(+1,67 R) ou de l'autre côté (+3,33 R).

  --essai note   : pour la note des modèles (17/12/2026). À chaque bougie où un modèle attend sa 3e touche
                   (2 touches + retour au 0,5, à l'heure, comme dans la notification), on note la situation
                   (temps restant, distance à la cible, volatilité, note actuelle…) et la suite : le modèle
                   va-t-il au bout (3e touche à l'heure, puis retour au 0,5 avant la mort) ?
                   Résultat : situations.csv.gz et un résumé par note actuelle, temps écoulé, côté, vue.

Usage (GitHub, secrets Alpaca) : python scanner/comparer_vues.py --essai retour --sortie outputs/comparaison
"""

from __future__ import annotations

import argparse
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from typing import Optional

import numpy as np
import pandas as pd

import alpaca as ap
import methode_simple as ms
import modeles_range as mr
import scanner_ranges as sr
from zigzag import zigzag

# Essais : {mode: (titre, vue suivie, retour au 0,5 par la mèche)}
ESSAIS = {
    "vues": {"haute": ("Vue la plus haute (actuelle)", "haute", False),
             "trouvee": ("Vue où le range est trouvé", "trouvee", False)},
    "retour": {"actuel": ("Retour au 0,5 actuel", "haute", False),
               "meche": ("Retour au 0,5 par la mèche", "haute", True)},
}
R_MILIEU, R_COTE = 0.5 / mr.EXTENSION, 1.0 / mr.EXTENSION


def niveaux(rng: mr.RangeTCT, t: int) -> tuple[float, float]:
    """Haut et bas du range à la bougie t (décalages déjà faits)."""
    haut, bas = rng.haut0, rng.bas0
    for e in rng.evenements:
        if e["type"] == "decalage" and e["barre"] <= t:
            if e["cote"] == "haut":
                haut = e["prix"]
            else:
                bas = e["prix"]
    return haut, bas


def issue(o, h, l, c, cote: str, t3: int, haut: float, bas: float) -> tuple[Optional[int], Optional[int], int]:
    """Après la 3e touche (bougie t3) du côté `cote` : (0,5 atteint avant la mort, autre côté atteint avant
    la mort, bougies jusqu'à la fin). 1 = oui, 0 = non (mort d'abord), None = ni l'un ni l'autre à ce jour."""
    hauteur = haut - bas
    mid = (haut + bas) / 2
    r05 = r1 = None
    for i in range(t3 + 1, len(c)):
        if cote == "bas":
            mort = min(o[i], c[i]) < bas - mr.EXTENSION * hauteur
            m, a = h[i] >= mid, h[i] >= haut
        else:
            mort = max(o[i], c[i]) > haut + mr.EXTENSION * hauteur
            m, a = l[i] <= mid, l[i] <= bas
        if mort:
            r05 = 0 if r05 is None else r05
            r1 = 0 if r1 is None else r1
            return r05, r1, i - t3
        if m and r05 is None:
            r05 = 1
        if a:
            return 1, 1, i - t3
    return r05, r1, len(c) - 1 - t3


def point_de_la_touche(h, l, rng: mr.RangeTCT, cote: str, t: int) -> int:
    """Bougie du point d'une touche qui commence à la bougie t : le plus haut (ou le plus bas) de la jambe
    jusqu'au retour au 0,5 (ou jusqu'à la mort du range), là où le Zig Zag « 2 bougies » place le point.
    Règle du 17/12/2026 : une touche se date à ce point, pas à la 1re bougie qui atteint le niveau."""
    haut, bas = niveaux(rng, t)
    fin = rng.mort if rng.mort is not None else len(h)
    for j in range(t, fin):
        if (cote == "haut" and l[j] <= (haut + bas) / 2) or (cote == "bas" and h[j] >= (haut + bas) / 2):
            fin = j + 1
            break
    seg = h[t:fin] if cote == "haut" else l[t:fin]
    return t + int(np.argmax(seg) if cote == "haut" else np.argmin(seg)) if len(seg) else t


def signaux(df: pd.DataFrame, rng: mr.RangeTCT, d: pd.DataFrame) -> list[dict]:
    """3e touches (côté complet) d'un range, avec leur suite sur la vue, et en D (à partir de la fin de la
    bougie de la 3e touche : même arrêt pour les deux façons)."""
    o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    od, hd, ld, cd = (d[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    out = []
    for cote in mr.COTES:
        s = rng.cotes[cote]
        if s.complet is None or len(s.barres_touches) < 3:
            continue
        t1, t3 = s.barres_touches[0], s.barres_touches[2]
        haut, bas = niveaux(rng, t3)
        # 2e et 3e touches datées au point de la touche (bout de la jambe, Zig Zag 2 bougies), pas à la
        # 1re bougie qui atteint le niveau (JNJ 3D : 3e touche le 16/11/26, pas le 29/10)
        t2 = sr.barre_de_la_touche(h, l, s.barres_touches, s.alerte, cote, 2)
        t3x = point_de_la_touche(h, l, rng, cote, t3)
        r05, r1, duree = issue(o, h, l, c, cote, t3, haut, bas)
        j = int(d["start"].searchsorted(df["end"].iloc[t3], side="left"))
        r05d, r1d, _ = issue(od, hd, ld, cd, cote, j - 1, haut, bas)
        out.append({"cote": cote, "le": df["start"].iloc[t3], "a_l_heure": (t3x - t2) <= (t2 - t1),
                    "ecart_12": t2 - t1, "attente_23": t3x - t2, "milieu": r05, "autre_cote": r1,
                    "milieu_d": r05d, "autre_cote_d": r1d, "bougies": duree, "haut": haut, "bas": bas})
    return out


def analyser(args: tuple) -> tuple[list[dict], dict]:
    """Tous les ranges de la méthode d'un actif sur tout l'historique, suivis des deux façons de l'essai."""
    sym, crypto, series, essai = args
    modes = ESSAIS[essai]
    d = series.get("D")
    comptes = {m: 0 for m in modes} | {"differents": 0}
    if d is None or len(d) < 60:
        return [], comptes
    pivots = {ut: zigzag(x["high"].to_numpy(float), x["low"].to_numpy(float), x["close"].to_numpy(float),
                         x["open"].to_numpy(float))
              for ut, x in series.items() if ut in ms.VUES and x is not None and len(x) >= 10}
    vus, out = {}, []
    for ut0 in ms.VUES_RECHERCHE:
        x = series.get(ut0)
        if x is None or ut0 not in pivots:
            continue
        f = len(x) / len(d)
        for a, b, _mv, ampleur in ms.candidats(x, pivots[ut0], len(x),
                                               recul_mouvement=max(10, round(mr.RECUL_MAX * f))):
            if not ms.nouveau_range(vus, a, b):
                continue
            ut, a_ut, b_ut = ms.choisir_vue(series, pivots, a, b, ut0)
            choix = {"haute": (ut, a_ut, b_ut), "trouvee": (ut0, a, b)}
            res, deja = {}, {}
            for mode, (_titre, vue, meche) in modes.items():
                u, aa, bb = choix[vue]
                if (u, meche) not in deja:
                    df = series[u]
                    ordre = ms.ordre_depuis(df, *ms.petites_unites(series, u)) if meche else None
                    rng = ms.range_sur_vue(df, pivots[u], aa, bb, ms.TYPES[a.type], ordre=ordre, retour_meche=meche)
                    deja[(u, meche)] = (u, signaux(df, rng, d) if rng is not None else None)
                res[mode] = deja[(u, meche)]
                if res[mode][1] is not None:
                    comptes[mode] += 1
            # les deux façons ne donnent pas les mêmes 3e touches
            differents = len({frozenset((g["cote"], g["le"]) for g in (r[1] or [])) for r in res.values()}) > 1
            comptes["differents"] += differents
            for mode, (u, sig) in res.items():
                for g in sig or []:
                    out.append({"actif": sym, "crypto": crypto, "mode": mode, "vue": u, "vue_trouvee": ut0,
                                "vue_haute": ut, "differents": differents, "type_range": ms.TYPES[a.type],
                                "mouvement": ampleur, **g})
    return out, comptes


def situations(df: pd.DataFrame, rng: mr.RangeTCT, crypto: bool) -> list[dict]:
    """Bougies où un côté du range est un modèle de la notification (2 touches, retour au 0,5, l'autre côté
    à 1 touche ou complet, pas trop tard, range d'au moins 10 % ; actions : côté bas seulement), avec ce
    qu'on sait à la clôture de la bougie et la suite : le modèle va-t-il au bout ?"""
    o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    n = len(c)
    lr = np.diff(np.log(c))
    out = []
    for cote in mr.COTES:
        if not crypto and cote == "haut":
            continue
        s, autre = rng.cotes[cote], rng.cotes["bas" if cote == "haut" else "haut"]
        if len(s.barres_touches) < 2 or s.alerte is None:
            continue
        b1 = s.barres_touches[0]
        b2 = sr.barre_de_la_touche(h, l, s.barres_touches, s.alerte, cote, 2)
        ecart = b2 - b1
        if ecart <= 0:
            continue
        fin = b2 + ecart                                     # dernière bougie pour une 3e touche à l'heure
        t3 = s.barres_touches[2] if len(s.barres_touches) >= 3 else None
        if t3 is not None and point_de_la_touche(h, l, rng, cote, t3) - b2 <= ecart:
            haut3, bas3 = niveaux(rng, t3)
            r05, r1, _ = issue(o, h, l, c, cote, t3, haut3, bas3)
            succes, autre_cote, touche3 = r05, r1, 1
        elif t3 is not None or fin <= n - 1 or rng.mort is not None:
            succes, autre_cote, touche3 = 0, 0, 0            # trop tard, ou mort avant
        else:
            succes = autre_cote = touche3 = None             # encore en attente aujourd'hui
        for t in range(s.alerte, min(fin, n - 1) + 1):
            if (t3 is not None and t >= t3) or (rng.mort is not None and t >= rng.mort):
                break
            k_autre = sum(1 for b in autre.barres_touches if b <= t)
            if not (k_autre == 1 or k_autre >= mr.TOUCHES_MODELE):
                continue
            haut, bas = niveaux(rng, t)
            if haut / bas - 1 < mr.RANGE_MIN:
                continue
            attente, restantes = t - b2, ecart - (t - b2)
            r = lr[max(0, t - sr.VOLATILITE_BOUGIES):t]
            vol = float(np.std(r, ddof=1)) if len(r) >= 5 else np.nan
            cible = bas if cote == "bas" else haut
            chance = sr.chance_d_atteindre(float(c[t]), cible, cote, vol, restantes)
            out.append({"le": df["start"].iloc[t], "cote": cote, "ecart_12": ecart, "attente": attente,
                        "restantes": restantes, "volatilite": vol, "distance": abs(np.log(cible / c[t])),
                        "position": (c[t] - bas) / (haut - bas), "taille": haut / bas - 1,
                        "gain_autre_cote": (haut / cible - 1) if cote == "bas" else (1 - bas / cible),
                        "chance_hasard": chance, "note_actuelle": sr.note_sur_5(chance, ecart, attente),
                        "touche3": touche3, "succes": succes, "autre_cote": autre_cote})
    return out


def analyser_note(args: tuple) -> tuple[list[dict], dict]:
    """Situations de tous les modèles d'un actif sur l'historique (vue la plus haute, retour au 0,5 par la
    mèche : les règles du scanner)."""
    sym, crypto, series, _essai = args
    d = series.get("D")
    comptes = {"ranges": 0}
    if d is None or len(d) < 60:
        return [], comptes
    pivots = {ut: zigzag(x["high"].to_numpy(float), x["low"].to_numpy(float), x["close"].to_numpy(float),
                         x["open"].to_numpy(float))
              for ut, x in series.items() if ut in ms.VUES and x is not None and len(x) >= 10}
    vus, out = {}, []
    for ut0 in ms.VUES_RECHERCHE:
        x = series.get(ut0)
        if x is None or ut0 not in pivots:
            continue
        f = len(x) / len(d)
        for a, b, _mv, ampleur in ms.candidats(x, pivots[ut0], len(x),
                                               recul_mouvement=max(10, round(mr.RECUL_MAX * f))):
            if not ms.nouveau_range(vus, a, b):
                continue
            ut, a_ut, b_ut = ms.choisir_vue(series, pivots, a, b, ut0)
            df = series[ut]
            rng = ms.range_sur_vue(df, pivots[ut], a_ut, b_ut, ms.TYPES[a.type],
                                   ordre=ms.ordre_depuis(df, *ms.petites_unites(series, ut)))
            if rng is None:
                continue
            comptes["ranges"] += 1
            vues = ms.vues_du_trait(pivots, a, b)
            bos = {k: ms.debute_par_un_bos(pivots[ut], a_ut, b_ut, k) for k in mr.COTES}
            for g in situations(df, rng, crypto):
                out.append({"actif": sym, "crypto": crypto, "vue": ut, "type_range": ms.TYPES[a.type],
                            "mouvement": ampleur, "debut_range": df["start"].iloc[a_ut.barre],
                            "vues": ",".join(vues), "nb_vues": len(vues), "bos_debut": bos[g["cote"]], **g})
    return out, comptes


def resume_note(sit: pd.DataFrame, comptes: dict) -> str:
    """Taux de modèles qui vont au bout, par note actuelle, temps écoulé, côté et vue."""
    s = sit.dropna(subset=["succes"]).copy()
    modeles = s.drop_duplicates(["actif", "vue", "debut_range", "cote"])
    s["temps"] = pd.cut(s["attente"] / s["ecart_12"], [-0.01, 0.25, 0.5, 0.75, 1.0],
                        labels=["0-25 %", "25-50 %", "50-75 %", "75-100 %"])
    s["classe"] = np.where(s["crypto"], "crypto", "action") + " " + s["cote"]

    def table(col: str, titre: str) -> list[str]:
        g = s.groupby(col, observed=True).agg(n=("succes", "size"), bout=("succes", "mean"),
                                              t3=("touche3", "mean"), autre=("autre_cote", "mean"))
        lignes = [f"## {titre}", "", "| | Bougies | 3e touche à l'heure | Va au bout (3e touche + 0,5) | Autre côté |",
                  "|---|---|---|---|---|"]
        lignes += [f"| {k} | {int(r.n)} | {r.t3:.0%} | {r.bout:.0%} | {r.autre:.0%} |" for k, r in g.iterrows()]
        return lignes + [""]

    lignes = ["# Note des modèles : ce qui va au bout (essai sur l'historique)", "",
              f"Ranges suivis : {comptes.get('ranges', 0)}. Modèles (une ligne par côté) : {len(modeles)}, "
              f"dont {modeles['succes'].mean():.0%} vont au bout. Bougies observées : {len(s)}.", ""]
    lignes += table("note_actuelle", "Par note actuelle")
    lignes += table("temps", "Par temps écoulé depuis la 2e touche (part de l'écart 1re → 2e)")
    lignes += table("classe", "Par classe et côté")
    lignes += table("vue", "Par vue")
    # 18/12/2026 : le trait du Zig Zag (premier point → rebond) vu sur plusieurs vues est-il plus fiable ?
    s["nb_vues"] = s["nb_vues"].clip(upper=5).astype(int).astype(str).replace({"5": "5 ou plus"})
    lignes += table("nb_vues", "Par nombre de vues où le trait du Zig Zag existe")
    s["vue_et_nb"] = s["vue"] + " · " + s["nb_vues"]
    lignes += table("vue_et_nb", "Par vue affichée et nombre de vues du trait")
    s["note_et_nb"] = s["note_actuelle"].fillna(-1).astype(int).astype(str).replace({"-1": "?"}) + "/5 · " + s["nb_vues"]
    lignes += table("note_et_nb", "Par note et nombre de vues du trait")
    # 18/12/2026 : seuls les ranges qui débutent par un BOS (cas HRL W) ?
    s["bos"] = s["bos_debut"].map({True: "BOS", False: "pas de BOS"}).fillna("pas de point avant")
    lignes += table("bos", "Le range débute-t-il par un BOS (de son côté) ?")
    s["note4"] = np.where(s["note_actuelle"] >= 4, "note ≥ 4", "note < 4")
    s["note4_et_bos"] = s["note4"] + " · " + s["bos"]
    lignes += table("note4_et_bos", "Note ≥ 4 (notification) et BOS")
    s["classe_et_bos"] = s["classe"] + " · " + s["bos"]
    lignes += table("classe_et_bos", "Classe, côté et BOS")
    s["type_et_bos"] = s["type_range"] + " · " + s["bos"]
    lignes += table("type_et_bos", "Type de range (après une baisse ou une hausse) et BOS")
    m = modeles.assign(bos=modeles["bos_debut"].map({True: "BOS", False: "pas de BOS"}).fillna("pas de point avant"))
    lignes += ["## Modèles (une ligne par côté) selon le BOS", "", "| | Modèles | Vont au bout |", "|---|---|---|"]
    lignes += [f"| {k} | {len(g)} | {g['succes'].mean():.0%} |" for k, g in m.groupby("bos")]
    lignes += [""]
    return "\n".join(lignes)


# =============================================================================
# Résumé
# =============================================================================

def _taux(x: pd.Series) -> str:
    x = x.dropna()
    return f"{x.mean():.0%} ({int(x.sum())}/{len(x)})" if len(x) else "—"


def _gain(x: pd.Series, r: float) -> str:
    x = x.dropna()
    return f"{(x * r - (1 - x)).mean():+.2f} R" if len(x) else "—"


def resume(sig: pd.DataFrame, comptes: dict, essai: str = "vues") -> str:
    MODES = {m: v[0] for m, v in ESSAIS[essai].items()}
    titre = {"vues": "Sur quelle vue compter les touches ?",
             "retour": "Retour au 0,5 par la mèche ?"}[essai]
    lignes = [f"# {titre} (essai sur l'historique)", "",
              "3e touche à l'heure, puis : le prix va-t-il au 0,5, puis de l'autre côté du range, avant que le "
              "range meure de ce côté ? Gain : entrée au côté touché, arrêt à la déviation (0,3), objectif 0,5 "
              "(+1,67 R) ou autre côté (+3,33 R).", ""]
    groupes = [("Tous les ranges", sig, comptes),
               ("Seulement les ranges où les deux façons donnent des 3e touches différentes", sig[sig["differents"]], None)]
    for titre, s, cpt in groupes:
        lignes += [f"## {titre}", "", "| | " + " | ".join(MODES.values()) + " |", "|---|---|---|"]
        rangs = []
        if cpt:
            rangs.append(("Ranges suivis", [str(cpt[m]) for m in MODES]))
        ok = {m: s[(s["mode"] == m) & s["a_l_heure"]] for m in MODES}
        rangs += [("3e touches à l'heure", [str(len(ok[m])) for m in MODES]),
                  ("… dont actions / cryptos", [f"{(~ok[m]['crypto']).sum()} / {ok[m]['crypto'].sum()}" for m in MODES]),
                  ("Va au 0,5 avant la mort", [_taux(ok[m]["milieu"]) for m in MODES]),
                  ("Va à l'autre côté avant la mort", [_taux(ok[m]["autre_cote"]) for m in MODES]),
                  ("Gain moyen, objectif 0,5", [_gain(ok[m]["milieu"], R_MILIEU) for m in MODES]),
                  ("Gain moyen, objectif autre côté", [_gain(ok[m]["autre_cote"], R_COTE) for m in MODES]),
                  ("Même chose, suivi en D (0,5 / autre côté)",
                   [f"{_gain(ok[m]['milieu_d'], R_MILIEU)} / {_gain(ok[m]['autre_cote_d'], R_COTE)}" for m in MODES]),
                  ("3e touches trop tard (écartées)", [str(((s["mode"] == m) & ~s["a_l_heure"]).sum()) for m in MODES])]
        lignes += [f"| {n} | " + " | ".join(v) + " |" for n, v in rangs] + [""]
    if comptes:
        lignes.append(f"Ranges où les deux façons donnent des 3e touches différentes : {comptes['differents']}.")
    return "\n".join(lignes)


# =============================================================================
# Données (GitHub : Alpaca pour les actions, Binance pour les cryptos)
# =============================================================================

def charger(maintenant: pd.Timestamp, essai: str, lot: int = 100) -> list[tuple]:
    http = sr.http_du_fil()
    actions = sr.univers_actions() + sr.univers_europe_us()
    cryptos = sr.univers_crypto()
    vide = pd.DataFrame(columns=["start", "end", "open", "high", "low", "close"])
    actifs = []
    for i in range(0, len(actions), lot):
        paquet = actions[i:i + lot]
        brut = ap.alpaca_query(http, "bars", paquet, {"timeframe": "1Day", "start": sr.DEBUT_JOUR_ACTIONS,
                                                      "adjustment": sr.AJUSTEMENT})
        for s, rows in brut.items():
            if rows:
                actifs.append(sr.Actif(s, False, sr.journalier_actions(rows), vide, maintenant, http))
        print(f"Cours journaliers des actions : {min(i + lot, len(actions))}/{len(actions)}", flush=True)
    hb = sr.http_binance()
    for s in cryptos:
        try:
            dj = sr._cadre(sr.binance_klines(hb, s, "1d", pd.Timestamp(sr.DEBUT_JOUR_CRYPTO, tz="UTC")))
        except Exception as err:  # noqa: BLE001
            print(f"{s} : cours Binance indisponibles ({err}), ignoré.", file=sys.stderr)
            continue
        if not dj.empty:
            cols = ["start", "end", "open", "high", "low", "close"]
            dj = dj.assign(start=dj["t"], end=dj["t"] + pd.Timedelta(days=1))
            d4 = vide
            if essai in ("retour", "note"):    # ordre dans une bougie D : 4h Binance depuis 2021
                d4 = sr._cadre(sr.binance_klines(hb, s, "4h", pd.Timestamp(sr.DEBUT_JOUR_CRYPTO, tz="UTC")))
                d4 = d4.assign(start=d4["t"], end=d4["t"] + pd.Timedelta(hours=4))[cols] if not d4.empty else vide
            actifs.append(sr.Actif(s, True, dj[cols], d4, maintenant, hb))
    print(f"Actifs : {len(actifs)}", flush=True)
    return [(a.symbole, a.crypto, {ut: a.serie(ut) for ut in ms.VUES} | {"4h": a.serie("4h")}, essai) for a in actifs]


def comparer(taches: list[tuple], processus: int = os.cpu_count() or 2) -> tuple[pd.DataFrame, dict]:
    essai = taches[0][3] if taches else "retour"
    modes = ESSAIS.get(essai, {})
    sig, comptes = [], ({m: 0 for m in modes} | {"differents": 0}) if essai in ESSAIS else {"ranges": 0}
    fonction = analyser_note if essai == "note" else analyser
    with ProcessPoolExecutor(processus) as ex:
        for k, (s, cpt) in enumerate(ex.map(fonction, taches, chunksize=4), 1):
            sig += s
            for m in comptes:
                comptes[m] += cpt[m]
            if k % 50 == 0 or k == len(taches):
                print(f"Analysés : {k}/{len(taches)}", flush=True)
    return pd.DataFrame(sig), comptes


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    p.add_argument("--sortie", default="outputs/comparaison")
    p.add_argument("--essai", choices=sorted(ESSAIS) + ["note"], default="retour")
    args = p.parse_args(argv)
    os.makedirs(args.sortie, exist_ok=True)
    sig, comptes = comparer(charger(pd.Timestamp.now(tz="UTC"), args.essai))
    if args.essai == "note":
        sig.to_csv(os.path.join(args.sortie, "situations.csv.gz"), index=False)
        texte = resume_note(sig, comptes)
        open(os.path.join(args.sortie, "resume.md"), "w").write(texte + "\n")
        print(texte)
        return 0
    sig.to_csv(os.path.join(args.sortie, "signaux.csv"), index=False)
    texte = resume(sig, comptes, args.essai)
    open(os.path.join(args.sortie, "resume.md"), "w").write(texte + "\n")
    print(texte)
    return 0


if __name__ == "__main__":
    sys.exit(main())
