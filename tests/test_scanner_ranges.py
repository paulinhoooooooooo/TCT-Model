"""Scanner des ranges : barres (séance de New York, semaines), alertes, mémoire des envois, rapport."""

import numpy as np
import pandas as pd
import pytest

import modeles_range as mr
import scanner_ranges as sr


def minutes_ny(jour: str, debut: str, fin: str, pas: int = 30) -> pd.DataFrame:
    t = pd.date_range(f"{jour} {debut}", f"{jour} {fin}", freq=f"{pas}min", tz=sr.NY, inclusive="left")
    c = np.arange(len(t), dtype=float) + 100
    return pd.DataFrame({"t": t.tz_convert("UTC"), "open": c, "high": c + 0.5, "low": c - 0.5, "close": c + 0.2})


def test_4h_actions_ancrees_sur_l_ouverture():
    df = sr.seance_actions(minutes_ny("2026-11-05", "04:00", "20:00"))   # pré et post-séance retirés
    h4 = sr.agreger(df, 240, actions=True)
    loc = h4["start"].dt.tz_convert(sr.NY)
    assert list(loc.dt.strftime("%H:%M")) == ["09:30", "13:30"]
    assert list(h4["end"].dt.tz_convert(sr.NY).dt.strftime("%H:%M")) == ["13:30", "16:00"]
    assert h4["open"].iloc[0] == df["open"].iloc[0] and h4["close"].iloc[-1] == df["close"].iloc[-1]
    assert h4["high"].iloc[0] == df["high"].iloc[:8].max()


def test_1h_actions_9h30_10h30():
    df = sr.seance_actions(minutes_ny("2026-11-05", "09:30", "16:00", pas=5))
    h1 = sr.agreger(df, 60, actions=True)
    assert len(h1) == 7 and h1["start"].dt.tz_convert(sr.NY).dt.strftime("%H:%M").iloc[1] == "10:30"


def test_45_min_actions_9h30_10h15_et_crypto_0h45():
    # BOS (19/12/2026) : bougies 45 min comme TradingView, depuis 9 h 30 ; la dernière s'arrête à 16 h
    df = sr.seance_actions(minutes_ny("2026-11-05", "09:30", "16:00", pas=5))
    m45 = sr.agreger(df, sr.MINUTES["45m"], actions=True)
    assert list(m45["start"].dt.tz_convert(sr.NY).dt.strftime("%H:%M")) == [
        "09:30", "10:15", "11:00", "11:45", "12:30", "13:15", "14:00", "14:45", "15:30"]
    assert m45["end"].dt.tz_convert(sr.NY).dt.strftime("%H:%M").iloc[-1] == "16:00"
    assert m45["high"].iloc[0] == df["high"].iloc[:9].max()
    t = pd.date_range("2026-11-05", periods=96, freq="15min", tz="UTC")
    c = pd.DataFrame({"t": t, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5})
    m45c = sr.agreger(c, 45, actions=False)
    assert len(m45c) == 32 and m45c["start"].dt.strftime("%H:%M").tolist()[:3] == ["00:00", "00:45", "01:30"]


def test_4h_crypto_en_utc():
    t = pd.date_range("2026-11-05", periods=48, freq="30min", tz="UTC")
    df = pd.DataFrame({"t": t, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5})
    h4 = sr.agreger(df, 240, actions=False)
    assert len(h4) == 6 and h4["start"].dt.hour.tolist() == [0, 4, 8, 12, 16, 20]


def test_semaines_terminees_seulement():
    jours = pd.bdate_range("2026-10-26", "2026-11-04")             # lundi 26/10 -> mercredi 4/11
    rows = [{"t": pd.Timestamp(d, tz=sr.NY).tz_convert("UTC").isoformat(), "o": 1, "h": 2, "l": 0.5, "c": 1.5}
            for d in jours]
    jour = sr.journalier_actions(rows)
    sem = sr.hebdomadaire(jour, actions=True)
    assert len(sem) == 2
    maintenant = pd.Timestamp("2026-11-05 02:00", tz="UTC")
    assert len(sr.terminees(sem, maintenant)) == 1                   # la semaine en cours est exclue
    assert sr.terminees(sem, maintenant)["end"].iloc[0] == pd.Timestamp("2026-10-30 16:00", tz=sr.NY)


def ligne(actif="JNJ", ut="D", alerte=None, vivant=True, touches=2, arme=True, sens="haut"):
    base = {"actif": actif, "classe": "action", "ut": ut, "debut_impulsion": "2026-06-22", "prix_debut": 226.4,
            "fin_impulsion": "2026-07-07", "prix_fin": 268.1, "valide_le": "2026-07-15", "haut": 282.0,
            "milieu": 254.2, "bas": 226.4, "ext_haut": 298.7, "ext_bas": 209.7, "vivant": vivant, "mort_le": "",
            "sens_mort": "", "cours": 276.2, "position": 0.1, "derniere_bougie": "2026-11-06",
            "mouvement_debut": "2026-03-02", "mouvement_prix_debut": 683.27, "mouvement_fin": "2026-05-06",
            "mouvement_prix_fin": 494.0, "mouvement_pct": -27.7, "mouvement_fois": 4.9,
            "haut_date": "30/10/26", "bas_date": "22/06/26", "type_range": "apres", "taille": 0.25}
    for cote in mr.COTES:
        a = alerte if cote == sens else None
        base.update({f"{cote}_touches": touches if cote == sens else 1, f"{cote}_retour_milieu": arme,
                     f"{cote}_alerte_le": a.strftime("%Y-%m-%d") if a is not None else "", f"{cote}_alerte_ts": a,
                     f"{cote}_zone_bas": 265.9, f"{cote}_zone_haut": 268.1, f"{cote}_zone_ut": "D",
                     f"{cote}_liquidite": np.nan, f"{cote}_liquidite_ut": ""})
    return base


MAINTENANT = pd.Timestamp("2026-11-08 01:30", tz="UTC")


def test_alertes_recentes_et_ranges_vivants_seulement():
    recente = ligne(alerte=MAINTENANT - pd.Timedelta(days=2), sens="bas")
    ancienne = ligne(actif="AAPL", alerte=MAINTENANT - pd.Timedelta(days=20), sens="bas")
    morte = ligne(actif="MSFT", alerte=MAINTENANT - pd.Timedelta(days=1), vivant=False, sens="bas")
    sans = ligne(actif="NVDA")
    distribution_action = ligne(actif="KO", alerte=MAINTENANT - pd.Timedelta(days=1))      # écartée
    distribution_crypto = dict(ligne(actif="BTC/USDT", alerte=MAINTENANT - pd.Timedelta(days=1)), classe="crypto")
    out = sr.alertes([recente, ancienne, morte, sans, distribution_action, distribution_crypto], MAINTENANT)
    assert [a["actif"] for a in out] == ["BTC/USDT", "JNJ"]
    assert out[1]["modele"] == "accumulation" and out[1]["id"] == "JNJ|D|bas|2026-06-22|2026-07-07|apres"
    assert out[0]["modele"] == "distribution"


def test_une_alerte_n_est_envoyee_qu_une_fois():
    a = sr.alertes([ligne(alerte=MAINTENANT - pd.Timedelta(days=1), sens="bas")], MAINTENANT)
    assert len(a) == 1 and sr.nouvelles_alertes(a, {}) == a
    etat = sr.etat_suivant({}, a, MAINTENANT)
    assert sr.nouvelles_alertes(a, etat) == []
    # au bout de 90 jours la mémoire est purgée
    plus_tard = sr.etat_suivant(etat, [], MAINTENANT + pd.Timedelta(days=sr.GARDE_ALERTES + 1))
    assert plus_tard["alertes_envoyees"] == {}


def test_rapport_et_notification():
    al = ligne(alerte=MAINTENANT - pd.Timedelta(days=1), sens="bas")
    attente = ligne(actif="AAPL", ut="4h", touches=2, arme=False, sens="bas")
    nouvelles = sr.alertes([al], MAINTENANT)
    texte = sr.rapport([al, attente], nouvelles, MAINTENANT, 2, [])
    assert "Alertes : 2 touches + retour au milieu" in texte
    assert "**JNJ** (Johnson & Johnson) | D · après gros mouvement | accumulation" in texte and "🆕" in texte
    assert "**AAPL** (Apple Inc.) | 4h · après gros mouvement | accumulation" in texte   # 2e touche en cours
    assert "zone 265,90–268,10 (D)" in texte
    assert "baisse −27,7 % (×4,9) du 02/03/2026 au 06/05/2026" in texte
    titre, corps = sr.message_notification(nouvelles, "https://exemple/rapport")
    assert titre == "Ranges : 1 modèle à 2 touches"
    assert "**D**" in corps
    assert "JNJ · accumulation · après gros mouvement · haut 30/10/26 · bas 22/06/26 · après baisse −28 %" in corps
    assert "282" not in corps                                         # plus de prix dans la notification
    assert "https://exemple/rapport" in corps
    beaucoup = [dict(nouvelles[0], actif=f"X{i}") for i in range(70)]
    titre, corps = sr.message_notification(beaucoup, None)
    assert titre == "Ranges : 70 modèles à 2 touches" and "… et 45 autres dans le rapport." in corps
    assert len(corps.encode()) < 3900                               # limite d'un message ntfy


