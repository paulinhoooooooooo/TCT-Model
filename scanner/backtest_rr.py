# -*- coding: utf-8 -*-
"""
backtest_rr.py — Essai sur l'historique : réussite des trades selon leur R:R (19/12/2026)
=========================================================================================

Question : faut-il garder les modèles 🎯 (zone touchée, BOS pas encore cassé) à partir d'un R:R de 2 ou de 3 ?

Pour chaque range de la méthode (vues D à W, comme le rapport) des ~2 dernières années, avec les règles du
scanner (zone et liquidité de la 2e touche, BOS sous le 0,25 de la vue du range au 5 min), on garde les trades
que la version A aurait montrés : 3e touche à l'heure, note d'au moins 4/5, BOS cassé avant la fin du temps
(2e touche + écart 1re → 2e), stop à moins de 15 % de l'entrée. Accumulations pour les actions,
accumulations et distributions pour les cryptos.

  - entrée : le BOS (ou l'ouverture de la bougie D de la cassure si elle s'ouvre déjà au-delà) ;
  - stop : sous le 3e point (ou le 2e s'il est plus bas) ;
  - objectif : l'autre côté du range (le haut d'origine pour une accumulation) ;
  - R:R = (objectif − BOS) / (BOS − stop).

Suite sur les bougies D : objectif atteint (gagné) ou stop touché (perdu) en premier ; une bougie qui fait les
deux compte comme perdue ; le jour de la cassure, seul l'objectif compte. Sans frais.

Argent (20/12/2026) : taille des positions par scanner/taille_position.py, en risque fixe (1 % du capital,
frais 1,14 $ par ordre, sans levier ; sortie à l'ouverture en cas de gap au-delà du stop), comparé au
montant fixe d'avant ; journal trade par trade dans journal_trades.csv.

Où mettre le stop (essai du 19/12/2026) : les mêmes trades sont aussi suivis avec le stop sous le 2e point, puis
sous le 3e point (au lieu du plus bas des deux).

Les actifs sont pris au hasard (graine fixe) jusqu'à la fin du temps donné (--minutes). Avec --tranche i/n, seul
un actif sur n est analysé (le i-e, puis le (i+n)-e…) : n passages en parallèle couvrent tout l'univers, et
--fusionner rassemble leurs dossiers en un seul résumé.

Règle des 2 bougies (essai du 20/12/2026, --deux-bougies) : le modèle doit être tracé par le Zig Zag. « retour » :
retour au 0,5 seulement une fois le point de la 2e touche validé (2 bougies de hausse de suite pour une accumulation) ;
« touche3 » : 3e touche seulement si la jambe qui descend dans la zone est validée (2 bougies de baisse de suite) ;
« les-deux » ; « non » : règle actuelle. Plusieurs à la fois (21/12/2026) : chaque actif est téléchargé une fois et
analysé avec chaque règle, un dossier par règle dans --sortie (modeles_range.regle_par_fil).

Plus de 2 ans (27/12/2026, --annees 10) : les ranges sont cherchés depuis 2016 (cryptos : 2017), le 5 min de
chaque action est téléchargé une fois pour toute la période (au lieu d'une requête par fenêtre) et donne aussi le
4h ; le stop à plus de 15 % se mesure au 3e point, comme le scanner depuis le 22/12/2026. Les bougies D de
tous les actifs sont gardées dans jours.csv.gz, pour essayer ensuite d'autres sorties sans rien retélécharger.
Calcul dans plusieurs processus (29/12/2026) : les fils téléchargent, un processus par cœur analyse.

Zone et liquidité de la 3e touche (29/12/2026, cas KEYS) : « plus-bas » (point le plus bas de la 2e touche, même sans
Zig Zag), « zone-vue » (zone cherchée à partir de la vue du range, puis vue par vue), « plus-bas-zone-vue » (les deux),
« tout-vue » (les deux, et la liquidité cherchée elle aussi à partir de la vue du range).

Usage (GitHub, secrets Alpaca) : python scanner/backtest_rr.py --sortie outputs/comparaison --minutes 130
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import multiprocessing
import os
import random
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, wait, FIRST_COMPLETED
from typing import Optional

import numpy as np
import pandas as pd

import backtest_bos as bb
import modeles_range as mr
import scanner_ranges as sr
import taille_position as tp

ANNEES = 2
SEANCES_PAR_AN = 252
DEBUT_5M = "2016-01-01"            # premier jour du 5 min (SIP) chez Alpaca
DEBUT_CRYPTO_LONG = "2017-08-01"   # premiers cours de Binance
TRANCHES = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (5, np.inf)]


def _jours_locaux(df: pd.DataFrame, crypto: bool) -> pd.Series:
    return pd.to_datetime(df["start"]).dt.tz_convert("UTC" if crypto else sr.NY).dt.normalize().dt.tz_localize(None)


def _suite(long: bool, k0: int, o: np.ndarray, h: np.ndarray, l: np.ndarray, stop: float,
           cible: float) -> tuple[str, Optional[int], float]:
    """Issue après la cassure (bougie D k0) : objectif ou stop en premier ; les deux dans la même bougie = perdu ;
    le jour de la cassure, seul l'objectif compte. Prix de sortie : l'objectif, ou le stop ; si la bougie s'ouvre
    déjà au-delà du stop (gap), la sortie se fait à l'ouverture (20/12/2026)."""
    if (long and h[k0] >= cible) or (not long and l[k0] <= cible):
        return "gagné", k0, cible
    for k in range(k0 + 1, len(h)):
        if l[k] < stop if long else h[k] > stop:
            return "perdu", k, (min(o[k], stop) if long else max(o[k], stop))
        if h[k] >= cible if long else l[k] <= cible:
            return "gagné", k, cible
    return "en cours", None, np.nan


