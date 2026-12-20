# -*- coding: utf-8 -*-
"""Rejeu au 5 min : stop classique, Stop Limit hors séance, sortie avant les résultats (20/12/2026)."""

from datetime import date

import numpy as np
import pytest

from backtest_complements import jour_de_reaction, jour_num, rejouer

STOP, CIBLE, ENTREE = 98.0, 106.0, 100.0


def _blocs(barres):
    """[(jour, "HH:MM", o, h, l, c)] -> un bloc comme Barres.depuis."""
    j = np.array([jour_num(b[0]) for b in barres], dtype=np.int64)
    m = np.array([int(b[1][:2]) * 60 + int(b[1][3:]) for b in barres], dtype=np.int64)
    return [(j, m) + tuple(np.array([b[k] for b in barres], float) for k in range(2, 6))]


def _rejouer(barres, resultats=()):
    return rejouer(_blocs(barres), "2026-01-05", ENTREE, STOP, CIBLE, True, list(resultats))


def test_gap_le_stop_classique_sort_a_l_ouverture_le_stop_limite_en_apres_marche():
    r = _rejouer([
        ("2026-01-05", "10:00", 99.5, 101, 99.2, 100.5),     # jour de la cassure
        ("2026-01-05", "16:30", 98.5, 98.6, 97.5, 97.8),     # après-marché : passe sous le stop
        ("2026-01-06", "09:30", 96.0, 96.5, 95.5, 96.2),     # ouverture en gap
    ])
    assert r["classique"]["issue"] == "perdu" and r["classique"]["sortie"] == pytest.approx(96.0)
    sl = r["stop_limite_0.01"]
    assert sl["issue"] == "perdu" and sl["sortie"] == pytest.approx(98.0) and sl["hors_seance"]
    assert sl["le"] == "2026-01-05"


def test_stop_limite_non_execute_puis_execute_quand_le_prix_revient():
    r = _rejouer([
        ("2026-01-05", "10:00", 99.5, 101, 99.2, 100.5),
        ("2026-01-06", "08:00", 96.5, 96.8, 96.0, 96.4),     # pré-marché : saute sous la limite (97,02)
        ("2026-01-06", "09:30", 96.4, 96.9, 95.0, 95.5),     # toujours sous la limite
        ("2026-01-07", "09:30", 96.0, 97.5, 95.8, 97.2),     # revient à la limite
    ])
    sl = r["stop_limite_0.01"]
    assert sl["issue"] == "perdu" and sl["sortie"] == pytest.approx(97.02) and sl["attente"] == 1
    assert r["stop_limite_0.02"]["sortie"] == pytest.approx(96.5)    # limite 96,04 : exécuté à l'ouverture
    assert r["classique"]["sortie"] == pytest.approx(96.4)           # ouverture de la séance


def test_faux_declenchement_hors_seance():
    r = _rejouer([
        ("2026-01-05", "10:00", 99.5, 101, 99.2, 100.5),
        ("2026-01-06", "07:00", 98.2, 98.3, 97.9, 98.1),     # un échange isolé sous le stop en pré-marché
        ("2026-01-06", "09:30", 99.0, 103, 98.9, 102),
        ("2026-01-07", "09:30", 102, 106.5, 101.8, 106),     # objectif
    ])
    assert r["stop_limite_0.01"]["issue"] == "perdu" and r["stop_limite_0.01"]["hors_seance"]
    assert r["classique"]["issue"] == "gagné" and r["classique"]["le"] == "2026-01-07"


def test_objectif_le_jour_de_la_cassure():
    r = _rejouer([("2026-01-05", "11:00", 100, 106.2, 99.9, 106)])
    assert all(v["issue"] == "gagné" and v["sortie"] == CIBLE for v in r.values())


def test_sortie_la_veille_des_resultats():
    r = _rejouer([
        ("2026-01-05", "10:00", 99.5, 101, 99.2, 100.5),
        ("2026-01-06", "15:55", 101, 101.5, 100.8, 101.2),   # dernière barre de la veille
        ("2026-01-06", "16:30", 101.2, 101.3, 101, 101.1),
        ("2026-01-07", "09:30", 90, 91, 89, 90.5),           # résultats : gap
    ], resultats=[date(2026, 1, 7)])
    assert r["sortie_avant"]["sortie"] == pytest.approx(101.2) and r["sortie_avant"]["le"] == "2026-01-06"
    assert r["sortie_avant"]["issue"] == "gagné"
    assert r["classique"]["sortie"] == pytest.approx(90)


def test_en_cours_si_rien_ne_se_passe():
    r = _rejouer([("2026-01-05", "10:00", 99.5, 101, 99.2, 100.5), ("2026-01-06", "10:00", 100, 101, 99, 100.5)])
    assert r["classique"]["issue"] == "en cours"


def test_jour_de_reaction_des_resultats():
    assert jour_de_reaction("2026-11-02T21:30:23.000Z") == date(2026, 11, 3)    # après la clôture
    assert jour_de_reaction("2026-11-02T12:00:00.000Z") == date(2026, 11, 2)    # avant l'ouverture
    assert jour_de_reaction("2026-11-07T15:00:00.000Z") == date(2026, 11, 9)    # samedi -> lundi
    assert jour_de_reaction("2026-11-06T22:00:00.000Z") == date(2026, 11, 9)    # vendredi soir -> lundi
