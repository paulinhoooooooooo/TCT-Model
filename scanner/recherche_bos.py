"""Recherche « BOS puis retour au plus bas » en vue D.

Motif cherché (schéma de l'utilisateur) :
  1. une forte baisse (au moins 30 % du plus haut au plus bas) en structure baissière : sommets de plus en
     plus bas et creux de plus en plus bas sur le Zig Zag « 2 bougies » ;
  2. un BOS : une clôture au-dessus du dernier sommet avant le plus bas ;
  3. le sommet qui suit le BOS ;
  4. le prix qui redescend vers le plus bas.
Le range va du plus bas au sommet après le BOS. Seuls les ranges encore vivants sont gardés (pas de
clôture au-delà de -0,3 ou de 1,3).

    python scanner/recherche_bos.py                         # S&P 500 + 20 cryptos (clés Alpaca nécessaires)
    python scanner/recherche_bos.py --sans-actions          # cryptos seulement (Binance, sans clé)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpaca as ap  # noqa: E402
import scanner_ranges as sr  # noqa: E402
import zigzag as zz  # noqa: E402

BAISSE_MIN = 0.30      # baisse minimale du plus haut au plus bas
RANGE_MIN = 0.10       # range d'au moins 10 % entre le plus bas et le sommet après le BOS
RETOUR = 0.75          # « revenu au niveau du plus bas » : dans le quart du bas du range
EXTENSION = 0.3        # mort du range : clôture au-delà de -0,3 ou de 1,3
RECUL_JOURS = 1100     # plus bas cherchés sur environ 3 ans de bougies
JAMBE_PROPRE = 0.0     # option : chaque jambe du Zig Zag dans le range doit faire au moins cette part de sa hauteur
OUT = Path("outputs/recherche_bos")


def chercher(df: pd.DataFrame, baisse_min: float = BAISSE_MIN, range_min: float = RANGE_MIN,
             recul: int = RECUL_JOURS, propre: bool = True) -> Optional[dict]:
    """Motif le plus récent d'une série journalière (bougies terminées), ou None."""
    o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    piv = [p for p in zz.zigzag(h, l, c, o) if p.confirme]
    n = len(c)
    trouve = None
    for i, bas in enumerate(piv):
        if bas.type != "bas" or i < 3 or bas.barre < n - recul:
            continue
        h1, b1, h2 = piv[i - 1], piv[i - 2], piv[i - 3]
        if not (bas.prix < b1.prix and h1.prix < h2.prix):          # dernier creux et dernier sommet plus bas
            continue
        k = i - 1                                                  # on remonte la baisse tant qu'elle est propre
        while k - 2 >= 0 and piv[k - 2].prix > piv[k].prix and piv[k - 1].prix > piv[k + 1].prix:
            k -= 2
        haut0 = piv[k]
        baisse = 1 - bas.prix / haut0.prix
        if baisse < baisse_min:
            continue
        cassure = np.nonzero(c[bas.barre + 1:] > h1.prix)[0]       # BOS : clôture au-dessus du dernier sommet
        if len(cassure) == 0:
            continue
        b = bas.barre + 1 + int(cassure[0])
        # sommet après le BOS : le sommet du Zig Zag qui suit le BOS ; ensuite, règles du range :
        # une déviation au-dessus qui reclôture dedans étend le sommet, une clôture au-delà de -0,3 / 1,3 le tue
        if propre:
            # une seule jambe nette du plus bas au sommet : le point suivant du Zig Zag est le sommet, et le BOS
            # se fait pendant cette jambe
            sommet = piv[i + 1] if i + 1 < len(piv) and piv[i + 1].barre >= b else None
        else:
            sommet = next((p for p in piv[i + 1:] if p.type == "haut" and p.barre >= b), None)
        if sommet is None:
            continue
        sommet0 = sommet
        if l[bas.barre + 1:sommet.barre + 1].min() < bas.prix:      # le plus bas doit le rester
            continue
        haut_s, barre_s, dev, mort = sommet.prix, sommet.barre, None, None
        for j in range(sommet.barre + 1, n):
            hh = haut_s - bas.prix
            if c[j] > haut_s + EXTENSION * hh or c[j] < bas.prix - EXTENSION * hh:
                mort = j
                break
            if h[j] > haut_s and (dev is None or h[j] > dev[0]):
                dev = (float(h[j]), j)
            if dev is not None and c[j] <= haut_s:
                haut_s, barre_s = dev
                dev = None
        sommet = zz.Pivot(barre=barre_s, prix=haut_s, type="haut", confirme=sommet.confirme)
        hauteur = sommet.prix - bas.prix
        if hauteur / bas.prix < range_min:
            continue
        fin_vie = mort if mort is not None else n
        pts = [p for p in piv if sommet0.barre <= p.barre < fin_vie]
        jambes = [abs(pts[k + 1].prix - pts[k].prix) / hauteur for k in range(len(pts) - 1)]
        if propre and any(x < JAMBE_PROPRE for x in jambes):
            continue
        plus_petite_jambe = min(jambes) if jambes else 1.0
        suite = l[sommet.barre + 1:mort if mort is not None else n]
        retour = (sommet.prix - suite.min()) / hauteur if len(suite) else 0.0     # 0 = sommet, 1 = plus bas
        jour = lambda x: df["start"].iloc[x].strftime("%d/%m/%y")             # noqa: E731
        trouve = {
            "plus_haut": haut0.prix, "plus_haut_le": jour(haut0.barre),
            "plus_bas": bas.prix, "plus_bas_le": jour(bas.barre), "baisse": baisse,
            "bos_niveau": h1.prix, "bos_le": jour(b),
            "sommet": sommet.prix, "sommet_le": jour(sommet.barre), "taille": hauteur / bas.prix,
            "retour": retour, "position": (sommet.prix - c[-1]) / hauteur, "cours": c[-1],
            "vivant": mort is None, "mort_le": jour(mort) if mort is not None else "",
            "plus_petite_jambe": plus_petite_jambe, "i_sommet0": sommet0.barre,
            "i_plus_haut": haut0.barre, "i_plus_bas": bas.barre, "i_bos": b, "i_sommet": sommet.barre,
            "i_dernier_sommet": h1.barre,
        }
    return trouve