def telecharger_5m(actif: sr.Actif, debut: pd.Timestamp) -> pd.DataFrame:
    """Actions, backtest long : tout le 5 min de séance depuis `debut`, année par année, gardé en mémoire ; les
    fenêtres y sont découpées au lieu d'être téléchargées une par une. Le 4h vient des mêmes bougies (servir_5m)."""
    morceaux, d = [], debut
    while d < actif.maintenant:
        f = min(d + pd.Timedelta(days=365), actif.maintenant)
        rows = sr.ap.alpaca_query(actif.http, "bars", [actif.symbole], {
            "timeframe": "5Min", "start": sr._iso(d), "end": sr._iso(f - pd.Timedelta(seconds=1)),
            "adjustment": sr.AJUSTEMENT})
        morceaux.append(sr.seance_actions(sr._cadre(rows.get(actif.symbole, []))))
        d = f
    morceaux = [m for m in morceaux if not m.empty]
    return (pd.concat(morceaux, ignore_index=True) if morceaux
            else pd.DataFrame(columns=["t", "open", "high", "low", "close"]))


def servir_5m(actif: sr.Actif, cinq: pd.DataFrame) -> None:
    """Branche les bougies 5 min `cinq` (triées) sur l'actif, avec la même limite de fenêtre que le scanner."""
    vide = pd.DataFrame(columns=["t", "open", "high", "low", "close"])
    if cinq.empty:
        actif._barres_5m = lambda debut, fin: vide
        return
    t = cinq["t"].dt.tz_convert("UTC").dt.tz_localize(None).to_numpy("datetime64[ns]")

    def rang(x) -> int:
        return int(np.searchsorted(t, np.datetime64(pd.Timestamp(x).tz_convert("UTC").tz_localize(None), "ns")))

    def barres(debut, fin):
        if (fin - debut).days > sr.MAX_FENETRE_5M:
            return vide
        return cinq.iloc[rang(debut):rang(fin)]

    actif._barres_5m = barres
    actif.cinq = cinq                                # toute la période, pour backtest_bos.py
    actif.h4 = sr.agreger(cinq, 240, actions=True)
    actif._series.pop("4h", None)


def _iso_ou_vide(ts) -> str:
    return pd.Timestamp(ts).isoformat() if ts is not None and not pd.isna(ts) else ""