def test_prix_lisibles():
    assert sr._p(126262.032) == "126 262,03"
    assert sr._p(0.00001234) == "0,00001234"


def test_meches_aberrantes_ramenees_au_corps():
    rows = [{"t": "2024-03-01T00:00:00Z", "o": 0.000013, "h": 0.003858, "l": 0.000012, "c": 0.000017},
            {"t": "2024-03-02T00:00:00Z", "o": 20.0, "h": 21.0, "l": 5.0, "c": 19.0},
            {"t": "2024-03-03T00:00:00Z", "o": 20.0, "h": 24.0, "l": 9.0, "c": 21.0}]
    df = sr._cadre(rows)
    assert df["high"].iloc[0] == 0.000017          # plus haut 227 fois au-dessus du corps : erroné
    assert df["low"].iloc[1] == 19.0               # plus bas 3,8 fois sous le corps : erroné
    assert (df["high"].iloc[2], df["low"].iloc[2]) == (24.0, 9.0)   # grandes mèches réelles gardées


def test_dates_du_haut_et_du_bas():
    df = pd.DataFrame({"start": pd.to_datetime(["2026-11-03 18:30", "2026-11-04 00:00"], utc=True)})
    assert sr._quand(df, 0, "4h", crypto=False) == "03/11/26 13h30"      # heure de New York
    assert sr._quand(df, 1, "4h", crypto=True) == "04/11/26 00h00"       # UTC pour la crypto
    assert sr._quand(df, 0, "D", crypto=False) == "03/11/26"


@pytest.fixture
def d_et_4h(monkeypatch):
    """Mise en page des messages sur plusieurs unités de temps (le scanner n'utilise plus que le D)."""
    monkeypatch.setattr(sr, "UTS", ("D", "4h"))


def test_vue_d_minimum():
    assert sr.UTS == ("D",)


def test_message_ranges_en_cours(d_et_4h):
    al = ligne(alerte=MAINTENANT - pd.Timedelta(days=1))
    attente = ligne(actif="AAPL", ut="4h", touches=2, arme=False)
    titre, corps = sr.message_ranges_en_cours([al, attente, ligne(actif="MSFT", vivant=False)], MAINTENANT)
    assert titre == "Ranges en cours (2)"
    assert "JNJ · distribution · après gros mouvement · haut 30/10/26 · bas 22/06/26 · touches haut 🔔2 / bas 1" in corps
    assert "AAPL · distribution" in corps and "touches haut ⏳2" in corps and "MSFT" not in corps
    assert "276" not in corps


def test_cadre_accepte_les_prix_en_texte_de_binance():
    df = sr._cadre([{"t": "2026-11-06T04:00:00+00:00", "o": "130.95", "h": "131.83", "l": "128.35", "c": "130.54"}])
    assert (df["high"].iloc[0], df["low"].iloc[0], df["close"].iloc[0]) == (131.83, 128.35, 130.54)


def test_liste_des_modeles_en_cours_avec_nom_et_nouveaux(d_et_4h):
    vue_hier = ligne(alerte=MAINTENANT - pd.Timedelta(days=1), sens="bas")
    nouveau = dict(ligne(actif="BSX", ut="4h", alerte=MAINTENANT - pd.Timedelta(days=2), sens="bas"),
                   nom="Boston Scientific")
    sans_retour = ligne(actif="AAPL", touches=2, arme=False, sens="bas")   # 2e touche sans retour au milieu
    trop_petit = dict(ligne(actif="MSFT", alerte=MAINTENANT, sens="bas"), taille=0.08)
    deux_deux = dict(ligne(actif="NVDA", alerte=MAINTENANT, sens="bas"), haut_touches=2)
    distribution_action = ligne(actif="KO", alerte=MAINTENANT)            # action en distribution : écartée
    modeles = sr.modeles_en_cours([vue_hier, nouveau, sans_retour, trop_petit, deux_deux, distribution_action])
    assert [m["actif"] for m in modeles] == ["JNJ", "BSX"]
    (titre_d, corps_d), (titre_4h, corps_4h) = sr.messages_modeles(modeles, MAINTENANT,
                                                                   veille={sr.cle_range(vue_hier)})
    assert titre_d == "D : 1 modèle (dont 0 🆕)" and titre_4h == "4h : 1 modèle (dont 1 🆕)"
    assert "🆕 BSX (Boston Scientific) · accumulation · haut 30/10/26 · bas 22/06/26 · après gros mouvement" in corps_4h
    assert corps_d.startswith("JNJ (") and "🆕 JNJ" not in corps_d
    assert "modèle complet à la 3e touche" in corps_d and "3e touche" not in corps_4h   # légende en tête


def test_liste_longue_decoupee_par_unite_de_temps_d_en_haut(d_et_4h):
    modeles = ([dict(ligne(actif=f"X{i}", ut="D"), nom="Société") for i in range(120)]
               + [dict(ligne(actif=f"Y{i}", ut="4h"), nom="Société") for i in range(60)])
    msgs = sr.messages_modeles(modeles, MAINTENANT, lien="https://exemple/rapport")
    assert len(msgs) > 2 and all(len(m.encode()) < 3900 for _, m in msgs)
    d = [m for t, m in msgs if t.startswith("D ")]
    h4 = [m for t, m in msgs if t.startswith("4h ")]
    assert len(d) + len(h4) == len(msgs) and msgs[0][0].startswith("D : 120 modèles") and msgs[0][0].endswith(f"— 1/{len(d)}")
    assert sum(m.count("X") for m in d) == 120 and sum(m.count("Y") for m in h4) == 60
    assert not any("Y" in m for m in d) and not any("X" in m for m in h4)      # jamais mélangés
    assert "https://exemple/rapport" in msgs[0][1]
    # envoyés à l'envers : le 1er message du D arrive en dernier, donc en haut du téléphone
    assert sr.ordre_d_envoi(msgs)[-1] == msgs[0] and sr.ordre_d_envoi(msgs)[0][0].startswith("4h ")


def test_actions_en_accumulation_seulement_cryptos_dans_les_deux_sens():
    crypto_dist = dict(ligne(actif="ETH/USDT", alerte=MAINTENANT), classe="crypto")
    crypto_acc = dict(ligne(actif="SOL/USDT", alerte=MAINTENANT, sens="bas"), classe="crypto")
    action_dist = ligne(actif="KO", alerte=MAINTENANT)
    action_acc = ligne(actif="PEP", alerte=MAINTENANT, sens="bas")
    garde = sr.modeles_en_cours([crypto_dist, crypto_acc, action_dist, action_acc])
    assert [m["actif"] for m in garde] == ["ETH/USDT", "SOL/USDT", "PEP"]
    texte = sr.rapport([crypto_dist, action_dist, action_acc], sr.alertes([crypto_dist, action_dist, action_acc],
                       MAINTENANT), MAINTENANT, 3, [])
    assert "**ETH/USDT**" in texte and "**PEP**" in texte and "**KO**" not in texte


def test_l_autre_cote_peut_avoir_deja_complete_son_modele():
    # TAO : distribution complète en haut (3 touches), puis 2 touches en bas suivies d'un retour au milieu
    ln = dict(ligne(actif="TAO/USDT", alerte=MAINTENANT, sens="bas"), classe="crypto", haut_touches=3)
    assert sr.cote_modele(ln) == "bas" and [m["actif"] for m in sr.modeles_en_cours([ln])] == ["TAO/USDT"]
    deux_deux = dict(ligne(actif="SOL/USDT", alerte=MAINTENANT, sens="bas"), classe="crypto", haut_touches=2)
    assert sr.cote_modele(deux_deux) is None


def test_espace_temps_3e_touche_trop_tardive():
    # 1re touche bougie 10, 2e touche bougie 40 (30 bougies d'écart) : modèle gardé jusqu'à 30 bougies d'attente
    assert not sr.troisieme_trop_tard(10, 40, 70) and sr.troisieme_trop_tard(10, 40, 71)
    assert not sr.troisieme_trop_tard(None, 40, 500)
    ln = ligne(alerte=MAINTENANT, sens="bas")
    assert sr.cote_modele(ln) == "bas"
    assert sr.cote_modele(dict(ln, bas_trop_tard=True)) is None


def test_alerte_apres_forte_baisse():
    zec = dict(ligne(actif="ZEC/USDT", alerte=MAINTENANT), classe="crypto", nom="Zcash", forte_baisse=0.38,
               range_premier="bas", range_haut_date="21/10/26", range_bas_date="18/10/26", haut_touche2_date="29/10/26")
    autre = dict(ligne(actif="ETH/USDT", alerte=MAINTENANT), classe="crypto", forte_baisse=np.nan)
    fortes = sr.modeles_forte_baisse(sr.modeles_en_cours([zec, autre]))
    assert [m["actif"] for m in fortes] == ["ZEC/USDT"]
    titre, corps = sr.message_forte_baisse(fortes, veille=set(), lien="https://exemple/rapport")
    assert titre == "Après forte baisse : 1 modèle (dont 1 🆕)"
    assert corps.split("\n")[0] == "• 🆕 ZEC (Zcash) · distribution · bas 18/10/26 → haut 21/10/26"
    assert "https://exemple/rapport" in corps
    assert sr.message_forte_baisse([], set()) is None
    etat = sr.etat_suivant({}, [], MAINTENANT, ["a"], [sr.cle_range(zec)])
    assert etat["liste_forte_baisse"] == [sr.cle_range(zec)]
    assert sr.message_forte_baisse(fortes, set(etat["liste_forte_baisse"]))[0].endswith("(dont 0 🆕)")


