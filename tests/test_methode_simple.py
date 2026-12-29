"""Méthode du 17/12/2026 (sans BOS) : baisse ou hausse de plus de 10 %, rebond, retour au 0,5, vue."""

import numpy as np
import pandas as pd
import pytest

import methode_simple as ms
import modeles_range as mr
import scanner_ranges as sr
from zigzag import zigzag

MAINTENANT = pd.Timestamp("2026-12-17 06:00", tz="UTC")


def barres(closes, meche=0.2, debut="2026-01-05"):
    """Bougies D à partir des clôtures : ouverture = clôture précédente, mèches de `meche`."""
    c = np.asarray(closes, float)
    o = np.r_[c[0], c[:-1]]
    start = pd.date_range(debut, periods=len(c), freq="D", tz="UTC")
    return pd.DataFrame({"start": start, "end": start + pd.Timedelta(days=1), "open": o, "close": c,
                         "high": np.maximum(o, c) + meche, "low": np.minimum(o, c) - meche})


# Baisse de 120 à 100 (−17 %), rebond à 110, retour au 0,5 (105)
BAISSE = [120, 118, 116, 114, 112, 110, 108, 106, 104, 102, 100]
REBOND = [102, 104, 106, 108, 110]
RETOUR = [108, 106, 104.5]


def test_range_apres_une_baisse_de_plus_de_10_pourcent():
    df = barres([125, 124] + BAISSE + REBOND + RETOUR + [106, 108])
    piv = zigzag(df.high, df.low, df.close, df.open)
    (bas, rebond, depart, baisse) = ms.candidats(df, piv)[0]
    assert (bas.type, bas.prix) == ("bas", pytest.approx(99.8))
    assert depart == (0, pytest.approx(125.2))
    assert (rebond.type, rebond.prix) == ("haut", pytest.approx(110.2))
    assert baisse == pytest.approx(1 - 99.8 / 125.2)                  # depuis le plus haut de la baisse


def test_pas_de_range_sans_retour_au_0_5():
    # le prix repart au-delà du rebond sans être revenu à 105 : pas de range (le haut ne monte pas avec lui)
    df = barres([125, 124] + BAISSE + REBOND + [108, 107, 109, 111, 113, 115])
    piv = zigzag(df.high, df.low, df.close, df.open)
    assert [c for c in ms.candidats(df, piv) if c[0].type == "bas"] == []


def test_pas_de_range_apres_une_petite_baisse():
    # 106 -> 100 : −6 %, sous les 10 %
    df = barres([106, 105, 104, 103, 102, 101, 100] + REBOND + RETOUR + [106, 108])
    piv = zigzag(df.high, df.low, df.close, df.open)
    assert [c for c in ms.candidats(df, piv) if c[0].type == "bas"] == []


def test_vue_la_plus_haute_ou_le_range_reste_visible():
    from zigzag import Pivot
    a, b = Pivot(10, 100.0, "bas", 12), Pivot(14, 110.0, "haut", 16)
    vu = [Pivot(1, 120.0, "haut", 2), Pivot(5, 100.0, "bas", 6), Pivot(7, 110.0, "haut", 8), Pivot(9, 104.0, "bas", 10)]
    perdu = [Pivot(1, 120.0, "haut", 2), Pivot(5, 100.0, "bas", 6), Pivot(9, 125.0, "haut", 10)]
    series = {ut: pd.DataFrame({"x": range(20)}) for ut in ms.VUES}
    # visible en 2D et 3D, perdu en 5D : on reste en 3D même s'il réapparaît en W (règle de l'UI)
    pivots = {"D": [a, b], "2D": vu, "3D": vu, "5D": perdu, "W": vu, "M": vu}
    ut, a3, b3 = ms.choisir_vue(series, pivots, a, b)
    assert ut == "3D" and (a3.barre, b3.barre) == (5, 7)
    # il faut aussi le point suivant (2 bougies de suite à nouveau dans le premier sens)
    pivots["2D"] = vu[:3]
    assert ms.choisir_vue(series, pivots, a, b)[0] == "D"