def deux_touches(actif: sr.Actif, df: pd.DataFrame, m: dict) -> Optional[dict]:
    """Touches du range « plus bas → sommet après le BOS », comptées par le scanner (zone d'offre / de demande,
    liquidité, haut ou bas du range, déviation qui reclôture dans le range ; retour au milieu entre deux
    touches). Renvoie le côté qui a fait 2 touches suivies d'un retour au 0,5, ou None."""
    debut = sr._jour_iso(df["start"].iloc[m["i_plus_bas"]])
    fin = sr._jour_iso(df["start"].iloc[m["i_sommet0"]])
    for ln in sr.analyser_actif(actif, uts=("D",)):
        if ln["debut_impulsion"] != debut or ln["fin_impulsion"] != fin or not ln["vivant"]:
            continue
        for cote in ("bas", "haut"):
            if (ln[f"{cote}_touches"] == 2 and ln.get(f"{cote}_alerte_ts") is not None
                    and sr.cote_suivie(ln, cote)):
                return {"modele": sr.mr.MODELE[cote], "touche2_le": ln.get(f"{cote}_touche2_date", ""),
                        "retour_milieu_le": ln[f"{cote}_alerte_le"],
                        "autre_cote": ln["haut_touches" if cote == "bas" else "bas_touches"]}
    return None


def candidats(piv: list, c: np.ndarray, n: int, baisse_min: float, recul: int, bos: bool) -> dict:
    """Plus bas d'une forte baisse en structure baissière, et jambe nette qui en part (le point suivant du
    Zig Zag). Avec bos=True, une clôture doit passer au-dessus du dernier sommet avant le plus bas pendant
    cette jambe. Renvoie {barre du plus bas : (plus haut de la baisse, plus bas, sommet, baisse)}."""
    out = {}
    for i, bas in enumerate(piv):
        if bas.type != "bas" or i < 3 or i + 1 >= len(piv) or bas.barre < n - recul:
            continue
        h1, b1, h2 = piv[i - 1], piv[i - 2], piv[i - 3]
        if not (bas.prix < b1.prix and h1.prix < h2.prix):
            continue
        k = i - 1
        while k - 2 >= 0 and piv[k - 2].prix > piv[k].prix and piv[k - 1].prix > piv[k + 1].prix:
            k -= 2
        baisse = 1 - bas.prix / piv[k].prix
        if baisse < baisse_min:
            continue
        sommet = piv[i + 1]
        if bos and not (c[bas.barre + 1:sommet.barre + 1] > h1.prix).any():
            continue
        out[bas.barre] = (piv[k], bas, sommet, baisse)
    return out