def test_ligne_avec_le_range_du_zig_zag_et_la_2e_touche(d_et_4h):
    # TSLA en 4h : range formé par la jambe 15/07 → 29/07, haut étendu le 02/11 à la 2e touche
    ln = dict(ligne(actif="TSLA", ut="4h", alerte=MAINTENANT), nom="Tesla", type_range="",
              range_premier="haut", range_haut_prix=406.59, range_bas_prix=297.38,
              range_haut_date="15/07/26 09h30", range_bas_date="29/07/26 13h30",
              haut_date="02/11/26 09h30", bas_date="29/07/26 13h30",
              haut_touche2_date="02/11/26 09h30", haut=414.23, bas=297.38)
    (titre, corps), = sr.messages_modeles([ln], MAINTENANT)
    assert ("🆕 TSLA (Tesla) · distribution · range : haut 15/07/26 09h30 → bas 29/07/26 13h30 · "
            "2e touche en haut le 02/11/26 09h30") in corps.split("\n")
    tableau = sr.ligne_tableau(ln, "haut")
    assert "| 414,23 (étendu) |" in tableau and "| 297,38 |" in tableau
    assert "| haut 15/07/26 09h30 → bas 29/07/26 13h30 |" in tableau and "| 2 (2e le 02/11/26 09h30) |" in tableau
    montee = dict(ln, range_premier="bas")                               # jambe montante : le bas d'abord
    assert "range : bas 29/07/26 13h30 → haut 15/07/26 09h30" in sr.messages_modeles([montee], MAINTENANT)[0][1]


def test_barre_du_point_extreme_de_la_2e_touche():
    high = np.array([10, 12, 11, 13, 14, 12, 9, 8.0])
    low = high - 1
    assert sr.barre_de_la_touche(high, low, [1, 3], 6, "haut", 2) == 4      # plus haut avant le retour au milieu
    assert sr.barre_de_la_touche(high, low, [1], None, "haut", 2) is None   # pas de 2e touche
    assert sr.barre_de_la_touche(high, low, [0, 5], None, "bas", 2) == 7    # pas encore de retour : jusqu'à la fin


def test_nom_des_actifs():
    assert sr.nom("BSX") == "Boston Scientific" and sr.nom("AAVE/USDT") == "Aave"


def test_note_sur_5_de_la_3e_touche():
    # KEYS au 09/12/2026 : 1re touche en bas le 05/11, 2e le 25/11 (14 bougies), 8 bougies d'attente,
    # cours 295,17, 3e touche à 269,75 (haut de la zone de demande), volatilité 4 % par bougie
    chance = sr.chance_d_atteindre(295.17, 269.75, "bas", 0.0405, 14 - 8)
    assert 0.3 < chance < 0.4
    assert sr.note_sur_5(chance, 14, 8) == 1.0          # 2 points, 1 de moins : la 3e touche n'est plus dans le 1/3
    assert sr.note_sur_5(chance, 14, 5) == 2.0          # encore dans le 1/3 du temps : pas de point en moins
    # + 0,5 si le range fait au moins 30 % d'une extrémité à l'autre (17/12/2026)
    assert sr.note_sur_5(chance, 14, 8, gain=0.30) == 1.5
    assert sr.note_sur_5(chance, 14, 8, gain=0.29) == 1.0
    assert sr.gain_du_range("bas", 120.0, 100.0) == pytest.approx(0.20)
    assert sr.gain_du_range("haut", 125.0, 100.0) == pytest.approx(0.20)
    assert sr.chance_d_atteindre(260, 269.75, "bas", 0.04, 3) == 1.0       # déjà atteinte
    assert sr.chance_d_atteindre(295.17, 269.75, "bas", 0.04, 0) == 0.0    # plus de temps
    assert sr.chance_d_atteindre(10, 12, "haut", 0.05, 30) > sr.chance_d_atteindre(10, 12, "haut", 0.05, 5)
    assert sr.note_sur_5(0.99, 14, 2) == 5 and sr.note_sur_5(0.99, 14, 2, gain=0.5) == 5.5
    assert sr.note_sur_5(0.0, 14, 12) == 0 and sr.note_sur_5(0.0, 14, 12, gain=0.4) == 0.5
    assert np.isnan(sr.note_sur_5(np.nan, 14, 8))


def test_cours_actuel_et_note_de_la_3e_touche_faite():
    df = pd.DataFrame({"open": [120, 112, 104, 103, 105], "high": [121, 113, 105, 106, 109.5],
                       "low": [118, 104, 99, 101, 102], "close": [119, 105, 101, 104, 108]})
    # la vue n'a pas encore terminé sa bougie suivante : le cours est la dernière clôture D plus récente
    df["start"] = pd.date_range("2026-11-02", periods=5, freq="7D", tz="UTC")
    df["end"] = df["start"] + pd.Timedelta(days=5)
    jour = pd.DataFrame({"start": [df["end"].iloc[-1] + pd.Timedelta(days=2)], "end": [df["end"].iloc[-1] + pd.Timedelta(days=3)],
                         "open": [108.0], "high": [111.0], "low": [107.0], "close": [110.5]})
    assert sr.cours_actuel(df, jour) == 110.5 and sr.cours_actuel(df, None) == 108
    assert sr.cours_actuel(df, jour.assign(start=df["start"].iloc[-1])) == 108   # bougie D déjà dans la vue
    # note : 5/5 si la touche est arrivée dans le 1/3 du temps, 4/5 après, + 0,5 si le range fait 30 %
    assert sr.note_touche_faite(14, 6) == 5 and sr.note_touche_faite(14, 9) == 4
    assert sr.note_touche_faite(14, 6, gain=0.4) == 5.5


def _barres_1h(closes):
    t = pd.date_range("2026-12-01 14:00", periods=len(closes), freq="1h", tz="UTC")
    o = [closes[0]] + closes[:-1]
    return pd.DataFrame({"start": t, "end": t + pd.Timedelta(hours=1), "open": o,
                         "high": [max(a, b) + 0.2 for a, b in zip(o, closes)],
                         "low": [min(a, b) - 0.2 for a, b in zip(o, closes)], "close": closes})


def test_bos_sommet_le_plus_bas_apres_le_plus_haut_entre_la_2e_touche_et_le_3e_point():
    # règle du 19/12/2026 : 2e touche à 100,3, sommet le plus haut 110,2 (t9), creux 105,3, sommet 108,7 (t15),
    # prise de liquidité (cible 101,5) en t18 : le BOS est le sommet le plus bas après 110,2, soit 108,7
    h1 = _barres_1h([106, 105, 103, 101, 100.5, 102, 104, 106, 108, 110, 109, 107, 105.5, 107, 108.5, 107, 105, 103,
                     101, 102, 104, 106.5, 108, 109, 110])
    t = h1["start"]

    def barres(ut, debut, fin):
        if ut != "1h":
            return pd.DataFrame(columns=h1.columns)             # rien en D : on descend
        return h1[(h1["start"] >= debut) & (h1["start"] < fin)]

    bos = mr.niveau_bos(barres, ["D", "1h"], "bas", t[2], t[6], t[16], t.iloc[-1] + pd.Timedelta(hours=1), 101.5)
    assert bos is not None and bos.ut == "1h"
    assert bos.prix == pytest.approx(108.7) and bos.debut == t[15]     # avant : le dernier creux, 105,3
    assert bos.prise == t[18]                                   # 1re bougie sous 101,5
    assert bos.casse == t[23]                                   # 1re mèche au-dessus de 108,7
    # pas encore cassé : la fenêtre s'arrête avant
    assert mr.niveau_bos(barres, ["1h"], "bas", t[2], t[6], t[16], t[23], 101.5).casse is None
    # le sommet le plus bas, pas forcément le dernier : 110,2, puis 106,7 (t15), puis 107,7 (t20), prise en t23
    pb = _barres_1h([106, 105, 103, 101, 100.5, 102, 104, 106, 108, 110, 108, 106, 104, 105, 106.5, 105, 103.5, 104.5,
                     106, 107.5, 106, 104, 102.5, 101, 102, 104, 106, 107, 108])
    tp = pb["start"]
    b2 = mr.niveau_bos(lambda ut, a, b: pb[(pb["start"] >= a) & (pb["start"] < b)], ["1h"], "bas",
                       tp[2], tp[6], tp[16], tp.iloc[-1] + pd.Timedelta(hours=1), 101.5)
    assert b2.prix == pytest.approx(106.7) and b2.debut == tp[15] and b2.prise == tp[23] and b2.casse == tp[27]
    # descente droite du sommet à la prise : pas de BOS dans cette unité
    droite = _barres_1h([106, 105, 103, 101, 100.5, 102, 104, 106, 108, 110, 109, 108, 107, 106, 105, 104, 103, 102,
                         101, 102, 104])
    td = droite["start"]
    assert mr.niveau_bos(lambda ut, a, b: droite[(droite["start"] >= a) & (droite["start"] < b)], ["1h"], "bas",
                         td[2], td[6], td[16], td.iloc[-1] + pd.Timedelta(hours=1), 101.5) is None