def test_monter_de_vue_a_partir_de_la_vue_de_recherche():
    from zigzag import Pivot
    a, b = Pivot(5, 100.0, "bas", 6), Pivot(7, 110.0, "haut", 8)
    vu = [Pivot(1, 120.0, "haut", 2), a, b, Pivot(9, 104.0, "bas", 10)]
    series = {ut: pd.DataFrame({"x": range(20)}) for ut in ms.VUES}
    # trouvé en 2D (absent du D) : on monte à partir du 2D, jusqu'au 3D ici
    pivots = {"D": [], "2D": vu, "3D": vu, "5D": [], "W": vu, "M": vu}
    assert ms.choisir_vue(series, pivots, a, b, "2D")[0] == "3D"
    assert ms.choisir_vue(series, pivots, a, b, "W")[0] == "M"


def test_range_qui_n_existe_qu_a_partir_du_2D():
    # en D : rien (petites oscillations de 1 %) ; en 2D : baisse de 17 %, rebond, retour au 0,5 (cas IREN)
    d = barres([100, 101] * 20)
    deux = barres([125, 124] + BAISSE + REBOND + RETOUR + [106, 108])
    assert ms.candidats(d, zigzag(d.high, d.low, d.close, d.open)) == []
    series = {"D": d, "2D": deux, "3D": None, "5D": None, "W": None, "M": None}
    trouves = ms.ranges_methode(series)
    baisses = [(ut, round(rng.bas0, 1), round(rng.haut0, 1)) for ut, rng, _ in trouves if rng.type_range == "baisse"]
    assert baisses == [("2D", 99.8, 110.2)]
    # le même range retrouvé en W (perdu en 3D) n'est pas compté deux fois : il reste en 2D
    series.update({"3D": d, "W": deux})
    baisses = [(ut, round(rng.bas0, 1)) for ut, rng, _ in ms.ranges_methode(series) if rng.type_range == "baisse"]
    assert baisses == [("2D", 99.8)]


def test_meme_creux_autre_sommet_sur_une_vue_plus_haute():
    # cas ANET : en D, creux 99,8 → rebond 110,2 ; en 2D, même creux → rebond 116,2. Deux ranges affichés.
    d = barres([125] * 10 + [125, 124] + BAISSE + REBOND + RETOUR + [106, 108])        # 30 bougies D au moins
    deux = barres([125, 124] + BAISSE + [102, 104, 106, 108, 110, 112, 114, 116] + [113, 110, 107.5] + [110, 112])
    series = {"D": d, "2D": deux, "3D": None, "5D": None, "W": None, "M": None}
    baisses = [(ut, round(rng.bas0, 1), round(rng.haut0, 1)) for ut, rng, _ in ms.ranges_methode(series)
               if rng.type_range == "baisse"]
    assert baisses == [("D", 99.8, 110.2), ("2D", 99.8, 116.2)]
    # rebond presque au même prix (110,3 au lieu de 110,2) : même sommet, un seul range
    deux = barres([125, 124] + BAISSE + REBOND[:-1] + [110.1] + RETOUR + [106, 108])
    series["2D"] = deux
    baisses = [(ut, round(rng.haut0, 1)) for ut, rng, _ in ms.ranges_methode(series) if rng.type_range == "baisse"]
    assert baisses == [("D", 110.2)]


def test_bougies_de_2_jours_et_du_mois():
    jour = barres([10, 11, 12, 13, 14], debut="2026-11-29")      # 29/11 -> 03/12
    deux = ms.bougies_n_jours(jour, 2, crypto=False)
    assert list(deux["open"]) == [10, 11, 13] and list(deux["close"]) == [11, 13, 14]
    assert deux["end"].iloc[-1] > jour["end"].iloc[-1]          # 3e bougie : un seul jour, pas terminée
    assert len(sr.terminees(deux, jour["end"].iloc[-1])) == 2
    mois = ms.bougies_mois(jour, crypto=True)
    assert list(mois["close"]) == [11, 14]                        # novembre, puis décembre (en cours)
    assert mois["end"].iloc[0] == pd.Timestamp("2026-12-01", tz="UTC")
    assert mois["end"].iloc[1] == pd.Timestamp("2027-01-01", tz="UTC")