def touches_recentes(actif: sr.Actif, bos: bool = True, jours: int = 90, baisse_min: float = BAISSE_MIN,
                     recul: int = RECUL_JOURS) -> Optional[dict]:
    """Range « plus bas → sommet » (une seule jambe) d'après une forte baisse, compté par le scanner : un côté a
    fait 2 touches suivies d'un retour au 0,5 dans les `jours` derniers jours, même si une 3e touche a suivi."""
    df = actif.serie("D")
    o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    piv = zz.zigzag(h, l, c, o)
    cibles = candidats(piv, c, len(c), baisse_min, recul, bos)
    if not cibles:
        return None
    etat = {"cible": False}

    def est_cible(rng) -> bool:
        return rng.a.barre in cibles and rng.b.barre == cibles[rng.a.barre][2].barre

    def seuils(rng):
        etat["cible"] = est_cible(rng)
        return sr.mr.seuils_du_range(rng, df, "D", actif.barres) if etat["cible"] else None

    def recalcul(cote, barre_extreme, barre_milieu, haut, bas):
        return (sr.mr.seuil_cote(df, "D", actif.barres, cote, barre_extreme, barre_milieu, haut, bas)
                if etat["cible"] else None)

    limite = actif.maintenant - pd.Timedelta(days=jours)
    jour = lambda x: df["start"].iloc[x].strftime("%d/%m/%y")             # noqa: E731
    trouve = None
    for rng in sr.mr.ranges_par_jambe(df, pivots=piv, seuils=seuils, recalcul=recalcul, recul=recul):
        if not est_cible(rng):
            continue
        haut0, bas, sommet, baisse = cibles[rng.a.barre]
        for cote in ("bas", "haut"):
            s = rng.cotes[cote]
            if s.touches < 2 or s.alerte is None or df["end"].iloc[s.alerte] < limite:
                continue
            if not actif.crypto and cote != "bas":
                continue
            b2 = sr.barre_de_la_touche(h, l, s.barres_touches, s.alerte, cote, 2)
            if s.complet is not None:
                b3 = sr.barre_extreme_apres(h, l, s.complet, (rng.haut + rng.bas) / 2, cote)
                etat_txt = f"modèle complet : 3e touche le {jour(b3)}"
            elif rng.mort is None:
                etat_txt = f"en cours ({s.touches} touches)"
            elif rng.sens_mort in ("haut", "bas"):
                etat_txt = f"range cassé par le {rng.sens_mort} le {jour(rng.mort)}"
            else:
                etat_txt = f"range terminé le {jour(rng.mort)}"
            if trouve is not None and trouve["baisse"] >= baisse:
                continue                                           # on garde la plus forte baisse
            trouve = {"actif": actif.symbole, "nom": sr.nom(actif.symbole), "modele": sr.mr.MODELE[cote],
                      "baisse": baisse, "plus_bas_le": jour(bas.barre), "sommet_le": jour(sommet.barre),
                      "touche2_le": jour(b2), "retour_milieu_le": jour(s.alerte), "etat": etat_txt,
                      "cours": c[-1], "position": (rng.haut - c[-1]) / (rng.haut - rng.bas)}
    return trouve


def rapport_recents(lignes: list[dict], titre: str) -> str:
    out = [f"## {titre} ({len(lignes)})", ""]
    if not lignes:
        return "\n".join(out + ["Aucun.", ""])
    out += ["| Actif | Modèle | Baisse | Range (plus bas → sommet) | 2e touche | Retour au 0,5 | Aujourd'hui |", "|---|---|---|---|---|---|---|"]
    for m in sorted(lignes, key=lambda m: (not m["etat"].startswith("en cours"), m["actif"])):
        out.append(f"| **{m['actif']}** ({m['nom']}) | {m['modele']} | −{m['baisse']:.0%} | {m['plus_bas_le']} → {m['sommet_le']} | "
                   f"{m['touche2_le']} | {m['retour_milieu_le']} | {m['etat']} |")
    return "\n".join(out + [""])


def statut(m: dict) -> str:
    if m["retour"] >= RETOUR:
        return "revenu au plus bas"
    if m["retour"] >= 0.5:
        return "revenu au milieu, en route vers le plus bas"
    return "pas encore revenu au milieu"