def test_bos_suit_le_nouveau_plus_bas_avant_la_cassure():
    # 19/12/2026 : liquidité prise (t18), petit rebond sans casser 108,7, puis le prix va chercher la zone de
    # demande plus bas (96,8 en t24) : le BOS devient le sommet le plus bas jusqu'à ce nouveau plus bas (103,7 en t21)
    h1 = _barres_1h([106, 105, 103, 101, 100.5, 102, 104, 106, 108, 110, 109, 107, 105.5, 107, 108.5, 107, 105, 103,
                     101, 102, 103.5, 102, 100, 98, 97, 99, 101.5, 104, 106])
    t = h1["start"]

    def barres(ut, debut, fin):
        return h1[(h1["start"] >= debut) & (h1["start"] < fin)] if ut == "1h" else pd.DataFrame(columns=h1.columns)

    bos = mr.niveau_bos(barres, ["1h"], "bas", t[2], t[6], t[16], t.iloc[-1] + pd.Timedelta(hours=1), 101.5)
    assert bos.prix == pytest.approx(103.7) and bos.debut == t[21]
    assert bos.prise == t[24] and bos.extreme == pytest.approx(96.8)
    assert bos.casse == t[27]                                   # avant : 108,7, jamais cassé ici
    # pas encore cassé : la fenêtre s'arrête au nouveau plus bas
    pas_encore = mr.niveau_bos(barres, ["1h"], "bas", t[2], t[6], t[16], t[25], 101.5)
    assert pas_encore.casse is None and pas_encore.prix == pytest.approx(103.7)
    assert pas_encore.vu_jusqu_a == t[25]
    # BOS sous le 0,25 du range (ici 104) : 108,7 est trop haut ; à la prise (t18), rien en dessous, donc on prend
    # le 3e point au plus bas de la bougie de la 3e touche (t24) : 103,7
    sous = mr.niveau_bos(barres, ["1h"], "bas", t[2], t[6], t[16], t.iloc[-1] + pd.Timedelta(hours=1), 101.5,
                         limite=104)
    assert sous.prix == pytest.approx(103.7) and sous.prise == t[24] and sous.casse == t[27]
    assert mr.niveau_bos(barres, ["1h"], "bas", t[2], t[6], t[16], t.iloc[-1] + pd.Timedelta(hours=1), 101.5,
                         limite=103) is None                 # aucun sommet sous 103 : pas de BOS


def test_bos_recherche_dans_toute_la_cascade_au_nouveau_plus_bas():
    # 19/12/2026 (DHI) : BOS trouvé en 1h à la prise (137,34) ; au nouveau plus bas, on refait toute la cascade
    # et le 2h a un sommet plus proche (133,76) : il devient le BOS, cassé par la 1re mèche au-dessus
    h = _barres_1h([136, 135, 132, 131, 129, 131, 133.5, 134])
    t = h["start"]
    bos = mr.Bos("1h", prix=137.34, debut=t[0], prise=t[1], extreme=134.8)
    vus = []

    def rechercher(fin):
        vus.append(fin)
        return ("2h", h, 4, 0, 133.76) if fin > t[4] else None
    mr.suivre_le_bos(bos, h, 2, "bas", rechercher)
    assert len(vus) == 3                                        # 3 nouveaux plus bas : t2, t3, t4
    assert bos.ut == "2h" and bos.prix == pytest.approx(133.76) and bos.prise == t[4]
    assert bos.extreme == pytest.approx(128.8) and bos.casse == t[7]   # t6 : mèche 133,7, pas encore ; t7 : 134,2
    assert mr.CASCADES_BOS["W"] == ["W", "D", "4h", "3h", "2h", "1h", "45m", "30m", "15m", "5m"]
    assert mr.CASCADES_BOS["5D"] == ["D", "4h", "3h", "2h", "1h", "45m", "30m", "15m", "5m"]
    # essai du 30/12/2026 : à partir de la vue du range (BOS_DEPUIS_LA_VUE)
    assert mr.cascade_du_bos("2D")[0] == "D"
    mr.regle_par_fil(bos_vue=True)
    try:
        assert mr.cascade_du_bos("2D") == ["2D", "D", "4h", "3h", "2h", "1h", "45m", "30m", "15m", "5m"]
        assert mr.cascade_du_bos("5D")[:5] == ["5D", "3D", "2D", "D", "4h"] and mr.cascade_du_bos("D")[0] == "D"
    finally:
        mr.regle_par_fil()


def test_bos_suivi_jusqu_a_la_vue_du_bos_deja_trouve():
    # essai du 01/01/2027 (Q 2D) : BOS 109,74 en 1h ; au nouveau plus bas, le 3h a un sommet à 109,75 (pas plus bas)
    # et le 1h un sommet à 109,02. Règle actuelle : on s'arrête au 3h, le BOS reste 109,74. Essai : 109,02.
    h = _barres_1h([108, 107, 106, 105, 106])
    t = h["start"]
    trouves = {"3h": 109.75, "1h": 109.02, "15m": 107.37}
    cascade = ["D", "3h", "1h", "15m"]

    def rechercher(fin, vues=tuple(cascade)):
        return next(((u, h, 3, 0, trouves[u]) for u in vues if u in trouves), None)
    for essai, attendu in ((False, 109.74), (True, 109.02)):       # jamais le 15m : sous la vue du BOS déjà trouvé
        mr.regle_par_fil(bos_suivi=essai)
        try:
            bos = mr.Bos("1h", prix=109.74, debut=t[0], prise=t[0], extreme=107.0)
            mr.suivre_le_bos(bos, h, 1, "bas", rechercher, cascade)
            assert bos.ut == "1h" and bos.prix == pytest.approx(attendu) and bos.casse is None
        finally:
            mr.regle_par_fil()


def test_notification_zone_touchee_a_r_r_3_et_approche():
    maintenant = pd.Timestamp("2026-12-19 01:00", tz="UTC")
    base = {"actif": "AOS", "nom": "A. O. Smith", "classe": "action", "ut": "D", "type_range": "baisse",
            "vivant": True, "taille": 0.3, "range_premier": "bas", "range_bas_date": "07/04/26",
            "range_haut_date": "12/05/26", "haut_touches": 1, "bas_touches": 2, "bas_retour_milieu": True,
            "haut_retour_milieu": False, "bas_alerte_ts": maintenant, "haut_alerte_ts": None, "bas_note": 4.5,
            "debut_impulsion": "2026-04-07", "fin_impulsion": "2026-05-12", "cours": 103.0, "bas_cible_3e": 100.0,
            "haut": 120.0, "bas": 100.0}
    loin = dict(base, actif="LOIN", cours=110.0)
    faible = dict(base, actif="FAIB", bas_note=3.5)
    # zone touchée, BOS 105, stop 102 : R:R = (120 - 105) / (105 - 102) = 5
    zone = dict(base, actif="ZONE", bas_touches=3, bas_retour_milieu=False, bas_touche3_en_cours=True,
                bas_touche3_date="14/12/26", bas_note=5.0, bas_bos=105.0, bas_stop=102.0, bas_bos_casse_le="")
    rr2 = dict(zone, actif="RR2", bas_stop=99.0)                 # (120 - 105) / (105 - 99) = 2,5 : pas envoyé
    sans_bos = dict(zone, actif="SANS", bas_bos=np.nan)          # pas de BOS, pas de R:R : pas envoyé
    tard = dict(zone, actif="TARD", bas_bos_hors_temps=True)
    casse = dict(zone, actif="CASS", bas_bos_casse_le="18/12/2026")   # BOS cassé : plus envoyé
    modeles = [base, loin, faible, zone, rr2, sans_bos, tard, casse]
    assert sr.rr_du_modele(zone, "bas") == pytest.approx(5.0)
    assert sr.rr_du_modele(rr2, "bas") == pytest.approx(2.5)
    assert np.isnan(sr.rr_du_modele(sans_bos, "bas"))
    # distribution : BOS 115, stop 118, objectif le bas 100 : (115 - 100) / (118 - 115) = 5
    assert sr.rr_du_modele({"haut_bos": 115.0, "haut_stop": 118.0, "haut": 120.0, "bas": 100.0}, "haut") == 5.0
    etapes = sr.version_a(modeles)
    assert [[m["actif"] for m in etapes[k]] for k in ("zone", "approche")] == [["ZONE"], ["AOS", "LOIN"]]
    (titre, corps), = sr.messages_version_a(etapes, lien="https://exemple")
    assert titre == "Modèles TCT : 3 (dont 3 🆕)"
    # une fiche par action (22/12/2026) : le nom en gras et la note sur leur ligne, le détail dessous
    assert corps.split("\n")[:8] == ["🎯 Zone touchée, BOS pas encore cassé, R:R ≥ 3 (1)", "",
                                     "🆕 𝗭𝗢𝗡𝗘 · A. O. Smith · 5/5",
                                     "bas 07/04/26 → haut 12/05/26 · 3e touche faite le 14/12/26 · BOS 105,00 · R:R 5",
                                     "", "👀 Zone bientôt touchée (2)", "", "🆕 𝗔𝗢𝗦 · A. O. Smith · 4,5/5"]
    assert corps.count("Zone de demande : ") == 2 and "BOS 105,00 · R:R 5\nZone" not in corps    # 👀 seulement
    assert "Rapport complet : https://exemple" in corps
    assert sr.messages_version_a({"zone": [], "approche": []})[0][0] == "Modèles TCT : aucun à 4/5 ou plus"
    beaucoup = [dict(base, actif=f"A{k:02d}") for k in range(40)]
    msgs = sr.messages_version_a(sr.version_a(beaucoup), max_octets=1000)
    assert len(msgs) > 1 and all(len(c.encode()) <= 1000 for _, c in msgs)
    assert sum(c.count("🆕 ") for _, c in msgs) == 40
    assert all(c.count(" · 4,5/5\nvue D · bas 07/04/26 → haut 12/05/26\nZone de demande : aucune\nLiquidité : aucune")
               == c.count("🆕 ") for _, c in msgs)   # fiches entières
    # note changée depuis hier
    (_, corps), = sr.messages_version_a(sr.version_a([base]), notes_hier={sr.cle_range(base): 4.0})
    assert "𝗔𝗢𝗦 · A. O. Smith · 4,5/5 (hier 4/5)\n" in corps



