"""Zig Zag « 2 bougies », ranges, touches et alertes (règles du fondateur)."""

import numpy as np
import pandas as pd
import pytest

import modeles_range as mr
from zigzag import zigzag


def barres(closes, meche=0.2, debut="2026-01-05", freq="D"):
    """Bougies à partir des clôtures : ouverture = clôture précédente, mèches de `meche` de chaque côté."""
    c = np.asarray(closes, float)
    o = np.r_[c[0], c[:-1]]
    start = pd.date_range(debut, periods=len(c), freq=freq, tz="UTC")
    pas = start[1] - start[0] if len(start) > 1 else pd.Timedelta(days=1)
    return pd.DataFrame({"start": start, "end": start + pas, "open": o, "close": c,
                         "high": np.maximum(o, c) + meche, "low": np.minimum(o, c) - meche})


BAISSE = [105, 104, 103, 102, 101, 100]
HAUSSE = [102, 104, 106, 108, 110, 112, 114, 116, 118, 120]
REPLI = [118, 116, 114, 112, 110, 109]            # retour au milieu (110) : range validé
TOUCHE2 = [111, 113, 115, 117, 119, 121]          # mèche au-delà du haut : décalage + 2e touche
RETOUR = [119, 117, 115, 113, 111, 109]           # retour au milieu : ALERTE
SORTIE = [112, 118, 124, 130]                     # clôture au-delà de -0,3 : range mort


def test_zigzag_deux_bougies():
    df = barres(BAISSE + HAUSSE + REPLI)
    piv = zigzag(df.high, df.low, df.close)
    bas = [p for p in piv if p.type == "bas"]
    hauts = [p for p in piv if p.type == "haut"]
    # égalité de mèches (99,8 sur deux bougies) : le pivot va sur la plus récente, comme dans le Pine
    assert bas[0].prix == pytest.approx(99.8) and bas[0].barre == 6
    assert bas[0].confirme == 7                    # deux bougies vertes après le creux
    assert hauts[-1].prix == pytest.approx(120.2) and hauts[-1].barre == 16
    assert hauts[-1].confirme == 17                # deux bougies rouges après le sommet


def test_zigzag_bougie_interieure_ignoree():
    # 3e bougie verte entièrement dans la précédente : ignorée ; une seule rouge ensuite ne valide rien
    df = pd.DataFrame({"open": [10, 10, 11, 11.2, 11.5], "close": [10, 11, 11.5, 11.4, 12.5],
                       "high": [10.1, 11.1, 11.8, 11.6, 12.6], "low": [9.9, 9.9, 10.9, 11.2, 11.4]})
    piv = zigzag(df.high, df.low, df.close)
    assert [p.type for p in piv] == ["bas"]       # une seule phase haussière, aucun sommet validé


def test_range_valide_touches_et_alerte():
    df = barres(BAISSE + HAUSSE + REPLI + TOUCHE2 + RETOUR)
    # le tout premier mouvement (105,2 -> 99,8 : 5,4 %) est sous les 10 % : pas de range
    (rng,) = mr.detecter_ranges(df, mouvement_min=None)
    assert (rng.a.prix, rng.b.prix) == (pytest.approx(99.8), pytest.approx(120.2))
    assert rng.validation == 20                    # clôture 110, mèche 109,8 <= milieu 110
    assert rng.vivant
    assert rng.haut == pytest.approx(121.2)        # décalé sur la mèche de la 2e touche
    haut = rng.cotes["haut"]
    assert haut.touches == 2 and haut.arme
    assert haut.alerte == len(df) - 1              # retour au milieu (110,5) de la dernière bougie
    assert rng.cotes["bas"].touches == 1 and rng.cotes["bas"].alerte is None


def test_pas_d_alerte_sans_retour_au_milieu():
    df = barres(BAISSE + HAUSSE + REPLI + TOUCHE2 + [120, 119])
    rng = mr.detecter_ranges(df, mouvement_min=None)[-1]
    assert rng.cotes["haut"].touches == 2
    assert not rng.cotes["haut"].arme and rng.cotes["haut"].alerte is None


def test_cloture_au_dela_de_moins_0_3_tue_le_range():
    # range 99,8 - 120,2 validé, puis une bougie clôture à 127 (> -0,3 = 126,32) : range mort
    df = barres(BAISSE + HAUSSE + REPLI + [127])
    (rng,) = mr.detecter_ranges(df, mouvement_min=None)
    assert rng.mort == len(df) - 1 and rng.sens_mort == "haut"


def _avec_bougie(df, o, c, h, l):
    t = df.start.iloc[-1] + pd.Timedelta(days=1)
    ligne = pd.DataFrame([{"start": t, "end": t + pd.Timedelta(days=1), "open": o, "close": c, "high": h, "low": l}])
    return pd.concat([df, ligne], ignore_index=True)


def test_deviation_etend_le_range_seulement_au_retour_dans_le_range():
    # range 99,8 - 120,2 : -0,3 = 126,32 ; mèche à 128 mais clôture à 121 (zone de déviation)
    df = _avec_bougie(barres(BAISSE + HAUSSE + REPLI + [111, 113, 115, 117, 119]), 119, 121, 128, 118.8)
    (rng,) = mr.detecter_ranges(df, mouvement_min=None)
    assert rng.vivant and rng.haut == pytest.approx(120.2)        # toujours en déviation : pas d'extension
    assert rng.cotes["haut"].touches == 2
    df = _avec_bougie(df, 121, 119, 121.2, 118.8)                   # clôture revenue dans le range
    (rng,) = mr.detecter_ranges(df, mouvement_min=None)
    assert rng.vivant and rng.haut == pytest.approx(120.2)        # 128 pas encore validé par le Zig Zag
    df = _avec_bougie(df, 119, 117, 119.2, 116.8)                   # 2e bougie rouge : sommet validé
    (rng,) = mr.detecter_ranges(df, mouvement_min=None)
    assert rng.vivant and rng.haut == 128                           # étendu au point du Zig Zag