def series(actions: list[str], cryptos: list[str], maintenant: pd.Timestamp) -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    if actions:
        http = sr.http_du_fil()
        for i in range(0, len(actions), 100):
            brut = ap.alpaca_query(http, "bars", actions[i:i + 100], {"timeframe": "1Day", "start": sr.DEBUT_JOUR_ACTIONS,
                                                                       "adjustment": "all"})
            out.update({s: sr.journalier_actions(rows) for s, rows in brut.items() if rows})
            print(f"Actions : {min(i + 100, len(actions))}/{len(actions)}", flush=True)
    hb = sr.http_binance()
    for s in cryptos:
        try:
            dj = sr._cadre(sr.binance_klines(hb, s, "1d", pd.Timestamp(sr.DEBUT_JOUR_CRYPTO, tz="UTC")))
            out[s] = dj.assign(start=dj["t"], end=dj["t"] + pd.Timedelta(days=1))
        except Exception as err:  # noqa: BLE001
            print(f"{s} : cours Binance indisponibles ({err}), ignoré.", file=sys.stderr)
    return {s: sr.terminees(df, maintenant) for s, df in out.items() if len(df)}


def _v(x: float) -> str:
    return f"{x:.2f}".replace(".", ",")


def rapport(lignes: list[dict], maintenant: pd.Timestamp, n_actifs: int) -> str:
    vivants = sorted((m for m in lignes if m["vivant"]), key=lambda m: (-m["retour"], m["actif"]))
    out = ["# BOS puis retour au plus bas (vue D)", "",
           f"_{maintenant.tz_convert('Europe/Paris').strftime('%d/%m/%Y %H h %M')} (Paris) — {n_actifs} actifs. "
           f"Baisse d'au moins {BAISSE_MIN:.0%} en structure baissière, BOS au-dessus du dernier sommet, range du plus "
           f"bas au sommet après le BOS (au moins {RANGE_MIN:.0%}), encore vivant._", ""]
    for titre, garde in (("Revenus au niveau du plus bas", lambda m: m["retour"] >= RETOUR),
                         ("Revenus au milieu, en route vers le plus bas", lambda m: 0.5 <= m["retour"] < RETOUR)):
        choix = [m for m in vivants if garde(m)]
        out += [f"## {titre} ({len(choix)})", ""]
        if not choix:
            out += ["Aucun.", ""]
            continue
        out += ["| Actif | Baisse | Plus bas | BOS | Sommet après le BOS | Range | Plus profond retour | Cours (position) |",
                "|---|---|---|---|---|---|---|---|"]
        for m in choix:
            out.append(f"| **{m['actif']}** ({m['nom']}) | −{m['baisse']:.0%} (depuis le {m['plus_haut_le']}) | "
                       f"{sr._p(m['plus_bas'])} le {m['plus_bas_le']} | le {m['bos_le']} (au-dessus de {sr._p(m['bos_niveau'])}) | "
                       f"{sr._p(m['sommet'])} le {m['sommet_le']} | {m['taille']:.0%} | {_v(m['retour'])} | "
                       f"{sr._p(m['cours'])} ({_v(m['position'])}) |")
        out.append("")
    out += ["_Position : 0 = au sommet après le BOS, 1 = au plus bas. « Plus profond retour » : le point le plus bas "
            "atteint depuis le sommet, sur la même échelle._"]
    return "\n".join(out) + "\n"


def rapport_touches(lignes: list[dict], maintenant: pd.Timestamp, n_actifs: int) -> str:
    out = ["# BOS, range net, 2 touches d'un côté + retour au milieu (vue D)", "",
           f"_{maintenant.tz_convert('Europe/Paris').strftime('%d/%m/%Y %H h %M')} (Paris) — {n_actifs} actifs. "
           f"Baisse d'au moins {BAISSE_MIN:.0%} en structure baissière, BOS, range formé par une seule jambe du plus bas "
           f"au sommet, encore vivant, avec 2 touches d'un côté suivies d'un retour au 0,5 (actions : accumulation "
           f"seulement)._", ""]
    if not lignes:
        return "\n".join(out + ["Aucun."]) + "\n"
    out += ["| Actif | Modèle | Range | 2e touche | Retour au 0,5 | Touches de l'autre côté | Cours (position) |",
            "|---|---|---|---|---|---|---|"]
    for m in sorted(lignes, key=lambda m: (m["modele"], m["actif"])):
        out.append(f"| **{m['actif']}** ({m['nom']}) | {m['modele']} | bas {m['plus_bas_le']} → haut {m['sommet_le']} | "
                   f"{m['touche2_le']} | {m['retour_milieu_le']} | {m['autre_cote']} | {sr._p(m['cours'])} ({_v(m['position'])}) |")
    return "\n".join(out) + "\n"