def trades_de_la_ligne(actif: sr.Actif, ln: dict, cache: dict, sl_au_3e: bool = False) -> tuple[list[dict], dict]:
    """Trades d'une ligne du rapport (un range), et les raisons des rejets. `sl_au_3e` : la limite de 15 % se
    mesure au 3e point (le stop actuel du scanner), pas au plus bas du 2e et du 3e."""
    out, rejets = [], {}
    ut = ln["ut"]
    if ut == sr.VUE_TROP_LONGUE:
        return out, rejets
    if ut not in cache:
        df = actif.serie(ut)
        cache[ut] = (df, {sr._quand(df, i, ut, actif.crypto): i for i in range(len(df))}, _jours_locaux(df, actif.crypto))
    df, etiquettes, jours_vue = cache[ut]
    if "_jour" not in cache:
        d = actif.serie("D")
        cache["_jour"] = (d, _jours_locaux(d, actif.crypto))
    d, jours_d = cache["_jour"]
    for cote in (("bas", "haut") if actif.crypto else ("bas",)):
        if ln[f"{cote}_touches"] < 3 or not ln.get(f"{cote}_bos_casse_le"):
            continue

        def rejet(r):
            rejets[r] = rejets.get(r, 0) + 1

        e, attente = ln[f"{cote}_ecart_touches_12"], ln[f"{cote}_attente_3e"]
        b3 = etiquettes.get(ln[f"{cote}_touche3_date"])
        if any(pd.isna(x) for x in (e, attente)) or b3 is None:
            rejet("touches introuvables")
            continue
        b2 = len(df) - 1 - int(attente)
        casse = pd.to_datetime(ln[f"{cote}_bos_casse_le"], format="%d/%m/%Y")
        jb = int(np.searchsorted(jours_vue.values, np.datetime64(casse), side="right")) - 1
        if b3 - b2 > e:
            rejet("3e touche en retard")
            continue
        if jb - b2 > e:
            rejet("BOS cassé après la fin du temps")
            continue
        note = max(0.0, sr.note_touche_faite(e, b3 - b2, ln[f"{cote}_gain"])
                   - sr.malus_cible(cote, float(ln.get(f"{cote}_cible_touche3", np.nan)), float(ln.get(f"{cote}_range_haut", ln["haut"])),
                                    float(ln.get(f"{cote}_range_bas", ln["bas"])),
                                    float(ln.get(f"{cote}_zone_{'haut' if cote == 'bas' else 'bas'}", np.nan))))
        if not note >= sr.NOTE_MIN_ESSAI:
            rejet("note sous 4/5")
            continue
        bos = float(ln[f"{cote}_bos"])
        cible = float(ln["range_haut_prix"] if cote == "bas" else ln["range_bas_prix"])
        long = cote == "bas"
        k0 = int(np.searchsorted(jours_d.values, np.datetime64(casse), side="left"))
        if k0 >= len(d) or jours_d.iloc[k0] != casse:
            rejet("jour de la cassure introuvable")
            continue
        o, h, l = (d[x].to_numpy(float) for x in ("open", "high", "low"))
        # Stop : sous le 2e point, ou sous le 3e s'il est plus bas. Le 3e point = le plus bas (en D) depuis le début
        # de la bougie de la 3e touche jusqu'à la cassure (le jour de la cassure seulement si elle s'ouvre sous le
        # BOS : le plus bas vient alors avant la cassure). Sur la vue (3D, 5D, W), sa bougie peut finir après.
        k3 = int(np.searchsorted(jours_d.values, np.datetime64(jours_vue.iloc[b3]), side="left"))
        fin3 = k0 + 1 if (o[k0] < bos if long else o[k0] > bos) else k0
        p2 = float(ln[f"{cote}_touche2_prix"])
        p3 = float((l[k3:fin3].min() if long else h[k3:fin3].max()) if k3 < fin3 else ln[f"{cote}_touche3_prix"])
        stop = min(p2, p3) if long else max(p2, p3)
        if (long and not stop < bos < cible) or (not long and not cible < bos < stop):
            rejet("niveaux incohérents")
            continue
        sl = p3 if sl_au_3e else stop
        if (bos / sl - 1 if long else sl / bos - 1) > sr.SL_MAX:
            rejet("stop à plus de 15 %")
            continue
        entree = max(bos, o[k0]) if long else min(bos, o[k0])
        c3, haut_r, bas_r = (float(ln.get(x, ln.get(y, np.nan))) for x, y in ((f"{cote}_cible_touche3", ""),
                             (f"{cote}_range_haut", "haut"), (f"{cote}_range_bas", "bas")))
        t = {"actif": ln["actif"], "classe": ln["classe"], "ut": ut, "cote": cote, "range": sr._range_txt(ln),
             "bos": bos, "bos_ut": ln[f"{cote}_bos_ut"], "casse": casse.date().isoformat(), "p2": p2, "p3": p3,
             "cible": cible, "entree": entree, "note": note,
             # prix visé par la 3e touche et sa place dans le range depuis l'extrême (0,25 = le quart côté touche)
             "cible3": c3, "cible3_pos": ((c3 - bas_r) if long else (haut_r - c3)) / (haut_r - bas_r)
             if haut_r > bas_r else np.nan,
             # niveaux visés (29/12/2026) et bougie (de la vue) où la cible de la 3e touche est atteinte
             "zone_ut": ln.get(f"{cote}_zone_ut", ""), "zone_bas": ln.get(f"{cote}_zone_bas", np.nan),
             "zone_haut": ln.get(f"{cote}_zone_haut", np.nan), "zone_le": _iso_ou_vide(ln.get(f"{cote}_zone_ts")),
             "liquidite": ln.get(f"{cote}_liquidite", np.nan), "liquidite_ut": ln.get(f"{cote}_liquidite_ut", ""),
             "prise_le": _iso_ou_vide(ln.get(f"{cote}_touche3_ts")), "touche2": str(ln.get(f"{cote}_touche2_date", ""))}
        # Variantes du stop (essai du 19/12/2026) : "" = règle actuelle (le plus bas des deux points),
        # "_2e" = sous le 2e point, "_3e" = sous le 3e point. Mêmes trades, même entrée, même objectif.
        for suffixe, sl in (("", stop), ("_2e", p2), ("_3e", p3)):
            # stop au niveau du BOS (ou au-delà) : aucun risque au BOS, donc pas de R:R (VTR, SCHW, KDP, 29/12/2026)
            if (long and not sl < min(bos, entree)) or (not long and not sl > max(bos, entree)):
                t.update({f"stop{suffixe}": sl, f"rr{suffixe}": np.nan, f"issue{suffixe}": "stop au-delà de l'entrée",
                          f"r{suffixe}": np.nan, f"risque{suffixe}": np.nan, f"jours{suffixe}": np.nan,
                          f"sortie{suffixe}": np.nan})
                if suffixe == "":
                    t.update({"rr_reel": np.nan, "r_reel": np.nan})
                continue
            rr = (cible - bos) / (bos - sl) if long else (bos - cible) / (sl - bos)
            rr_reel = (cible - entree) / (entree - sl) if long else (entree - cible) / (sl - entree)
            issue, fin, prix_sortie = _suite(long, k0, o, h, l, sl, cible)
            t.update({f"stop{suffixe}": sl, f"rr{suffixe}": rr, f"issue{suffixe}": issue, f"sortie{suffixe}": prix_sortie,
                      f"risque{suffixe}": abs(bos / sl - 1),
                      f"jours{suffixe}": (fin - k0) if fin is not None else np.nan,
                      f"r{suffixe}": (rr if issue == "gagné" else -1.0 if issue == "perdu" else np.nan)})
            if suffixe == "":
                t.update({"rr_reel": rr_reel,
                          "r_reel": rr_reel if issue == "gagné" else -1.0 if issue == "perdu" else np.nan})
        out.append(t)
    return out, rejets


# Règles essayées (modeles_range.regle_par_fil) : 2 bougies pour le retour au 0,5 et / ou la 3e touche (20/12/2026),
# liquidité de la 3e touche jusqu'au 0,5 au lieu du 0,25 (21/12/2026 ; règle du scanner jusqu'au 31/12/2026)
REGLES = {"non": {}, "retour": {"retour": True}, "touche3": {"touche3": True},
          "les-deux": {"retour": True, "touche3": True}, "liquidite-0.5": {"liquidite": 0.5},
          # règle d'avant le 30/12/2026, puis chaque changement seul ; « non » = les deux, comme le scanner
          "avant-3012": {"plus_bas": False, "zone_vue": False},
          "plus-bas": {"plus_bas": True, "zone_vue": False}, "zone-vue": {"plus_bas": False, "zone_vue": True},
          "plus-bas-zone-vue": {"plus_bas": True, "zone_vue": True},
          "tout-vue": {"plus_bas": True, "zone_vue": True, "liquidite_vue": True},
          # règles actuelles du scanner, mais liquidité de la 3e touche jusqu'au 0,25 seulement (31/12/2026)
          "liq-0.25": {"liquidite": 0.25},
          "range-devie": {"devie": True}, "range-devie-0.25": {"devie": True, "liquidite": 0.25},
          "range-devie-bos-15m": {"devie": True, "bos_depuis": "15m"},
          "range-devie-liq-1h": {"devie": True, "liquidite_ut_min": "1h"},
          "liq-1h-bos-15m": {"devie": True, "liquidite_ut_min": "1h", "bos_depuis": "15m"},
          "vue-partout": {"devie": True, "liquidite_vue": True, "bos_vue": True},
          "vue-partout-liq-1h": {"devie": True, "liquidite_vue": True, "bos_vue": True, "liquidite_ut_min": "1h"},
          "vue-partout-0.25": {"devie": True, "liquidite_vue": True, "bos_vue": True, "liquidite": 0.25},
          # méthode de l'utilisateur (JBL, 30/12/2026) : tout depuis la vue du range, liquidité en 1h au minimum, zone jusqu'au 0,5
          "methode": {"devie": True, "liquidite_vue": True, "bos_vue": True, "liquidite_ut_min": "1h", "zone_limite": 0.5},
          "methode-plate": {"devie": True, "liquidite_vue": True, "bos_vue": True, "liquidite_ut_min": "1h",
                            "zone_limite": 0.5, "bougie_plate": 0.02},
          "methode-liq-0.25": {"devie": True, "liquidite_vue": True, "bos_vue": True, "liquidite_ut_min": "1h",
                               "zone_limite": 0.5, "liquidite": 0.25},
          # après le backtest du 31/12/2026 : liquidité jusqu'au 0,25 seulement, zone au-delà du 0,25 sans point en moins
          "methode-finale": {"devie": True, "liquidite_vue": True, "bos_vue": True, "liquidite_ut_min": "1h",
                             "zone_limite": 0.5, "liquidite": 0.25, "bougie_plate": 0.02, "malus_zone": False},
          # 01/01/2027 : « non » = zone et liquidité sous le 0,25 ; ici la zone peut aller jusqu'au 0,5 (au-delà, la 3e
          # touche serait déjà faite au retour au 0,5), seule ou avec la liquidité ; aucun point en moins au-delà du 0,25
          "zone-0.5": {"zone_limite": 0.5, "liquidite": 0.25, "malus": False},
          "sans-limite": {"zone_limite": 0.5, "liquidite": 0.5, "malus": False},
          # règles actuelles, mais après un nouveau plus bas le BOS descend jusqu'à la vue du BOS déjà trouvé (Q, 01/01/2027)
          "bos-suivi": {"liquidite": 0.25, "bos_suivi": True}}
