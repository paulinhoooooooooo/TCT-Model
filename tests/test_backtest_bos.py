# -*- coding: utf-8 -*-
"""Backtest du BOS suivi en 5 min (01/01/2027, cas Q)."""
import numpy as np
import pandas as pd
import pytest

import backtest_bos as bb
import backtest_rr as b
import modeles_range as mr
import scanner_ranges as sr
from zigzag import zigzag


def _cours(bougies):
    """Cours de 5 min à partir de [(séance, ouverture, haut, bas, clôture)]."""
    jours = pd.bdate_range("2024-03-04", periods=max(x[0] for x in bougies) + 1, tz=sr.NY)
    rang: dict = {}
    t = []
    for s, *_ in bougies:
        rang[s] = rang.get(s, -1) + 1
        t.append(jours[s] + pd.Timedelta(minutes=570 + 5 * rang[s]))
    cinq = pd.DataFrame({"t": pd.DatetimeIndex(t).tz_convert("UTC"), **{n: [float(x[i]) for x in bougies]
                                                                       for i, n in enumerate(("open", "high", "low", "close"), 1)}})
    vide = pd.DataFrame(columns=["start", "end", "open", "high", "low", "close"])
    return bb.Cours(sr.Actif("X", False, vide, vide, pd.Timestamp("2025-01-01", tz="UTC")), cinq)


def test_un_pivot_ne_change_plus_une_fois_valide():
    """Un seul Zig Zag par vue sert à toutes les dates : les sommets validés à la bougie n sont les mêmes avec ou sans la suite."""
    g = np.random.default_rng(1)
    c = 100 + np.cumsum(g.normal(0, 1, 400))
    h, l, o = c + g.random(400), c - g.random(400), np.r_[c[0], c[:-1]]
    tout = zigzag(h, l, c, o)
    for n in range(10, 400, 13):
        assert zigzag(h[:n], l[:n], c[:n], o[:n]) == [p for p in tout if p.confirme < n]


def test_choix_du_bos_selon_la_regle():
    # Q le 30/12/2026 : 109,75 en 3h, 109,02 en 1h, 107,37 en 15 min, 105,18 en 5 min
    cascade = ["D", "3h", "1h", "15m", "5m"]
    vus = {"D": None, "3h": (109.75, "3h", 0), "1h": (109.02, "1h", 0), "15m": (107.37, "15m", 0), "5m": (105.18, "5m", 0)}
    deja = (109.74, "1h", 0)
    assert bb.choisir("premier", cascade, vus, deja)[0] == 109.75             # gardé seulement s'il est plus bas : 109,74
    assert bb.choisir("meme-vue", cascade, vus, deja)[0] == 109.02
    assert bb.choisir("meme-vue", cascade, vus, None)[0] == 109.75
    assert [bb.choisir("dernier", cascade[:cascade.index(u) + 1], vus, deja)[0] for u in ("1h", "15m", "5m")] == [109.02, 107.37, 105.18]
    assert bb.choisir("dernier", cascade, {}, None) is None
    # BOS à au moins 3 % du point bas (104,28 : 107,41) : 15 min et 5 min trop près, on remonte au 1h
    assert bb.choisir("dernier", cascade, vus, deja, 104.28 * 1.03)[0] == 109.02


def _etat(i0, i_bas, prix):
    return (i0, i_bas, {(0.5, 0.0, rep): {"1h": None if prix is None else (prix, "1h", 0)} for rep in (False, True)})


REGLE = (False, 0.5, "premier", "1h", 0.0)


def test_bos_casse_puis_nouveau_plus_bas_le_meme_jour_est_perdu():
    """KEYS du 09/06/2026 : ouverture au-dessus du BOS (338,89), puis 315 dans la journée. En bougies D, on croyait le BOS
    pas encore cassé (nouveau plus bas, clôture dessous) et le trade perdu disparaissait."""
    c = _cours([(0, 105, 106, 100, 101), (0, 101, 102, 100.5, 101), (1, 104, 106, 103, 104), (1, 104, 104, 95, 96),
                (2, 96, 120, 96, 120)])
    etats = [_etat(1, 0, 105.0)]
    for f in (bb.suivre_en_direct, bb.suivre_au_matin):
        x = f(c, etats, 5, REGLE, ["1h"])
        assert (x["k"], x["bos"][0], x["p3"], x["touche"]) == (2, 105.0, 100.0, False)
    s = bb._sortie(c, 2, 105.0, 105.0, 100.0, 120.0, False, "_3e")
    assert (s["issue_3e"], s["sortie_3e"], s["jours_3e"], s["rr_3e"]) == ("perdu", 100.0, 0, 3.0)


def test_ordre_du_matin_garde_le_bos_de_la_veille():
    # jour 1 : nouveau plus bas (99) et BOS plus bas (102), cassé dans la journée, sans toucher l'ordre du matin (105)
    c = _cours([(0, 104, 104, 100, 101), (1, 101, 101, 99, 100), (1, 100, 103, 100, 103), (2, 103, 106, 103, 106)])
    etats = [_etat(1, 0, 105.0), _etat(2, 1, 102.0)]
    assert bb.suivre_en_direct(c, etats, 4, REGLE, ["1h"])["k"] == 2
    assert bb.suivre_au_matin(c, etats, 4, REGLE, ["1h"]) is None             # la clôture (103) a déjà cassé 102 : modèle caché
    # le jour de la 3e touche, une mèche après le plus bas suffit
    c = _cours([(0, 104, 104, 100, 101), (0, 101, 105.5, 101, 102), (1, 102, 106, 102, 106)])
    assert bb.suivre_au_matin(c, [_etat(1, 0, 105.0)], 3, REGLE, ["1h"]) is None