def main(argv: Optional[list[str]] = None) -> int:
    ap_ = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap_.add_argument("--symboles", help="liste séparée par des virgules (ex. AAPL,BTC/USDT)")
    ap_.add_argument("--cryptos", type=int, default=sr.NB_CRYPTOS)
    ap_.add_argument("--sans-actions", action="store_true")
    ap_.add_argument("--baisse-min", type=float, default=BAISSE_MIN)
    ap_.add_argument("--sortie", type=Path, default=OUT)
    ap_.add_argument("--recents", type=int, metavar="JOURS",
                     help="2 touches + retour au 0,5 dans les JOURS derniers jours, avec et sans BOS")
    ap_.add_argument("--deux-touches", action="store_true",
                     help="garder seulement les ranges avec 2 touches d'un côté suivies d'un retour au 0,5")
    args = ap_.parse_args(argv)
    maintenant = pd.Timestamp.now(tz="UTC")
    if args.symboles:
        liste = [s.strip().upper() for s in args.symboles.split(",") if s.strip()]
        actions = [s for s in liste if "/" not in s]
        cryptos = [s for s in liste if "/" in s]
    else:
        actions = [] if args.sans_actions else sr.univers_actions()
        cryptos = sr.univers_crypto(n=args.cryptos)
    print(f"Univers : {len(actions)} actions, {len(cryptos)} cryptos", flush=True)
    if args.recents:
        avec, sans = [], []

        def un_actif(actif):
            res = []
            for bos in (True, False):
                try:
                    res.append(touches_recentes(actif, bos=bos, jours=args.recents, baisse_min=args.baisse_min))
                except Exception as err:  # noqa: BLE001
                    print(f"{actif.symbole} : échec ({err})", file=sys.stderr)
                    res.append(None)
            return res

        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(6) as ex:
            for k, (m_avec, m_sans) in enumerate(ex.map(un_actif, sr.charger_actifs(actions, cryptos, maintenant)), 1):
                for m, liste, nom_ in ((m_avec, avec, "avec"), (m_sans, sans, "sans")):
                    if m:
                        liste.append(m)
                        print(f"{m['actif']} ({nom_} BOS) : {m['modele']}, {m['etat']}", flush=True)
                if k % 10 == 0:
                    print(f"Analyse : {k}", flush=True)
        args.sortie.mkdir(parents=True, exist_ok=True)
        texte = (f"# 2 touches d'un côté + retour au 0,5 dans les {args.recents} derniers jours (vue D)\n\n"
                 f"_Baisse d'au moins {args.baisse_min:.0%} en structure baissière, range formé par une seule jambe du plus "
                 f"bas au sommet suivant ; touches comptées par le scanner._\n\n"
                 + rapport_recents(avec, "Avec BOS") + "\n" + rapport_recents(sans, "Sans BOS"))
        (args.sortie / "recherche_recents.md").write_text(texte, encoding="utf-8")
        print(f"avec BOS : {len(avec)} ; sans BOS : {len(sans)} ; rapport : {args.sortie / 'recherche_recents.md'}")
        return 0
    if args.deux_touches:
        gardes = []
        for actif in sr.charger_actifs(actions, cryptos, maintenant):
            try:
                df = actif.serie("D")
                m = chercher(df, baisse_min=args.baisse_min)
                if m and m["vivant"] and m["retour"] >= 0.5:
                    t = deux_touches(actif, df, m)
                    if t:
                        gardes.append({"actif": actif.symbole, "nom": sr.nom(actif.symbole), **m, **t})
                        print(f"{actif.symbole} : {t['modele']}", flush=True)
            except Exception as err:  # noqa: BLE001
                print(f"{actif.symbole} : échec ({err})", file=sys.stderr)
        args.sortie.mkdir(parents=True, exist_ok=True)
        (args.sortie / "recherche_bos_touches.md").write_text(rapport_touches(gardes, maintenant, len(actions) + len(cryptos)),
                                                               encoding="utf-8")
        pd.DataFrame(gardes).to_csv(args.sortie / "recherche_bos_touches.csv", index=False)
        print(f"{len(gardes)} range(s) ; rapport : {args.sortie / 'recherche_bos_touches.md'}")
        return 0
    lignes = []
    for s, df in series(actions, cryptos, maintenant).items():
        m = chercher(df, baisse_min=args.baisse_min)
        if m:
            lignes.append({"actif": s, "nom": sr.nom(s), **m})
    args.sortie.mkdir(parents=True, exist_ok=True)
    (args.sortie / "recherche_bos.md").write_text(rapport(lignes, maintenant, len(actions) + len(cryptos)), encoding="utf-8")
    pd.DataFrame(lignes).to_csv(args.sortie / "recherche_bos.csv", index=False)
    print(f"{sum(m['vivant'] for m in lignes)} range(s) vivant(s) ; rapport : {args.sortie / 'recherche_bos.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