class _Actif:
    """Actif minimal : bougies D faites à partir du 5 min donné par séance ({jour: [(ouverture, haut, bas, clôture)]})."""
    crypto, http = False, None

    def __init__(self, symbole, seances, fin=True):
        self.symbole, lignes = symbole, []
        for jour, bougies in seances.items():
            t0 = pd.Timestamp(jour, tz=sr.NY) + pd.Timedelta(minutes=sr.OUVERTURE)
            lignes += [(t0 + pd.Timedelta(minutes=5 * k), *b) for k, b in enumerate(bougies)]
        c = pd.DataFrame(lignes, columns=["start", "open", "high", "low", "close"])
        self.jour = c.groupby(c["start"].dt.normalize()).agg(open=("open", "first"), high=("high", "max"), low=("low", "min"),
                                                             close=("close", "last")).reset_index()
        self.jour["end"] = (self.jour["start"] + pd.Timedelta(minutes=sr.FERMETURE)).dt.tz_convert("UTC")
        self.jour["start"] = (self.jour["start"] + pd.Timedelta(minutes=sr.OUVERTURE)).dt.tz_convert("UTC")
        c["start"] = c["start"].dt.tz_convert("UTC")
        self.cinq = c if fin else c.iloc[:0]

    def serie(self, ut):
        return self.jour

    def barres(self, ut, debut, fin):
        return self.cinq[(self.cinq["start"] >= debut) & (self.cinq["start"] < fin)].reset_index(drop=True)


def test_bos_touche_hier():
    """✅ (01/01/2027) : 🎯 de la veille dont le BOS a été touché, même si le prix a refait un plus bas ensuite (Q du
    24/12/2026 : 110,00 à l'ouverture, BOS 109,74, puis 107,11), et modèles cassés hier."""
    q = {"actif": "Q", "nom": "Qnity Electronics", "ut": "2D", "cote": "bas", "note": 4.0, "range": "haut 11/11/26 → bas 25/11/26",
         "bos": 109.739, "stop": 107.27, "objectif": 129.92}
    seances = {"2026-12-23": [(108.6, 109.37, 107.27, 109.25)],
               "2026-12-24": [(109.65, 110.0, 108.48, 108.74), (108.74, 108.8, 107.11, 107.67)]}
    hier, auj = pd.Timestamp("2026-12-24 05:43", tz="UTC"), pd.Timestamp("2026-12-25 05:43", tz="UTC")
    etat = {"genere_le": hier.isoformat(), "bos_vus_le": hier.isoformat(), "cibles": [q, dict(q, actif="LOIN", bos=115.0)]}
    actifs = [_Actif("Q", seances), _Actif("LOIN", seances)]
    t, = sr.bos_touches([], actifs, etat, auj)
    assert sr.fiche_bos_touche(t) == (
        "𝗤 · Qnity Electronics · 4/5\n"
        "vue 2D · haut 11/11/26 → bas 25/11/26 · BOS 109,74 touché le 24/12 à 15h30 · stop 107,27 · objectif 129,92 · R:R 8,2\n"
        "❌ Stop touché ensuite")
    # une seule fois : le lendemain, aucune nouvelle séance
    assert sr.bos_touches([], actifs, dict(etat, bos_vus_le=auj.isoformat()), auj + pd.Timedelta(days=1)) == []
    # stop pas touché : gain depuis le BOS ; objectif atteint ; sans 5 min, seulement le jour
    encours, = sr.bos_touches([], [_Actif("Q", {"2026-12-24": [(108, 111, 108, 110.836)]})], etat, auj)
    assert sr.fiche_bos_touche(encours).endswith("\nEn cours : 110,84 (+1,0 % depuis le BOS)")
    assert sr.fiche_bos_touche(dict(encours, cours=109.73)).endswith("\nEn cours : 109,73 (+0,0 % depuis le BOS)")
    gagne, = sr.bos_touches([], [_Actif("Q", {"2026-12-24": [(108, 111, 108, 111), (111, 130, 111, 130)]})], etat, auj)
    assert sr.fiche_bos_touche(gagne).endswith("\n🏁 Objectif atteint")
    sans, = sr.bos_touches([], [_Actif("Q", seances, fin=False)], etat, auj)
    assert "touché le 24/12 · stop" in sr.fiche_bos_touche(sans) and "⚠️" in sr.fiche_bos_touche(sans)


def test_bos_casse_hier_sans_etre_dans_les_cibles_de_la_veille():
    # zone touchée puis BOS cassé le même jour ; l'ouverture au-dessus du BOS, avant le point bas, ne compte pas
    casse = {"actif": "AOS", "nom": "A. O. Smith", "classe": "action", "ut": "D", "type_range": "baisse", "vivant": True,
             "taille": 0.2, "range_premier": "bas", "range_bas_date": "07/04/26", "range_haut_date": "12/05/26", "haut_touches": 1,
             "bas_touches": 3, "bas_retour_milieu": False, "haut_retour_milieu": False, "bas_alerte_ts": 1, "haut_alerte_ts": None,
             "bas_note": 5.0, "debut_impulsion": "2026-04-07", "fin_impulsion": "2026-05-12", "haut": 120.0, "bas": 100.0,
             "bas_touche3_en_cours": True, "bas_touche3_prix": 102.0, "bas_bos": 105.0, "bas_stop": 102.0,
             "bas_bos_casse_le": "24/12/2026"}
    seances = {"2026-12-24": [(105.5, 106, 104, 104), (104, 104, 102, 103), (103, 105.2, 103, 105.1)]}
    hier, auj = pd.Timestamp("2026-12-24 05:43", tz="UTC"), pd.Timestamp("2026-12-25 05:43", tz="UTC")
    etat = {"genere_le": hier.isoformat(), "cibles": []}
    autres = [dict(casse, bas_bos_casse_le="23/12/2026"), dict(casse, bas_note=3.5), dict(casse, bas_stop=99.0)]
    assert sr.bos_touches(autres, [_Actif("AOS", seances)], etat, auj) == []
    t, = sr.bos_touches([casse, dict(casse, ut="2D")], [_Actif("AOS", seances)], etat, auj)
    assert sr.fiche_bos_touche(t).split("\n")[1:] == [
        "vue D · bas 07/04/26 → haut 12/05/26 · BOS 105,00 touché le 24/12 à 15h40 · stop 102,00 · objectif 120,00 · R:R 5 · pas dans 🎯 hier",
        "En cours : 105,10 (+0,1 % depuis le BOS)"]
    # la case est entre 🎯 et 👀, et part même sans modèle du jour
    (titre, corps), = sr.messages_version_a({"zone": [], "approche": []}, touches=[t], entete_vix="VIX")
    assert titre == "Modèles TCT : aucun à 4/5 ou plus" and corps.startswith("VIX\n\n✅ BOS touché hier (1)\n\n𝗔𝗢𝗦 · A. O. Smith · 5/5\n")
    zone = dict(casse, actif="ZONE", bas_bos_casse_le="")
    attente = dict(casse, actif="ATT", bas_touches=2, bas_retour_milieu=True, bas_touche3_en_cours=False)
    etapes = sr.version_a([zone, attente])
    (titre, corps), = sr.messages_version_a(etapes, touches=[t])
    assert titre == "Modèles TCT : 2 (dont 2 🆕)" and corps.index("🎯") < corps.index("✅ BOS touché hier (1)") < corps.index("👀 Zone")
    # l'état garde les 🎯 envoyés ; si l'envoi échoue, ceux d'avant et la date d'avant restent
    suivant = sr.etat_suivant({}, [], auj, cibles=sr.cibles_du_jour(etapes))
    assert [(c["actif"], c["bos"], c["stop"], c["objectif"]) for c in suivant["cibles"]] == [("ZONE", 105.0, 102.0, 120.0)]
    echec = sr.etat_suivant(suivant, [], auj + pd.Timedelta(days=1))
    assert echec["cibles"] == suivant["cibles"] and echec["bos_vus_le"] == suivant["bos_vus_le"] == "2026-12-25T05:43:00Z"