def test_bougies_de_n_jours_ancrees_sur_l_annee_comme_tradingview():
    # actions : comptées depuis la 1re séance de l'année, coupées au 31/12
    jours = pd.to_datetime(["2025-12-26", "2025-12-29", "2025-12-30", "2025-12-31", "2026-01-02", "2026-01-05",
                            "2026-01-06", "2026-01-07"]).tz_localize("America/New_York")
    jour = pd.DataFrame({"start": (jours + pd.Timedelta(hours=9, minutes=30)).tz_convert("UTC"),
                         "end": (jours + pd.Timedelta(hours=16)).tz_convert("UTC"),
                         "open": range(8), "high": range(8), "low": range(8), "close": range(8)})
    trois = ms.bougies_n_jours(jour, 3, crypto=False)
    debuts = [t.tz_convert("America/New_York").strftime("%d/%m") for t in trois["start"]]
    # 2025 : 4 séances ici, mais le rang dans l'année compte depuis la 1re séance de la série de 2025
    assert debuts[-3:] == ["31/12", "02/01", "07/01"]               # coupée au 31/12, puis 02/01 + 05/01 + 06/01
    assert trois["end"].iloc[-1] > jour["end"].iloc[-1]             # 07/01 seule : pas terminée
    # la dernière bougie de l'année (31/12 seule) est terminée le 31/12 au soir
    fin_annee = ms.bougies_n_jours(jour.iloc[:4], 3, crypto=False)
    assert fin_annee["end"].iloc[-1] == pd.Timestamp("2025-12-31 16:00", tz="America/New_York")
    # cryptos : jours calendaires depuis le 1er janvier
    j = pd.date_range("2025-12-29", "2026-01-04", freq="D", tz="UTC")
    cj = pd.DataFrame({"start": j, "end": j + pd.Timedelta(days=1), "open": range(7), "high": range(7),
                       "low": range(7), "close": range(7)})
    c3 = ms.bougies_n_jours(cj, 3, crypto=True)
    assert [t.strftime("%d/%m") for t in c3["start"]] == ["29/12", "30/12", "01/01", "04/01"]   # 30/12 : 364e jour
    assert c3["end"].iloc[1] == pd.Timestamp("2026-01-01", tz="UTC")
    assert c3["end"].iloc[-1] == pd.Timestamp("2026-01-07", tz="UTC")


def test_range_mort_quand_le_corps_sort_de_la_deviation():
    # range 100 - 110, déviation basse à 97 : une ouverture à 96 tue le range même si la clôture revient
    df = barres([125, 124] + BAISSE + REBOND + RETOUR + [103])
    o, h, l, c = (df[k].to_numpy(float).copy() for k in ("open", "high", "low", "close"))
    o[-1], l[-1], c[-1] = 96.0, 95.8, 103.0
    piv = zigzag(h, l, c, o)
    bas = next(p for p in piv if p.type == "bas" and p.prix < 100)
    reb = next(p for p in piv if p.type == "haut" and p.barre > bas.barre)
    df2 = df.assign(open=o, low=l, close=c)
    rng = ms.range_sur_vue(df2, piv, bas, reb, "baisse")
    assert rng is not None and rng.mort == len(df) - 1 and rng.sens_mort == "bas"
    # mèche à 95,8 seulement (ouverture et clôture dans la déviation) : le range vit
    o[-1] = 99.0
    rng = ms.range_sur_vue(df.assign(open=o, low=l, close=c), piv, bas, reb, "baisse")
    assert rng is not None and rng.vivant


