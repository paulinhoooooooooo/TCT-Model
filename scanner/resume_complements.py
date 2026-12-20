# -*- coding: utf-8 -*-
"""
resume_complements.py — Chiffres du rapport « gestion du risque » (20/12/2026)
=============================================================================

À partir d'un passage rr fusionné (trades_rr.csv, avec les gaps) et des compléments (rejeu_5min.csv,
resultats.csv) : argent en risque fixe pour chaque stop et chaque R:R, stop classique contre Stop Limit hors
séance, gaps, résultats d'entreprise (pas d'entrée / sortie la veille), durée des trades selon le R:R.

Actions : rejeu au 5 min (stop classique = référence). Cryptos : backtest journalier (jamais fermées).

Usage : python scanner/resume_complements.py --fusion outputs/fusion --complements outputs/complements \\
            --sortie outputs/rapport
"""

from __future__ import annotations

import argparse
import dataclasses
import os
import sys

import numpy as np
import pandas as pd

import taille_position as tp

STOPS = (("_min", "", "Stop actuel (le plus bas des deux points)"), ("_2e", "_2e", "Stop sous le 2e point"),
         ("_3e", "_3e", "Stop sous le 3e point"))
SEUILS = (2, 3)
JOURS_SANS_RESULTATS = 10


def cadre(trades: pd.DataFrame, rejeu: pd.DataFrame, variante: str, suffixe: str, mode: str) -> pd.DataFrame:
    """Trades d'un stop et d'une façon de sortir, colonnes sans suffixe (stop, rr, issue, jours, sortie)."""
    base = trades[["actif", "classe", "cote", "casse", "entree", "cible"]].copy()
    for k in ("stop", "rr", "issue", "jours", "sortie"):
        base[k] = trades[f"{k}{suffixe}"] if f"{k}{suffixe}" in trades else np.nan
    r = rejeu[(rejeu.variante == variante) & (rejeu["mode"] == mode)].set_index("ligne")
    act = base.index[(base.classe == "action") & base.index.isin(r.index)]
    base.loc[act, "issue"] = r.loc[act, "issue"]
    base.loc[act, "sortie"] = r.loc[act, "sortie"]
    le = pd.to_datetime(r.loc[act, "le"], errors="coerce")
    casse = pd.to_datetime(base.loc[act, "casse"])
    jours = [np.busday_count(c.date(), l.date()) if pd.notna(l) else np.nan for c, l in zip(casse, le)]
    base.loc[act, "jours"] = jours
    base.loc[act, "le"] = r.loc[act, "le"]
    base.loc[act, "hors_seance"] = r.loc[act, "hors_seance"].astype(bool)
    base.loc[act, "attente"] = r.loc[act, "attente"]
    # actions sans rejeu (R:R sous 2 pour ce stop) : hors du rapport
    return base[(base.classe != "action") | base.index.isin(r.index)]


def r_reel(f: pd.DataFrame) -> pd.Series:
    sens = np.where(f.cote == "bas", 1, -1)
    return sens * (f.sortie - f.entree) / (sens * (f.entree - f.stop))


def annees(trades: pd.DataFrame) -> float:
    c = pd.to_datetime(trades.casse)
    return (c.max() - c.min()).days / 365.25


def argent(f: pd.DataFrame, p: tp.Parametres, ans: float) -> dict:
    st, j = tp.simuler(f, "", p)
    st["par_an"] = (st["final"] / p.capital_initial) ** (1 / ans) - 1 if st["final"] > 0 else -1.0
    st["journal"] = j
    return st


def _pct(x):
    return f"{x:+.0%}" if np.isfinite(x) else "–"


def resultats_de(resultats: pd.DataFrame) -> dict[str, np.ndarray]:
    return {s: np.sort(pd.to_datetime(g.jour_de_reaction).values.astype("datetime64[D]"))
            for s, g in resultats.groupby("actif")}


def croise_resultats(f: pd.DataFrame, res: dict, fin_col: str = "le", jours_max: int | None = None) -> pd.Series:
    """Vrai si des résultats tombent après l'entrée : avant la sortie (fin_col) ou dans jours_max jours ouvrés."""
    out = []
    for r in f.itertuples():
        dates = res.get(r.actif)
        if dates is None or r.classe != "action":
            out.append(False)
            continue
        c = np.datetime64(pd.Timestamp(r.casse).date(), "D")
        if jours_max is not None:
            fin = np.busday_offset(c, jours_max, roll="forward")
        else:
            le = getattr(r, fin_col, None)
            fin = np.datetime64(le, "D") if isinstance(le, str) and le else np.datetime64("2100-01-01")
        out.append(bool(((dates > c) & (dates <= fin)).any()))
    return pd.Series(out, index=f.index)