def test_notification_approche_zone_et_liquidite():
    # 29/12/2026 : sous chaque 👀, la zone et la liquidité visées par la 3e touche, avec la vue de chacune
    maintenant = pd.Timestamp("2026-12-29 05:42", tz="UTC")
    stz = {"actif": "STZ", "nom": "Constellation Brands", "classe": "action", "ut": "W", "type_range": "hausse",
           "vivant": True, "taille": 0.4, "range_premier": "haut", "range_haut_date": "sem. 12/05/25",
           "range_bas_date": "sem. 10/11/25", "haut_touches": 1, "bas_touches": 2, "bas_retour_milieu": True,
           "haut_retour_milieu": False, "bas_alerte_ts": maintenant, "haut_alerte_ts": None, "bas_note": 5.5,
           "debut_impulsion": "2025-05-12", "fin_impulsion": "2025-11-10", "cours": 130.92, "haut": 188.71,
           "bas": 109.73, "bas_zone_bas": 109.73, "bas_zone_haut": 123.2, "bas_zone_ut": "W",
           "bas_liquidite": 128.06, "bas_liquidite_ut": "D"}
    (_, corps), = sr.messages_version_a(sr.version_a([stz]))
    assert corps.split("\n\n")[1] == ("🆕 𝗦𝗧𝗭 · Constellation Brands · 5,5/5\n"
                                      "vue W · haut sem. 12/05/25 → bas sem. 10/11/25\n"
                                      "Zone de demande : 109,73 – 123,20 (vue W)\nLiquidité : 128,06 (vue D)")
    # distribution (cryptos) : zone d'offre ; la vue D est écrite aussi
    uni = dict(stz, actif="UNI/USDT", nom="Uniswap", classe="crypto", ut="D", haut_touches=2, bas_touches=1,
               haut_retour_milieu=True, bas_retour_milieu=False, haut_alerte_ts=maintenant, bas_alerte_ts=None,
               haut_note=5.0, haut=4.62, bas=4.16, haut_zone_bas=4.685, haut_zone_haut=4.739, haut_zone_ut="1h",
               haut_liquidite=4.705, haut_liquidite_ut="1h", range_haut_date="20/12/26", range_bas_date="22/12/26")
    fiche = sr.fiche(uni, "haut", approche=True)
    assert fiche.split("\n")[1:] == ["distribution · vue D · haut 20/12/26 → bas 22/12/26",
                                     "Zone d'offre : 4,68 – 4,74 (vue 1h)", "Liquidité : 4,71 (vue 1h)"]
    # pas de zone (pas de FVG) : « aucune »
    sans = sr.lignes_zone_liquidite(dict(stz, bas_zone_ut="", bas_zone_bas=np.nan, bas_zone_haut=np.nan), "bas")
    assert sans == "Zone de demande : aucune\nLiquidité : 128,06 (vue D)"


def test_vix_en_haut_de_la_notification(monkeypatch):
    lundi = pd.Timestamp("2026-12-28 05:42", tz="UTC")
    cboe = b"DATE,OPEN,HIGH,LOW,CLOSE\n12/23/2026,17.26,17.5,15.68,15.68\n12/24/2026,15.68,15.69,14.69,14.82\n"
    fred = b"observation_date,VIXCLS\n2026-12-23,15.68\n2026-12-24,.\n"
    jeudi = pd.Timestamp("2026-12-24")
    assert sr.lire_vix(cboe, "DATE", "CLOSE", lundi) == (jeudi, 14.82)
    assert sr.lire_vix(fred, "observation_date", "VIXCLS", lundi) == (pd.Timestamp("2026-12-23"), 15.68)
    # séance du jour pas encore finie : la veille ; clôture trop ancienne : rien
    assert sr.lire_vix(cboe, "DATE", "CLOSE", pd.Timestamp("2026-12-24 18:00", tz="UTC"))[1] == 15.68
    with pytest.raises(ValueError):
        sr.lire_vix(cboe, "DATE", "CLOSE", pd.Timestamp("2027-01-15 05:42", tz="UTC"))

    # Cboe en panne : FRED ; les deux en panne : pas de VIX, la notification part quand même
    pannes = {"cboe"}

    def telecharger(url):
        if any(p in url for p in pannes):
            raise TimeoutError(url)
        return fred if "fred" in url else cboe
    monkeypatch.setattr(sr, "_telecharger_vix", telecharger)
    assert sr.vix_de_la_veille(lundi)[1] == 15.68
    pannes.add("fred")
    assert sr.vix_de_la_veille(lundi) is None and sr.ligne_vix(None) == ""
    pannes.clear()
    ligne = sr.ligne_vix(sr.vix_de_la_veille(lundi))
    assert ligne == "📊 VIX : 𝟭𝟰,𝟴 (clôture du 24/12)"
    assert sr.ligne_vix((jeudi, 25.0)).endswith("\nÀ 25 ou plus, les schémas ont mieux réussi sur 10 ans.")

    base = {"actif": "AOS", "ut": "W", "type_range": "accumulation", "range_premier": "bas", "vivant": True,
            "range_bas_date": "07/04/26", "range_haut_date": "12/05/26", "bas_touches": 2, "bas_retour_milieu": True,
            "bas_note": 4.5, "haut": 120.0, "bas": 100.0, "debut_impulsion": "07/04/26", "fin_impulsion": "12/05/26"}
    etapes = {"zone": [], "approche": [dict(base, actif=f"A{k:02d}") for k in range(40)]}
    monkeypatch.setattr(sr, "cote_modele", lambda ln: "bas")
    msgs = sr.messages_version_a(etapes, max_octets=1000, entete_vix=ligne)
    assert msgs[0][1].startswith(ligne + "\n\n👀 Zone bientôt touchée (40)\n\n")
    assert sum("VIX" in c for _, c in msgs) == 1 and all(len(c.encode()) <= 1000 for _, c in msgs)
    vide = sr.messages_version_a({"zone": [], "approche": []}, entete_vix=ligne)
    assert len(vide) == 1 and vide[0][1].startswith(ligne + "\n\nModèles à 4/5 ou plus.")


def test_nom_en_gras():
    assert sr.gras("DHI") == "𝗗𝗛𝗜" and sr.gras("BRK.B") == "𝗕𝗥𝗞.𝗕" and sr.gras("1INCH") == "𝟭𝗜𝗡𝗖𝗛"
    assert sr.gras("az") == "𝗮𝘇"


def test_stop_sous_le_3e_point():
    # 21/12/2026 : stop sous le 3e point, même s'il est plus haut que le 2e (BE, range W : 2e point 136,88,
    # 3e point 170,91 : stop à 170,91, 15 % au-dessus = 196,55)
    assert sr.point_du_stop("bas", 136.88, 170.91) == 170.91
    assert sr.point_du_stop("bas", 136.88, 130.0) == 130.0
    assert sr.trop_loin_du_stop("bas", 197.0, 170.91) and not sr.trop_loin_du_stop("bas", 182.10, 170.91)
    # distribution : stop au-dessus du 3e point
    assert sr.point_du_stop("haut", 100.0, 110.0) == 110.0
    assert sr.point_du_stop("haut", 110.0, 100.0) == 100.0
    assert sr.trop_loin_du_stop("haut", 95.0, 110.0) and not sr.trop_loin_du_stop("haut", 97.0, 110.0)
    assert not sr.trop_loin_du_stop("bas", np.nan, 100.0)
    # 3e touche pas encore faite : le 2e point
    assert sr.point_du_stop("bas", 136.88, np.nan) == 136.88


def test_rr_avec_le_stop_sous_le_3e_point():
    # entrée au BOS 120, objectif le haut du range 180 ; stop au 3e point 105 (le 2e à 100) : R:R 60 / 15 = 4
    ln = {"bas_bos": 120.0, "bas_stop": sr.point_du_stop("bas", 100.0, 105.0), "haut": 180.0, "bas": 100.0}
    assert sr.rr_du_modele(ln, "bas") == 4.0


def test_note_dans_la_notification_meilleures_notes_en_haut():
    def modele(actif, note):
        return dict(ligne(actif=actif, alerte=MAINTENANT, sens="bas"), forte_baisse=0.35, bas_note=note)
    fortes = sr.modeles_forte_baisse(sr.modeles_en_cours([modele("KEYS", 1.0), modele("LITE", 4.0)]))
    titre, corps = sr.message_forte_baisse(fortes, veille=set())
    lignes = corps.split("\n")
    assert lignes[0].startswith("• 🆕 LITE") and lignes[0].endswith("· bas 22/06/26 · note 4/5")
    assert " · distribution" not in lignes[0] and "retour" not in lignes[0]      # le bas, le haut et la note
    assert lignes[1].startswith("• 🆕 KEYS") and lignes[1].endswith("note 1/5")
    assert "| 1/5 |" in sr.ligne_tableau(modele("KEYS", 1.0), "bas")
    assert sr._note_txt(modele("KEYS", 2.5), "bas") == " · note 2,5/5"
    assert "| — |" in sr.ligne_tableau(ligne(alerte=MAINTENANT, sens="bas"), "bas")