def _deux_touches_puis_deviation_a_la_3e():
    """Range 99,8 - 120,2 ; 2e touche en déviation à 128 (décalage), retour au milieu, puis 3e touche en
    déviation à 131 avec un sommet du Zig Zag et une clôture revenue dans le range."""
    df = _avec_bougie(barres(BAISSE + HAUSSE + REPLI + [111, 113, 115, 117, 119]), 119, 121, 128, 118.8)
    df = _avec_bougie(df, 121, 119, 121.2, 118.8)
    df = _avec_bougie(df, 119, 117, 119.2, 116.8)                   # sommet 128 validé : haut = 128
    for c0, c1 in [(117, 115), (115, 113), (113, 111), (111, 116), (116, 120), (120, 124), (124, 127)]:
        df = _avec_bougie(df, c0, c1, max(c0, c1) + 0.2, min(c0, c1) - 0.2)
    df = _avec_bougie(df, 127, 127.5, 131, 126.8)                    # 3e touche : mèche à 131 (déviation)
    df = _avec_bougie(df, 127.5, 125, 127.7, 124.8)                  # clôture revenue dans le range
    df = _avec_bougie(df, 125, 122, 125.2, 121.8)                    # sommet 131 validé par le Zig Zag
    return df


def test_le_range_ne_se_decale_qu_une_fois_par_la_2e_touche():
    (rng,) = mr.detecter_ranges(_deux_touches_puis_deviation_a_la_3e(), mouvement_min=None)
    haut = rng.cotes["haut"]
    assert haut.touches == 3 and haut.complet is not None
    assert rng.vivant and rng.haut == 128                           # 131 (3e touche) ne décale pas le range
    assert [e["prix"] for e in rng.evenements if e["type"] == "decalage"] == [128]


def test_une_simple_meche_en_deviation_n_etend_pas_le_range():
    # mèche à 124 en zone de déviation, mais pas de sommet du Zig Zag (la hausse continue juste après) :
    # le range ne bouge pas (cas de BTC en mars 2026)
    df = _avec_bougie(barres(BAISSE + HAUSSE + REPLI + [111, 113, 115, 117, 119]), 119, 119.5, 124, 118.8)
    df = _avec_bougie(df, 119.5, 121, 121.2, 119.3)
    df = _avec_bougie(df, 121, 122, 122.2, 120.8)
    df = _avec_bougie(df, 122, 119, 122.2, 118.8)                   # clôture dans le range
    (rng,) = mr.detecter_ranges(df, mouvement_min=None)
    assert rng.vivant and rng.haut == pytest.approx(120.2)


def test_cloture_au_dela_de_la_deviation_tue_le_range_sans_l_etendre():
    df = _avec_bougie(barres(BAISSE + HAUSSE + REPLI + [111, 113, 115, 117, 119]), 119, 121, 128, 118.8)
    df = _avec_bougie(df, 121, 127, 127.2, 120.8)                   # clôture 127 > -0,3 (126,32)
    (rng,) = mr.detecter_ranges(df, mouvement_min=None)
    assert rng.mort == len(df) - 1 and rng.sens_mort == "haut" and rng.haut == pytest.approx(120.2)


def test_une_tendance_tue_le_range_meme_si_le_haut_se_decale():
    # montée régulière après le range : chaque mèche décale le haut, mais la limite -0,3 ne suit pas
    df = barres(BAISSE + HAUSSE + REPLI + list(range(111, 135)))
    rng = mr.detecter_ranges(df, mouvement_min=None)[-1]
    assert rng.mort is not None and rng.sens_mort == "haut"


def test_2e_touche_au_prix_de_la_1re_ou_au_dela():
    # montée à 116,7 sans atteindre le haut (120,2) : pas de 2e touche, même avec une liquidité à 116
    df = barres(BAISSE + HAUSSE + REPLI + [111, 113, 115, 116.5] + [115, 113, 111, 109])
    seuil = mr.Seuil(liquidite=mr.Liquidite("4h", 116.0, df.start.iloc[0]))
    for s_ in (None, seuil):
        rng = mr.detecter_ranges(df, seuils=(lambda r, s_=s_: {"haut": s_}) if s_ else None, mouvement_min=None)[-1]
        assert rng.cotes["haut"].touches == 1
    # au même prix que la 1re : 2e touche
    df = _avec_bougie(barres(BAISSE + HAUSSE + REPLI + [111, 113, 115, 117, 119]), 119, 119.5, 120.2, 118.8)
    rng = mr.detecter_ranges(df, mouvement_min=None)[-1]
    assert rng.cotes["haut"].touches == 2


def test_seuil_zone_et_liquidite_avancent_la_3e_touche():
    # 2e touche au-dessus du haut puis retour au milieu ; montée à 116,7 : 3e touche seulement avec la liquidité
    df = barres(BAISSE + HAUSSE + REPLI + TOUCHE2 + RETOUR + [111, 113, 115, 116.5] + [115, 113, 111])
    sans = mr.detecter_ranges(df, mouvement_min=None)[-1]
    assert sans.cotes["haut"].touches == 2 and sans.cotes["haut"].alerte is not None
    seuil = mr.Seuil(liquidite=mr.Liquidite("4h", 116.0, df.start.iloc[0]))
    avec = mr.detecter_ranges(df, seuils=lambda r: {"haut": seuil}, mouvement_min=None)[-1]
    assert avec.cotes["haut"].touches == 3 and avec.cotes["haut"].complet is not None


def test_seuil_du_mauvais_cote_du_milieu_ignore():
    s = mr.Seuil(zone=mr.Zone("D", bas=105.0, haut=120.0, debut=pd.Timestamp("2026-01-01", tz="UTC")))
    assert s.prix("haut", 120.0, milieu=110.0) == 120.0
    assert s.prix("bas", 100.0, milieu=110.0) == 100.0


