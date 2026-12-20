# -*- coding: utf-8 -*-
"""
taille_position.py — Taille des positions : risque fixe ou montant fixe (20/12/2026)
=====================================================================================

Risque fixe : si le stop est touché, chaque trade fait perdre le même montant (risque_pct du capital actuel,
frais compris). C'est la quantité qui s'adapte à la distance du stop :

    risque_montant   = capital × risque_pct
    risque_par_unite = entree − stop (achat) ou stop − entree (vente à découvert)
    quantite         = (risque_montant − 2 × frais_fixes_par_ordre) / (risque_par_unite + entree × 2 × frais_pct)

La quantité est toujours arrondie à l'inférieur (jamais plus que le risque visé) ; le montant investi ne dépasse
pas capital × levier_max (sinon la quantité est réduite et le journal note un risque réel plus petit que le risque
visé) ; sans stop, ou si la quantité tombe à 0, pas de trade.

Montant fixe (l'ancien mode, gardé pour comparer) : mise_fixe par trade, au plus plafond_fixe engagés.

Tous les montants sont en dollars (les cours des actions sont en USD, ceux des cryptos en USDT).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Optional

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------------------------------------------
# Paramètres (un seul endroit)
# ---------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Parametres:
    sizing_mode: str = "risque_fixe"         # "risque_fixe" | "montant_fixe"
    capital_initial: float = 2280.0          # 2 000 € ≈ 2 280 $
    risque_pct: float = 0.01                 # 1 % du capital actuel par trade, frais compris
    frais_fixes_par_ordre: float = 1.14      # 1 € à l'achat, 1 € à la vente
    frais_pct: float = 0.0                   # par côté (commission + spread)
    levier_max: float = 1.0                  # 1 = pas de levier
    fractions_autorisees: bool = True        # actions fractionnées (False : nombre entier d'actions)
    fractions_cryptos: bool = True           # cryptos : toujours en fractions (1 BTC dépasse le capital)
    mise_fixe: float = 114.0                 # montant fixe : 100 € ≈ 114 $ par trade
    plafond_fixe: float = 1140.0             # montant fixe : 1 000 € ≈ 1 140 $ engagés au plus
    max_trades_ouverts: Optional[int] = None  # risque fixe : au plus N trades ouverts (None = pas de limite)
    positions_reduites: bool = True          # False : trade sauté s'il n'y a pas la place d'une position entière


PARAMS = Parametres()

PAS_FRACTION = 1e-6      # les fractions sont arrondies (vers le bas) au millionième d'unité
_EPS = 1e-9


def arrondi_bas(quantite: float, fractions: bool) -> float:
    if not np.isfinite(quantite) or quantite <= 0:
        return 0.0
    if fractions:
        return math.floor(quantite / PAS_FRACTION + _EPS) * PAS_FRACTION
    return float(math.floor(quantite + _EPS))


@dataclass
class Taille:
    quantite: float
    investi: float = 0.0
    risque_vise: float = 0.0
    risque_reel: float = 0.0     # perte si le stop est touché sans gap, frais compris
    remarque: str = ""
    refus: Optional[str] = None  # raison si pas de trade

    @property
    def refusee(self) -> bool:
        return self.refus is not None


def _manque(x) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x))


def taille_position(capital: float, entree: float, stop: Optional[float], long: bool = True,
                    p: Parametres = PARAMS, disponible: Optional[float] = None,
                    fractions: Optional[bool] = None) -> Taille:
    """Quantité en risque fixe. `disponible` : montant encore investissable (capital × levier moins ce qui est
    déjà engagé dans d'autres trades) ; par défaut capital × levier_max."""
    if _manque(stop):
        return Taille(0.0, refus="pas de stop : le risque fixe ne peut pas être calculé, indique le stop à utiliser")
    if _manque(entree) or entree <= 0:
        return Taille(0.0, refus="pas de prix d'entrée")
    fractions = p.fractions_autorisees if fractions is None else fractions
    risque_par_unite = entree - stop if long else stop - entree
    if risque_par_unite <= 0:
        return Taille(0.0, refus="stop du mauvais côté de l'entrée")
    risque_montant = capital * p.risque_pct
    par_unite = risque_par_unite + entree * 2 * p.frais_pct
    q = arrondi_bas((risque_montant - 2 * p.frais_fixes_par_ordre) / par_unite, fractions)
    if q <= 0:
        return Taille(0.0, risque_vise=risque_montant,
                      refus="frais plus grands que le risque visé, ou stop trop large pour le capital")
    plafond = capital * p.levier_max if disponible is None else min(disponible, capital * p.levier_max)
    remarque = ""
    if q * entree > plafond + _EPS:
        q = arrondi_bas(plafond / entree, fractions)
        if q <= 0:
            return Taille(0.0, risque_vise=risque_montant, refus="pas assez de capital disponible")
        if q * par_unite <= 2 * p.frais_fixes_par_ordre:
            return Taille(0.0, risque_vise=risque_montant,
                          refus="place restante trop petite : les frais dépasseraient le risque du trade")
        reel = q * par_unite + 2 * p.frais_fixes_par_ordre
        remarque = (f"plafonné à {plafond:.2f} $ investis (levier max {p.levier_max:g}) : "
                    f"risque réel {reel:.2f} $ < risque visé {risque_montant:.2f} $")
    return Taille(quantite=q, investi=q * entree, risque_vise=risque_montant,
                  risque_reel=q * par_unite + 2 * p.frais_fixes_par_ordre, remarque=remarque)


def resultat_trade(quantite: float, entree: float, sortie: float, long: bool = True, p: Parametres = PARAMS) -> float:
    """Gain (ou perte, négatif) en dollars, frais compris : frais fixes à l'achat et à la vente, frais en % des
    deux côtés."""
    brut = quantite * ((sortie - entree) if long else (entree - sortie))
    return brut - 2 * p.frais_fixes_par_ordre - quantite * (entree + sortie) * p.frais_pct


# ---------------------------------------------------------------------------------------------------------------
# Simulation sur la liste des trades du backtest
# ---------------------------------------------------------------------------------------------------------------


def _fin(casse: pd.Timestamp, jours, crypto: bool) -> pd.Timestamp:
    if pd.isna(jours):
        return pd.Timestamp.max
    return casse + (pd.Timedelta(days=int(jours)) if crypto else pd.offsets.BDay(int(jours)))


def simuler(trades: pd.DataFrame, suffixe: str = "", p: Parametres = PARAMS) -> tuple[dict, pd.DataFrame]:
    """Rejoue les trades dans l'ordre de leur cassure (le meilleur R:R d'abord le même jour), avec le stop de la
    variante `suffixe` ("" : le plus bas des deux points, "_2e", "_3e").

    risque_fixe : le capital est recalculé à chaque trade fermé ; un nouveau trade risque risque_pct du capital
    du moment ; le total investi des trades ouverts ne dépasse pas capital × levier_max (s'il manque de la place,
    la quantité est réduite, ou le trade sauté). montant_fixe : mise_fixe par trade, au plus plafond_fixe
    engagés (le trade est sauté s'il n'y a plus la place d'une mise), capital fixe.
    Un trade « en cours » à la fin garde son argent engagé et ne compte pas dans le résultat."""
    col = {k: f"{k}{suffixe}" for k in ("stop", "rr", "issue", "jours", "sortie")}
    t = trades[trades[col["rr"]].notna()].copy()
    t["casse"] = pd.to_datetime(t["casse"])
    t = t.sort_values(["casse", col["rr"]], ascending=[True, False])
    fixe = p.sizing_mode == "montant_fixe"
    capital = p.capital_initial if not fixe else p.plafond_fixe
    courbe = [capital]
    ouverts: list[dict] = []   # {"fin", "investi", "resultat"}
    journal = []

    def fermer(jusqua: pd.Timestamp) -> None:
        nonlocal capital
        for o in sorted([o for o in ouverts if o["fin"] <= jusqua], key=lambda o: o["fin"]):
            ouverts.remove(o)
            if not fixe:
                capital += o["resultat"]
            courbe.append(courbe[-1] + o["resultat"] if fixe else capital)

    for r in t.itertuples():
        fermer(r.casse)
        long = r.cote == "bas"
        crypto = r.classe == "crypto"
        engage = sum(o["investi"] for o in ouverts)
        stop, issue = getattr(r, col["stop"]), getattr(r, col["issue"])
        sortie = getattr(r, col["sortie"], np.nan) if col["sortie"] in t.columns else np.nan
        if issue in ("gagné", "perdu") and pd.isna(sortie):   # backtest sans le prix de sortie : pas de gap
            sortie = r.cible if issue == "gagné" else stop
        ligne = {"actif": r.actif, "classe": r.classe, "cote": r.cote, "entree_le": r.casse.date().isoformat(),
                 "entree": r.entree, "stop": stop, "cible": r.cible, "rr": getattr(r, col["rr"]), "issue": issue,
                 "sortie": sortie, "capital_avant": capital}
        if fixe:
            if p.plafond_fixe - engage + _EPS < p.mise_fixe:
                journal.append({**ligne, "pris": False, "remarque": "sauté : plafond atteint"})
                continue
            tl = Taille(quantite=arrondi_bas(p.mise_fixe / r.entree, True), risque_vise=np.nan)
            tl.investi = tl.quantite * r.entree
            tl.risque_reel = abs(r.entree - stop) * tl.quantite + 2 * p.frais_fixes_par_ordre
        else:
            if p.max_trades_ouverts is not None and len(ouverts) >= p.max_trades_ouverts:
                journal.append({**ligne, "pris": False,
                                "remarque": f"sauté : déjà {p.max_trades_ouverts} trades ouverts"})
                continue
            fr = p.fractions_cryptos if crypto else p.fractions_autorisees
            place = capital * p.levier_max - engage
            if p.positions_reduites:
                tl = taille_position(capital, r.entree, stop, long, p, disponible=place, fractions=fr)
            else:
                # position entière = celle qu'on prendrait sans autre trade ouvert ; sinon on saute
                tl = taille_position(capital, r.entree, stop, long, p, fractions=fr)
                if not tl.refusee and tl.investi > place + _EPS:
                    tl.refus = "pas la place d'une position entière"
            if tl.refusee:
                journal.append({**ligne, "pris": False, "risque_vise": tl.risque_vise, "remarque": f"sauté : {tl.refus}"})
                continue
        termine = issue in ("gagné", "perdu")
        res = resultat_trade(tl.quantite, r.entree, sortie, long, p) if termine else np.nan
        fin = _fin(r.casse, getattr(r, col["jours"]), crypto) if termine else pd.Timestamp.max
        gap = bool(issue == "perdu" and ((sortie < stop) if long else (sortie > stop)))
        ouverts.append({"fin": fin, "investi": tl.investi, "resultat": res if termine else 0.0})
        journal.append({**ligne, "pris": True, "sortie_le": fin.date().isoformat() if termine else "",
                        "quantite": tl.quantite, "investi": tl.investi, "risque_vise": tl.risque_vise,
                        "risque_reel": tl.risque_reel, "resultat": res, "gap": gap,
                        "remarque": tl.remarque or ("gap : sortie à l'ouverture, au-delà du stop" if gap else "")})
    fermer(pd.Timestamp.max - pd.Timedelta(days=1))
    j = pd.DataFrame(journal)
    return _stats(j, courbe, capital, p), j


def _stats(j: pd.DataFrame, courbe: list[float], capital: float, p: Parametres) -> dict:
    fixe = p.sizing_mode == "montant_fixe"
    depart = p.plafond_fixe if fixe else p.capital_initial
    vide = {"pris": 0, "sautes": int(len(j)), "reduits": 0, "termines": 0, "gagnes": 0, "perdus": 0, "gaps": 0,
            "total": 0.0, "final": depart, "pct": 0.0, "pire_baisse": 0.0, "pire_trade": np.nan,
            "pire_trade_r": np.nan, "en_cours": 0}
    if j.empty or not j["pris"].any():
        return vide
    pris = j[j["pris"]]
    fini = pris[pris["issue"].isin(["gagné", "perdu"])]
    total = float(fini["resultat"].sum())
    c = np.array(courbe, dtype=float)
    baisse = float(np.max(1 - c / np.maximum.accumulate(c))) if len(c) else 0.0
    pire = fini.loc[fini["resultat"].idxmin()] if len(fini) else None
    return {"pris": int(len(pris)), "sautes": int((~j["pris"]).sum()),
            "reduits": int(pris["remarque"].fillna("").str.startswith("plafonné").sum()),
            "termines": int(len(fini)), "gagnes": int((fini["issue"] == "gagné").sum()),
            "perdus": int((fini["issue"] == "perdu").sum()), "gaps": int(fini["gap"].fillna(False).astype(bool).sum()),
            "total": total, "final": depart + total, "pct": total / depart, "pire_baisse": baisse,
            "pire_trade": float(pire["resultat"]) if pire is not None else np.nan,
            "pire_trade_r": (float(pire["resultat"] / pire["risque_vise"])
                             if pire is not None and not fixe and pire["risque_vise"] else np.nan),
            "en_cours": int(len(pris) - len(fini))}


def avec(**k) -> Parametres:
    """Les paramètres par défaut, avec quelques valeurs changées (ex. avec(sizing_mode="montant_fixe"))."""
    return replace(PARAMS, **k)