def test_notification_des_modeles_valides_par_un_bos():
    avec = dict(ligne(actif="SLB", alerte=MAINTENANT, sens="bas"), bos_haussier_le="13/11/26", bos_baissier_le="",
                bas_note=3.0)
    sans = dict(ligne(actif="KEYS", alerte=MAINTENANT, sens="bas"), bos_haussier_le="", bos_baissier_le="")
    mauvais_sens = dict(ligne(actif="GOOG", alerte=MAINTENANT, sens="bas"), bos_haussier_le="",
                        bos_baissier_le="20/11/26")
    zec = dict(ligne(actif="ZEC/USDT", alerte=MAINTENANT), classe="crypto", bos_haussier_le="",
               bos_baissier_le="02/12/26")                                    # distribution : BOS baissier
    retenus = sr.modeles_bos(sr.modeles_en_cours([avec, sans, mauvais_sens, zec]))
    assert [m["actif"] for m in retenus] == ["SLB", "ZEC/USDT"]
    titre, corps = sr.message_bos(retenus, veille={sr.cle_range(zec)})
    assert titre == "Après BOS : 2 modèles (dont 1 🆕)"
    assert corps.split("\n")[0] == "• 🆕 SLB (Schlumberger) · haut 30/10/26 · bas 22/06/26 · note 3/5"
    assert corps.split("\n")[1].startswith("• ZEC (ZEC) · distribution · ")
    etat = sr.etat_suivant({}, [], MAINTENANT, [], [], [sr.cle_range(avec)])
    assert etat["liste_bos"] == [sr.cle_range(avec)]


def test_euro_stoxx_50_par_ses_cotations_de_new_york():
    europe = sr.univers_europe_us()
    assert len(europe) == 13 and {"ASML", "SAP", "TTE", "SNY", "DB"} <= set(europe)
    assert all("/" not in s and "." not in s for s in europe)          # symboles Alpaca
    assert sr.nom("TTE") == "TotalEnergies, Euro Stoxx 50"   # « TTE (TotalEnergies, Euro Stoxx 50) »
    assert not set(europe) & set(pd.read_csv(sr.SP500_SECOURS)["symbole"])   # pas en double avec le S&P 500


def test_notification_meme_3e_touche_une_seule_ligne(monkeypatch):
    # SMCI du 20/12/2026 : 3 ranges W, même 3e touche (20,76) et même BOS ; on garde celui qui vise le plus haut
    # (sans la limite de 50 % de gain du 22/12/2026, testée à part : ces ranges visent plus de 100 %)
    monkeypatch.setattr(sr, "GAIN_MAX", np.inf)
    maintenant = pd.Timestamp("2026-12-20 01:00", tz="UTC")
    base = {"actif": "SMCI", "nom": "Supermicro", "classe": "action", "ut": "W", "type_range": "baisse",
            "vivant": True, "taille": 0.3, "haut_touches": 1, "bas_touches": 3, "bas_retour_milieu": False,
            "haut_retour_milieu": False, "bas_alerte_ts": maintenant, "haut_alerte_ts": None, "bas_note": 4.5,
            "bas_touche3_en_cours": True, "bas_touche3_date": "sem. 07/12/26", "bas_touche3_prix": 20.7638,
            "bas_bos": 26.74, "bas_stop": 19.48, "bas_bos_casse_le": "", "cours": 26.06, "bas": 19.48}
    r1 = dict(base, haut=66.44, range_premier="bas", range_bas_date="sem. 03/02/25", range_haut_date="sem. 18/02/25",
              debut_impulsion="2025-02-03", fin_impulsion="2025-02-18")
    r2 = dict(base, haut=66.44, range_premier="haut", range_haut_date="sem. 18/02/25", range_bas_date="sem. 07/04/25",
              debut_impulsion="2025-02-18", fin_impulsion="2025-04-07")
    r3 = dict(base, haut=62.36, range_premier="bas", range_bas_date="sem. 07/04/25", range_haut_date="sem. 28/07/25",
              debut_impulsion="2025-04-07", fin_impulsion="2025-07-28")
    r3d = dict(r3, ut="3D", bas_note=4.0, range_haut_date="23/06/26", range_premier="haut", range_bas_date="23/07/26",
               haut=70.0, debut_impulsion="2026-06-23", fin_impulsion="2026-07-23")   # vise plus haut : gardé
    autre = dict(r1, bas_touche3_prix=25.68, bas_bos=27.52, bas_stop=23.38, haut=51.4)  # autre 3e touche : à part
    etapes = sr.version_a([r1, r2, r3, autre])
    (titre, corps), = sr.messages_version_a(etapes)
    assert titre == "Modèles TCT : 2 (dont 2 🆕)"
    blocs = corps.split("\n\n")
    assert blocs[0] == "🎯 Zone touchée, BOS pas encore cassé, R:R ≥ 3 (2)"
    assert blocs[1] == ("🆕 𝗦𝗠𝗖𝗜 · Supermicro · 4,5/5\nvue W · bas sem. 03/02/25 → haut sem. 18/02/25 (autres débuts de "
                        "range : sem. 18/02/25, sem. 07/04/25) · 3e touche faite le sem. 07/12/26 · BOS 26,74 · R:R 5,5")
    assert "(autre" not in blocs[2] and "BOS 27,52" in blocs[2]
    # même 3e touche dans une autre vue, qui vise plus haut : c'est elle qui est gardée, la vue des autres est dite
    (_, corps), = sr.messages_version_a(sr.version_a([r1, r3d]), veille={sr.cle_range(r1)})
    assert corps.split("\n\n")[1].startswith(                     # pas 🆕 : le trade était déjà là hier
        "𝗦𝗠𝗖𝗜 · Supermicro · 4/5\nvue 3D · haut 23/06/26 → bas 23/07/26 (autre début de range : sem. 03/02/25 en W)")


def test_notification_approche_meme_2e_touche_une_seule_ligne():
    # PHM du 20/12/2026 : 2 ranges W, même 2e touche (106,91), 3e touche pas encore faite ; on garde celui qui
    # vise le plus haut (139,55)
    maintenant = pd.Timestamp("2026-12-20 01:00", tz="UTC")
    base = {"actif": "PHM", "nom": "PulteGroup", "classe": "action", "ut": "W", "type_range": "baisse",
            "vivant": True, "taille": 0.3, "haut_touches": 1, "bas_touches": 2, "bas_retour_milieu": True,
            "haut_retour_milieu": False, "bas_alerte_ts": maintenant, "haut_alerte_ts": None, "bas_note": 4.5,
            "bas_touche2_prix": 106.91, "bas_touche2_date": "sem. 12/10/26", "cours": 112.0, "bas_cible_3e": 110.5,
            "bas": 106.91}
    r1 = dict(base, haut=139.47, range_premier="haut", range_haut_date="sem. 20/04/26", range_bas_date="sem. 18/05/26",
              debut_impulsion="2026-04-20", fin_impulsion="2026-05-18")
    r2 = dict(base, haut=139.55, range_premier="bas", range_bas_date="sem. 18/05/26", range_haut_date="sem. 22/06/26",
              debut_impulsion="2026-05-18", fin_impulsion="2026-06-22")
    autre = dict(r1, actif="TXT", nom="Textron")                  # autre actif : à part
    (titre, corps), = sr.messages_version_a(sr.version_a([r1, r2, autre]))
    assert titre == "Modèles TCT : 2 (dont 2 🆕)"
    blocs = corps.split("\n\n")
    assert blocs[0] == "👀 Zone bientôt touchée (2)"
    assert blocs[1] == ("🆕 𝗣𝗛𝗠 · PulteGroup · 4,5/5\nvue W · bas sem. 18/05/26 → haut sem. 22/06/26 (autre début de "
                        "range : sem. 20/04/26)\nZone de demande : aucune\nLiquidité : aucune")
    assert blocs[2].startswith("🆕 𝗧𝗫𝗧 · Textron · ") and "(autre" not in blocs[2]


def test_note_moins_un_quand_la_liquidite_est_entre_0_25_et_0_5():
    # 21/12/2026 : range 100 → 200 ; accumulation : liquidité à 120 (0,2) sans malus, à 140 (0,4) un point de moins
    assert sr.malus_cible("bas", 120.0, 200.0, 100.0) == 0.0
    assert sr.malus_cible("bas", 125.0, 200.0, 100.0) == 0.0       # pile au 0,25
    assert sr.malus_cible("bas", 140.0, 200.0, 100.0) == 1.0
    assert sr.malus_cible("haut", 160.0, 200.0, 100.0) == 1.0      # distribution : 0,4 sous le haut
    assert sr.malus_cible("haut", 190.0, 200.0, 100.0) == 0.0
    assert sr.malus_cible("bas", np.nan, 200.0, 100.0) == 0.0
    # essai du 31/12/2026 : pas de point en moins quand la cible au-delà du 0,25 est la zone (JBL)
    assert sr.malus_cible("bas", 140.0, 200.0, 100.0, 140.0) == 1.0
    sr.mr.regle_par_fil(malus=False)
    try:
        assert sr.malus_cible("bas", 140.0, 200.0, 100.0) == 0.0               # essai du 01/01/2027 : aucun point en moins
    finally:
        sr.mr.regle_par_fil()
    sr.mr.regle_par_fil(malus_zone=False)
    try:
        assert sr.malus_cible("bas", 140.0, 200.0, 100.0, 140.0) == 0.0        # la zone
        assert sr.malus_cible("bas", 140.0, 200.0, 100.0, 120.0) == 1.0        # la liquidité
        assert sr.malus_cible("bas", 140.0, 200.0, 100.0, np.nan) == 1.0
    finally:
        sr.mr.regle_par_fil()