def test_zone_et_liquidite_seulement_dans_le_quart_du_range():
    # range 100 → 120, milieu 110 : quart du haut entre 115 et 120, quart du bas entre 100 et 105
    t = pd.Timestamp("2026-01-01", tz="UTC")
    assert mr.Seuil(zone=mr.Zone("D", 113.0, 120.0, t)).prix("haut", 120.0, 110.0) == 120.0   # dépasse 0,25
    assert mr.Seuil(zone=mr.Zone("D", 116.0, 120.0, t)).prix("haut", 120.0, 110.0) == 116.0
    assert mr.Seuil(zone=mr.Zone("D", 100.0, 107.0, t)).prix("bas", 100.0, 110.0) == 100.0    # cas ECHO
    assert mr.Seuil(zone=mr.Zone("D", 100.0, 104.0, t)).prix("bas", 100.0, 110.0) == 104.0
    # liquidité : dans le quart aussi depuis le 01/01/2027 (jusqu'au 0,5 du 21/12 au 31/12/2026)
    assert mr.Seuil(liquidite=mr.Liquidite("4h", 106.0, t)).prix("bas", 100.0, 110.0) == 100.0
    assert mr.Seuil(liquidite=mr.Liquidite("4h", 103.0, t)).prix("bas", 100.0, 110.0) == 103.0
    assert mr.Seuil(liquidite=mr.Liquidite("4h", 111.0, t)).prix("bas", 100.0, 110.0) == 100.0


# --- Zones d'offre / de demande et liquidité : cascade d'unités de temps ---------------------------

def source(series: dict):
    def barres_ut(ut, debut, fin):
        df = series.get(ut)
        if df is None:
            return pd.DataFrame(columns=["start", "end", "open", "high", "low", "close"])
        return df[(df.start >= debut) & (df.start < fin)].reset_index(drop=True)
    return barres_ut


def _bougies(lignes, freq="D", debut="2026-03-20"):
    """Bougies (open, high, low, close) consécutives."""
    start = pd.date_range(debut, periods=len(lignes), freq=freq, tz="UTC")
    pas = start[1] - start[0]
    o, h, l, c = zip(*lignes)
    return pd.DataFrame({"start": start, "end": start + pas, "open": o, "high": h, "low": l, "close": c})


def test_zone_de_demande_fvg_entre_la_bougie_1_et_la_3():
    # SMCI en D (mars 2026) : bougie 1 = 23/03 (plus bas 19,48, haut 22,14) ; bougie 3 = 25/03 (bas 22,57)
    # 22,57 > 22,14 : FVG. Zone = toute la bougie 1 : 19,48 - 22,14.
    jour = _bougies([(22.52, 23.09, 20.35, 20.53), (20.31, 22.14, 19.48, 21.58),
                     (21.30, 22.56, 20.99, 22.23), (22.63, 24.19, 22.57, 24.05)])
    z = mr.zone_offre_demande(source({"D": jour}), ["D", "4h"], "bas", jour.start[1], jour.end[1])
    assert z.ut == "D" and (z.bas, z.haut) == (19.48, 22.14)


def test_zone_sans_fvg_on_descend_d_unite_de_temps():
    # D : la bougie 3 redescend sous le haut de la bougie 1 (pas de FVG) ; en 1h, FVG après la bougie la plus basse
    jour = _bougies([(22.0, 22.5, 21.0, 21.2), (21.2, 22.1, 19.5, 21.8), (21.8, 22.6, 21.0, 22.3),
                     (22.3, 22.9, 21.9, 22.8)])
    t0, t1 = jour.start[1], jour.end[1]
    h1 = _bougies([(21.2, 21.3, 20.6, 20.7), (20.31, 21.29, 19.5, 21.29), (21.29, 21.5, 21.2, 21.45),
                   (21.45, 21.8, 21.4, 21.7), (21.7, 22.1, 21.6, 22.0)], freq="h", debut=t0.strftime("%Y-%m-%d"))
    z = mr.zone_offre_demande(source({"D": jour, "1h": h1}), ["D", "1h"], "bas", t0, t1)
    assert z.ut == "1h" and (z.bas, z.haut) == (19.5, 21.29)


def test_zone_d_offre_fvg():
    # bougie 1 = la plus haute (110 - 104) ; bougie 3 : haut 103 < 104 : FVG ; zone 104 - 110
    jour = _bougies([(100, 104, 99, 103), (103, 110, 104, 106), (106, 106.5, 102, 102.5), (102.5, 103, 98, 99)])
    z = mr.zone_offre_demande(source({"D": jour}), ["D"], "haut", jour.start[1], jour.end[1])
    assert (z.bas, z.haut) == (104, 110)


def test_pas_de_fvg_pas_de_zone():
    jour = _bougies([(100, 104, 99, 103), (103, 110, 104, 106), (106, 107, 103.5, 104), (104, 105, 103, 104.5)])
    assert mr.zone_offre_demande(source({"D": jour}), ["D"], "haut", jour.start[1], jour.end[1]) is None


def test_zone_en_w_tant_qu_elle_reste_sous_le_0_25():
    # 19/12/2026 (PHM W) : on part de la vue W ; FVG en W (bas de la semaine 3 au-dessus du haut de la semaine 1)
    sem = _bougies([(111.4, 115.1, 106.91, 113.3), (113.3, 120.96, 109.2, 120.9), (121.0, 127.3, 118.08, 124.5)],
                   freq="7D", debut="2026-10-12")
    jour = _bougies([(109.37, 109.74, 106.91, 109.1), (111.82, 113.73, 111.06, 112.7), (113.3, 115.1, 112.14, 113.3)],
                    debut="2026-10-14")
    src = source({"W": sem, "D": jour})
    t0, t1 = sem.start[0], sem.end[0]
    z = mr.zone_offre_demande(src, ["W", "D"], "bas", t0, t1, limite=116)
    assert z.ut == "W" and (z.bas, z.haut) == (106.91, 115.1)
    # le haut de la zone W (115,10) dépasse le 0,25 (115,05) : on descend en D, 106,91 - 109,74
    z = mr.zone_offre_demande(src, ["W", "D"], "bas", t0, t1, limite=115.05)
    assert z.ut == "D" and (z.bas, z.haut) == (106.91, 109.74)


def test_liquidite_premier_sommet_intermediaire():
    # 4h : sommet 120 puis creux, rebond à 117 (entre 0 et 0,25 du range 100-120 : >= 115), puis milieu
    h4 = barres([118, 119, 120, 118, 116, 114, 115.5, 117, 115, 113, 111, 109], freq="4h")
    t0, t1 = h4.start[2], h4.end[2]
    liq = mr.niveau_liquidite(source({"4h": h4}), ["4h"], "haut", t0, t1, h4.end.iloc[-1], milieu=110,
                              limite=115)
    assert liq.ut == "4h" and liq.prix == pytest.approx(117.2)