def main(argv=None) -> int:
    a = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    a.add_argument("--fusion", required=True)
    a.add_argument("--complements", required=True)
    a.add_argument("--sortie", required=True)
    args = a.parse_args(argv)
    os.makedirs(args.sortie, exist_ok=True)
    trades = pd.read_csv(os.path.join(args.fusion, "trades_rr.csv"))
    rejeu = pd.read_csv(os.path.join(args.complements, "rejeu_5min.csv"))
    res = resultats_de(pd.read_csv(os.path.join(args.complements, "resultats.csv")))
    p = tp.PARAMS
    ans = annees(trades)
    L = [f"# Chiffres du rapport ({len(trades)} trades, {ans:.1f} ans, capital {p.capital_initial:.0f} $, "
         f"risque {p.risque_pct:.0%}, frais {p.frais_fixes_par_ordre} $ par ordre, fractions "
         f"{'oui' if p.fractions_autorisees else 'non'})", ""]
    journaux = []

    # 1. référence : stop classique
    L += ["## 1. Référence (stop classique, gaps comptés)", "",
          "| Stop | R:R | Pris | Réduits | Sautés | Gagnés / perdus | Réussite | Gain | Par an | Pire baisse | "
          "Pire trade (R) | Durée moyenne (j) |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    ref = {}
    for var, suf, nom in STOPS:
        for s in SEUILS:
            f = cadre(trades, rejeu, var, suf, "classique")
            f = f[f.rr >= s]
            st = argent(f, p, ans)
            ref[(var, s)] = (f, st)
            journaux.append(st["journal"].assign(stop=nom, filtre=f"R:R >= {s}", sortie_mode="classique"))
            fini = st["gagnes"] + st["perdus"]
            pris = st["journal"][st["journal"].pris]
            dur = (pd.to_datetime(pris.sortie_le, errors="coerce") - pd.to_datetime(pris.entree_le)).dt.days.mean()
            L.append(f"| {nom} | ≥ {s} | {st['pris']} | {st['reduits']} | {st['sautes']} | {st['gagnes']} / "
                     f"{st['perdus']} | {st['gagnes'] / max(fini, 1):.0%} | {st['total']:+.0f} $ ({st['pct']:+.0%}) | "
                     f"{_pct(st['par_an'])} | −{st['pire_baisse']:.0%} | {st['pire_trade_r']:+.1f} | {dur:.0f} |")

    # 2. durée des trades selon le R:R (tous les trades terminés, stop classique)
    L += ["", "## 2. Durée d'un trade selon le R:R (jours calendaires, de l'entrée à la sortie)", "",
          "| R:R | " + " | ".join(n for _, _, n in STOPS) + " |", "|---|" + "---|" * len(STOPS)]
    tranches = [(2, 3), (3, 4), (4, 5), (5, np.inf), (2, np.inf), (3, np.inf)]
    cadres = {var: cadre(trades, rejeu, var, suf, "classique") for var, suf, _ in STOPS}
    for lo, hi in tranches:
        cases = []
        for var, suf, _ in STOPS:
            f = cadres[var]
            f = f[(f.rr >= lo) & (f.rr < hi) & f.issue.isin(["gagné", "perdu"])]
            d = pd.Series(np.where(f.classe == "crypto", f.jours,
                                   (pd.to_datetime(f.le, errors="coerce") - pd.to_datetime(f.casse)).dt.days),
                          index=f.index, dtype=float)
            g, pe = d[f.issue == "gagné"], d[f.issue == "perdu"]
            cases.append(f"{d.mean():.0f} j (médiane {d.median():.0f} ; gagnés {g.mean():.0f} j, perdus "
                         f"{pe.mean():.0f} j ; n={len(d)})" if len(d) else "–")
        nom = f"{lo:g} à {hi:g}" if np.isfinite(hi) else f"{lo:g} et plus"
        L.append(f"| {nom} | " + " | ".join(cases) + " |")

    # 3. stop classique contre Stop Limit hors séance
    L += ["", "## 3. Stop classique ou Stop Limit hors séance (limite 0,5 / 1 / 2 % sous le stop)", "",
          "| Stop | R:R | Classique | SL 0,5 % | SL 1 % | SL 2 % | Pertes déclenchées hors séance (1 %) | "
          "Faux déclenchements (1 %) | Pas exécuté tout de suite (1 %) | Perte moyenne classique / SL 1 % (R) |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for var, suf, nom in STOPS:
        for s in SEUILS:
            f0, st0 = ref[(var, s)]
            cases = [f"{st0['pct']:+.0%}"]
            for m in ("0.005", "0.01", "0.02"):
                f = cadre(trades, rejeu, var, suf, f"stop_limite_{m}")
                f = f[f.rr >= s]
                st = argent(f, p, ans)
                if m == "0.01":
                    journaux.append(st["journal"].assign(stop=nom, filtre=f"R:R >= {s}", sortie_mode="stop limite 1 %"))
                    f1 = f
                cases.append(f"{st['pct']:+.0%}")
            a1 = f1[(f1.classe == "action") & (f1.issue == "perdu")]
            hs = int(a1.hors_seance.fillna(False).astype(bool).sum())
            faux = int(((f1.issue == "perdu") & (f0.issue.reindex(f1.index) == "gagné")).sum())
            attente = int((f1.attente.fillna(0) > 0).sum())
            p0 = r_reel(f0[(f0.classe == "action") & (f0.issue == "perdu")]).mean()
            p1 = r_reel(a1).mean()
            L.append(f"| {nom} | ≥ {s} | " + " | ".join(cases) + f" | {hs} sur {len(a1)} | {faux} | {attente} | "
                     f"{p0:+.2f} / {p1:+.2f} |")

    # 4. gaps (stop classique)
    L += ["", "## 4. Gaps (stop classique, actions)", "",
          "| Stop | R:R | Pertes | Dont gaps | Perte moyenne d'un gap (R) | Pire gap (R) | Gaps le jour des résultats |",
          "|---|---|---|---|---|---|---|"]
    for var, suf, nom in STOPS:
        for s in SEUILS:
            f0, _ = ref[(var, s)]
            pe = f0[(f0.classe == "action") & (f0.issue == "perdu")]
            rr = r_reel(pe)
            gap = pe[rr < -1.0001]
            jr = 0
            for r in gap.itertuples():
                d = res.get(r.actif)
                if d is not None and isinstance(r.le, str) and (d == np.datetime64(r.le, "D")).any():
                    jr += 1
            L.append(f"| {nom} | ≥ {s} | {len(pe)} | {len(gap)} ({len(gap) / max(len(pe), 1):.0%}) | "
                     f"{r_reel(gap).mean():+.2f} | {r_reel(gap).min():+.1f} | {jr} |")

    # 5. résultats d'entreprise
    L += ["", f"## 5. Résultats d'entreprise ({len(res)} sociétés du S&P 500 avec leurs dates)", "",
          "| Stop | R:R | Trades qui traversent des résultats : réussite / R moyen (n) | Les autres : réussite / R moyen (n) "
          f"| Référence | Pas d'entrée si résultats ≤ {JOURS_SANS_RESULTATS} j ouvrés | Sortie la veille des résultats |",
          "|---|---|---|---|---|---|---|"]
    for var, suf, nom in STOPS:
        for s in SEUILS:
            f0, st0 = ref[(var, s)]
            fini = f0[f0.issue.isin(["gagné", "perdu"]) & (f0.classe == "action")]
            x = croise_resultats(fini, res)

            def resume_groupe(g):
                return (f"{(g.issue == 'gagné').mean():.0%} / {r_reel(g).mean():+.2f} R ({len(g)})" if len(g) else "–")
            sans = f0[~croise_resultats(f0, res, jours_max=JOURS_SANS_RESULTATS)]
            st1 = argent(sans, p, ans)
            f2 = cadre(trades, rejeu, var, suf, "sortie_avant")
            st2 = argent(f2[f2.rr >= s], p, ans)
            journaux.append(st2["journal"].assign(stop=nom, filtre=f"R:R >= {s}", sortie_mode="sortie avant résultats"))
            L.append(f"| {nom} | ≥ {s} | {resume_groupe(fini[x])} | {resume_groupe(fini[~x])} | {st0['pct']:+.0%} | "
                     f"{st1['pct']:+.0%} ({st1['pris']} pris) | {st2['pct']:+.0%} |")

    open(os.path.join(args.sortie, "chiffres.md"), "w").write("\n".join(L) + "\n")
    pd.concat(journaux, ignore_index=True).to_csv(os.path.join(args.sortie, "journal_trades.csv"), index=False)
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