def test_stop_trop_loin_mesure_au_bos():
    # LINK 3D (22/12/2026) : cours 7,697, stop 6,71 (14,7 %), mais BOS 9,718 (45 % au-dessus) : trop loin
    assert not sr.trop_loin_du_stop("bas", 7.697, 6.71)
    assert sr.sl_trop_loin("bas", 7.697, 9.718, 6.71)
    # FISV W : BOS 49,81, stop 45,88 (8,6 %) : gardé ; sans BOS, le cours seul compte
    assert not sr.sl_trop_loin("bas", 48.72, 49.8112, 45.88)
    assert not sr.sl_trop_loin("bas", 7.697, np.nan, 6.71)
    # BOS cassé puis cours parti trop haut ; distribution
    assert sr.sl_trop_loin("bas", 60.0, 49.8112, 45.88)
    assert sr.sl_trop_loin("haut", 108.0, 90.0, 110.0) and not sr.sl_trop_loin("haut", 108.0, 100.0, 110.0)


def _bougies_jour(debut, valeurs):
    t = pd.date_range(debut, periods=len(valeurs), freq="D", tz="UTC")
    return pd.DataFrame([dict(start=x, end=x + pd.Timedelta(days=1), open=o, high=h, low=l, close=c)
                         for x, (o, h, l, c) in zip(t, valeurs)])


def test_3e_point_suit_la_bougie_en_cours_de_la_vue():
    # DHI W (22/12/2026) : 3e point 128,79 dans la semaine terminée, 127,78 le lundi suivant
    vue = pd.DataFrame([dict(start=pd.Timestamp("2026-12-14", tz="UTC"), end=pd.Timestamp("2026-12-21", tz="UTC"),
                             open=145.0, high=145.0, low=128.79, close=130.6)])
    jour = _bougies_jour("2026-12-18", [(131.0, 132.0, 130.0, 130.6)] * 3 + [(129.6, 130.5, 127.78, 128.2)])
    lundi = pd.Timestamp("2026-12-21", tz="UTC")
    assert sr.point3_a_jour("bas", 128.79, vue, 0, jour, 150.0) == (127.78, lundi)
    # rien de nouveau (ou pas de bougie D plus récente) : inchangé
    assert sr.point3_a_jour("bas", 120.0, vue, 0, jour, 150.0) == (120.0, None)
    assert sr.point3_a_jour("bas", 128.79, vue, 0, jour.iloc[:3], 150.0) == (128.79, None)
    # prix déjà revenu au 0,5 après la touche : la touche est finie
    assert sr.point3_a_jour("bas", 128.79, vue, 0, jour, 140.0) == (128.79, None)

    def bos(prix, casse):
        return mr.Bos("4h", prix, lundi, lundi, casse=casse)
    # BOS déjà cassé avant : le 3e point ne bouge plus ; cassé ce jour-là : compte si le jour ouvre sous le BOS
    assert sr.point3_a_jour("bas", 128.79, vue, 0, jour, 150.0, bos(133.0, lundi - pd.Timedelta(days=1)))[1] is None
    assert sr.point3_a_jour("bas", 128.79, vue, 0, jour, 150.0, bos(130.0, lundi))[0] == 127.78
    assert sr.point3_a_jour("bas", 128.79, vue, 0, jour, 150.0, bos(129.0, lundi))[0] == 128.79
    # distribution : miroir
    haut = _bougies_jour("2026-12-21", [(130.0, 146.0, 129.0, 131.0)])
    assert sr.point3_a_jour("haut", 145.0, vue, 0, haut, 110.0) == (146.0, lundi)


def test_notification_pas_plus_de_50_pour_cent_de_gain_vise():
    # 22/12/2026 : 🎯 gardé si le gain du BOS à l'objectif est d'au plus 50 % (LINK 3D : 9,718 -> 23,73 = +144 %)
    maintenant = pd.Timestamp("2026-12-22 01:00", tz="UTC")
    base = {"actif": "LINK/USDT", "nom": "Chainlink", "classe": "crypto", "ut": "3D", "type_range": "baisse",
            "vivant": True, "taille": 0.3, "haut_touches": 1, "bas_touches": 3, "bas_retour_milieu": False,
            "haut_retour_milieu": False, "bas_alerte_ts": maintenant, "haut_alerte_ts": None, "bas_note": 4.5,
            "bas_touche3_en_cours": True, "bas_touche3_date": "15/12/26", "bas_touche3_prix": 95.0, "bas_bos": 100.0,
            "bas_stop": 95.0, "bas_bos_casse_le": "", "cours": 98.0, "bas": 95.0, "range_premier": "haut",
            "range_bas_date": "10/10/25", "debut_impulsion": "2025-10-07", "fin_impulsion": "2025-10-10"}
    trop = dict(base, haut=151.0, range_haut_date="07/10/25")
    pile = dict(base, haut=150.0, range_haut_date="13/10/25", debut_impulsion="2025-10-13")
    assert sr.version_a([trop])["zone"] == [] and sr.version_a([pile])["zone"] == [pile]
    # même 3e touche : le range qui vise moins de 50 % prend la place, l'autre n'est pas cité
    (titre, corps), = sr.messages_version_a(sr.version_a([trop, pile]))
    assert titre.startswith("Modèles TCT : 1 ") and "13/10/25" in corps and "07/10/25" not in corps
    assert "gain visé d'au plus 50 %" in corps
    # distribution : BOS 100, objectif le bas (45 : 55 % ; 55 : 45 %)
    vente = dict(base, haut=105.0, haut_touches=3, bas_touches=1, haut_touche3_en_cours=True, haut_note=4.5,
                 bas_touche3_en_cours=False, haut_alerte_ts=maintenant, bas_alerte_ts=None, haut_bos=100.0,
                 haut_stop=105.0, haut_bos_casse_le="", bas_bos=np.nan, range_haut_date="07/10/25")
    assert sr.version_a([dict(vente, bas=45.0)])["zone"] == [] and len(sr.version_a([dict(vente, bas=55.0)])["zone"]) == 1
    # 👀 : pas encore de BOS, donc pas de limite
    approche = dict(trop, bas_touches=2, bas_touche3_en_cours=False, bas_retour_milieu=True, bas_bos=np.nan)
    assert len(sr.version_a([approche])["approche"]) == 1


def test_vue_4h_calee_sur_le_jour_et_vue_8h_des_cryptos():
    # 29/12/2026 : ranges cherchés aussi en 4h (et en 8h pour les cryptos)
    jours = [pd.Timestamp(f"2026-12-{j} 09:30", tz=sr.NY) for j in (21, 22)]
    jour = pd.DataFrame({"start": [j.tz_convert("UTC") for j in jours],
                         "end": [(j + pd.Timedelta(hours=6.5)).tz_convert("UTC") for j in jours],
                         "open": [100.0, 104.0], "high": [105.02, 110.0], "low": [98.97, 103.0], "close": [104.0, 109.0]})
    h4 = pd.DataFrame([(j + pd.Timedelta(hours=x), j + pd.Timedelta(hours=y), *p) for j, x, y, p in (
        (jours[0], 0, 4, (100.0, 102.0, 99.0, 101.0)), (jours[0], 4, 6.5, (101.0, 105.0, 100.5, 104.0)),
        (jours[1], 0, 4, (104.0, 110.0, 103.0, 108.0)), (jours[1], 4, 6.5, (108.0, 109.5, 107.0, 109.0)))],
        columns=["start", "end", "open", "high", "low", "close"])
    for c in ("start", "end"):
        h4[c] = h4[c].dt.tz_convert("UTC")
    x = sr.caler_sur_le_jour(h4, jour)
    assert list(x["high"]) == [102.0, 105.02, 110.0, 109.5] and list(x["low"]) == [98.97, 100.5, 103.0, 107.0]
    assert list(h4["high"]) == [102.0, 105.0, 110.0, 109.5]                 # l'original ne bouge pas

    debut = pd.Timestamp("2026-12-01", tz="UTC")
    q = pd.DataFrame({"start": [debut + pd.Timedelta(hours=4 * k) for k in range(7)]})
    q["end"] = q["start"] + pd.Timedelta(hours=4)
    q["open"] = q["close"] = [float(k) for k in range(1, 8)]
    q["high"], q["low"] = q["close"] + 0.5, q["close"] - 0.5
    a = sr.Actif("BTC/USDT", True, jour, q, q["end"].iloc[-1])
    huit = a.serie("8h")
    assert len(huit) == 3                                                    # la 4e n'est pas terminée
    assert list(huit["high"]) == [2.5, 4.5, 6.5] and list(huit["low"]) == [0.5, 2.5, 4.5]
    assert len(a.barres("8h", debut, debut + pd.Timedelta(hours=16))) == 2
    assert sr.Actif("X", False, jour, h4, debut).serie("8h").empty           # action : pas de 8h
    assert sr.mr.CASCADES["8h"][:2] == ["8h", "4h"] and sr.mr.CASCADES_BOS["8h"][:3] == ["8h", "4h", "3h"]