def test_liquidite_trop_basse_on_descend():
    # rebond à 112 seulement (< 0,25) en 4h : rien ; jambe droite en 1h : rien non plus
    h4 = barres([118, 119, 120, 118, 116, 113, 111, 112.5, 113.5, 112, 110, 109], freq="4h")
    t0, t1 = h4.start[2], h4.end[2]
    assert mr.niveau_liquidite(source({"4h": h4}), ["4h", "1h"], "haut", t0, t1, h4.end.iloc[-1],
                               milieu=110, limite=115) is None


# --- Premier range après un gros mouvement --------------------------------------------------------

OSCILLATIONS = [130, 133, 136, 133, 130, 133, 136, 133, 130, 133, 136, 133, 130, 133, 136, 133, 130]  # 6,4
GROSSE_BAISSE = [127, 124, 121, 118, 115, 112, 109, 106, 103, 100]      # 136,2 -> 99,8 : ≈ 5,7 fois
REACTION = [103, 106, 109, 112, 109, 106, 105]   # 99,8 -> 112,2 : +12,4 % (< 3 fois), puis retour au milieu
# (une réaction elle-même énorme serait un nouveau gros mouvement : le range partirait de son sommet)


def test_mouvement_en_plusieurs_vagues_mesure_depuis_l_extreme():
    # baisse en deux vagues avec un rebond au milieu : le mouvement part du plus haut avant la baisse
    df = barres(OSCILLATIONS + [127, 122, 117, 120, 123, 118, 113, 108, 103, 100, 103, 106])
    h, l, c = (df[k].to_numpy(float) for k in ("high", "low", "close"))
    piv = zigzag(h, l, c)
    k = max(i for i, p in enumerate(piv) if p.type == "bas")
    mv = mr.mouvement_vers(piv, k, h, l)
    assert mv.prix_debut == pytest.approx(136.2) and mv.prix_fin == pytest.approx(99.8)
    assert mv.fois >= 3 and mv.pourcent < -25


def test_premier_range_apres_un_gros_mouvement():
    df = barres(OSCILLATIONS + GROSSE_BAISSE + REACTION)
    (rng,) = mr.detecter_ranges(df)
    assert rng.mouvement.prix_debut == pytest.approx(136.2)
    assert rng.a.prix == pytest.approx(rng.mouvement.prix_fin)          # le range part de la fin du mouvement
    assert rng.a.type == "bas" and rng.b.prix == pytest.approx(112.2)    # jusqu'au haut de la réaction
    # sans gros mouvement, les oscillations ne forment aucun range
    assert mr.detecter_ranges(barres(OSCILLATIONS + OSCILLATIONS)) == []


def test_range_de_depart_d_au_moins_10_pourcent():
    petite = [102, 104, 106, 108, 105, 103, 102]                        # 99,8 -> 108,2 : +8,4 %
    df = barres(OSCILLATIONS + GROSSE_BAISSE + petite)
    assert mr.detecter_ranges(df) == []
    assert len(mr.detecter_ranges(df, range_min=None)) == 1             # sans la condition, il existait
    # la réaction repart plus haut (113,2 : +13,4 %) puis revient au milieu : le range est validé
    df = barres(OSCILLATIONS + GROSSE_BAISSE + petite + [105, 108, 111, 113, 110, 107, 106])
    (rng,) = mr.detecter_ranges(df)
    assert (rng.bas0, rng.haut0) == (pytest.approx(99.8), pytest.approx(113.2))


def test_un_seul_range_par_gros_mouvement():
    # après la mort du premier range, il faut un nouveau gros mouvement
    df = barres(OSCILLATIONS + GROSSE_BAISSE + REACTION + [108, 112, 116, 120, 118, 116, 118, 120, 118, 116])
    ranges = mr.detecter_ranges(df)
    assert ranges[0].mort is not None and ranges[0].sens_mort == "haut"
    assert all(r.mouvement is not None and r.mouvement.fois >= mr.MOUVEMENT_MIN for r in ranges)


def test_zone_et_liquidite_recalculees_sur_le_nouveau_haut():
    df = barres(BAISSE + HAUSSE + REPLI + TOUCHE2 + RETOUR)
    appels = []
    nouveau = mr.Seuil(liquidite=mr.Liquidite("1h", 119.0, df.start.iloc[0]))

    def recalcul(cote, barre_extreme, barre_milieu, haut, bas):
        appels.append((cote, barre_extreme, barre_milieu, haut, bas))
        return nouveau

    rng = mr.detecter_ranges(df, seuils=lambda r: {"haut": mr.Seuil(), "bas": mr.Seuil()},
                             mouvement_min=None, recalcul=recalcul)[-1]
    # point le plus haut de la 2e touche (30/12/2026) : 2 bougies à 121,2, la 1re compte (le Zig Zag prend la dernière)
    i_haut = len(BAISSE + HAUSSE + REPLI + TOUCHE2) - 1
    assert appels == [("haut", i_haut, len(df) - 1, pytest.approx(121.2), pytest.approx(99.8))]
    assert rng.cotes["haut"].seuil is nouveau                      # en haut du range décalé
    assert rng.cotes["bas"].seuil.liquidite is None                # le bas n'a pas bougé


def test_zone_et_liquidite_de_la_2e_touche_meme_sans_decalage():
    # règle du 19/12/2026 (ARES 3D) : la 3e touche vise la zone et la liquidité de la 2e touche, pas de la 1re
    touche2 = [111, 113, 115, 117, 119, 120]                      # 2e touche au même prix que le haut (120,2)
    df = barres(BAISSE + HAUSSE + REPLI + touche2 + RETOUR)
    appels = []
    nouveau = mr.Seuil(liquidite=mr.Liquidite("1h", 119.0, df.start.iloc[0]))

    def recalcul(cote, barre_extreme, barre_milieu, haut, bas):
        appels.append((cote, barre_extreme, barre_milieu, haut, bas))
        return nouveau

    rng = mr.detecter_ranges(df, seuils=lambda r: {"haut": mr.Seuil(), "bas": mr.Seuil()},
                             mouvement_min=None, recalcul=recalcul)[-1]
    i_touche2 = len(BAISSE + HAUSSE + REPLI + touche2) - 1
    assert rng.cotes["haut"].touches == 2 and rng.haut == pytest.approx(120.2)   # pas de décalage
    assert appels == [("haut", i_touche2, len(df) - 1, pytest.approx(120.2), pytest.approx(99.8))]
    assert rng.cotes["haut"].seuil is nouveau
    assert rng.cotes["bas"].seuil.liquidite is None                # le bas n'a qu'une touche


