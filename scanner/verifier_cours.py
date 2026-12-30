# -*- coding: utf-8 -*-
"""
verifier_cours.py — Cours journaliers d'actions tels qu'Alpaca les donne au scanner (17/12/2026)
================================================================================================

Pour comparer avec le graphique TradingView quand un range semble faux (cas SKYD et JNJ) : affiche les
bougies D de quelques jours pour chaque réglage d'ajustement des cours (divisions, dividendes, scissions).

Usage (GitHub, secrets Alpaca) :
  python scanner/verifier_cours.py --symboles SKYD,JNJ --jours 2026-10-07,2026-10-13 \
      --ajustements "split;split,dividend;all"
"""

from __future__ import annotations

import argparse
import sys

import pandas as pd

import alpaca as ap
import scanner_ranges as sr


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    p.add_argument("--symboles", default="SKYD,JNJ")
    p.add_argument("--jours", default="2026-10-07,2026-10-13")
    p.add_argument("--ajustements", default="split;split,dividend;all")
    p.add_argument("--unite", choices=("D", "5m"), default="D", help="5m : toutes les bougies 5 min de séance, du 1er au dernier jour")
    args = p.parse_args(argv)
    symboles = [s.strip().upper() for s in args.symboles.split(",") if s.strip()]
    jours = [j.strip() for j in args.jours.split(",") if j.strip()]
    debut = (pd.Timestamp(min(jours)) - pd.Timedelta(days=5)).strftime("%Y-%m-%d")
    http = sr.http_du_fil()
    if args.unite == "5m":
        # Alpaca refuse les 15 dernières minutes : on s'arrête avant (jours passés : à la fin du dernier jour)
        fin = min(pd.Timestamp(max(jours), tz="UTC") + pd.Timedelta(hours=23, minutes=59),
                  pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
        brut = ap.alpaca_query(http, "bars", symboles, {"timeframe": "5Min", "start": min(jours), "end": fin,
                                                        "adjustment": sr.AJUSTEMENT})
        for s in symboles:
            for b in sr.seance_actions(sr._cadre(brut.get(s, []))).itertuples():
                print(f"COURS,{s},{b.t.isoformat()},{b.open:g},{b.high:g},{b.low:g},{b.close:g}")
        return 0
    for aj in [a.strip() for a in args.ajustements.split(";") if a.strip()]:
        print(f"\n=== Ajustement « {aj} » ===")
        try:
            brut = ap.alpaca_query(http, "bars", symboles, {"timeframe": "1Day", "start": debut, "adjustment": aj})
        except Exception as err:  # noqa: BLE001
            print(f"Refusé par Alpaca : {err}")
            continue
        for s in symboles:
            rows = brut.get(s, [])
            if not rows:
                print(f"{s} : aucun cours")
                continue
            df = sr.journalier_actions(rows)
            df["jour"] = df["start"].dt.tz_convert(sr.NY).dt.strftime("%Y-%m-%d")
            for j in jours:
                x = df[df["jour"] == j]
                if x.empty:
                    print(f"{s} {j} : pas de séance")
                else:
                    r = x.iloc[0]
                    print(f"{s} {j} : ouverture {r.open:.2f} haut {r.high:.2f} bas {r.low:.2f} clôture {r.close:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