# essais faits avant le 01/01/2027 : la liquidité pouvait aller jusqu'au 0,5 ; on garde cette limite pour que leurs
# résultats restent comparables (« liquidite-0.5 » = règles du scanner du 30 et du 31/12/2026, « non » = règles actuelles)
REGLES = {k: v if k == "non" else {"liquidite": 0.5, **v} for k, v in REGLES.items()}
TITRES = {"non": "", "zone-0.5": " — liquidité jusqu'au 0,25, zone jusqu'au 0,5",
          "sans-limite": " — zone et liquidité jusqu'au 0,5",
          "bos-suivi": " — nouveau BOS cherché jusqu'à la vue du BOS déjà trouvé",
          "range-devie": " — niveaux mesurés sur le range dévié",
          "liq-0.25": " — liquidité de la 3e touche jusqu'au 0,25",
          "range-devie-0.25": " — niveaux mesurés sur le range dévié, liquidité jusqu'au 0,25",
          "range-devie-bos-15m": " — niveaux mesurés sur le range dévié, BOS cherché à partir du 15 min",
          "range-devie-liq-1h": " — niveaux mesurés sur le range dévié, liquidité en 1h au minimum",
          "liq-1h-bos-15m": " — range dévié, liquidité en 1h au minimum, BOS à partir du 15 min",
          "vue-partout": " — range dévié ; zone, liquidité et BOS cherchés depuis la vue du range",
          "vue-partout-liq-1h": " — range dévié ; tout depuis la vue du range, liquidité en 1h au minimum",
          "vue-partout-0.25": " — range dévié ; tout depuis la vue du range, liquidité jusqu'au 0,25",
          "methode": " — tout depuis la vue du range, liquidité en 1h au minimum, zone jusqu'au 0,5",
          "methode-plate": " — la même, bougies presque plates (moins de 0,02 %) pas comptées contre le modèle",
          "methode-finale": " — tout depuis la vue du range, liquidité en 1h au minimum et jusqu'au 0,25, zone sans malus",
          "methode-liq-0.25": " — la même, liquidité seulement jusqu'au 0,25",
          "avant-3012": " — zone et liquidité d'avant le 30/12/2026", "liquidite-0.5": " — liquidité de la 3e touche jusqu'au 0,5",
          "retour": " — règle des 2 bougies pour le retour au 0,5",
          "plus-bas": " — zone et liquidité au point le plus bas de la 2e touche",
          "zone-vue": " — zone cherchée depuis la vue du range",
          "plus-bas-zone-vue": " — point le plus bas, et zone depuis la vue du range",
          "tout-vue": " — point le plus bas, zone et liquidité depuis la vue du range",
          "touche3": " — règle des 2 bougies pour la 3e touche",
          "les-deux": " — règle des 2 bougies (retour au 0,5 et 3e touche : modèle tracé par le Zig Zag)"}


def analyser(actif: sr.Actif, limite: pd.Timestamp, regles: tuple = ("non",), annees: float = ANNEES,
             processus: Optional[ProcessPoolExecutor] = None) -> tuple[dict, Optional[str]]:
    """Trades et rejets de l'actif pour chaque règle ({règle: (trades, rejets)}), et l'erreur éventuelle. Backtest
    long : le téléchargement se fait ici (fil), le calcul dans `processus`."""
    long = annees > ANNEES
    actif.http = sr.http_binance() if actif.crypto else sr.http_du_fil()
    if not long:
        return calculer(actif, limite, regles, annees)
    cinq = None
    try:
        if not actif.crypto:
            cinq = telecharger_5m(actif, max(limite - pd.Timedelta(days=200), pd.Timestamp(DEBUT_5M, tz="UTC")))
        donnees = (actif.symbole, actif.crypto, actif.jour, actif.h4, actif.maintenant, cinq)
        return (processus.submit(calculer_long, donnees, limite, regles, annees).result() if processus is not None
                else calculer_long(donnees, limite, regles, annees))
    except Exception:  # noqa: BLE001 — un actif en échec ne doit pas arrêter l'essai
        return {g: ([], {}) for g in regles}, traceback.format_exc()