def test_dans_une_tendance_il_faut_un_nouveau_gros_mouvement():
    # baisse puis hausse énorme -> 1er range -> poussée qui le tue -> nouveau sommet et nouveau range :
    # le 2e ne compte pas, car depuis la mort du 1er la poussée n'est pas un gros mouvement
    rallye = list(range(103, 149, 3)) + [150]                           # 99,8 -> 150,2
    repli = [147, 144, 141, 138, 135, 138, 141, 143]                   # 150,2 -> 134,8 : 11,4 %, milieu
    poussee = [146, 149, 152, 156, 159, 162, 165, 168]                 # tue le range, sommet 168,2
    repli2 = [165, 162, 159, 156, 153, 151, 154, 157, 160, 161]        # 168,2 -> 150,8 : 11,5 %, milieu
    df = barres(OSCILLATIONS + GROSSE_BAISSE + rallye + repli + poussee + repli2)
    ranges = mr.detecter_ranges(df)
    assert len(ranges) == 1 and ranges[0].mort is not None and ranges[0].haut0 == pytest.approx(150.2)


def test_la_3e_touche_complete_le_modele_de_ce_cote_et_le_range_continue():
    base = BAISSE + HAUSSE + REPLI + TOUCHE2 + RETOUR
    touche3 = [113, 117, 121, 122, 118, 114, 110]                      # 3e touche en haut, retour au milieu
    df = barres(base + touche3 + [113, 117, 121, 118, 114, 110])       # le prix revient en haut une 4e fois
    rng = mr.detecter_ranges(df, mouvement_min=None)[0]
    assert rng.cotes["haut"].touches == 3 and rng.cotes["haut"].alerte is not None
    assert rng.cotes["haut"].complet == len(base) + 2                  # bougie de la 3e touche
    assert rng.mort is None                                            # le range vit encore pour le bas
    assert rng.cotes["bas"].touches == 1


def test_le_range_s_arrete_quand_les_deux_cotes_sont_complets():
    base = BAISSE + HAUSSE + REPLI + TOUCHE2 + RETOUR + [113, 117, 121, 122, 118, 114, 110]   # haut complet
    bas = [106, 102, 100, 104, 108, 111, 107, 103, 100]                # 2e touche en bas, milieu, 3e touche
    df = barres(base + bas + [104, 108])
    rng = mr.detecter_ranges(df, mouvement_min=None)[0]
    assert rng.cotes["haut"].complet is not None and rng.cotes["bas"].touches == 3
    assert rng.cotes["bas"].alerte == len(base) + 5                    # retour au milieu après la 2e touche
    assert rng.mort == len(base + bas) - 1 and rng.sens_mort == "modèles complets"


def test_couleur_des_bougies_rendement_arrondi():
    from zigzag import couleur_bougie
    assert couleur_bougie(100.0, 100.0) == 1            # 0,00 % : verte
    assert couleur_bougie(100.0, 99.996) == 1           # -0,004 % arrondi à -0,00 % : verte
    assert couleur_bougie(100.0, 99.994) == -1          # -0,006 % arrondi à -0,01 % : rouge
    assert couleur_bougie(100.0, 100.5) == 1 and couleur_bougie(100.0, 99.0) == -1
    assert couleur_bougie(float("nan"), 100.0) == -1    # première bougie : rouge, comme dans Pine


def test_range_de_la_derniere_jambe_du_gros_mouvement():
    # baisse 136,2 -> 99,8 ; la jambe forme le range (136,2 - 99,8), validé au retour au milieu (118)
    df = barres(OSCILLATIONS + GROSSE_BAISSE + [103, 106, 109, 112, 115, 118, 117, 116, 113, 110, 108])
    (rng,) = mr.detecter_ranges(df, type_range="jambe")
    assert (rng.haut0, rng.bas0) == (pytest.approx(136.2), pytest.approx(99.8)) and rng.type_range == "jambe"
    assert rng.mouvement.prix_fin == pytest.approx(99.8)
    # le range « après » le mouvement est différent : 99,8 -> sommet de la réaction (118,2), validé à 109
    (apres,) = mr.detecter_ranges(df)
    assert apres.bas0 == pytest.approx(99.8) and apres.haut0 == pytest.approx(118.2)


# --- Un range par jambe du Zig Zag (ranges dans des ranges) ----------------------------------------

def test_un_range_par_jambe_et_ranges_imbriques():
    df = barres(BAISSE + HAUSSE + REPLI + TOUCHE2 + RETOUR)
    ranges = mr.ranges_par_jambe(df)
    par_points = {(round(r.haut0, 1), round(r.bas0, 1)): r for r in ranges}
    grand = par_points[(120.2, 99.8)]                                  # la hausse 99,8 -> 120,2
    assert grand.vivant and grand.cotes["haut"].touches == 2 and grand.cotes["haut"].alerte is not None
    assert (120.2, 108.8) in par_points                                # le repli forme un range dans le range
    petit = par_points[(105.2, 99.8)]                                  # 5,4 % : suivi, mais tué par la hausse
    assert petit.mort is not None and petit.sens_mort == "haut"


def test_jambe_sous_5_pourcent_ignoree_et_10_pourcent_avec_extension():
    df = barres(BAISSE + HAUSSE + REPLI)
    assert all(r.haut0 / r.bas0 - 1 >= mr.JAMBE_MIN for r in mr.ranges_par_jambe(df))
    rng = [r for r in mr.ranges_par_jambe(barres(BAISSE + HAUSSE + REPLI + TOUCHE2 + RETOUR))
           if r.haut0 == pytest.approx(120.2) and r.bas0 == pytest.approx(108.8)][0]
    assert rng.haut0 / rng.bas0 - 1 == pytest.approx(0.1048, abs=1e-3)
    assert rng.taille >= rng.haut0 / rng.bas0 - 1                       # l'extension peut l'agrandir


