# -*- coding: utf-8 -*-
"""Backtest long (27/12/2026) : le 5 min préchargé donne les mêmes fenêtres que le téléchargement à la demande."""
import numpy as np
import pandas as pd

import backtest_rr as b
import scanner_ranges as sr


def _cinq():
    jours = pd.bdate_range("2024-01-02", "2025-12-30", tz=sr.NY)
    t = pd.DatetimeIndex(np.concatenate([pd.date_range(j + pd.Timedelta(minutes=570), periods=78, freq="5min")
                                         .tz_convert("UTC").values for j in jours])).tz_localize("UTC")
    p = 100 + np.arange(len(t)) * 0.001
    return pd.DataFrame({"t": t, "open": p, "high": p + 1, "low": p - 1, "close": p})


def test_fenetres_du_5_min_precharge():
    cinq = _cinq()
    vide = pd.DataFrame(columns=["start", "end", "open", "high", "low", "close"])
    a = sr.Actif("X", False, vide, vide, pd.Timestamp("2025-12-31", tz="UTC"))
    b.servir_5m(a, cinq)
    d, f = pd.Timestamp("2025-03-03 15:00", tz="UTC"), pd.Timestamp("2025-03-05 15:00", tz="UTC")
    x = a._barres_5m(d, f)
    pd.testing.assert_frame_equal(x, cinq[(cinq.t >= d) & (cinq.t < f)])
    # même limite que le scanner : pas de recherche en 5 min sur plus de MAX_FENETRE_5M jours
    assert a._barres_5m(f - pd.Timedelta(days=sr.MAX_FENETRE_5M + 1), f).empty
    assert len(a.serie("4h")) == 2 * cinq.t.dt.date.nunique()


def test_stop_au_niveau_du_bos_sans_division_par_zero(monkeypatch):
    """3e point exactement au prix du BOS et ouverture au-dessus (VTR, SCHW, KDP) : pas de R:R, l'actif continue."""
    monkeypatch.setattr(sr, "note_touche_faite", lambda *a: 5.0)
    t = pd.DatetimeIndex([j + pd.Timedelta(minutes=570) for j in pd.bdate_range("2024-03-04", periods=12, tz=sr.NY)]).tz_convert("UTC")
    bas = [100.0] * 8 + [104.0] * 4
    d = pd.DataFrame({"start": t, "end": t + pd.Timedelta(minutes=390), "open": [x + 1 for x in bas],
                      "high": [x + 2 for x in bas], "low": bas, "close": [x + 1 for x in bas]})

    class Faux:
        crypto = False

        def serie(self, ut):
            return d
    ln = {"actif": "X", "classe": "action", "ut": "D", "bas_touches": 3, "bas_bos_casse_le": "14/03/2024",
          "bas_ecart_touches_12": 6, "bas_attente_3e": 9, "bas_touche3_date": sr._quand(d, 5, "D", False),
          "bas_gain": 0.2, "bas_cible_touche3": 95.0, "haut": 130.0, "bas": 90.0, "bas_bos": 100.0,
          "bas_bos_ut": "D", "range_haut_prix": 130.0, "range_bas_prix": 90.0, "bas_touche2_prix": 90.0,
          "bas_touche3_prix": 100.0}
    monkeypatch.setattr(sr, "_range_txt", lambda ln: "")
    trades, rejets = b.trades_de_la_ligne(Faux(), ln, {}, sl_au_3e=True)
    assert rejets == {} and len(trades) == 1
    assert trades[0]["p3"] == trades[0]["bos"] == 100.0 and np.isnan(trades[0]["rr_3e"])
    assert trades[0]["issue_3e"] == "stop au-delà de l'entrée" and trades[0]["rr"] == 3.0


def test_regles_zone_et_liquidite_du_01_01_2027():
    # « non » = zone et liquidité sous le 0,25 ; les deux essais laissent la zone, puis les deux, aller jusqu'au 0,5
    import backtest_rr as b
    import modeles_range as mr
    vu = {}
    for g in ("non", "zone-0.5", "sans-limite", "liquidite-0.5"):
        try:
            mr.regle_par_fil(**b.REGLES[g])
            vu[g] = (mr.limite_zone(), mr.limite_liquidite(), mr.malus())
        finally:
            mr.regle_par_fil()
    assert vu == {"non": (0.25, 0.25, True), "zone-0.5": (0.5, 0.25, False), "sans-limite": (0.5, 0.5, False),
                  "liquidite-0.5": (0.25, 0.5, True)}