def calculer_long(donnees: tuple, limite: pd.Timestamp, regles: tuple, annees: float) -> tuple[dict, Optional[str]]:
    """Backtest long, dans un processus à part : l'actif est refait à partir de ses bougies (le 5 min des actions est
    déjà là ; celui des cryptos est demandé à Binance, fenêtre par fenêtre)."""
    symbole, crypto, jour, h4, maintenant, cinq = donnees
    actif = sr.Actif(symbole, crypto, jour, h4, maintenant, sr.http_binance() if crypto else None)
    if cinq is not None:
        servir_5m(actif, cinq)
    return calculer(actif, limite, regles, annees)


def calculer(actif: sr.Actif, limite: pd.Timestamp, regles: tuple, annees: float) -> tuple[dict, Optional[str]]:
    long = annees > ANNEES
    res = {g: ([], {}) for g in regles}
    try:
        cache: dict = {}
        recul = round(SEANCES_PAR_AN * annees * (1.45 if actif.crypto else 1)) if long else sr.ms.RECUL
        cours = bb.Cours(actif, actif.cinq) if any(g in bb.REGLES_BOS or g in bb.PRECIS for g in regles) and len(getattr(actif, "cinq", ())) else None
        for g in dict.fromkeys("non" if g in bb.REGLES_BOS else bb.PRECIS.get(g, g) for g in regles):
            mr.regle_par_fil(**REGLES[g])
            lignes = sr.ranges_de_la_methode(actif, limite, recul, fines=())         # vues D à W seulement
            # suivi en 5 min : les règles du BOS sur les ranges du scanner, le BOS actuel sur ceux des règles « precis- »
            noms = ({n: n for n in regles if n in bb.REGLES_BOS} if g == "non" else
                    {"bos-actuel" + ("-matin" if n.endswith("-matin") else ""): n for n in regles if bb.PRECIS.get(n) == g})
            if noms and cours is not None:
                for ln in lignes:
                    for n, t in bb.trades_bos(actif, ln, tuple(noms), cours, sr.NOTE_MIN_ESSAI).items():
                        res[noms[n]][0].append(t)
            if g not in regles:
                continue
            trades, rejets = res[g]
            for ln in lignes:
                t, r = trades_de_la_ligne(actif, ln, cache, sl_au_3e=long)
                trades += t
                for k, v in r.items():
                    rejets[k] = rejets.get(k, 0) + v
        return res, None
    except Exception:  # noqa: BLE001 — un actif en échec ne doit pas arrêter l'essai
        return res, traceback.format_exc()
    finally:
        mr.regle_par_fil()
        actif._cinq.clear()


def _ligne(nom: str, t: pd.DataFrame) -> str:
    fini = t[t.issue != "en cours"]
    if fini.empty:
        return f"| {nom} | {len(t)} | 0 | – | – | – | – |"
    g = (fini.issue == "gagné").mean()
    return (f"| {nom} | {len(t)} | {len(fini)} | {g:.0%} | {fini.r.mean():+.2f} R | {fini.r_reel.mean():+.2f} R "
            f"| {fini.r.sum():+.1f} R |")


VARIANTES_STOP = (("", "stop actuel (le plus bas du 2e et du 3e point)"), ("_2e", "stop sous le 2e point"),
                  ("_3e", "stop sous le 3e point"))
SEUILS_ARGENT = (2, 2.5, 3, 4, 5)


def _annees(trades: pd.DataFrame) -> float:
    c = pd.to_datetime(trades["casse"])
    return max((c.max() - c.min()).days / 365.25, 1 / 12)


def _n(x: float, d: int = 0, signe: bool = False) -> str:
    """Nombre à la française : espace pour les milliers, virgule décimale."""
    t = f"{x:{'+' if signe else ''},.{d}f}"
    return t.replace(",", " ").replace(".", ",")


def _eur(x: float) -> str:
    return f"{_n(x, 0, True)} $"