def test_chaque_range_meurt_seul():
    df = barres(BAISSE + HAUSSE + REPLI + TOUCHE2 + RETOUR + SORTIE)
    ranges = {(round(r.haut0, 1), round(r.bas0, 1)): r for r in mr.ranges_par_jambe(df)}
    assert ranges[(120.2, 99.8)].mort is not None                      # clôture au-delà de son -0,3
    assert ranges[(120.2, 108.8)].mort is not None                     # et de celui du range intérieur


def test_creux_apres_une_forte_baisse_et_jambe_nette():
    from zigzag import Pivot
    P = lambda b, prix, ty: Pivot(b, prix, ty, b + 2)                                   # noqa: E731
    # sommets et creux de plus en plus bas : 100 -> 80 -> 90 -> 70 -> 78 -> 55 (−45 %), puis sommet 75
    piv = [P(0, 100, "haut"), P(5, 80, "bas"), P(10, 90, "haut"), P(15, 70, "bas"), P(20, 78, "haut"),
           P(25, 55, "bas"), P(30, 75, "haut"), P(35, 62, "bas")]
    c = np.full(40, 60.0)
    trouves = mr.creux_apres_forte_baisse(piv, c)
    assert sorted(trouves) == [15, 25]                                                  # 100 -> 70 : −30 %
    h0, bas, sommet, baisse = trouves[25]
    assert h0.prix == 100 and sommet.barre == 30 and baisse == pytest.approx(0.45)
    assert mr.creux_apres_forte_baisse(piv, c, baisse_min=0.5) == {}                    # baisse trop faible
    assert mr.creux_apres_forte_baisse(piv, c, bos=True) == {}                          # pas de clôture > 78
    # depuis le 09/12/2026 : une baisse de 22 % compte (seuil 20 %, au lieu de 30 %)
    piv22 = [P(0, 100, "haut"), P(5, 85, "bas"), P(10, 92, "haut"), P(15, 78, "bas"), P(20, 88, "haut")]
    assert mr.BAISSE_FORTE == 0.20 and list(mr.creux_apres_forte_baisse(piv22, np.full(25, 80.0))) == [15]
    assert mr.creux_apres_forte_baisse(piv22, np.full(25, 80.0), baisse_min=0.30) == {}
    c[28] = 79
    assert list(mr.creux_apres_forte_baisse(piv, c, bos=True)) == [25]                  # BOS pendant la jambe


def test_bos_premier_passage_en_haut_au_dessus_du_sommet_d_avant_le_bas():
    from zigzag import Pivot
    P = lambda b, prix, ty: Pivot(b, prix, ty, b + 2)                                   # noqa: E731
    # baisse 100 -> 60 -> 80 (sommet d'avant le bas) -> 40 (bas du range), puis montée jusqu'à 85
    piv = [P(0, 100, "haut"), P(5, 60, "bas"), P(8, 80, "haut"), P(10, 40, "bas"), P(15, 85, "haut")]
    high = np.array([100, 90, 80, 70, 65, 62, 70, 75, 80, 60, 45, 50, 63, 82, 84, 85, 70, 60, 55, 50.0])
    low = high - 5
    low[10] = 40.0
    apres = mr.RangeTCT(a=piv[3], b=piv[4], milieu_atteint=17, validation=17, croisement_a=12, haut0=85, bas0=40,
                        cotes={"bas": mr.Cote(touches=2, barres_touches=[10, 18])})       # 2e touche en bas : 18
    assert mr.bos_du_range(apres, piv, high, low, "bas") == 13          # 1re bougie au-dessus de 80
    # range d'avant le BOS : dernière jambe de la baisse (80 -> 40), validé par le même passage en haut
    jambe = mr.RangeTCT(a=piv[2], b=piv[3], milieu_atteint=12, validation=12, croisement_a=9, haut0=80, bas0=40,
                        cotes={"bas": mr.Cote(touches=2, barres_touches=[10, 18])})
    assert mr.bos_du_range(jambe, piv, high, low, "bas") == 13
    # le premier point en haut reste sous 80 : le BOS vient plus tard, quand le prix passe 80 (bougie 19)
    plus_tard = np.minimum(high, 78.0)
    plus_tard[19] = 90.0
    piv_78 = piv[:4] + [P(15, 78, "haut")]
    assert mr.bos_du_range(apres, piv_78, plus_tard, np.minimum(low, 73.0), "bas") == 19
    # le prix ne repasse jamais 80 (cas de KEYS et GOOG en novembre 2026) : pas de BOS
    assert mr.bos_du_range(apres, piv_78, np.minimum(high, 78.0), np.minimum(low, 73.0), "bas") is None


def test_regle_des_2_bougies_retour_au_0_5(monkeypatch):
    # essai du 20/12/2026 : le retour au 0,5 doit être tracé par le Zig Zag (point de la 2e touche validé)
    base = BAISSE + HAUSSE + REPLI + TOUCHE2                       # 2e touche en haut à la dernière bougie
    un_seul = base + [109, 112, 115]                               # une seule bougie rouge jusqu'au 0,5
    rng = mr.detecter_ranges(barres(un_seul), mouvement_min=None)[0]
    assert rng.cotes["haut"].alerte == len(base)                   # règle actuelle : la mèche suffit
    monkeypatch.setattr(mr, "DEUX_BOUGIES_TOUCHE3", True)          # règle de la 3e touche seule : rien ne change
    assert mr.detecter_ranges(barres(un_seul), mouvement_min=None)[0].cotes["haut"].alerte == len(base)
    for touche3 in (False, True):                                  # retour seul, puis les deux
        monkeypatch.setattr(mr, "DEUX_BOUGIES_RETOUR", True)
        monkeypatch.setattr(mr, "DEUX_BOUGIES_TOUCHE3", touche3)
        rng = mr.detecter_ranges(barres(un_seul), mouvement_min=None)[0]
        assert rng.cotes["haut"].touches == 2 and rng.cotes["haut"].alerte is None
        rng = mr.detecter_ranges(barres(base + RETOUR), mouvement_min=None)[0]
        assert rng.cotes["haut"].alerte == len(base + RETOUR) - 1  # 2 bougies rouges : le sommet est validé


