# -*- coding: utf-8 -*-
"""Taille des positions en risque fixe (règles du 20/12/2026)."""

import pandas as pd
import pytest

from taille_position import Parametres, avec, resultat_trade, simuler, taille_position


def test_1_risque_fixe_avec_levier():
    p = Parametres(frais_fixes_par_ordre=0, fractions_autorisees=True, levier_max=5)
    t = taille_position(10_000, 100, 99.74, True, p)
    assert t.quantite == pytest.approx(384.615, abs=1e-3)
    assert t.investi == pytest.approx(38_461.54, abs=0.01)
    assert resultat_trade(t.quantite, 100, 99.74, True, p) == pytest.approx(-100, abs=0.01)
    assert t.remarque == ""


def test_2_plafond_sans_levier():
    p = Parametres(frais_fixes_par_ordre=0, fractions_autorisees=True, levier_max=1)
    t = taille_position(10_000, 100, 99.74, True, p)
    assert t.quantite == pytest.approx(100)
    assert t.investi == pytest.approx(10_000)
    assert t.risque_reel == pytest.approx(26, abs=0.01)
    assert "plafonné" in t.remarque and "risque réel 26.00" in t.remarque


def test_3_frais_fixes_et_actions_entieres():
    p = Parametres(frais_fixes_par_ordre=1.14, fractions_autorisees=False, levier_max=1)
    t = taille_position(2_280, 57.62, 54.22, True, p)
    assert t.quantite == 6
    assert t.investi == pytest.approx(345.72)
    perte = -resultat_trade(t.quantite, 57.62, 54.22, True, p)
    assert perte == pytest.approx(22.68)
    assert perte <= 22.80


def test_4_vente_a_decouvert():
    p = Parametres(frais_fixes_par_ordre=0, fractions_autorisees=True, levier_max=1)
    t = taille_position(10_000, 100, 102, False, p)
    assert t.quantite == pytest.approx(50)
    assert t.investi == pytest.approx(5_000)
    assert resultat_trade(t.quantite, 100, 102, False, p) == pytest.approx(-100)


def test_5_interets_composes():
    p = Parametres(frais_fixes_par_ordre=0, fractions_autorisees=True, levier_max=1)
    capital = 10_000.0
    for _ in range(6):                                   # 6 pertes de 1R
        t = taille_position(capital, 100, 98, True, p)
        capital += resultat_trade(t.quantite, 100, 98, True, p)
    assert round(capital, 2) == 9_414.80
    for _ in range(3):                                   # 3 gains de 3R
        t = taille_position(capital, 100, 98, True, p)
        capital += resultat_trade(t.quantite, 100, 106, True, p)
    assert round(capital, 2) == 10_287.81


@pytest.mark.parametrize("stop", [None, float("nan")])
def test_6_trade_sans_stop_refuse(stop):
    t = taille_position(10_000, 100, stop)
    assert t.refusee and t.quantite == 0
    assert "pas de stop" in t.refus


def test_frais_plus_grands_que_le_risque():
    t = taille_position(200, 50, 49)                    # risque 2 $, frais 2,28 $
    assert t.refusee and "frais" in t.refus


def _trades(lignes):
    cols = ["actif", "classe", "cote", "casse", "entree", "stop", "cible", "rr", "issue", "jours", "sortie"]
    return pd.DataFrame(lignes, columns=cols)


def test_simulation_capital_recalcule_et_place_limitee():
    p = avec(capital_initial=10_000, frais_fixes_par_ordre=0, fractions_autorisees=True)
    t = _trades([
        # perdu le lendemain : −1 % ; le capital tombe à 9 900
        ("A", "action", "bas", "2026-01-05", 100, 98, 106, 3, "perdu", 1, 98),
        # gap : ouverture à 96, sous le stop 98 → perte de 2 R
        ("B", "action", "bas", "2026-01-07", 100, 98, 106, 3, "perdu", 1, 96),
        # deux trades le même jour : le second n'a plus que le reste du capital
        ("C", "action", "bas", "2026-01-12", 100, 99.5, 102, 4, "gagné", 3, 102),
        ("D", "action", "bas", "2026-01-12", 100, 99.6, 101, 3.5, "gagné", 3, 101),
    ])
    s, j = simuler(t, "", p)
    j = j.set_index("actif")
    assert j.loc["A", "resultat"] == pytest.approx(-100, abs=1e-3)
    assert j.loc["B", "capital_avant"] == pytest.approx(9_900, abs=1e-3)
    assert j.loc["B", "resultat"] == pytest.approx(-198, abs=1e-3)          # 2 × 99 $ : le gap est compté
    assert bool(j.loc["B", "gap"])
    assert j.loc["C", "investi"] == pytest.approx(9_702, abs=0.01)         # 1 % de 9 702 / 0,5 → plafonné au capital
    assert j.loc["D", "pris"] == False                                     # plus de place
    assert s["gaps"] == 1 and s["reduits"] == 1 and s["sautes"] == 1


def test_simulation_montant_fixe():
    p = avec(sizing_mode="montant_fixe", frais_fixes_par_ordre=1.14, mise_fixe=114, plafond_fixe=228)
    t = _trades([
        ("A", "action", "bas", "2026-01-05", 57, 54, 66, 3, "gagné", 5, 66),
        ("B", "action", "bas", "2026-01-05", 50, 48, 56, 3, "perdu", 2, 48),
        ("C", "action", "bas", "2026-01-06", 40, 39, 44, 4, "gagné", 2, 44),   # 2 mises déjà engagées : sauté
    ])
    s, j = simuler(t, "", p)
    assert s["pris"] == 2 and s["sautes"] == 1
    assert s["total"] == pytest.approx(114 * (66 / 57 - 1) + 114 * (48 / 50 - 1) - 4 * 1.14, abs=0.01)


def test_simulation_max_trades_ouverts_sans_positions_reduites():
    p = avec(capital_initial=10_000, frais_fixes_par_ordre=0, max_trades_ouverts=2, positions_reduites=False)
    t = _trades([
        ("A", "action", "bas", "2026-01-05", 100, 96, 112, 3, "gagné", 10, 112),   # 1 % / 4 % : 2 500 investis
        ("B", "action", "bas", "2026-01-05", 100, 98, 106, 3, "gagné", 10, 106),   # 1 % / 2 % : 5 000 investis
        ("C", "action", "bas", "2026-01-06", 100, 96, 108, 2, "perdu", 2, 96),     # déjà 2 trades ouverts
        ("D", "action", "bas", "2026-01-20", 100, 98, 104, 2, "perdu", 2, 98),     # A et B fermés : pris
        ("E", "action", "bas", "2026-01-21", 100, 99, 103, 3, "perdu", 2, 99),     # 1 % / 1 % : 10 000, pas la place
    ])
    s, j = simuler(t, "", p)
    j = j.set_index("actif")
    assert list(j["pris"]) == [True, True, False, True, False]
    assert j.loc["C", "remarque"] == "sauté : déjà 2 trades ouverts"
    assert j.loc["E", "remarque"] == "sauté : pas la place d'une position entière"
    assert s["reduits"] == 0
    assert j.loc["D", "investi"] == pytest.approx(j.loc["D", "capital_avant"] * 0.01 / 0.02, abs=0.01)