def test_notification_de_la_methode_avec_la_vue():
    base = {"actif": "AOS", "nom": "A. O. Smith", "classe": "action", "ut": "W", "type_range": "baisse",
            "vivant": True, "taille": 0.3, "range_premier": "bas", "range_bas_date": "sem. 07/04/25",
            "range_haut_date": "sem. 12/05/25", "haut_touches": 3, "bas_touches": 2, "bas_retour_milieu": True,
            "haut_retour_milieu": False, "bas_alerte_ts": MAINTENANT, "haut_alerte_ts": None, "bas_note": 2.0,
            "debut_impulsion": "2025-04-07", "fin_impulsion": "2025-05-12"}
    vieux = dict(base, actif="SLB", nom="Schlumberger", ut="D", type_range="jambe")
    mensuel = dict(base, actif="SYK", nom="Stryker Corporation", ut="M")   # 19/12/2026 : vue M trop longue
    retenus = sr.modeles_methode(sr.modeles_en_cours([base, vieux, mensuel]))
    assert [m["actif"] for m in retenus] == ["AOS"]
    # 18/12/2026 : seulement les notes d'au moins 4/5, ou les notes qui ont changé depuis la veille
    titre, corps = sr.message_methode(retenus)
    assert titre == "Baisse/hausse de 10 % : aucun modèle à 4/5 ou plus"
    assert "1 autre sous 4/5 sans changement de note" in corps
    cle = sr.cle_range(base)
    titre, corps = sr.message_methode(retenus, {cle}, notes_hier={cle: 1.0})
    assert titre == "Baisse/hausse de 10 % : 1 modèle (dont 0 🆕)"
    assert corps.split("\n")[0] == ("• AOS (A. O. Smith) · vue W · bas sem. 07/04/25 → haut sem. 12/05/25 · note 2/5"
                                    " (hier 1/5)")
    assert "1 autre" not in sr.message_methode(retenus, {cle}, notes_hier={cle: 1.0})[1]
    assert sr.message_methode(retenus, {cle}, notes_hier={cle: 2.0})[0].endswith("aucun modèle à 4/5 ou plus")
    trois = dict(base, bas_note=4.0)
    assert sr.message_methode([dict(base, bas_note=3.5)])[0].endswith("aucun modèle à 4/5 ou plus")
    titre, corps = sr.message_methode([trois])
    assert titre == "Baisse/hausse de 10 % : 1 modèle (dont 1 🆕)"
    assert corps.split("\n")[0] == "• 🆕 AOS (A. O. Smith) · vue W · bas sem. 07/04/25 → haut sem. 12/05/25 · note 4/5"
    etat = sr.etat_suivant({}, [], MAINTENANT, [], [], [], [cle], sr.notes_des_modeles(retenus))
    assert etat["liste_methode"] == [cle] and etat["notes_methode"] == {cle: 2.0}
    assert sr.etat_suivant(etat, [], MAINTENANT)["notes_methode"] == {cle: 2.0}
    # 3e touche faite à l'heure, stop pas trop loin : toujours un modèle, « 3e touche faite le … »
    faite = dict(base, bas_touches=3, bas_retour_milieu=False, bas_touche3_en_cours=True, haut_touches=1,
                 bas_touche3_date="14/12/26", bas_note=5.0)
    assert sr.cote_modele(faite) == "bas"
    assert sr.cote_modele(dict(faite, bas_touche3_en_cours=False)) is None
    assert "· 3e touche faite le 14/12/26 · note 5/5" in sr.message_methode([faite])[1]
    # BOS (18/12/2026) : niveau à surveiller, puis date de la cassure par une mèche
    assert "· 3e touche faite le 14/12/26 · BOS 182,10 · note 5/5" in sr.message_methode([dict(faite, bas_bos=182.1)])[1]
    casse = dict(faite, bas_bos=182.1, bas_bos_casse_le="14/12/2026")
    assert "· 3e touche faite le 14/12/26 · BOS cassé le 14/12 · note 5/5" in sr.message_methode([casse])[1]
    # plusieurs messages quand tout ne tient pas dans un seul (limite de ntfy)
    beaucoup = [dict(trois, actif=f"A{k:02d}", debut_impulsion=f"2025-04-{k + 1:02d}") for k in range(30)]
    msgs = sr.messages_methode(beaucoup, lien="https://exemple", max_octets=1000)
    assert len(msgs) > 1 and all(len(c.encode()) <= 1000 for _, c in msgs)
    assert msgs[0][0].startswith(f"Baisse/hausse de 10 % (1/{len(msgs)}) : 30 modèles")
    assert msgs[1][0] == f"Baisse/hausse de 10 % (2/{len(msgs)})"
    assert "Rapport complet : https://exemple" in msgs[0][1] and "Rapport complet" not in msgs[1][1]
    assert sum(c.count("• ") for _, c in msgs) == 30 and "autres dans le rapport" not in msgs[0][1]
    assert len(sr.messages_methode(beaucoup[:2], lien="https://exemple")) == 1
    seul = sr.messages_methode(retenus, lien="https://exemple")
    assert len(seul) == 1 and seul[0][0].endswith("aucun modèle à 4/5 ou plus") and "https://exemple" in seul[0][1]
    assert sr.messages_methode([]) == []
    assert sr._type(base) == "après une baisse de plus de 10 %"