def test_regle_des_2_bougies_3e_touche(monkeypatch):
    base = BAISSE + HAUSSE + REPLI + TOUCHE2 + RETOUR              # alerte en haut à la dernière bougie
    d_un_coup = base + [121.5, 118, 114]                           # une seule bougie verte jusqu'au haut
    deux = base + [113, 117, 121, 122, 118, 114, 110]              # 2 bougies vertes : le creux est validé
    assert mr.detecter_ranges(barres(d_un_coup), mouvement_min=None)[0].cotes["haut"].complet == len(base)
    monkeypatch.setattr(mr, "DEUX_BOUGIES_RETOUR", True)           # règle du retour seule : la 3e touche compte
    haut = mr.detecter_ranges(barres(d_un_coup), mouvement_min=None)[0].cotes["haut"]
    assert haut.alerte == len(base) - 1 and haut.complet == len(base)
    for retour in (False, True):                                   # 3e touche seule, puis les deux
        monkeypatch.setattr(mr, "DEUX_BOUGIES_RETOUR", retour)
        monkeypatch.setattr(mr, "DEUX_BOUGIES_TOUCHE3", True)
        haut = mr.detecter_ranges(barres(d_un_coup), mouvement_min=None)[0].cotes["haut"]
        assert haut.alerte == len(base) - 1 and haut.touches == 2 and haut.complet is None
        haut = mr.detecter_ranges(barres(deux), mouvement_min=None)[0].cotes["haut"]
        assert haut.touches == 3 and haut.complet == len(base) + 2  # même bougie que la règle actuelle


def test_regle_des_2_bougies_par_fil():
    # backtest (21/12/2026) : chaque fil essaie sa règle, sans toucher à celle du module
    import threading
    vu = {}

    def essai(nom, retour, touche3):
        mr.regle_par_fil(retour, touche3)
        vu[nom] = mr.regle_deux_bougies()
        mr.regle_par_fil()
        vu[nom + " après"] = mr.regle_deux_bougies()

    fils = [threading.Thread(target=essai, args=a) for a in (("retour", True, False), ("touche3", False, True))]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    assert vu == {"retour": (True, False), "touche3": (False, True),
                  "retour après": (False, False), "touche3 après": (False, False)}
    assert mr.regle_deux_bougies() == (False, False)


def test_liquidite_de_la_3e_touche_jusqu_au_0_25():
    # 01/01/2027 : range 100 → 200 ; accumulation, liquidité à 140 (0,4 au-dessus du bas), zone à 140
    liq = mr.Seuil(liquidite=mr.Liquidite("D", prix=140.0, debut=pd.Timestamp("2026-01-01")))
    zone = mr.Seuil(zone=mr.Zone("D", bas=130.0, haut=140.0, debut=pd.Timestamp("2026-01-01")))
    assert mr.niveau_cote(200, 100, "bas", 0.25) == 125 and mr.niveau_cote(200, 100, "haut", 0.25) == 175
    assert mr.limite_liquidite() == 0.25
    assert mr.LIMITE_BOS == 0.5                                    # le BOS, lui, va jusqu'au 0,5
    assert liq.prix("bas", 100.0, 150.0) == 100.0                  # au-delà du 0,25 : pas visée
    assert zone.prix("bas", 100.0, 150.0) == 100.0                 # la zone reste dans le quart
    haut = mr.Seuil(liquidite=mr.Liquidite("D", prix=155.0, debut=pd.Timestamp("2026-01-01")))
    assert haut.prix("haut", 200.0, 150.0) == 200.0                # distribution : 0,45 sous le haut
    pres = mr.Seuil(liquidite=mr.Liquidite("D", prix=120.0, debut=pd.Timestamp("2026-01-01")))
    assert pres.prix("bas", 100.0, 150.0) == 120.0
    try:
        mr.regle_par_fil(liquidite=0.5)                            # règle du 21/12 au 31/12/2026 (backtest)
        assert liq.prix("bas", 100.0, 150.0) == 140.0 and haut.prix("haut", 200.0, 150.0) == 155.0
    finally:
        mr.regle_par_fil()
    assert mr.limite_liquidite() == 0.25


def _vues(prix, debut="2026-01-02"):
    """Bougies D (actions) à partir de (open, high, low, close), leurs vues 2D, 3D, 5D, et barres(ut, debut, fin)."""
    import methode_simple as ms
    st = pd.bdate_range(debut, periods=len(prix), tz="America/New_York") + pd.Timedelta(hours=9.5)
    o, h, l, c = zip(*prix)
    d = pd.DataFrame({"start": st.tz_convert("UTC"), "end": (st + pd.Timedelta(hours=6.5)).tz_convert("UTC"),
                      "open": o, "high": h, "low": l, "close": c})
    series = {"D": d, **{f"{n}D": ms.bougies_n_jours(d, n, False) for n in (2, 3, 5)}}

    def source(ut, debut, fin):
        if ut not in series:
            return None
        x = series[ut]
        return x[(x["start"] >= debut) & (x["start"] < fin)].reset_index(drop=True)
    return series, source


# KEYS du 18/11 au 08/12/2026 ; 5 séances avant : les bougies 2D et 3D tombent comme sur le graphique
KEYS = [(300, 301, 299, 300)] * 5 + [
    (289.67, 290.06, 281.74, 286.30), (293.34, 298.96, 281.07, 281.42), (281.86, 285.55, 260.41, 261.51),
    (284.06, 293.36, 284.06, 289.63), (280.59, 283.48, 268.92, 272.22), (259.00, 269.75, 255.24, 267.69),
    (275.00, 279.06, 272.23, 278.74), (285.00, 290.54, 282.04, 287.30), (293.22, 300.73, 289.99, 300.29),
    (296.00, 301.47, 295.87, 298.87), (305.00, 310.67, 302.91, 303.03), (294.39, 296.74, 287.14, 291.74),
    (281.55, 291.09, 279.58, 290.51), (290.81, 295.43, 287.81, 295.17)]


