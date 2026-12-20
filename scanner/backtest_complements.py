# -*- coding: utf-8 -*-
"""
backtest_complements.py — Compléments du backtest R:R (20/12/2026), sur les trades d'un passage déjà fait
==========================================================================================================

Les mêmes trades (même entrée, même stop, même objectif) sont rejoués au 5 min, toutes séances (pré-marché
4 h – 9 h 30, séance 9 h 30 – 16 h, après-marché 16 h – 20 h, heure de New York), de plusieurs façons :

  - classique      : stop actif seulement en séance (IBKR par défaut) ; s'il est cassé pendant la fermeture,
                     sortie à l'ouverture (gap) ;
  - stop_limite_X  : Stop Limit « autorisé hors des heures normales » (IBKR) : le stop peut se déclencher en
                     pré-marché ou en après-marché ; il devient alors un ordre limite à X % sous le stop, exécuté
                     seulement à ce prix ou mieux (s'il a déjà sauté plus bas, on attend que le prix remonte) ;
  - sortie_avant   : comme classique, mais sortie à la clôture de la veille des résultats d'entreprise ;
  - (l'essai « pas d'entrée si des résultats tombent dans les 10 jours ouvrés » se fait au résumé, à partir des
    dates des résultats : il ne demande pas de cours).

Règles communes, comme le backtest : le jour de la cassure, seul l'objectif compte (en séance) ; l'objectif est
un ordre en séance ; un trade qui touche le stop et l'objectif dans le même 5 min compte comme perdu.

Dates des résultats : communiqués déposés à la SEC (formulaire 8-K, rubrique 2.02), avec leur heure : après
16 h, la réaction est le lendemain. Seulement pour le S&P 500 (pas pour les sociétés européennes cotées à New
York, qui ne déposent pas de 8-K). Cryptos : jamais fermées, pas de résultats, inchangées.

Usage (GitHub, secrets Alpaca) :
  python scanner/backtest_complements.py --trades outputs/fusion/trades_rr.csv --sortie outputs/complements
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Optional

import numpy as np
import pandas as pd

import alpaca as ap
import scanner_ranges as sr

MARGES = (0.005, 0.01, 0.02)          # limite du Stop Limit : 0,5 %, 1 %, 2 % sous le stop
JOURS_SANS_RESULTATS = 10             # pas d'entrée si des résultats tombent dans ces jours ouvrés
ORIGINE = pd.Timestamp("2024-12-02", tz=sr.NY)
BLOC = 28                             # jours par téléchargement de 5 min (≈ 20 séances × 192 barres)
SEC_UA = {"User-Agent": "TCT-Model backtest research", "Accept": "application/json"}
SEC_DEBUT = "2024-12-01"
PRE, SEANCE, POST = 4 * 60, 9 * 60 + 30, 16 * 60
FIN_POST = 20 * 60
VARIANTES_STOP = ("", "_2e", "_3e")


# ---------------------------------------------------------------------------------------------------------------
# Dates des résultats (SEC)
# ---------------------------------------------------------------------------------------------------------------


def jour_de_reaction(acceptation_utc: str) -> date:
    """Premier jour de séance où le cours réagit : le jour même si déposé avant 16 h (New York), sinon le jour
    ouvré suivant ; un dépôt du week-end compte pour le lundi."""
    t = pd.Timestamp(acceptation_utc)
    t = (t.tz_localize("UTC") if t.tzinfo is None else t).tz_convert(sr.NY)
    j = pd.Timestamp(t.date())
    if t.hour * 60 + t.minute >= POST:
        j += pd.offsets.BDay(1)
    elif j.weekday() >= 5:
        j += pd.offsets.BDay(1)
    return j.date()


def _resultats_du_bloc(r: dict) -> list[str]:
    out = []
    for f, items, acc in zip(r.get("form", []), r.get("items", []), r.get("acceptanceDateTime", [])):
        if f == "8-K" and "2.02" in str(items).split(","):
            out.append(acc)
    return out


def dates_resultats(http: ap.Http, cik: int) -> list[date]:
    base = "https://data.sec.gov/submissions/"
    d = json.loads(http.get(f"{base}CIK{cik:010d}.json", headers=SEC_UA))
    acc = _resultats_du_bloc(d["filings"]["recent"])
    for f in d["filings"].get("files", []):
        if f.get("filingTo", "") >= SEC_DEBUT:
            acc += _resultats_du_bloc(json.loads(http.get(base + f["name"], headers=SEC_UA)))
    return sorted({jour_de_reaction(a) for a in acc if a[:10] >= SEC_DEBUT})


def ciks_sp500(http: ap.Http) -> dict[str, int]:
    df = pd.read_csv(io.BytesIO(http.get(sr.SP500_CSV)))
    sym = df["Symbol"].astype(str).str.strip().str.upper().str.replace("-", ".", regex=False)
    return {s: int(c) for s, c in zip(sym, df["CIK"]) if pd.notna(c)}


# ---------------------------------------------------------------------------------------------------------------
# Cours 5 min, toutes séances
# ---------------------------------------------------------------------------------------------------------------


def jour_num(x) -> int:
    """Date -> numéro de jour (jours depuis 1970), pour comparer vite."""
    return int(np.datetime64(pd.Timestamp(x).date(), "D").astype(np.int64))


def jour_txt(n: int) -> str:
    return str(np.datetime64(int(n), "D"))


class Barres:
    """5 min d'un actif, toutes séances, par blocs de BLOC jours alignés sur ORIGINE (partagés entre les trades
    de l'actif). Chaque bloc : (jour, minute à New York, open, high, low, close) en tableaux."""

    def __init__(self, symbole: str, maintenant: pd.Timestamp):
        self.symbole, self.maintenant, self.blocs = symbole, maintenant, {}
        self.requetes = 0

    def _telecharger(self, d: pd.Timestamp, f: pd.Timestamp) -> pd.DataFrame:
        rows = ap.alpaca_query(sr.http_du_fil(), "bars", [self.symbole],
                               {"timeframe": "5Min", "start": sr._iso(d.tz_convert("UTC")),
                                "end": sr._iso(f.tz_convert("UTC")), "adjustment": sr.AJUSTEMENT})
        self.requetes += 1
        return sr._cadre(rows.get(self.symbole, []))

    def bloc(self, k: int):
        if k not in self.blocs:
            d = ORIGINE + pd.Timedelta(days=BLOC * k)
            f = min(d + pd.Timedelta(days=BLOC), self.maintenant)
            df = self._telecharger(d, f) if d < f else pd.DataFrame(columns=["t", "open", "high", "low", "close"])
            if df.empty:
                self.blocs[k] = tuple(np.array([], dtype=t) for t in (np.int64, np.int64, float, float, float, float))
            else:
                loc = df["t"].dt.tz_convert(sr.NY)
                jours = loc.dt.tz_localize(None).dt.normalize().to_numpy().astype("datetime64[D]").astype(np.int64)
                minutes = (loc.dt.hour * 60 + loc.dt.minute).to_numpy().astype(np.int64)
                garde = (minutes >= PRE) & (minutes < FIN_POST)
                self.blocs[k] = (jours[garde], minutes[garde]) + tuple(
                    df[c].to_numpy(float)[garde] for c in ("open", "high", "low", "close"))
        return self.blocs[k]

    def depuis(self, jour):
        """Barres à partir du jour donné (heure de New York), bloc par bloc, jusqu'à maintenant."""
        j0 = jour_num(jour)
        k = int((pd.Timestamp(jour).tz_localize(sr.NY) - ORIGINE).days // BLOC)
        while ORIGINE + pd.Timedelta(days=BLOC * k) < self.maintenant:
            b = self.bloc(k)
            i = int(np.searchsorted(b[0], j0, side="left"))
            if i < len(b[0]):
                yield tuple(x[i:] for x in b)
            k += 1


# ---------------------------------------------------------------------------------------------------------------
# Rejouer un trade
# ---------------------------------------------------------------------------------------------------------------


def rejouer(blocs, casse, entree: float, stop: float, cible: float, long: bool, resultats,
            marges=MARGES) -> dict:
    """Issue de chaque façon de sortir : {mode: {"issue", "sortie", "le", "hors_seance", "attente",
    "declenche"}}. issue : gagné / perdu / en cours. Pour « sortie_avant », une sortie avant les résultats compte
    « gagné » ou « perdu » selon le prix de sortie (au-dessus ou au-dessous de l'entrée pour un achat)."""
    sens = 1 if long else -1
    c0 = jour_num(casse)
    reactions = sorted(n for n in (jour_num(r) for r in resultats) if n > c0)
    e0 = reactions[0] if reactions else None
    sl = [(f"stop_limite_{m:g}", stop * (1 - sens * m)) for m in marges]
    modes = {"classique": None, "sortie_avant": None, **{nom: None for nom, _ in sl}}
    declenche = {nom: None for nom, _ in sl}      # (jour, hors séance)
    au_dela = (lambda p: p < stop) if long else (lambda p: p > stop)
    atteint = (lambda p: p >= cible) if long else (lambda p: p <= cible)

    def pire(a, b):
        return min(a, b) if long else max(a, b)

    def finir(mode, issue, prix, jour, hors_seance=False, attente=0):
        modes[mode] = {"issue": issue, "sortie": float(prix), "le": jour_txt(jour), "hors_seance": bool(hors_seance),
                       "attente": int(attente), "declenche": declenche.get(mode) is not None}

    cloture = None                                # (jour, prix) de la dernière barre de séance vue
    for jours, minutes, o, h, l, c in blocs:
        for i in range(len(jours)):
            j, mn = int(jours[i]), int(minutes[i])
            seance = SEANCE <= mn < POST
            haut, bas = (h[i], l[i]) if long else (l[i], h[i])
            # sortie la veille des résultats : à la clôture de la dernière séance avant le jour de réaction
            if modes["sortie_avant"] is None and e0 is not None and j >= e0 and cloture is not None and cloture[0] < e0:
                finir("sortie_avant", "gagné" if sens * (cloture[1] - entree) > 0 else "perdu", cloture[1], cloture[0])
            if j == c0 and mn < POST:
                # jour de la cassure (avant la fin de séance) : seul l'objectif compte
                if seance and atteint(haut):
                    for mode in modes:
                        if modes[mode] is None:
                            finir(mode, "gagné", cible, j)
                if seance:
                    cloture = (j, c[i])
                continue
            # Stop Limit autorisé hors séance : actif aussi en pré-marché et en après-marché
            for nom, limite in sl:
                if modes[nom] is not None:
                    continue
                if declenche[nom] is None:
                    if au_dela(bas):
                        declenche[nom] = (j, not seance)
                        prix = pire(o[i], stop)
                        if sens * (prix - limite) >= 0:
                            finir(nom, "perdu", prix, j, not seance)
                            continue
                    elif seance and atteint(haut):
                        finir(nom, "gagné", cible, j)
                        continue
                    else:
                        continue
                # ordre limite en attente (le prix a sauté sous la limite) : exécuté s'il revient à la limite
                if (h[i] >= limite) if long else (l[i] <= limite):
                    jd, hs = declenche[nom]
                    finir(nom, "perdu", max(o[i], limite) if long else min(o[i], limite), j, hs,
                          np.busday_count(np.datetime64(jd, "D"), np.datetime64(j, "D")))
            # stop classique (et sortie avant les résultats) : seulement en séance
            if seance:
                for mode in ("classique", "sortie_avant"):
                    if modes[mode] is not None:
                        continue
                    if au_dela(bas):
                        finir(mode, "perdu", pire(o[i], stop), j)
                    elif atteint(haut):
                        finir(mode, "gagné", cible, j)
                cloture = (j, c[i])
            if all(v is not None for v in modes.values()):
                return modes
    for mode in modes:
        if modes[mode] is None:
            modes[mode] = {"issue": "en cours", "sortie": np.nan, "le": "", "hors_seance": False, "attente": 0,
                           "declenche": declenche.get(mode) is not None}
    return modes


# ---------------------------------------------------------------------------------------------------------------


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    p.add_argument("--trades", required=True, help="trades_rr.csv d'un passage (fusionné)")
    p.add_argument("--sortie", default="outputs/complements")
    p.add_argument("--rr-min", type=float, default=2.0, help="seulement les trades d'au moins ce R:R (une variante)")
    p.add_argument("--symboles", default="", help="seulement ces actifs (essai rapide), séparés par des virgules")
    args = p.parse_args(argv)
    os.makedirs(args.sortie, exist_ok=True)
    debut = time.monotonic()
    maintenant = (pd.Timestamp.now(tz="UTC").floor("min") - pd.Timedelta(minutes=20)).tz_convert(sr.NY)
    trades = pd.read_csv(args.trades)
    actions = trades[(trades.classe == "action")
                     & (trades[[f"rr{s}" for s in VARIANTES_STOP]].max(axis=1) >= args.rr_min)].copy()
    if args.symboles.strip():
        actions = actions[actions.actif.isin([x.strip().upper() for x in args.symboles.split(",")])]
    print(f"{len(actions)} trades d'actions à rejouer ({actions.actif.nunique()} actifs)", flush=True)

    # 1. dates des résultats
    http_sec = ap.Http(headers=SEC_UA, min_interval=0.15, retries=3)
    try:
        ciks = ciks_sp500(http_sec)
    except Exception as err:  # noqa: BLE001
        print(f"Liste du S&P 500 (CIK) indisponible : {err}", file=sys.stderr)
        ciks = {}
    resultats: dict[str, list[date]] = {}
    for s in sorted(actions.actif.unique()):
        if s in ciks:
            try:
                resultats[s] = dates_resultats(http_sec, ciks[s])
            except Exception as err:  # noqa: BLE001
                print(f"{s} : résultats SEC indisponibles ({err})", file=sys.stderr)
    pd.DataFrame([(s, d.isoformat()) for s, ds in resultats.items() for d in ds],
                 columns=["actif", "jour_de_reaction"]).to_csv(os.path.join(args.sortie, "resultats.csv"), index=False)
    print(f"Résultats SEC : {len(resultats)} sociétés, {sum(map(len, resultats.values()))} dates "
          f"({time.monotonic() - debut:.0f} s)", flush=True)

    # 2. rejouer les trades au 5 min
    def un_actif(sym: str) -> tuple[list[dict], Optional[str], int]:
        b = Barres(sym, maintenant)
        out = []
        try:
            for idx, r in actions[actions.actif == sym].iterrows():
                for s in VARIANTES_STOP:
                    stop, rr = r.get(f"stop{s}"), r.get(f"rr{s}")
                    if pd.isna(stop) or pd.isna(rr) or rr < args.rr_min:
                        continue
                    res = rejouer(b.depuis(r.casse), r.casse, r.entree, stop, r.cible,
                                  r.cote == "bas", resultats.get(sym, []))
                    for mode, v in res.items():
                        out.append({"ligne": idx, "actif": sym, "variante": s or "_min", "mode": mode, **v})
            return out, None, b.requetes
        except Exception:  # noqa: BLE001
            return out, traceback.format_exc(), b.requetes

    lignes, echecs, requetes = [], [], 0
    symboles = sorted(actions.actif.unique())
    with ThreadPoolExecutor(sr.TRAVAILLEURS) as ex:
        for k, (sym, (out, err, n)) in enumerate(zip(symboles, ex.map(un_actif, symboles)), 1):
            lignes += out
            requetes += n
            if err:
                echecs.append(sym)
                print(f"{sym} : échec\n{err}", file=sys.stderr)
            if k % 25 == 0:
                print(f"{k}/{len(symboles)} actifs, {requetes} requêtes ({time.monotonic() - debut:.0f} s)", flush=True)
    pd.DataFrame(lignes).to_csv(os.path.join(args.sortie, "rejeu_5min.csv"), index=False)
    with open(os.path.join(args.sortie, "infos.json"), "w") as f:
        json.dump({"trades": len(actions), "actifs": len(symboles), "echecs": echecs, "requetes": requetes,
                   "minutes": (time.monotonic() - debut) / 60, "societes_resultats": len(resultats)}, f)
    print(f"Fini : {len(lignes)} lignes, {len(echecs)} échecs, {requetes} requêtes, "
          f"{(time.monotonic() - debut) / 60:.0f} min", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