def gestion_du_risque(trades: pd.DataFrame, p: tp.Parametres = tp.PARAMS) -> tuple[list[str], pd.DataFrame]:
    """Sections du résumé sur l'argent (risque fixe, puis montant fixe pour comparer) et journal des trades."""
    annees = _annees(trades)
    avec_gaps = "sortie" in trades and trades["sortie"].notna().any()
    fixe = dataclasses.replace(p, sizing_mode="montant_fixe")
    lignes = ["", f"## Gestion du risque : risque fixe de {p.risque_pct:.0%} par trade", "",
              f"Capital de départ {_n(p.capital_initial)} $, recalculé après chaque trade fermé ; frais "
              f"{_n(p.frais_fixes_par_ordre, 2)} $ à l'achat et à la vente{f' + {p.frais_pct:.2%} par côté' if p.frais_pct else ''} ; "
              f"levier max {p.levier_max:g} ; "
              f"{'actions et cryptos en fractions' if p.fractions_autorisees else 'actions en nombre entier, cryptos en fractions'}. "
              "Le total investi des "
              "trades ouverts ne dépasse jamais le capital : s'il manque de la place, la position est réduite "
              "(« réduits ») ou le trade sauté. "
              + ("Gaps comptés : si le jour s'ouvre déjà au-delà du stop, sortie à l'ouverture."
                 if avec_gaps else "**Sans les gaps** (ce passage n'a pas gardé le prix d'ouverture du jour de sortie) : "
                 "sortie toujours au stop exact.")
              + f" Période : {_n(annees, 1)} ans.", ""]
    journaux = []
    for suffixe, nom in VARIANTES_STOP:
        if f"issue{suffixe}" not in trades:
            continue
        lignes += [f"### {nom[0].upper() + nom[1:]}", "",
                   "| Filtre | Pris | Réduits | Sautés | Gagnés / perdus | Réussite | Capital final | Gain | Par an "
                   "| Pire baisse | Pire trade |",
                   "|---|---|---|---|---|---|---|---|---|---|---|"]
        for seuil in SEUILS_ARGENT:
            choix = trades[trades[f"rr{suffixe}"] >= seuil]
            st, j = tp.simuler(choix, suffixe, p)
            if seuil in (2, 3):
                journaux.append(j.assign(stop_variante=nom, filtre=f"R:R >= {seuil:g}", mode="risque_fixe"))
            fini = st["gagnes"] + st["perdus"]
            par_an = (st["final"] / p.capital_initial) ** (1 / annees) - 1 if st["final"] > 0 else -1.0
            pire = (f"{_eur(st['pire_trade'])} ({st['pire_trade_r']:+.1f} R)" if np.isfinite(st["pire_trade"]) else "–")
            lignes.append(f"| R:R ≥ {seuil:g} | {st['pris']} | {st['reduits']} | {st['sautes']} | {st['gagnes']} / "
                          f"{st['perdus']} | {st['gagnes'] / fini if fini else 0:.0%} | "
                          f"{_n(st['final'])} $ | {_eur(st['total'])} ({st['pct']:+.0%}) | {par_an:+.0%} | "
                          f"−{st['pire_baisse']:.0%} | {pire} |")
        if avec_gaps:
            v = trades[(trades[f"issue{suffixe}"] == "perdu") & trades[f"sortie{suffixe}"].notna()]
            longs = v["cote"] == "bas"
            g = v[(longs & (v[f"sortie{suffixe}"] < v[f"stop{suffixe}"]))
                  | (~longs & (v[f"sortie{suffixe}"] > v[f"stop{suffixe}"]))]
            if len(v):
                r = ((g[f"sortie{suffixe}"] - g["entree"]) / (g["entree"] - g[f"stop{suffixe}"])).abs()
                lignes += ["", f"Pertes avec gap (tous les trades de cette ligne de stop) : {len(g)} sur {len(v)}"
                           + (f", en moyenne −{r.mean():.2f} R au lieu de −1 R (pire −{r.max():.1f} R)." if len(g) else ".")]
        lignes.append("")
    lignes += [f"## Pour comparer : montant fixe ({_n(fixe.mise_fixe)} $ par trade, {_n(fixe.plafond_fixe)} $ au "
               "maximum engagés), mêmes frais et mêmes sorties", "",
               "Comme le calcul « 100 € par trade, 1 000 € au maximum » d'avant (fractions d'action), mais avec les "
               "frais et les gaps. Le capital ne se recalcule pas : « par an » = gain ÷ plafond ÷ années.", "",
               "| Stop | Filtre | Pris | Sautés | Gagnés / perdus | Gain | Par an |", "|---|---|---|---|---|---|---|"]
    for suffixe, nom in VARIANTES_STOP:
        if f"issue{suffixe}" not in trades:
            continue
        for seuil in (2, 3):
            st, j = tp.simuler(trades[trades[f"rr{suffixe}"] >= seuil], suffixe, fixe)
            journaux.append(j.assign(stop_variante=nom, filtre=f"R:R >= {seuil:g}", mode="montant_fixe"))
            lignes.append(f"| {nom} | R:R ≥ {seuil:g} | {st['pris']} | {st['sautes']} | {st['gagnes']} / {st['perdus']} "
                          f"| {_eur(st['total'])} ({st['pct']:+.0%}) | {st['pct'] / annees:+.0%} |")
    return lignes, pd.concat(journaux, ignore_index=True) if journaux else pd.DataFrame()


def resume(trades: pd.DataFrame, infos: dict) -> str:
    entete = ("| Trades | Nombre | Terminés | Réussite | Moyenne par trade | Moyenne (entrée réelle) | Total |\n"
              "|---|---|---|---|---|---|---|")
    regle = TITRES.get(_regle(infos), f" — {_regle(infos)}")
    lignes = [f"# Backtest R:R ({infos['date']}){regle}", "",
              f"{infos['actifs']} actifs analysés sur {infos['univers']} (au hasard), {infos.get('annees', ANNEES):g} ans d'historique, "
              f"{infos['minutes']:.0f} min. {len(trades)} trades (doublons retirés : même actif, même BOS, même stop, "
              f"même objectif). Échecs : {infos['echecs']}.", "",
              "## Par seuil de R:R (ce que le filtre garderait)", "", entete]
    lignes.append(_ligne("tous", trades))
    for s in (1, 1.5, 2, 2.5, 3, 4, 5):
        lignes.append(_ligne(f"R:R ≥ {s:g}", trades[trades.rr >= s]))
    lignes += ["", "## Par tranche de R:R", "", entete]
    for a, b in TRANCHES:
        nom = f"{a:g} à {b:g}" if np.isfinite(b) else f"{a:g} et plus"
        lignes.append(_ligne(nom, trades[(trades.rr >= a) & (trades.rr < b)]))
    lignes += ["", "## Où mettre le stop : sous le 2e point ou sous le 3e (mêmes trades, même entrée)", "",
               "| Stop | Trades | Terminés | Réussite | Moyenne par trade | Total | R:R médian | Risque médian "
               "| R:R ≥ 2 : réussite / moyenne (nombre) | R:R ≥ 3 : réussite / moyenne (nombre) |",
               "|---|---|---|---|---|---|---|---|---|---|"]
    for suffixe, nom in (("", "le plus bas des deux (actuel)"), ("_2e", "sous le 2e point"), ("_3e", "sous le 3e point")):
        if f"issue{suffixe}" not in trades:
            continue
        v = trades[trades[f"rr{suffixe}"].notna()]
        fini = v[v[f"issue{suffixe}"].isin(["gagné", "perdu"])]
        if fini.empty:
            continue

        def stats(x, suffixe=suffixe):
            x = x[x[f"issue{suffixe}"].isin(["gagné", "perdu"])]
            if not len(x):
                return "–"
            return f"{(x[f'issue{suffixe}'] == 'gagné').mean():.0%} / {x[f'r{suffixe}'].mean():+.2f} R ({len(x)})"
        lignes.append(f"| {nom} | {len(v)} | {len(fini)} | {(fini[f'issue{suffixe}'] == 'gagné').mean():.0%} | "
                      f"{fini[f'r{suffixe}'].mean():+.2f} R | {fini[f'r{suffixe}'].sum():+.1f} R | "
                      f"{v[f'rr{suffixe}'].median():.2f} | {v[f'risque{suffixe}'].median():.1%} | "
                      f"{stats(v[v[f'rr{suffixe}'] >= 2])} | {stats(v[v[f'rr{suffixe}'] >= 3])} |")
    if "p2" in trades:
        n_egal = int((trades.p2 == trades.p3).sum())
        n_bas = int((trades.p3 < trades.p2).sum()) if (trades.cote == "bas").all() else int(
            ((trades.cote == "bas") & (trades.p3 < trades.p2) | (trades.cote == "haut") & (trades.p3 > trades.p2)).sum())
        lignes += ["", f"3e point au-delà du 2e (plus bas pour un achat) : {n_bas} trades ; au même prix : {n_egal}. "
                   "Un stop « au-delà de l'entrée » (point au-dessus du BOS pour un achat) ne compte pas dans sa ligne."]
    lignes += gestion_du_risque(trades)[0]
    lignes += ["", "## Actions / cryptos", "", entete]
    for c in ("action", "crypto"):
        for s in (2, 3):
            lignes.append(_ligne(f"{c}s, R:R ≥ {s}", trades[(trades.classe == c) & (trades.rr >= s)]))
    fini = trades[trades.issue != "en cours"]
    if not fini.empty:
        lignes += ["", f"Durée médiane jusqu'à l'issue : {fini.jours.median():.0f} jours D ; "
                       f"R:R médian {trades.rr.median():.2f} ; risque médian {trades.risque.median():.1%}."]
    lignes += ["", "Trades rejetés (pas montrés par la version A) : "
               + ", ".join(f"{k} {v}" for k, v in sorted(infos["rejets"].items(), key=lambda x: -x[1]))]
    lignes += ["", "Réussite = objectif (l'autre côté du range) atteint avant le stop. Moyenne en R : gagné = +R:R, "
               "perdu = −1. « Entrée réelle » : à l'ouverture si la bougie de la cassure s'ouvre au-delà du BOS."]
    return "\n".join(lignes)