def test_zone_cherchee_depuis_la_vue_du_range():
    # KEYS 3D (29/12/2026) : pas de FVG en 3D, FVG en 2D (bougie des 25 et 27/11) ; avant : la bougie D du 25/11
    series, source = _vues(KEYS)
    vue = series["3D"]
    (j,) = np.flatnonzero(vue["low"] == 255.24)
    args = ("bas", vue["start"][j], vue["end"][j])
    z = mr.zone_offre_demande(source, mr.CASCADES["3D"], *args, limite=287.19)
    assert (z.ut, z.bas, z.haut) == ("D", 255.24, 269.75)
    z = mr.zone_offre_demande(source, mr.CASCADES_VUE["3D"], *args, limite=287.19)
    assert (z.ut, z.bas, z.haut) == ("2D", 255.24, 279.06)
    # zone 2D au-dessus du 0,25 du range : on descend en D
    z = mr.zone_offre_demande(source, mr.CASCADES_VUE["3D"], *args, limite=275.0)
    assert (z.ut, z.haut) == ("D", 269.75)
    assert mr.CASCADES_VUE["5D"][:4] == ["5D", "3D", "2D", "D"] and mr.CASCADES_VUE["W"][:3] == ["W", "5D", "3D"]
    assert mr.CASCADES_VUE["D"] == mr.CASCADES["D"]


def test_bougie_2d_qui_commence_avant_la_vue_du_dessus():
    # le plus bas est le 1er jour de la 2e bougie 3D ; la bougie 2D qui le contient a commencé la veille
    series, source = _vues([(110, 111, 109, 110)] * 3 + [(100, 101, 90, 100), (104, 105, 103, 104)]
                           + [(112, 113, 111, 112)] * 4)
    vue, deux, d = series["3D"].iloc[1], series["2D"], series["D"]
    assert vue["low"] == 90 and vue["start"] == d["start"][3] and deux["start"][1] == d["start"][2]
    assert mr._bougie_du_point(source, deux, vue["start"], vue["end"], "bas") == 1


def test_zone_et_liquidite_au_point_le_plus_haut_de_la_2e_touche(monkeypatch):
    # 2e touche à 121,2 : point du Zig Zag, le range se décale ; puis 122,7 sans Zig Zag avant le retour au 0,5
    suite = [119, 117, 115, 118, 121.5, 122.5, 109]
    df = barres(BAISSE + HAUSSE + REPLI + TOUCHE2 + suite)
    i_zigzag, i_plus_haut = len(BAISSE + HAUSSE + REPLI + TOUCHE2), len(df) - 1
    assert df["high"].iloc[-2:].max() == pytest.approx(122.7)

    def bougies(plus_bas):
        appels = []

        def recalcul(cote, barre_extreme, barre_milieu, haut, bas):
            appels.append((cote, barre_extreme, round(haut, 2)))
            return mr.Seuil()
        monkeypatch.setattr(mr, "PLUS_BAS_2E_TOUCHE", plus_bas)
        rng = mr.detecter_ranges(df, seuils=lambda r: {"haut": mr.Seuil(), "bas": mr.Seuil()}, mouvement_min=None,
                                 recalcul=recalcul)[0]
        assert rng.cotes["haut"].alerte == len(df) - 1
        return appels
    assert bougies(False) == [("haut", i_zigzag, 121.2)]
    ((cote, barre, haut),) = bougies(True)
    assert cote == "haut" and haut == 121.2                       # le haut du range ne bouge pas
    assert barre in (i_plus_haut - 1, i_plus_haut) and df["high"][barre] == pytest.approx(122.7)


def test_regles_de_zone_activees_dans_le_scanner():
    # 30/12/2026 : point le plus bas de la 2e touche et zone depuis la vue du range ; pas la liquidité depuis la vue
    assert mr.regle_des_niveaux() == (True, True, False)


def test_liquidite_premier_creux_apres_le_plus_bas_keys():
    # KEYS 3D : 1er creux du Zig Zag D entre le 25/11 (255,24) et le retour au 0,5 (16/12) : 279,58 le 07/12
    suite = [(291.82, 300.87, 291.82, 300.67), (295.95, 301.70, 286.73, 287.78), (288.50, 296.66, 285.19, 295.84),
             (295.84, 308.00, 295.72, 303.38), (306.28, 309.50, 302.06, 302.61), (313.00, 317.25, 306.18, 314.82)]
    series, source = _vues(KEYS + suite)
    vue, d = series["3D"], series["D"]
    (j,) = np.flatnonzero(vue["low"] == 255.24)
    liq = mr.niveau_liquidite(source, mr.CASCADES["3D"], "bas", vue["start"][j], vue["end"][j], d["end"].iloc[-1],
                              316.45, 316.45)
    assert (liq.ut, liq.prix) == ("D", 279.58)


def test_bougie_presque_plate():
    """JBL, 1h, 30/11/2026 : 246,82 → 245,535 → 245,52 (− 0,006 %) → 244,335. Deux bougies rouges de suite, sauf si la
    bougie presque plate ne compte pas (essai du 30/12/2026)."""
    import zigzag as zz
    h = [247.904, 246.38, 247.09, 247.11, 246.11, 246.2, 246.44, 252.86, 254.55]
    b = [239.92, 243.435, 244.298, 245.15, 244.91, 244.31, 244.32, 248.47, 249.86]
    c = [243.76, 245.05, 246.82, 245.535, 245.52, 244.335, 245.88, 250.055, 254.17]
    assert (244.31, "bas") in [(p.prix, p.type) for p in zz.zigzag(h, b, c)]
    assert 244.31 not in [p.prix for p in zz.zigzag(h, b, c, plat=0.02)]
    assert mr._plat("bas") == {}
    mr.regle_par_fil(bougie_plate=0.02)
    try:
        assert mr._plat("bas") == {"plat": 0.02, "couleur_plat": 1} and mr._plat("haut")["couleur_plat"] == -1
    finally:
        mr.regle_par_fil()
