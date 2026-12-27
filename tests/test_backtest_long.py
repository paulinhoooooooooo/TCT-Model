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