def _regle(infos: dict) -> str:
    """Règle des 2 bougies d'un passage (les passages du 20/12/2026 n'ont que « deux_bougies »)."""
    return infos.get("regle") or ("les-deux" if infos.get("deux_bougies") else "non")


def ecrire_jours(sortie: str, actifs: list) -> None:
    """Bougies D de tous les actifs (les mêmes que celles du backtest), pour essayer d'autres sorties ensuite."""
    morceaux = []
    for a in actifs:
        d = a.serie("D")
        morceaux.append(pd.DataFrame({"actif": a.symbole, "jour": _jours_locaux(d, a.crypto).dt.strftime("%Y-%m-%d"),
                                      **{k: d[k].to_numpy(float) for k in ("open", "high", "low", "close")}}))
    if morceaux:
        os.makedirs(sortie, exist_ok=True)
        pd.concat(morceaux).to_csv(os.path.join(sortie, "jours.csv.gz"), index=False, float_format="%.8g")


def ecrire(sortie: str, trades: list[dict], infos: dict) -> None:
    t = pd.DataFrame(trades)
    if not t.empty:
        t = t.drop_duplicates(subset=["actif", "cote", "bos", "p2", "p3", "cible", "casse"]).reset_index(drop=True)
    os.makedirs(sortie, exist_ok=True)
    t.to_csv(os.path.join(sortie, "trades_rr.csv"), index=False)
    texte = resume(t, infos) if not t.empty else "# Backtest R:R : aucun trade"
    if not t.empty:
        gestion_du_risque(t)[1].to_csv(os.path.join(sortie, "journal_trades.csv"), index=False)
    open(os.path.join(sortie, "resume.md"), "w").write(texte + "\n")
    with open(os.path.join(sortie, "infos.json"), "w") as f:
        json.dump(infos, f)