def test_meme_bougie_bos_et_nouveau_plus_bas():
    c = _cours([(0, 104, 104, 100, 101), (1, 101, 106, 99, 105), (2, 106, 106, 95, 96), (3, 96, 106, 94, 95)])
    assert bb._cassure(c, 1, 2, 105.5, 100.0) == (1, 99.0, False)             # verte : d'abord le bas, puis le BOS
    assert bb._cassure(c, 3, 4, 105.5, 95.0) == (3, 95.0, True)               # rouge : le BOS, puis le stop
    assert bb._sortie(c, 3, 105.5, 105.5, 95.0, 130.0, True, "_3e")["issue_3e"] == "perdu"
    assert bb._cassure(c, 1, 2, 107.0, 100.0) is None


def test_bos_valide_seulement_a_la_fin_de_sa_bougie():
    """Le sommet validé par la bougie du plus bas ne compte qu'à la fin de cette bougie."""
    v = bb.Sommets.__new__(bb.Sommets)
    v.ut, v.k2 = "1h", 0
    v.st, v.en = np.arange(10) * 100, np.arange(10) * 100 + 100
    v.barre, v.conf, v.prix = np.array([2, 5]), np.array([4, 7]), np.array([120.0, 108.0])
    assert v.bos(750, 755, 115.0) is None and v.valide_plus_tard(750, 755) == 800
    assert v.bos(750, 800, 115.0) == (108.0, "1h", 500) and v.valide_plus_tard(750, 800) is None
    assert v.bos(750, 800, 107.0) is None and v.bos(650, 9999, 115.0) is None   # au-dessus de la limite ; validé trop tard


def test_bos_a_trois_pour_cent_du_point_bas():
    # point bas à 100 : le sommet à 102 est trop près, on prend celui à 104 (sous la limite), sinon rien dans cette vue
    v = bb.Sommets.__new__(bb.Sommets)
    v.ut, v.k2 = "1h", 0
    v.st, v.en = np.arange(12) * 100, np.arange(12) * 100 + 100
    v.barre, v.conf, v.prix = np.array([1, 4, 7]), np.array([3, 6, 9]), np.array([120.0, 104.0, 102.0])
    assert v.bos(1050, 1100, 115.0)[0] == 102.0
    assert v.bos(1050, 1100, 115.0, 100 * 1.03) == (104.0, "1h", 400)
    assert v.bos(1050, 1100, 103.5, 100 * 1.03) is None


def test_reprise_apres_un_bos_casse_puis_un_nouveau_plus_bas():
    """Q (24 puis 28/12/2026) : BOS 105 touché puis stop à 100 ; nouveau sommet à 104 après le plus bas : 2e entrée."""
    c = _cours([(0, 104, 104, 100, 101), (1, 104, 106, 103, 104), (1, 104, 104, 95, 96), (2, 96, 104, 96, 97), (2, 97, 97, 94, 95),
                (3, 95, 103, 95, 103), (4, 103, 105, 103, 105), (4, 105, 130, 105, 130)])
    etats = [_etat(1, 0, 105.0), _etat(3, 2, 105.0), _etat(5, 4, 104.0)]
    etats[1][2][0.5, 0.0, True] = {"1h": None}                                # le sommet à 105 a déjà été dépassé
    for f in (bb.suivre_en_direct, bb.suivre_au_matin):
        x = bb.entrees(f, c, etats, 8, REGLE, ["1h"])
        assert [(q["k"], q["bos"][0], q["p3"]) for q in x] == [(1, 105.0, 100.0), (6, 104.0, 94.0)]


def test_sommet_deja_depasse_refuse_pour_une_reprise():
    v = bb.Sommets.__new__(bb.Sommets)
    v.ut, v.k2 = "1h", 0
    v.st, v.en = np.arange(12) * 100, np.arange(12) * 100 + 100
    v.barre, v.conf, v.prix, v.franchi = np.array([1, 4, 7]), np.array([3, 6, 9]), np.array([120.0, 102.0, 104.0]), np.array([99, 8, 99])
    assert v.bos(1050, 1100, 115.0)[0] == 102.0                               # 1re entrée : règle du scanner
    assert v.bos(1050, 1100, 115.0, 0.0, 10)[0] == 104.0                      # reprise : 102 dépassé à la bougie 8


def test_noms_des_regles():
    assert set(bb.PRECIS.values()) <= set(b.REGLES) and not set(bb.REGLES_BOS) & set(b.REGLES)
    for depart, limite, methode, plancher, ecart in bb.REGLES_BOS.values():
        assert limite in (0.25, 0.5) and ecart in (0.0, 0.03) and methode in ("premier", "meme-vue", "dernier")
        for ut in ("D", "2D", "3D", "5D", "W"):
            assert plancher in (mr.CASCADES_BOS_VUE if depart else mr.CASCADES_BOS).get(ut, mr.CASCADES_BOS["D"])