# --- Retour au 0,5 par la mèche (essai du 17/12/2026, cas PEPE) ---------------------------------------

def _pepe(bougie10_bas=116.0, bougie11_bas=113.0):
    """Range 100 → 120 (0,5 à 110). 2e touche en mèche à 126 (bougie 10), validée par le Zig Zag à la
    bougie 14 : range décalé 100 → 126, 0,5 à 113. La bougie 11 descend à 113 (0,5 du range décalé, pas
    celui de l'ancien), puis 3e touche à 126,5 (bougie 16)."""
    from zigzag import Pivot
    ohlc = [(105, 106, 103, 104), (104, 104, 101, 102), (102, 102, 100, 101), (101, 110, 101, 109),
            (109, 116, 108, 115), (115, 120, 114, 118), (118, 118, 112, 113), (113, 113, 108, 109),
            (109, 114, 109, 113), (113, 118, 112, 117), (117, 126, bougie10_bas, 118),
            (118, 119, bougie11_bas, 114), (114, 117, 114, 116), (116, 116, 114, 115), (115, 116, 114, 114.5),
            (114.5, 118, 114.5, 117), (117, 126.5, 116, 123), (123, 124, 120, 121), (121, 122, 119, 120)]
    o, h, l, c = (np.array(x, float) for x in zip(*ohlc))
    start = pd.date_range("2026-10-01", periods=len(o), freq="D", tz="UTC")
    df = pd.DataFrame({"start": start, "end": start + pd.Timedelta(days=1), "open": o, "high": h, "low": l, "close": c})
    piv = [Pivot(2, 100.0, "bas", 4), Pivot(5, 120.0, "haut", 7), Pivot(7, 108.0, "bas", 9), Pivot(10, 126.0, "haut", 14)]
    return df, piv


def test_retour_au_0_5_par_la_meche_avant_la_validation_du_decalage():
    df, piv = _pepe()
    sans = ms.range_sur_vue(df, piv, piv[0], piv[1], "baisse", retour_meche=False)
    avec = ms.range_sur_vue(df, piv, piv[0], piv[1], "baisse", retour_meche=True)
    assert sans.haut == avec.haut == 126.0                       # décalé à la 2e touche
    assert sans.cotes["haut"].touches == 2                        # 113 n'est pas sous l'ancien 0,5 (110)
    assert avec.cotes["haut"].touches == 3 and avec.cotes["haut"].complet == 16


def test_retour_au_0_5_dans_la_bougie_de_la_touche():
    # la bougie 10 (2e touche) descend elle-même à 112 ; la suivante reste au-dessus du 0,5 (113)
    df, piv = _pepe(bougie10_bas=112.0, bougie11_bas=114.0)
    apres = lambda cote, barre, niveau: True       # l'unité plus petite : la mèche vient après le sommet
    avant = lambda cote, barre, niveau: False
    assert ms.range_sur_vue(df, piv, piv[0], piv[1], "baisse", ordre=apres, retour_meche=True).cotes["haut"].touches == 3
    assert ms.range_sur_vue(df, piv, piv[0], piv[1], "baisse", ordre=avant, retour_meche=True).cotes["haut"].touches == 2
    assert ms.range_sur_vue(df, piv, piv[0], piv[1], "baisse", retour_meche=True).cotes["haut"].touches == 2


def test_ordre_dans_une_bougie_par_l_unite_plus_petite():
    vue = pd.DataFrame({"start": [pd.Timestamp("2026-10-29", tz="UTC")], "end": [pd.Timestamp("2026-10-30", tz="UTC")]})
    t = pd.date_range("2026-10-29", periods=6, freq="4h", tz="UTC")
    h4 = pd.DataFrame({"start": t, "end": t + pd.Timedelta(hours=4),
                       "high": [5.15, 5.18, 5.07, 5.52, 5.68, 5.26], "low": [4.86, 4.90, 4.78, 4.83, 5.22, 4.40]})
    ordre = ms.ordre_depuis(vue, None, h4)                         # PEPE le 29/10/26 : sommet à 16 h, 4,40 à 20 h
    assert ordre("haut", 0, 4.44) is True
    assert ordre("haut", 0, 4.30) is False                          # jamais descendu à 4,30 après le sommet
    assert ms.ordre_depuis(vue)("haut", 0, 4.44) is None            # pas de cours plus fins : on ne sait pas


