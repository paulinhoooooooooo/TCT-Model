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
    args = p.parse_args(argv)
    symboles = [s.strip().upper() for s in args.symboles.split(",") if s.strip()]
    jours = [j.strip() for j in args.jours.split(",") if j.strip()]
    debut = (pd.Timestamp(min(jours)) - pd.Timedelta(days=5)).strftime("%Y-%m-%d")
    http = sr.http_du_fil()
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