def fusionner(dossiers: list[str], sortie: str) -> None:
    """Rassemble les passages par tranche (trades_rr.csv + infos.json de chaque dossier) en un seul résumé."""
    os.makedirs(sortie, exist_ok=True)
    trades, infos = [], {"actifs": 0, "univers": 0, "minutes": 0.0, "echecs": 0, "rejets": {}}
    for d in dossiers:
        t = pd.read_csv(os.path.join(d, "trades_rr.csv"))
        trades += t.to_dict("records")
        i = json.load(open(os.path.join(d, "infos.json")))
        infos["date"] = i["date"]
        for k in ("actifs", "univers", "echecs"):
            infos[k] += i[k]
        infos["minutes"] = max(infos["minutes"], i["minutes"])
        infos["regle"] = _regle(i)
        infos["annees"] = i.get("annees", ANNEES)
        for k, v in i["rejets"].items():
            infos["rejets"][k] = infos["rejets"].get(k, 0) + v
    ecrire(sortie, trades, infos)


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    p.add_argument("--sortie", default="outputs/comparaison")
    p.add_argument("--minutes", type=float, default=130, help="temps donné à l'analyse (on ne lance plus d'actif après)")
    p.add_argument("--symboles", help="liste séparée par des virgules ; défaut : tout l'univers")
    p.add_argument("--univers", choices=("scanner", "sp600"), default="scanner",
                   help="scanner : S&P 500, Euro Stoxx 50 coté à New York et cryptos ; sp600 : S&P SmallCap 600")
    p.add_argument("--graine", type=int, default=19122026)
    p.add_argument("--cadence", type=float, default=None,
                   help="secondes entre deux requêtes Alpaca (0,32 seul ; plus lent quand plusieurs passages tournent)")
    p.add_argument("--tranche", help="« i/n » : seulement le i-e actif sur n (passages en parallèle)")
    p.add_argument("--fusionner", nargs="+", help="dossiers des tranches à rassembler (rien n'est téléchargé)")
    p.add_argument("--regles", "--deux-bougies", dest="deux_bougies", nargs="*", choices=list(REGLES) + list(bb.REGLES_BOS) + list(bb.PRECIS), default=None,
                   help="règle(s) à essayer : non (actuelle), retour, touche3, les-deux (2 bougies), liquidite-0.5, plus-bas, zone-vue, plus-bas-zone-vue, tout-vue, range-devie, range-devie-0.25, range-devie-bos-15m, range-devie-liq-1h, liq-1h-bos-15m, vue-partout, vue-partout-liq-1h, vue-partout-0.25, methode, methode-plate, methode-liq-0.25, methode-finale, liq-0.25, zone-0.5, sans-limite, bos-suivi, et les règles du BOS de backtest_bos.py (backtest long, actions) ; "
                        "--deux-bougies seul : « les-deux » ; plusieurs : un dossier par règle dans --sortie")
    p.add_argument("--annees", type=float, default=ANNEES,
                   help="années d'historique ; plus de 2 : backtest long, depuis 2016 au plus (voir l'en-tête)")
    args = p.parse_args(argv)
    if args.deux_bougies is None:
        regles = ("non",)
    else:
        regles = tuple(dict.fromkeys(args.deux_bougies or ["les-deux"]))
    dossier = {g: args.sortie if len(regles) == 1 else os.path.join(args.sortie, g) for g in regles}
    if args.cadence:
        sr.CADENCE.intervalle = args.cadence
    if args.fusionner:
        fusionner(args.fusionner, args.sortie)
        print(open(os.path.join(args.sortie, "resume.md")).read())
        return 0
    os.makedirs(args.sortie, exist_ok=True)
    debut = time.monotonic()
    # 20 min de marge : l'offre gratuite d'Alpaca refuse les cours SIP de moins de 15 min (403), ce qui
    # arrive quand le chargement est court (petit passage, une seule tranche).
    maintenant = pd.Timestamp.now(tz="UTC").floor("min") - pd.Timedelta(minutes=20)
    limite = maintenant - pd.Timedelta(days=365 * args.annees)
    if args.annees > ANNEES:
        sr.DEBUT_JOUR_CRYPTO = DEBUT_CRYPTO_LONG
        sr.HISTO_4H_CRYPTO = round(365 * args.annees)
    if args.symboles:
        demandes = [s.strip().upper() for s in args.symboles.split(",") if s.strip()]
        actions, cryptos = [s for s in demandes if "/" not in s], [s for s in demandes if "/" in s]
    elif args.univers == "sp600":
        actions, cryptos = sr.univers_petites(), []
    else:
        actions = sr.univers_actions()
        actions += [s for s in sr.univers_europe_us() if s not in actions]
        cryptos = sr.univers_crypto()
    if args.tranche:
        i, n = (int(x) for x in args.tranche.split("/"))
        ordre = actions + cryptos
        random.Random(args.graine).shuffle(ordre)
        ordre = ordre[i - 1::n]
        actions, cryptos = [s for s in actions if s in ordre], [s for s in cryptos if s in ordre]
        rang = {s: k for k, s in enumerate(ordre)}
        actifs = sorted(sr.charger_actifs(actions, cryptos, maintenant), key=lambda a: rang[a.symbole])
    else:
        actifs = sr.charger_actifs(actions, cryptos, maintenant)
        random.Random(args.graine).shuffle(actifs)
    print(f"{len(actifs)} actifs chargés ({time.monotonic() - debut:.0f} s)", flush=True)
    if args.annees > ANNEES:
        ecrire_jours(args.sortie, actifs)
    trades: dict = {g: [] for g in regles}
    rejets: dict = {g: {} for g in regles}
    echecs: list[str] = []
    faits = 0
    file = iter(actifs)
    # Backtest long : un processus par cœur pour le calcul (« spawn » : les fils du chargement ne sont pas copiés),
    # et assez de fils pour que le téléchargement ait toujours un actif d'avance.
    coeurs = os.cpu_count() or 2
    processus = (ProcessPoolExecutor(coeurs, mp_context=multiprocessing.get_context("spawn"))
                 if args.annees > ANNEES else None)
    fils = coeurs + 3 if processus is not None else sr.TRAVAILLEURS
    with ThreadPoolExecutor(fils) as ex:
        en_cours = {}
        for a in file:
            en_cours[ex.submit(analyser, a, limite, regles, args.annees, processus)] = a
            if len(en_cours) >= fils:
                break
        while en_cours:
            finis, _ = wait(en_cours, return_when=FIRST_COMPLETED)
            for f in finis:
                a = en_cours.pop(f)
                res, err = f.result()
                for g, (t, r) in res.items():
                    trades[g] += t
                    for k, v in r.items():
                        rejets[g][k] = rejets[g].get(k, 0) + v
                faits += 1
                if err:
                    echecs.append(a.symbole)
                    print(f"{a.symbole} : échec\n{err}", file=sys.stderr)
                if faits % 25 == 0:
                    n = ", ".join(f"{g} {len(trades[g])}" for g in regles)
                    print(f"{faits} actifs, trades : {n} ({time.monotonic() - debut:.0f} s)", flush=True)
                    for g in regles:
                        ecrire(dossier[g], trades[g], {"date": maintenant.strftime("%d/%m/%Y"), "actifs": faits,
                                                       "univers": len(actifs), "minutes": (time.monotonic() - debut) / 60,
                                                       "echecs": len(echecs), "rejets": rejets[g], "regle": g,
                                                       "annees": args.annees})
                if time.monotonic() - debut < args.minutes * 60:
                    nxt = next(file, None)
                    if nxt is not None:
                        en_cours[ex.submit(analyser, nxt, limite, regles, args.annees, processus)] = nxt
    if processus is not None:
        processus.shutdown()
    for g in regles:
        infos = {"date": maintenant.strftime("%d/%m/%Y"), "actifs": faits, "univers": len(actifs),
                 "minutes": (time.monotonic() - debut) / 60, "echecs": len(echecs), "rejets": rejets[g], "regle": g, "annees": args.annees}
        ecrire(dossier[g], trades[g], infos)
        print(open(os.path.join(dossier[g], "resume.md")).read())
    return 0


if __name__ == "__main__":
    sys.exit(main())