def test_vues_du_trait():
    from zigzag import Pivot
    P = lambda b, prix, t: Pivot(b, prix, t, b + 2)
    a, b = P(0, 100.0, "haut"), P(3, 80.0, "bas")
    pivots = {"D": [P(0, 100.0, "haut"), P(3, 80.0, "bas"), P(5, 90.0, "haut")],
              "2D": [P(0, 100.0, "haut"), P(1, 80.0, "bas")],
              "3D": [P(0, 100.0, "haut"), P(1, 85.0, "bas")]}
    assert ms.vues_du_trait(pivots, a, b) == ("D", "2D")


def test_range_qui_debute_par_un_bos_cas_hrl():
    from zigzag import Pivot
    # HRL W : sommet 29,54, baisse droite jusqu'à 19,93, rebond 23,97, creux 21,07, sommet 25,16, creux 19,18
    p = [Pivot(0, 29.54, "haut", 1), Pivot(10, 19.93, "bas", 11), Pivot(15, 23.97, "haut", 16),
         Pivot(20, 21.07, "bas", 21), Pivot(27, 25.16, "haut", 28), Pivot(38, 19.18, "bas", 39)]
    assert ms.debute_par_un_bos(p, p[1], p[2]) is False      # 23,97 ne dépasse pas 29,54 : pas de BOS
    assert ms.debute_par_un_bos(p, p[3], p[4]) is True       # 21,07 → 25,16 : 25,16 dépasse 23,97
    assert ms.debute_par_un_bos(p, p[4], p[5]) is True       # 25,16 → 19,18 : même point haut
    assert ms.debute_par_un_bos(p, p[0], p[1]) is None       # pas de sommet avant


def test_vues_4h_et_8h_ne_changent_rien_aux_ranges_deja_trouves():
    # 29/12/2026 : 4h (8h pour les cryptos) cherchés après le D ; du 4h on monte au 8h, puis au D
    from zigzag import Pivot
    a, b, c = Pivot(3, 90.0, "bas", 5), Pivot(8, 110.0, "haut", 10), Pivot(12, 95.0, "bas", 14)
    pv = [a, b, c]
    x = pd.DataFrame({"x": range(20)})
    assert ms.choisir_vue({"4h": x, "8h": x, "D": x}, {"4h": pv, "8h": pv, "D": pv}, a, b, "4h")[0] == "D"
    assert ms.choisir_vue({"4h": x, "D": x}, {"4h": pv, "D": pv}, a, b, "4h")[0] == "D"      # action : pas de 8h
    assert ms.choisir_vue({"4h": x, "8h": x, "D": x}, {"4h": pv, "8h": [], "D": pv}, a, b, "4h")[0] == "4h"
    assert ms.petites_unites({"4h": 1, "D": 2}, "4h") == () and ms.petites_unites({"4h": 1, "D": 2}, "8h") == (1,)

    # marche au hasard : les ranges du D et au-dessus sont les mêmes avec ou sans les vues fines
    rng = np.random.default_rng(3)
    p = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, 6 * 300)))
    st = pd.date_range("2026-01-01", periods=len(p), freq="4h", tz="UTC")
    o = np.r_[p[0], p[:-1]]
    q = pd.DataFrame({"start": st, "end": st + pd.Timedelta(hours=4), "open": o, "high": np.maximum(o, p) * 1.002,
                      "low": np.minimum(o, p) * 0.998, "close": p})

    def par(n):
        return q.groupby(np.arange(len(q)) // n).agg(start=("start", "first"), end=("end", "last"), open=("open", "first"),
                                                     high=("high", "max"), low=("low", "min"), close=("close", "last"))
    d = par(6)
    series = {"4h": q, "8h": par(2), "D": d, **{f"{n}D": ms.bougies_n_jours(d, n, True) for n in (2, 3, 5)}}
    def cle(r):
        return r[0], r[1].a.prix, r[1].b.prix, r[1].haut, r[1].bas, r[1].mort
    sans, avec = ms.ranges_methode(series), ms.ranges_methode(series, fines=ms.VUES_FINES)
    assert [cle(r) for r in avec[:len(sans)]] == [cle(r) for r in sans]
    assert {r[0] for r in avec[len(sans):]} >= {"4h"}
