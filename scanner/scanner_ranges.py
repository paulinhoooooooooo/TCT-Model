# -*- coding: utf-8 -*-
"""
scanner_ranges.py — Scanner des modèles d'accumulation / distribution (ranges du fondateur)
==========================================================================================

Chaque nuit, pour le S&P 500, les sociétés de l'Euro Stoxx 50 cotées à New York et les 20 premières cryptos, en hebdomadaire (W), journalier (D) et
4 heures (4h) :
  1. trace le Zig Zag « 2 bougies » (zigzag.py) ;
  2. repère le range en cours et le suit (modeles_range.py) : validation au 0,5, décalages, mort ;
  3. cherche la zone d'offre / de demande et le niveau de liquidité de chaque côté, du W au 5 min ;
  4. compte les touches et lève une ALERTE quand un côté a fait sa 2e touche suivie d'un retour au
     milieu (sans retour au milieu : pas d'alerte) ;
  5. écrit le rapport (Markdown + CSV) et envoie les nouvelles alertes sur le téléphone (ntfy).

Données : actions Alpaca (clés ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY, compte d'essai gratuit) ;
cryptos Binance (données publiques, sans clé).
Actions : cours ajustés des dividendes et des divisions, séance de New York seulement (comme le
graphique TradingView du fondateur). Crypto : cours Binance (paires USDT), journées et semaines en UTC.
Seules les bougies terminées sont utilisées.

    python scanner/scanner_ranges.py                              # tout l'univers
    python scanner/scanner_ranges.py --symboles JNJ,AAPL,BTC/USDT  # quelques actifs
    python scanner/scanner_ranges.py --etat etat_ranges.json --notifier
"""

from __future__ import annotations

import argparse
import io
import json
import math
import os
import sys
import threading
import time
import traceback
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Iterable, Optional

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import methode_simple as ms  # noqa: E402
import modeles_range as mr  # noqa: E402
import notifier  # noqa: E402
import alpaca as ap  # noqa: E402

NY = "America/New_York"
OUVERTURE = 9 * 60 + 30   # 9 h 30, heure de New York
FERMETURE = 16 * 60
UTS = ("D",)                   # W retiré le 11/11/2026, 4h retiré le 02/12/2026 : vue D minimum
MINUTES = {"4h": 240, "3h": 180, "2h": 120, "1h": 60, "45m": 45, "30m": 30, "15m": 15, "5m": 5}
DEBUT_JOUR_ACTIONS = "2016-01-01"
DEBUT_JOUR_CRYPTO = "2021-01-01"
# Cours Alpaca ajustés des divisions et des dividendes, pas des scissions (17/12/2026) : comme le graphique
# TradingView de l'utilisateur. Avec "all", la scission de SKYD (14/10/26) multipliait tous ses cours
# d'avant par 0,76 (bas du 07/10/26 à 6,60 au lieu de 8,65 : faux range). Sans les dividendes, JNJ était
# décalé de 0,5 % (bas du 13/10/26 à 245,17 au lieu de 243,95).
AJUSTEMENT = "split,dividend"
HISTO_4H_JOURS = 200       # profondeur de l'historique 4 heures (≈ 270 bougies 4h pour une action)
HISTO_4H_CRYPTO = 365      # la crypto tient en une seule requête groupée
TRAVAILLEURS = 4           # téléchargements en parallèle (débit Alpaca partagé : 200 requêtes / min)
MAX_FENETRE_5M = 400       # jours : au-delà, pas de recherche en 5 min (fenêtre trop longue)
BLOC_5M_JOURS = 60         # actions : 5 min des 60 derniers jours téléchargés une fois par actif
MAX_BOUGIES_FENETRE = 3000 # une unité de temps fine n'est pas consultée sur une fenêtre plus longue que
                           # 3 000 de ses bougies (ex. 5 min : ≈ 10 jours en crypto) : trop fin pour la jambe
JOURS_ALERTE = 5           # une alerte plus ancienne n'est plus envoyée
SUIVI_SIGNALES = 60         # jours : modèles déjà signalés encore montrés dans le rapport
GARDE_ALERTES = 90         # jours pendant lesquels on se souvient d'une alerte envoyée

# Crypto : cours de Binance (paires USDT, comme les graphiques TradingView du fondateur), par l'adresse
# publique de données de marché (sans clé). Les cours crypto d'Alpaca contenaient de fausses mèches
# (AAVE/USD 4h : plus haut à 145,00 le 06/11/2026 04h UTC pour 131,83 chez Binance).
BINANCE_KLINES = "https://data-api.binance.vision/api/v3/klines"
BINANCE_PRIX = "https://data-api.binance.vision/api/v3/ticker/price"
SP500_CSV = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
COINGECKO = "https://api.coingecko.com/api/v3/coins/markets"
NB_CRYPTOS = 20
STABLES = {"USDT", "USDC", "USDG", "USDS", "DAI", "USDE", "PYUSD", "FDUSD", "TUSD", "USD1", "RLUSD", "USDD",
           "USDY", "USDF", "PAXG", "XAUT", "BUIDL", "USYC", "EURC", "WBTC", "STETH", "WETH"}
# Si CoinGecko ne répond pas : capitalisations d'octobre 2026, paires USDT cotées par Binance
CRYPTOS_SECOURS = ["BTC", "ETH", "XRP", "SOL", "HYPE", "DOGE", "LINK", "ADA", "BCH", "UNI", "LTC", "AVAX",
                   "SHIB", "PEPE", "AAVE", "ONDO", "DOT", "SKY", "RENDER", "ARB", "FIL", "POL", "TRUMP"]
SP500_SECOURS = HERE / "donnees" / "sp500.csv"   # symbole, nom
# Euro Stoxx 50 : les 13 sociétés aussi cotées à New York (NYSE / Nasdaq), composition de septembre 2026
EURO_STOXX_50_US = HERE / "donnees" / "euro_stoxx_50_us.csv"   # symbole US, nom, cotation_europe
NOMS_CRYPTOS = {"BTC": "Bitcoin", "ETH": "Ethereum", "XRP": "XRP", "SOL": "Solana", "HYPE": "Hyperliquid",
                "DOGE": "Dogecoin", "LINK": "Chainlink", "ADA": "Cardano", "BCH": "Bitcoin Cash", "UNI": "Uniswap",
                "LTC": "Litecoin", "AVAX": "Avalanche", "SHIB": "Shiba Inu", "PEPE": "Pepe", "AAVE": "Aave",
                "ONDO": "Ondo", "DOT": "Polkadot", "SKY": "Sky", "RENDER": "Render", "ARB": "Arbitrum",
                "FIL": "Filecoin", "POL": "Polygon", "TRUMP": "Official Trump", "BNB": "BNB", "TRX": "TRON",
                "XLM": "Stellar", "SUI": "Sui", "TON": "Toncoin", "HBAR": "Hedera", "NEAR": "NEAR Protocol"}
NOMS: dict[str, str] = {}      # symbole -> nom de la société ou de la crypto


def nom(symbole: str) -> str:
    """Nom lisible : « Boston Scientific » pour BSX, « Aave » pour AAVE/USDT."""
    if symbole in NOMS:
        return NOMS[symbole]
    base = symbole.split("/")[0]
    if "/" in symbole:
        return NOMS_CRYPTOS.get(base, base)
    if not NOMS.get("__sp500__"):
        try:
            secours = pd.read_csv(SP500_SECOURS)
            NOMS.update(dict(zip(secours["symbole"], secours["nom"])))
        except OSError:
            pass
        NOMS["__sp500__"] = "1"
    return NOMS.get(symbole, symbole)

OUT = ap.ROOT / "outputs" / "ranges"
AVERTISSEMENT = ("Repérage automatique des règles du fondateur, à vérifier sur le graphique : "
                 "ce n'est pas un conseil d'investissement.")


# =============================================================================
# Univers
# =============================================================================

def univers_actions(http: Optional[ap.Http] = None) -> list[str]:
    """Composition actuelle du S&P 500 (symboles Alpaca, ex. BRK.B) ; liste rangée dans le dépôt en secours."""
    http = http or ap.Http(headers={"User-Agent": "FlowFund-Research/1.0"}, retries=2)
    try:
        df = pd.read_csv(io.BytesIO(http.get(SP500_CSV)))
        df = df.assign(symbole=df["Symbol"].astype(str).str.strip().str.upper().str.replace("-", ".", regex=False))
        if len(df) >= 450:
            NOMS.update(dict(zip(df["symbole"], df["Security"].astype(str).str.strip())))
            return sorted(set(df["symbole"]))
    except Exception as err:  # noqa: BLE001
        print(f"S&P 500 : liste en ligne indisponible ({err}), liste du dépôt utilisée.", file=sys.stderr)
    secours = pd.read_csv(SP500_SECOURS)
    NOMS.update(dict(zip(secours["symbole"], secours["nom"])))
    return list(secours["symbole"])


def univers_petites() -> list[str]:
    """S&P SmallCap 600 (liste du 24/12/2026, Wikipédia) : backtest seulement (29/12/2026), pas dans le scanner."""
    return pd.read_csv(HERE / "donnees" / "sp600.csv", keep_default_na=False)["symbole"].tolist()


def univers_europe_us() -> list[str]:
    """Sociétés de l'Euro Stoxx 50 aussi cotées à New York : cours Alpaca en dollars, comme le S&P 500
    (le graphique en euros peut un peu différer, à cause du change). Liste à revoir chaque septembre."""
    df = pd.read_csv(EURO_STOXX_50_US)
    NOMS.update({s: f"{n}, Euro Stoxx 50" for s, n in zip(df["symbole"], df["nom"])})
    return list(df["symbole"])


def univers_crypto(http: Optional[ap.Http] = None, n: int = NB_CRYPTOS) -> list[str]:
    """Les n premières cryptos par capitalisation (hors monnaies stables), parmi les paires USDT de
    Binance. Renvoie des symboles « BTC/USDT »."""
    http = http or ap.Http(headers={"User-Agent": "TCT-Model/1.0"}, retries=2)
    disponibles: Optional[set[str]] = None
    try:
        prix = json.loads(http.get(BINANCE_PRIX))
        disponibles = {x["symbol"][:-4] for x in prix if x["symbol"].endswith("USDT")}
    except Exception as err:  # noqa: BLE001
        print(f"Crypto : liste Binance indisponible ({err}).", file=sys.stderr)
    try:
        top = json.loads(http.get(COINGECKO, params={"vs_currency": "usd", "order": "market_cap_desc",
                                                      "per_page": 250, "page": 1}))
        classement = [c["symbol"].upper() for c in top]
        for c in top:
            NOMS.setdefault(f"{c['symbol'].upper()}/USDT", c["name"])
    except Exception as err:  # noqa: BLE001
        print(f"Crypto : classement CoinGecko indisponible ({err}), liste de secours.", file=sys.stderr)
        classement = CRYPTOS_SECOURS
    if disponibles is None:
        disponibles = set(CRYPTOS_SECOURS)
    out = []
    for c in classement:
        if c in STABLES or c in out or c not in disponibles:
            continue
        out.append(c)
        if len(out) == n:
            break
    return [f"{c}/USDT" for c in out]


# =============================================================================
# Barres : téléchargement et agrégation
# =============================================================================

MECHE_ABERRANTE = 3.0      # mèche plus de 3 fois au-delà du corps : cours erroné (vu sur SHIB chez Alpaca)


def _cadre(rows: list[dict]) -> pd.DataFrame:
    """Barres Alpaca -> [t, open, high, low, close]. Les mèches aberrantes (plus haut au-delà de 3 fois le
    haut du corps, plus bas en deçà du tiers du bas du corps) sont ramenées au corps : ce sont des cours
    erronés (ex. SHIB/USD fin février 2024, plus haut à 0,00386 pour un cours de 0,00002)."""
    if not rows:
        return pd.DataFrame(columns=["t", "open", "high", "low", "close"])
    df = pd.DataFrame(rows)
    o, c = df["o"].astype(float), df["c"].astype(float)
    haut_corps, bas_corps = np.maximum(o, c), np.minimum(o, c)
    h, l = df["h"].astype(float), df["l"].astype(float)   # Binance donne les prix en texte
    high = h.where(h <= MECHE_ABERRANTE * haut_corps, haut_corps)
    low = l.where(l >= bas_corps / MECHE_ABERRANTE, bas_corps)
    return pd.DataFrame({"t": pd.to_datetime(df["t"], utc=True), "open": o, "high": high, "low": low,
                         "close": c}).sort_values("t", ignore_index=True)


def binance_klines(http: ap.Http, symbole: str, intervalle: str, debut: pd.Timestamp,
                   fin: Optional[pd.Timestamp] = None) -> list[dict]:
    """Bougies Binance (« AAVE/USDT », intervalle « 1d », « 4h » ou « 5m ») de debut à fin, page par page
    (1 000 par page), au format des barres Alpaca ({t, o, h, l, c}) pour passer par _cadre."""
    paire = symbole.replace("/", "")
    debut_ms = int(pd.Timestamp(debut).timestamp() * 1000)
    fin_ms = int(pd.Timestamp(fin).timestamp() * 1000) if fin is not None else None
    out: list[dict] = []
    while True:
        params = {"symbol": paire, "interval": intervalle, "startTime": debut_ms, "limit": 1000}
        if fin_ms is not None:
            params["endTime"] = fin_ms
        page = json.loads(http.get(BINANCE_KLINES, params=params))
        out += [{"t": pd.Timestamp(k[0], unit="ms", tz="UTC").isoformat(), "o": k[1], "h": k[2], "l": k[3],
                 "c": k[4]} for k in page]
        if len(page) < 1000:
            return out
        debut_ms = page[-1][0] + 1


class _Cadence:
    """Espacement minimal entre deux requêtes, partagé par tous les fils (offre gratuite Alpaca :
    200 requêtes par minute pour tout le compte)."""

    def __init__(self, intervalle: float = 0.32):
        self.verrou = threading.Lock()
        self.prochain = 0.0
        self.intervalle = intervalle

    def attendre(self) -> None:
        with self.verrou:
            maintenant = time.monotonic()
            creneau = max(maintenant, self.prochain)
            self.prochain = creneau + self.intervalle
        if creneau > maintenant:
            time.sleep(creneau - maintenant)


CADENCE = _Cadence()
_fil = threading.local()


@dataclass
class HttpCadence(ap.Http):
    cadence: Optional[_Cadence] = None

    def request(self, *args, **kwargs) -> bytes:
        if self.cadence is not None:
            self.cadence.attendre()
        return super().request(*args, **kwargs)


CADENCE_BINANCE = _Cadence(0.1)


def http_binance() -> ap.Http:
    """Client sans clé pour les données publiques de Binance (les clés Alpaca n'y sont jamais envoyées)."""
    if not hasattr(_fil, "binance"):
        _fil.binance = HttpCadence(headers={"Accept": "application/json", "User-Agent": "TCT-Model/1.0"},
                                   min_interval=0.0, cadence=CADENCE_BINANCE)
    return _fil.binance


def http_du_fil() -> ap.Http:
    """Client Alpaca propre au fil d'exécution, cadencé avec les autres fils."""
    if not hasattr(_fil, "http"):
        base = ap.alpaca_http()
        _fil.http = HttpCadence(headers=dict(base.headers), min_interval=0.0, cadence=CADENCE)
    return _fil.http


def _iso(ts: pd.Timestamp) -> str:
    return pd.Timestamp(ts).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def journalier_actions(rows: list[dict]) -> pd.DataFrame:
    """Barres journalières Alpaca -> [start, end, open, high, low, close] : séance 9 h 30 - 16 h (New York)."""
    df = _cadre(rows)
    jour = df["t"].dt.tz_convert(NY).dt.normalize()
    df["start"] = (jour + pd.Timedelta(minutes=OUVERTURE)).dt.tz_convert("UTC")
    df["end"] = (jour + pd.Timedelta(minutes=FERMETURE)).dt.tz_convert("UTC")
    return df[["start", "end", "open", "high", "low", "close"]]


def seance_actions(df: pd.DataFrame) -> pd.DataFrame:
    """Garde les barres intraday de la séance régulière (9 h 30 - 16 h, New York)."""
    if df.empty:
        return df
    loc = df["t"].dt.tz_convert(NY)
    m = loc.dt.hour * 60 + loc.dt.minute
    return df[(m >= OUVERTURE) & (m < FERMETURE)].reset_index(drop=True)


def agreger(df: pd.DataFrame, minutes: int, actions: bool) -> pd.DataFrame:
    """Barres fines [t, open, high, low, close] -> barres de `minutes` minutes [start, end, ...].
    Actions : ancrées sur l'ouverture de 9 h 30 (comme TradingView), coupées à 16 h. Crypto : UTC."""
    cols = ["start", "end", "open", "high", "low", "close"]
    if df.empty:
        return pd.DataFrame(columns=cols)
    if actions:
        loc = df["t"].dt.tz_convert(NY)
        jour = loc.dt.normalize()
        m = loc.dt.hour * 60 + loc.dt.minute
        debut = jour + pd.to_timedelta(OUVERTURE + ((m - OUVERTURE) // minutes) * minutes, unit="min")
        fin = debut + pd.Timedelta(minutes=minutes)
        cloture = jour + pd.Timedelta(minutes=FERMETURE)
        fin = fin.where(fin <= cloture, cloture).dt.tz_convert("UTC")
        cle = debut.dt.tz_convert("UTC")
    else:
        cle = df["t"].dt.floor(f"{minutes}min")
        fin = cle + pd.Timedelta(minutes=minutes)
    g = pd.DataFrame({"start": cle, "end": fin, "open": df["open"], "high": df["high"], "low": df["low"],
                      "close": df["close"]}).groupby("start", sort=True)
    out = g.agg(end=("end", "max"), open=("open", "first"), high=("high", "max"), low=("low", "min"),
                close=("close", "last")).reset_index()
    return out[cols]


def hebdomadaire(jour: pd.DataFrame, actions: bool) -> pd.DataFrame:
    """Barres journalières -> hebdomadaires (semaine du lundi). Fin nominale : vendredi 16 h (actions)
    ou lundi suivant 0 h UTC (crypto), pour ne garder que les semaines terminées."""
    cols = ["start", "end", "open", "high", "low", "close"]
    if jour.empty:
        return pd.DataFrame(columns=cols)
    ref = jour["start"].dt.tz_convert(NY) if actions else jour["start"]
    lundi = (ref.dt.normalize() - pd.to_timedelta(ref.dt.day_of_week, unit="D"))
    if actions:
        fin = (lundi + pd.Timedelta(days=4, minutes=FERMETURE)).dt.tz_convert("UTC")
    else:
        fin = lundi + pd.Timedelta(days=7)
    g = pd.DataFrame({"semaine": lundi, "start": jour["start"], "end": fin, "open": jour["open"],
                      "high": jour["high"], "low": jour["low"], "close": jour["close"]}).groupby("semaine", sort=True)
    out = g.agg(start=("start", "first"), end=("end", "max"), open=("open", "first"), high=("high", "max"),
                low=("low", "min"), close=("close", "last")).reset_index(drop=True)
    return out[cols]


def terminees(df: pd.DataFrame, maintenant: pd.Timestamp) -> pd.DataFrame:
    return df[df["end"] <= maintenant].reset_index(drop=True)


@dataclass
class Actif:
    """Un actif et ses barres. Les barres fines (5 min) sont téléchargées à la demande, fenêtre par
    fenêtre, quand une zone ou une liquidité n'est pas trouvée en unité de temps plus haute."""

    symbole: str
    crypto: bool
    jour: pd.DataFrame                      # [start, end, open, high, low, close]
    h4: pd.DataFrame
    maintenant: pd.Timestamp
    http: Optional[ap.Http] = None
    _cinq: list = field(default_factory=list)   # [(ut, debut, fin, DataFrame)] déjà téléchargés
    _series: dict = field(default_factory=dict)
    telechargements: int = 0

    def serie(self, ut: str) -> pd.DataFrame:
        """Série complète (bougies terminées) d'une unité de temps : W, D ou 4h (le scanner n'utilise plus que D ; 4h et moins servent aux zones)."""
        if ut not in self._series:
            if ut == "W":
                df = hebdomadaire(self.jour, not self.crypto)
            elif ut in ms.JOURS_VUE:                 # 2D, 3D, 5D (méthode du 17/12/2026)
                df = ms.bougies_n_jours(self.jour, ms.JOURS_VUE[ut], self.crypto)
            elif ut == "M":
                df = ms.bougies_mois(self.jour, self.crypto, NY)
            elif ut == "D":
                df = self.jour
            elif ut == "8h":                         # cryptos (29/12/2026) : bougies de 0 h, 8 h et 16 h UTC
                df = agreger(self.h4.rename(columns={"start": "t"}), 480, False) if self.crypto else self.h4.iloc[:0]
            else:
                df = self.h4
            self._series[ut] = terminees(df, self.maintenant)
        return self._series[ut]

    def _barres_5m(self, debut: pd.Timestamp, fin: pd.Timestamp) -> pd.DataFrame:
        for u, d, f, df in self._cinq:
            if u == "5m-brut" and d <= debut and fin <= f:
                return df[(df["t"] >= debut) & (df["t"] < fin)]
        if self.http is None or (fin - debut).days > MAX_FENETRE_5M:
            return pd.DataFrame(columns=["t", "open", "high", "low", "close"])
        if debut >= self.maintenant - pd.Timedelta(days=BLOC_5M_JOURS):
            # fenêtre récente : un seul bloc de 5 min des derniers jours, réutilisé ensuite
            d, f = self.maintenant - pd.Timedelta(days=BLOC_5M_JOURS + 1), self.maintenant
        else:
            d, f = debut - pd.Timedelta(days=1), min(fin + pd.Timedelta(days=1), self.maintenant)
        params = {"timeframe": "5Min", "start": _iso(d), "end": _iso(f)}
        self.telechargements += 1
        if self.crypto:
            df = _cadre(binance_klines(http_binance(), self.symbole, "5m", d, f))
        else:
            rows = ap.alpaca_query(self.http, "bars", [self.symbole], {**params, "adjustment": AJUSTEMENT})
            df = seance_actions(_cadre(rows.get(self.symbole, [])))
        self._cinq.append(("5m-brut", d, f, df))
        return df[(df["t"] >= debut) & (df["t"] < fin)]

    def barres(self, ut: str, debut: pd.Timestamp, fin: pd.Timestamp) -> pd.DataFrame:
        """Bougies terminées de l'unité de temps `ut` qui commencent dans [debut, fin)."""
        if ut in MINUTES and ut != "4h":
            par_jour = 24 * 60 / MINUTES[ut] if self.crypto else (FERMETURE - OUVERTURE) / MINUTES[ut]
            if (fin - debut).total_seconds() / 86400 * par_jour > MAX_BOUGIES_FENETRE:
                return pd.DataFrame(columns=["start", "end", "open", "high", "low", "close"])
        if ut in ("W", "D", "8h") or ut in ms.JOURS_VUE:
            df = self.serie(ut)
        elif ut == "4h" and not self.h4.empty and self.h4["start"].iloc[0] <= debut:
            df = self.serie("4h")
        elif self.crypto:
            df = self._barres_binance(ut, debut, fin)   # Binance donne chaque unité de temps directement
        else:
            cinq = self._barres_5m(debut, fin)
            df = terminees(agreger(cinq, MINUTES[ut], not self.crypto), self.maintenant)
        return df[(df["start"] >= debut) & (df["start"] < fin)].reset_index(drop=True)

    def _barres_binance(self, ut: str, debut: pd.Timestamp, fin: pd.Timestamp) -> pd.DataFrame:
        """Crypto : bougies Binance de l'unité de temps demandée (1h, 30 min…), sans passer par le 5 min
        (jusqu'à 12 fois moins de bougies à télécharger), gardées pour les fenêtres suivantes. Le 3h et le 45 min
        n'existent pas chez Binance : ils sont faits à partir du 1h et du 15 min (bougies de 0 h, 3 h, 6 h… et de
        0 h, 0 h 45, 1 h 30… UTC, comme TradingView)."""
        if ut in ("3h", "45m"):
            fines = self._barres_binance("1h" if ut == "3h" else "15m", debut, fin)
            return terminees(agreger(fines.rename(columns={"start": "t"})[["t", "open", "high", "low", "close"]],
                                     MINUTES[ut], False), self.maintenant)
        for u, d, f, df in self._cinq:
            if u == ut and d <= debut and fin <= f:
                return df
        if (fin - debut).days > MAX_FENETRE_5M:
            return pd.DataFrame(columns=["start", "end", "open", "high", "low", "close"])
        bloc = pd.Timedelta(minutes=MINUTES[ut] * MAX_BOUGIES_FENETRE)
        if debut >= self.maintenant - bloc:
            # fenêtre récente : un seul bloc des 3 000 dernières bougies, réutilisé ensuite
            d, f = self.maintenant - bloc - pd.Timedelta(days=1), self.maintenant
        else:
            d, f = debut - pd.Timedelta(days=1), min(fin + pd.Timedelta(days=1), self.maintenant)
        self.telechargements += 1
        brut = _cadre(binance_klines(http_binance(), self.symbole, ut, d, f))
        df = terminees(brut.assign(start=brut["t"], end=brut["t"] + pd.Timedelta(minutes=MINUTES[ut]))
                       [["start", "end", "open", "high", "low", "close"]], self.maintenant)
        self._cinq.append((ut, d, f, df))
        return df


def charger_actifs(actions: list[str], cryptos: list[str], maintenant: pd.Timestamp,
                   lot: int = 100, lot_4h: int = 20) -> list[Actif]:
    """Télécharge le journalier et le 4 heures de tout l'univers (requêtes groupées, en parallèle)."""
    http = http_du_fil()
    debut_4h = _iso(maintenant - pd.Timedelta(days=HISTO_4H_JOURS))
    jours: dict[str, pd.DataFrame] = {}
    for i in range(0, len(actions), lot):
        paquet = actions[i:i + lot]
        brut = ap.alpaca_query(http, "bars", paquet, {"timeframe": "1Day", "start": DEBUT_JOUR_ACTIONS,
                                                      "adjustment": AJUSTEMENT})
        jours.update({s: journalier_actions(rows) for s, rows in brut.items() if rows})
        print(f"Cours journaliers des actions : {min(i + lot, len(actions))}/{len(actions)}", flush=True)

    def quatre_heures(paquet: list[str]) -> dict[str, pd.DataFrame]:
        brut = ap.alpaca_query(http_du_fil(), "bars", paquet, {"timeframe": "30Min", "start": debut_4h,
                                                               "adjustment": AJUSTEMENT})
        return {s: agreger(seance_actions(_cadre(rows)), 240, actions=True) for s, rows in brut.items()}

    h4s: dict[str, pd.DataFrame] = {}
    paquets = [actions[i:i + lot_4h] for i in range(0, len(actions), lot_4h)]
    with ThreadPoolExecutor(TRAVAILLEURS) as ex:
        for k, res in enumerate(ex.map(quatre_heures, paquets), 1):
            h4s.update(res)
            if k % 5 == 0 or k == len(paquets):
                print(f"Cours 4h des actions : {min(k * lot_4h, len(actions))}/{len(actions)}", flush=True)
    vide = pd.DataFrame(columns=["start", "end", "open", "high", "low", "close"])
    out: list[Actif] = []
    for s in actions:
        if s not in jours:
            print(f"{s} : aucun cours Alpaca, ignoré.", file=sys.stderr)
            continue
        out.append(Actif(s, False, jours[s], h4s.get(s, vide), maintenant, http))
    if cryptos:
        hb = http_binance()
        for s in cryptos:
            try:
                dj = _cadre(binance_klines(hb, s, "1d", pd.Timestamp(DEBUT_JOUR_CRYPTO, tz="UTC")))
                d4 = _cadre(binance_klines(hb, s, "4h", maintenant - pd.Timedelta(days=HISTO_4H_CRYPTO)))
            except Exception as err:  # noqa: BLE001
                print(f"{s} : cours Binance indisponibles ({err}), ignoré.", file=sys.stderr)
                continue
            if dj.empty:
                print(f"{s} : aucun cours Binance, ignoré.", file=sys.stderr)
                continue
            dj = dj.assign(start=dj["t"], end=dj["t"] + pd.Timedelta(days=1))
            d4 = d4.assign(start=d4["t"], end=d4["t"] + pd.Timedelta(hours=4))
            cols = ["start", "end", "open", "high", "low", "close"]
            out.append(Actif(s, True, dj[cols], d4[cols], maintenant, hb))
        print(f"Cours des cryptos : {len(cryptos)}", flush=True)
    return out


# =============================================================================
# Analyse
# =============================================================================

def _date(ts) -> str:
    return pd.Timestamp(ts).tz_convert(NY).strftime("%d/%m/%Y") if ts is not None and not pd.isna(ts) else ""


def _jour_iso(ts) -> str:
    return pd.Timestamp(ts).tz_convert("UTC").strftime("%Y-%m-%d") if ts is not None else ""


def _quand(df: pd.DataFrame, barre: int, ut: str, crypto: bool) -> str:
    """Date d'une bougie, comme sur TradingView : « 03/11/26 » en W et D ; « 03/11/26 13h30 » en 4h
    (heure de New York pour une action, UTC pour une crypto)."""
    if barre < 0:
        return ""
    t = pd.Timestamp(df.at[barre, "start"])
    if ut == "W":
        t = t.tz_convert("UTC" if crypto else NY)
        return t.strftime("sem. %d/%m/%y")
    if ut in ("D", "2D", "3D", "5D", "M"):
        return t.tz_convert("UTC" if crypto else NY).strftime("%d/%m/%y")
    return t.tz_convert("UTC" if crypto else NY).strftime("%d/%m/%y %Hh%M")


def barre_de_la_touche(high, low, barres_touches: list, alerte: Optional[int], cote: str, n: int) -> Optional[int]:
    """Bougie du point extrême de la n-ième touche d'un côté (plus haut pour le haut, plus bas pour le bas),
    entre le début de la touche et le retour au milieu qui la suit (ou la touche suivante, ou la fin)."""
    if len(barres_touches) < n:
        return None
    debut = barres_touches[n - 1]
    if n == 2 and alerte is not None:
        fin = alerte
    elif len(barres_touches) > n:
        fin = barres_touches[n] - 1
    else:
        fin = len(high) - 1
    fin = max(fin, debut)
    seg = high[debut:fin + 1] if cote == "haut" else low[debut:fin + 1]
    return debut + int(np.argmax(seg) if cote == "haut" else np.argmin(seg))


def barre_extreme_apres(high, low, debut: Optional[int], milieu: float, cote: str,
                        jusqu_a: Optional[int] = None) -> Optional[int]:
    """Bougie du point extrême d'une touche qui commence à `debut` : plus haut (côté haut) ou plus bas
    (côté bas) jusqu'au retour du prix au milieu du range (ou jusqu'à la fin, ou jusqu'à la bougie
    `jusqu_a` : celle où le BOS est cassé, qui fixe le 3e point)."""
    if debut is None:
        return None
    fin = len(high) - 1 if jusqu_a is None else max(debut, min(jusqu_a, len(high) - 1))
    for j in range(debut, fin + 1):
        if (cote == "haut" and low[j] <= milieu) or (cote == "bas" and high[j] >= milieu):
            fin = j
            break
    seg = high[debut:fin + 1] if cote == "haut" else low[debut:fin + 1]
    return debut + int(np.argmax(seg) if cote == "haut" else np.argmin(seg))


def troisieme_trop_tard(b1: Optional[int], b2: Optional[int], derniere: int) -> bool:
    """Espace temps 2/3 - 1/3 (01/12/2026) : la 3e touche arrive en général deux fois plus vite après la 2e
    que la 2e après la 1re. Le modèle est abandonné quand l'attente depuis la 2e touche dépasse l'écart
    entre la 1re et la 2e (au-delà de 1/2 - 1/2). Compté en bougies, comme sur le graphique."""
    if b1 is None or b2 is None:
        return False
    return derniere - b2 > b2 - b1


VOLATILITE_BOUGIES = 20    # bougies pour la volatilité habituelle (écart-type des variations de clôture)


def volatilite(df: pd.DataFrame, n: int = VOLATILITE_BOUGIES) -> float:
    """Variation habituelle d'une bougie à l'autre : écart-type des variations de clôture (en log) des
    `n` dernières bougies (0,03 = 3 % par bougie)."""
    r = np.log(df["close"].astype(float)).diff().iloc[-n:].dropna()
    return float(r.std()) if len(r) >= 5 else np.nan


def chance_d_atteindre(cours: float, cible: float, cote: str, vol: float, bougies: float) -> float:
    """Chance que le prix touche `cible` dans les `bougies` à venir s'il bouge au hasard avec sa
    volatilité habituelle (principe de réflexion d'une marche au hasard : 2 × (1 − Φ(d / (σ √n))))."""
    if any(isinstance(x, float) and math.isnan(x) for x in (cours, cible, vol, bougies)):
        return np.nan
    if (cote == "bas" and cours <= cible) or (cote == "haut" and cours >= cible):
        return 1.0
    if bougies <= 0 or not (cours > 0 and cible > 0 and vol > 0):
        return 0.0
    return float(math.erfc(abs(math.log(cible / cours)) / (vol * math.sqrt(bougies)) / math.sqrt(2)))


GAIN_INTERESSANT = 0.30   # + 0,5 point quand le range fait au moins 30 % d'une extrémité à l'autre (17/12/2026)


def gain_du_range(cote: str, haut: float, bas: float) -> float:
    """Rendement d'une extrémité du range à l'autre : du bas au haut pour un achat (côté bas), du haut au
    bas pour une vente (côté haut)."""
    return haut / bas - 1 if cote == "bas" else 1 - bas / haut


def note_sur_5(chance: float, ecart: float, attente: float, gain: float = np.nan) -> float:
    """Note du modèle : la chance d'aller chercher la 3e touche dans le temps qui reste (jusqu'à l'écart
    1re → 2e touche), sur 5 ; un point de moins quand la 3e touche ne peut plus arriver dans le 1/3 (la
    prochaine bougie est déjà au-delà de la moitié de l'écart 1re → 2e) (01/12/2026). + 0,5 point si le
    range fait au moins 30 % d'une extrémité à l'autre, quel que soit l'actif : note jusqu'à 5,5 (17/12/2026)."""
    if any(isinstance(x, float) and math.isnan(x) for x in (chance, ecart, attente)):
        return np.nan
    note = math.floor(5 * chance + 0.5)
    if attente + 1 > ecart / 2:
        note -= 1
    note = float(max(0, min(5, note)))
    if gain >= GAIN_INTERESSANT:
        note += 0.5
    return note


def plus_recentes(df: pd.DataFrame, jour: Optional[pd.DataFrame]) -> pd.DataFrame:
    """Bougies D terminées après la dernière bougie terminée de la vue (la semaine en cours en vue W, par
    exemple) : le prix a pu bouger depuis (BE W, 18/12/2026)."""
    if jour is None or jour.empty or df.empty:
        return df.iloc[0:0]
    return jour[jour["start"] >= df["end"].iloc[-1]]


def cours_actuel(df: pd.DataFrame, jour: Optional[pd.DataFrame]) -> float:
    """Dernier cours connu : la clôture de la bougie terminée la plus récente, de la vue ou en D."""
    recentes = plus_recentes(df, jour)
    return float(recentes["close"].iloc[-1]) if len(recentes) else float(df["close"].iloc[-1])


SL_MAX = 0.15   # au-delà de 15 % entre l'entrée (le BOS) ou le cours et le point du stop, le SL est trop loin


def point_du_stop(cote: str, point2: float, point3: float) -> float:
    """Point sous lequel se place le stop (au-dessus pour une distribution) : le 3e point (21/12/2026 ; avant,
    depuis le 18/12/2026, le plus bas du 2e et du 3e point). Backtest : avec un R:R d'au moins 3, le stop sous le
    3e point rapporte plus (+905 $ contre +758 $ sur 1,9 an avec 2 280 $), au prix de gaps plus gros. Sans 3e
    point (3e touche pas encore faite) : le 2e."""
    return point2 if point3 is None or (isinstance(point3, float) and math.isnan(point3)) else point3


def trop_loin_du_stop(cote: str, cours: float, stop: float, sl_max: float = SL_MAX) -> bool:
    """Le cours est-il à plus de 15 % au-dessus du point du stop (en dessous pour une distribution) ?"""
    if any(isinstance(x, float) and math.isnan(x) for x in (cours, stop)) or stop <= 0 or cours <= 0:
        return False
    return cours / stop - 1 > sl_max if cote == "bas" else stop / cours - 1 > sl_max


def sl_trop_loin(cote: str, cours: float, bos: float, stop: float) -> bool:
    """Stop à plus de 15 % ? Mesuré depuis le prix d'entrée, le BOS (22/12/2026, comme dans le backtest), et depuis
    le cours. Avant, seulement depuis le cours : LINK 3D du 22/12/2026 était affiché (cours 7,70, stop 6,71)
    alors que son BOS (9,72) est 45 % au-dessus du stop."""
    return trop_loin_du_stop(cote, cours, stop) or trop_loin_du_stop(cote, bos, stop)


def point3_a_jour(cote: str, point3: float, df: pd.DataFrame, c: int, jour: Optional[pd.DataFrame], milieu: float,
                  bos: Optional[mr.Bos] = None) -> tuple[float, Optional[pd.Timestamp]]:
    """3e point avec les bougies D de la bougie en cours de la vue (22/12/2026) : si le prix est allé plus bas (plus
    haut pour une distribution) depuis la dernière bougie terminée de la vue, avant la cassure du BOS et avant le
    retour au 0,5, c'est le nouveau 3e point. DHI W du 22/12/2026 : 127,78 le 21/12, au lieu de 128,79 la semaine
    d'avant. Le jour de la cassure compte seulement s'il s'ouvre avant le BOS (comme dans le backtest).
    Renvoie (prix, début de la bougie D du nouveau point, ou None s'il n'a pas changé)."""
    bas, quand = cote == "bas", None
    suite = plus_recentes(df, jour)
    vus = df.iloc[c:]
    if suite.empty or ((vus["high"] >= milieu) if bas else (vus["low"] <= milieu)).any():
        return point3, None
    casse = bos.casse if bos is not None else None
    for b in suite.itertuples():
        if casse is not None and (b.start > casse or (b.start == casse
                                                      and not (b.open < bos.prix if bas else b.open > bos.prix))):
            break
        if (b.low < point3) if bas else (b.high > point3):
            point3, quand = float(b.low if bas else b.high), b.start
        if (b.high >= milieu) if bas else (b.low <= milieu):
            break
    return point3, quand


def bos_de_la_3e_touche(actif: "Actif", ut: str, df: pd.DataFrame, cote: str, cible: float, b2: int,
                        c: int, limite: Optional[float] = None) -> Optional[mr.Bos]:
    """BOS entre la 2e touche (bougie b2 de la vue) et la prise de liquidité (dans la bougie c, celle de la 3e
    touche), cherché de l'unité de la vue vers le 5 min ; cassé dès qu'une mèche le dépasse : dans l'unité du
    BOS jusqu'à la fin de la bougie c, puis sur les bougies D suivantes (18/12/2026). Le BOS doit être sous
    `limite` (0,5 du range depuis le 21/12/2026, 0,25 avant ; au-dessus pour une distribution)."""
    cascade = mr.cascade_du_bos(ut)
    bos = mr.niveau_bos(actif.barres, cascade, cote, df.at[b2, "start"], df.at[b2, "end"], df.at[c, "start"],
                        df.at[c, "end"], cible, limite=limite)
    if bos is None or bos.casse is not None:
        return bos
    # après les bougies regardées dans l'unité du BOS : bougies D (4h pour un range 4h ou 8h, dont la bougie finit en
    # cours de journée). Si le prix va plus bas sans casser le BOS, ce nouveau plus bas devient le 3e point et le BOS
    # est recherché à nouveau dans toute la cascade (19/12/2026)
    jour = actif.serie("4h" if ut in ms.VUES_FINES else "D").reset_index(drop=True)
    depart = bos.vu_jusqu_a if bos.vu_jusqu_a is not None else df.at[c, "end"]
    suite = np.flatnonzero((jour["start"] >= depart).to_numpy())
    if not len(suite):
        return bos
    fen = mr.Fenetres(actif.barres, df.at[b2, "start"] - pd.Timedelta(days=10), jour["end"].iat[-1])
    return mr.suivre_le_bos(bos, jour, int(suite[0]), cote,
                            lambda fin, vues=cascade: mr.chercher_bos(fen, vues, cote, df.at[b2, "start"], df.at[b2, "end"],
                                                                      df.at[c, "start"], fin, None, limite=limite), cascade)


def malus_cible(cote: str, cible: float, haut: float, bas: float, zone: Optional[float] = None) -> float:
    """1 point de note en moins quand la 3e touche vise une liquidité entre 0,25 et 0,5 du range (au-delà du quart
    côté touche ; 21/12/2026) : le modèle reste valide, mais il réussit moins souvent (backtest : 27 % de trades
    gagnés au lieu de 35 %). 0 sinon. Ne sert plus depuis le 01/01/2027 (liquidité limitée au 0,25), sauf si
    `LIMITE_LIQUIDITE` est remise à 0,5."""
    if any(isinstance(x, float) and math.isnan(x) for x in (cible, haut, bas)) or haut <= bas or not mr.malus():
        return 0.0
    if zone is not None and not mr.malus_zone() and abs(cible - zone) <= 1e-9 * abs(cible):
        return 0.0                                 # la cible est le bord de la zone (essai du 31/12/2026)
    pos = (cible - bas) / (haut - bas) if cote == "bas" else (haut - cible) / (haut - bas)
    return 1.0 if pos > mr.QUART_SEUIL + 1e-9 else 0.0


def _bord_zone(cote: str, zone) -> Optional[float]:
    """Bord de la zone le plus proche du milieu : le prix que vise la 3e touche quand elle vise la zone."""
    return None if zone is None else (zone.haut if cote == "bas" else zone.bas)


def note_touche_faite(ecart: float, delai: float, gain: float = np.nan) -> float:
    """3e touche faite à l'heure : 5/5 (la cible est atteinte), un point
    de moins si la touche est arrivée après le 1/3 du temps (`delai` bougies après la 2e touche), + 0,5 si
    le range fait au moins 30 % (17/12/2026)."""
    return note_sur_5(1.0, ecart, delai - 1, gain)


def decrire(actif: Actif, ut: str, df: pd.DataFrame, rng: mr.RangeTCT) -> dict:
    """Une ligne du rapport pour un range."""
    niv = mr.niveaux(rng.haut, rng.bas)
    # Cours : la dernière clôture D si elle est plus récente que la dernière bougie terminée de la vue
    # (en W, la semaine en cours compte déjà ; 18/12/2026)
    jour = actif.serie("D") if ut not in ("D",) + ms.VUES_FINES else None
    dernier = cours_actuel(df, jour)
    hauteur = rng.haut - rng.bas
    ligne = {
        "actif": actif.symbole, "classe": "crypto" if actif.crypto else "action", "ut": ut,
        "type_range": rng.type_range, "nom": nom(actif.symbole),
        "debut_impulsion": _jour_iso(df.at[rng.a.barre, "start"]), "prix_debut": rng.a.prix,
        "fin_impulsion": _jour_iso(df.at[rng.b.barre, "start"]), "prix_fin": rng.b.prix,
        "valide_le": _jour_iso(df.at[rng.validation, "end"]),
        "haut": rng.haut, "milieu": niv["0.5"], "bas": rng.bas, "ext_haut": niv["-0.3"], "ext_bas": niv["1.3"],
        "vivant": rng.vivant, "mort_le": _jour_iso(df.at[rng.mort, "end"]) if rng.mort is not None else "",
        "sens_mort": rng.sens_mort or "", "cours": dernier,
        "position": (rng.haut - dernier) / hauteur if hauteur > 0 else np.nan,   # 0 = haut, 1 = bas
        "taille": rng.taille,                                                     # 0,10 = 10 %
        "derniere_bougie": _jour_iso(df["end"].iloc[-1]),
        "haut_date": _quand(df, rng.barre_haut, ut, actif.crypto),
        "bas_date": _quand(df, rng.barre_bas, ut, actif.crypto),
        # les deux points du Zig Zag qui forment le range (avant toute extension), dans l'ordre du temps
        "range_premier": rng.a.type,
        "range_haut_prix": rng.cote_extreme("haut").prix, "range_bas_prix": rng.cote_extreme("bas").prix,
        "range_haut_date": _quand(df, rng.cote_extreme("haut").barre, ut, actif.crypto),
        "range_bas_date": _quand(df, rng.cote_extreme("bas").barre, ut, actif.crypto),
    }
    mv = rng.mouvement
    ligne.update({
        "mouvement_debut": _jour_iso(df.at[mv.debut, "start"]) if mv else "",
        "mouvement_prix_debut": mv.prix_debut if mv else np.nan,
        "mouvement_fin": _jour_iso(df.at[mv.fin, "start"]) if mv else "",
        "mouvement_prix_fin": mv.prix_fin if mv else np.nan,
        "mouvement_pct": mv.pourcent if mv else np.nan,
        "mouvement_fois": mv.fois if mv else np.nan,
    })
    vol = volatilite(df)
    for cote in mr.COTES:
        s: mr.Cote = rng.cotes[cote]
        # haut et bas pour ce côté : l'extrême de la 2e touche s'il n'est pas encore validé (NIVEAUX_RANGE_DEVIE)
        rh = rng.haut if s.devie is None or cote == "bas" else s.devie
        rb = rng.bas if s.devie is None or cote == "haut" else s.devie
        seuil = s.seuil or mr.Seuil()
        ligne[f"{cote}_touches"] = s.touches
        b2 = barre_de_la_touche(df["high"].values, df["low"].values, s.barres_touches, s.alerte, cote, 2)
        ligne[f"{cote}_touche2_date"] = _quand(df, b2, ut, actif.crypto) if b2 is not None else ""
        b1 = s.barres_touches[0] if s.barres_touches else None
        ligne[f"{cote}_ecart_touches_12"] = b2 - b1 if b1 is not None and b2 is not None else np.nan  # bougies
        ligne[f"{cote}_attente_3e"] = len(df) - 1 - b2 if b2 is not None else np.nan                    # bougies
        ligne[f"{cote}_trop_tard"] = s.touches == 2 and troisieme_trop_tard(b1, b2, len(df) - 1)
        # note sur 5 : seulement pour un côté qui attend sa 3e touche
        e, a = ligne[f"{cote}_ecart_touches_12"], ligne[f"{cote}_attente_3e"]
        attend = s.touches == 2 and b1 is not None and b2 is not None
        cible = seuil.prix(cote, rh if cote == "haut" else rb, (rh + rb) / 2) if attend else np.nan
        chance = chance_d_atteindre(dernier, cible, cote, vol, e - a) if attend else np.nan
        ligne[f"{cote}_cible_3e"] = cible
        ligne[f"{cote}_bougies_restantes"] = e - a if attend else np.nan
        ligne[f"{cote}_volatilite"] = vol
        ligne[f"{cote}_chance_3e"] = chance
        gain = gain_du_range(cote, rh, rb)
        ligne[f"{cote}_range_haut"], ligne[f"{cote}_range_bas"] = rh, rb      # range vu de ce côté
        ligne[f"{cote}_gain"] = gain
        ligne[f"{cote}_note"] = (max(0.0, note_sur_5(chance, e, a, gain) - malus_cible(cote, cible, rh, rb, _bord_zone(cote, seuil.zone)))
                                 if attend else np.nan)
        # 3e touche faite à l'heure : le modèle reste affiché (18/12/2026). La touche est datée au point le plus
        # bas (ou le plus haut) qui suit, jusqu'au retour au 0,5 ou jusqu'à la cassure du BOS, qui fixe ce point
        # (règle 16 ; AXON 3D). BOS = sommet le plus bas après le plus haut, entre la 2e touche et le 3e point (19/12) ; cassé
        # par une mèche. Caché si le BOS ou le cours est à plus de 15 % au-dessus du stop, le 3e point (22/12/2026 ;
        # avant : le plus bas du 2e et du 3e point). Le 0,25 ne sert plus qu'à la liquidité.
        c = s.complet
        hv, lv = df["high"].values, df["low"].values
        milieu = (rh + rb) / 2
        b3 = barre_extreme_apres(hv, lv, c, milieu, cote)
        a_l_heure = (s.touches >= mr.TOUCHES_MODELE and c is not None and b1 is not None and b2 is not None
                     and b3 - b2 <= b2 - b1)
        bos, cible3, jour3 = None, np.nan, None
        if a_l_heure:
            cible3 = seuil.prix(cote, rb if cote == "bas" else rh, milieu)
            quart = mr.niveau_cote(rh, rb, cote, mr.LIMITE_BOS)
            bos = bos_de_la_3e_touche(actif, ut, df, cote, cible3, b2, c, quart)
            if bos is not None and bos.casse is not None:
                jb = int(np.searchsorted(df["start"].values, np.datetime64(bos.casse.tz_convert("UTC").tz_localize(None)),
                                         side="right")) - 1
                b3 = barre_extreme_apres(hv, lv, c, milieu, cote, jusqu_a=jb)
                a_l_heure = b3 - b2 <= b2 - b1
        ligne[f"{cote}_cible_touche3"] = cible3          # prix visé par la 3e touche (zone, liquidité ou extrême)
        prix_point = df["low"] if cote == "bas" else df["high"]
        p2 = float(prix_point.iloc[b2]) if b2 is not None else np.nan
        p3 = float(prix_point.iloc[b3]) if b3 is not None and c is not None else np.nan
        ligne[f"{cote}_touche2_prix"], ligne[f"{cote}_touche3_prix"] = p2, p3
        casse = bos is not None and bos.casse is not None
        if a_l_heure:
            p3, nouveau = point3_a_jour(cote, p3, df, c, jour, milieu, bos)
            ligne[f"{cote}_touche3_prix"] = p3
            if nouveau is not None and not casse:        # 3e point dans la bougie en cours de la vue
                b3, jour3 = len(df), nouveau
                a_l_heure = b3 - b2 <= b2 - b1
        stop = point_du_stop(cote, p2, p3)
        ligne[f"{cote}_stop"] = stop
        ligne[f"{cote}_bos"] = bos.prix if bos else np.nan
        ligne[f"{cote}_bos_ut"] = bos.ut if bos else ""
        ligne[f"{cote}_bos_date"] = _date(bos.debut) if bos else ""
        ligne[f"{cote}_bos_casse_le"] = _date(bos.casse) if casse else ""
        # version A (essai du 19/12/2026) : le BOS doit casser avant la fin du temps (2e touche + écart 1re → 2e)
        ligne[f"{cote}_bos_hors_temps"] = bool(a_l_heure and bos is not None and not casse
                                               and len(df) - 1 - b2 > b2 - b1)
        trop_loin = a_l_heure and sl_trop_loin(cote, dernier, bos.prix if bos else np.nan, stop)
        ligne[f"{cote}_sl_trop_loin"] = trop_loin
        touchee = a_l_heure and not trop_loin
        ligne[f"{cote}_touche3_en_cours"] = touchee
        date3 = ("" if b3 is None else _quand(df, b3, ut, actif.crypto) if jour3 is None
                 else jour3.tz_convert("UTC" if actif.crypto else NY).strftime("%d/%m/%y"))
        ligne[f"{cote}_touche3_date"] = date3
        if touchee:
            ligne[f"{cote}_chance_3e"] = 1.0
            ligne[f"{cote}_note"] = max(0.0, note_touche_faite(e, b3 - b2, gain) - malus_cible(cote, cible3, rh, rb, _bord_zone(cote, seuil.zone)))
        ligne[f"{cote}_complet_le"] = date3
        ligne[f"{cote}_retour_milieu"] = s.arme
        ligne[f"{cote}_alerte_le"] = _jour_iso(df.at[s.alerte, "end"]) if s.alerte is not None else ""
        ligne[f"{cote}_alerte_ts"] = df.at[s.alerte, "end"] if s.alerte is not None else None
        z, lq = seuil.zone, seuil.liquidite
        ligne[f"{cote}_zone_bas"] = z.bas if z else np.nan
        ligne[f"{cote}_zone_haut"] = z.haut if z else np.nan
        ligne[f"{cote}_zone_ut"] = z.ut if z else ""
        ligne[f"{cote}_zone_ts"] = z.debut if z else None        # « _ts » : pas écrit dans ranges.csv
        ligne[f"{cote}_touche3_ts"] = df.at[c, "start"] if c is not None else None   # bougie de la prise de la cible
        ligne[f"{cote}_liquidite"] = lq.prix if lq else np.nan
        ligne[f"{cote}_liquidite_ut"] = lq.ut if lq else ""
    return ligne


def analyser_actif(actif: Actif, recent_jours: int = JOURS_ALERTE, uts: Iterable[str] = UTS,
                   mouvement_min: Optional[float] = mr.MOUVEMENT_MIN, methode: bool = True) -> list[dict]:
    """Ranges vivants (et morts récemment) de l'actif, avec leurs touches, sur chaque unité de temps ;
    plus les ranges de la méthode du 17/12/2026 (sans BOS), chacun sur sa vue (D, 2D, 3D, 5D, W ou M)."""
    lignes = []
    limite = actif.maintenant - pd.Timedelta(days=recent_jours)
    for ut in uts:
        df = actif.serie(ut)
        if len(df) < 30:
            continue
        o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        pivots = mr.zigzag(h, l, c, o)
        # vue D : ranges qui partent du plus bas d'une forte baisse (alerte « après forte baisse »)
        fortes = mr.creux_apres_forte_baisse(pivots, c, recul=mr.RECUL_JAMBES.get(ut)) if ut == "D" else {}

        def seuils(rng: mr.RangeTCT, df=df, ut=ut):
            if rng.mort is not None and df.at[rng.mort, "end"] < limite:
                return None
            return mr.seuils_du_range(rng, df, ut, actif.barres)

        def recalcul(cote, barre_extreme, barre_milieu, haut, bas, df=df, ut=ut):
            return mr.seuil_cote(df, ut, actif.barres, cote, barre_extreme, barre_milieu, haut, bas)

        # Un range par jambe du Zig Zag : des ranges dans des ranges, chacun suivi pour lui-même
        for rng in mr.ranges_par_jambe(df, pivots=pivots, seuils=seuils, recalcul=recalcul,
                                       recul=mr.RECUL_JAMBES.get(ut), mouvement_min=mouvement_min or mr.MOUVEMENT_MIN):
            if rng.vivant or df.at[rng.mort, "end"] >= limite:
                ln = decrire(actif, ut, df, rng)
                fb = fortes.get(rng.a.barre)
                ln["forte_baisse"] = fb[3] if fb is not None and rng.b.barre == fb[2].barre else np.nan
                # BOS qui valide le range : après le bas du range, passage au-dessus du sommet d'avant ce bas
                for cote, sens in (("bas", "haussier"), ("haut", "baissier")):
                    j = mr.bos_du_range(rng, pivots, h, l, cote)
                    ln[f"bos_{sens}_le"] = _quand(df, j, ut, actif.crypto) if j is not None else ""
                lignes.append(ln)
    if methode:
        lignes += ranges_de_la_methode(actif, limite)
    return lignes


def caler_sur_le_jour(h4: pd.DataFrame, jour: pd.DataFrame) -> pd.DataFrame:
    """Actions : bougies 4h dont le plus haut et le plus bas de chaque séance sont ceux de la bougie D (les 30 min
    d'Alpaca s'en écartent parfois d'un centime). Sans cela, un range vu en 4h et en D n'aurait pas les mêmes prix :
    il serait compté deux fois et ne monterait pas de vue (29/12/2026)."""
    if h4.empty or jour.empty:
        return h4
    x = h4.reset_index(drop=True).copy()
    cle = x["start"].dt.tz_convert(NY).dt.normalize()
    d = jour.set_index(jour["start"].dt.tz_convert(NY).dt.normalize())
    d = d[~d.index.duplicated()]
    for col, choix in (("high", "idxmax"), ("low", "idxmin")):
        barres = getattr(x.groupby(cle)[col], choix)()          # la bougie 4h du plus haut (bas) de chaque séance
        barres = barres[barres.index.isin(d.index)]
        x.loc[barres.to_numpy(), col] = d.loc[barres.index, col].to_numpy(float)
    x["high"] = x[["open", "high", "close"]].max(axis=1)
    x["low"] = x[["open", "low", "close"]].min(axis=1)
    return x


def ranges_de_la_methode(actif: Actif, limite: pd.Timestamp, recul: int = ms.RECUL,
                         fines: tuple = ms.VUES_FINES) -> list[dict]:
    """Méthode du 17/12/2026 (sans BOS, methode_simple.py) : baisse (ou hausse) de plus de 10 %, range du
    point le plus bas (ou haut) au rebond, validé au retour au 0,5, suivi sur la vue la plus haute où il
    reste visible. Vivants, ou morts depuis moins de `limite`. `recul` : bougies D où l'on cherche le premier
    point (backtest sur plus de 2 ans). `fines` : vues sous le D, 4h et 8h (29/12/2026 ; 8h : cryptos)."""
    series = {ut: actif.serie(ut) for ut in ms.VUES}
    if "8h" in fines and actif.crypto:
        series["8h"] = actif.serie("8h")
    series["4h"] = actif.serie("4h")                 # ordre dans une bougie D (retour au 0,5 par la mèche)
    if "4h" in fines and not actif.crypto:
        series["4h"] = caler_sur_le_jour(series["4h"], series["D"])

    def seuils_vue(ut, df):
        def seuils(rng: mr.RangeTCT):
            if rng.mort is not None and df.at[rng.mort, "end"] < limite:
                return None
            return mr.seuils_du_range(rng, df, ut, actif.barres)
        return seuils

    def recalcul_vue(ut, df):
        def recalcul(cote, barre_extreme, barre_milieu, haut, bas):
            return mr.seuil_cote(df, ut, actif.barres, cote, barre_extreme, barre_milieu, haut, bas)
        return recalcul

    lignes = []
    for ut, rng, ampleur in ms.ranges_methode(series, seuils_vue, recalcul_vue, recul, fines):
        df = series[ut]
        if rng.vivant or df.at[rng.mort, "end"] >= limite:
            ln = decrire(actif, ut, df, rng)
            ln["forte_baisse"] = np.nan
            ln["bos_haussier_le"] = ln["bos_baissier_le"] = ""
            ln["mouvement_10"] = ampleur              # baisse (ou hausse) avant le range : 0,13 = 13 %
            ln["vues_du_trait"] = ",".join(rng.vues)  # vues où le trait du Zig Zag existe (18/12/2026)
            ln["bos_debut"] = rng.bos_debut           # le range débute-t-il par un BOS ? (essai 18/12/2026)
            lignes.append(ln)
    return lignes


def alertes(lignes: list[dict], maintenant: pd.Timestamp, recent_jours: int = JOURS_ALERTE) -> list[dict]:
    """Alertes récentes (2e touche + retour au milieu) des ranges encore vivants."""
    out = []
    for ln in lignes:
        if not ln["vivant"]:
            continue
        for cote in mr.COTES:
            ts = ln[f"{cote}_alerte_ts"]
            if not cote_suivie(ln, cote) or ts is None or ts < maintenant - pd.Timedelta(days=recent_jours):
                continue
            ident = (f"{ln['actif']}|{ln['ut']}|{cote}|{ln['debut_impulsion']}|{ln['fin_impulsion']}"
                     f"|{ln.get('type_range', 'apres')}")
            out.append({**ln, "cote": cote, "modele": mr.MODELE[cote], "id": ident,
                        "alerte_le": ln[f"{cote}_alerte_le"], "touches": ln[f"{cote}_touches"]})
    return sorted(out, key=lambda a: (a["alerte_le"], a["ut"] == "W", a["ut"] == "D"), reverse=True)


# =============================================================================
# Rapport et notification
# =============================================================================

def _p(x: float) -> str:
    """Prix lisible (format français, chiffres significatifs selon l'ordre de grandeur)."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return ""
    dec = 2 if abs(x) >= 1 else (4 if abs(x) >= 0.01 else 8)
    return f"{x:,.{dec}f}".replace(",", " ").replace(".", ",")


def _zone_txt(ln: dict, cote: str) -> str:
    parts = []
    if ln[f"{cote}_zone_ut"]:
        parts.append(f"zone {_p(ln[f'{cote}_zone_bas'])}–{_p(ln[f'{cote}_zone_haut'])} ({ln[f'{cote}_zone_ut']})")
    if ln[f"{cote}_liquidite_ut"]:
        parts.append(f"liquidité {_p(ln[f'{cote}_liquidite'])} ({ln[f'{cote}_liquidite_ut']})")
    return " · ".join(parts) or "—"


def _mouvement_txt(ln: dict, court: bool = False) -> str:
    """« baisse -27,7 % (×4,9) du 02/03/2026 au 06/05/2026 » ; version courte : « après baisse -28 % »."""
    pct = ln.get("mouvement_pct")
    if pct is None or (isinstance(pct, float) and math.isnan(pct)):
        return ""
    sens = "hausse" if pct > 0 else "baisse"
    if court:
        return f"après {sens} {pct:+.0f} %".replace("-", "−")
    d0 = pd.Timestamp(ln["mouvement_debut"]).strftime("%d/%m/%Y")
    d1 = pd.Timestamp(ln["mouvement_fin"]).strftime("%d/%m/%Y")
    return (f"{sens} {pct:+.1f} % (×{ln['mouvement_fois']:.1f}) du {d0} au {d1}").replace(".", ",").replace("-", "−")


def _d(ln: dict, cote: str) -> str:
    """« (03/11/26) » : date du haut ou du bas du range, pour le retrouver vite sur le graphique."""
    quand = ln.get(f"{cote}_date")
    return f" ({quand})" if isinstance(quand, str) and quand else ""


TYPES_RANGE = {"baisse": "après une baisse de plus de 10 %", "hausse": "après une hausse de plus de 10 %",
               "apres": "après gros mouvement", "jambe": "dernière jambe d'un gros mouvement",
               "apres+jambe": "après un gros mouvement et dernière jambe du suivant", "": "range"}


def _type(ln: dict) -> str:
    t = ln.get("type_range", "")
    return TYPES_RANGE.get(t if isinstance(t, str) else "", "range")


def _dates(ln: dict) -> str:
    """« haut 06/11/26 04h00 · bas 06/11/26 20h00 » : bougies du haut et du bas du range."""
    return f"haut {ln.get('haut_date') or '?'} · bas {ln.get('bas_date') or '?'}"


def _range_txt(ln: dict) -> str:
    """« range : haut 15/07/26 09h30 → bas 29/07/26 13h30 » : les deux points du Zig Zag qui forment le
    range, dans l'ordre du temps (pas le haut ou le bas étendu)."""
    rh, rb = ln.get("range_haut_date"), ln.get("range_bas_date")
    if not (isinstance(rh, str) and rh and isinstance(rb, str) and rb):
        return _dates(ln)
    points = [("haut", rh), ("bas", rb)]
    if ln.get("range_premier") == "bas":
        points.reverse()
    return f"range : {points[0][0]} {points[0][1]} → {points[1][0]} {points[1][1]}"


def _touche2_txt(ln: dict, cote: str) -> str:
    """« · 2e touche en haut le 02/11/26 09h30 »."""
    quand = ln.get(f"{cote}_touche2_date")
    return f" · 2e touche en {cote} le {quand}" if isinstance(quand, str) and quand else ""


def _etendu(ln: dict, cote: str) -> str:
    """« (étendu) » quand le haut (ou le bas) a été décalé au-delà du point du Zig Zag."""
    p0 = ln.get(f"range_{cote}_prix")
    if p0 is None or (isinstance(p0, float) and math.isnan(p0)):
        return _d(ln, cote)
    return " (étendu)" if abs(ln[cote] - p0) > 1e-9 * abs(p0) else ""


def _note(ln: dict, cote: Optional[str]) -> float:
    """Note sur 5 du côté qui attend sa 3e touche (NaN si pas de note)."""
    v = ln.get(f"{cote}_note", np.nan) if cote else np.nan
    try:
        return float(v)
    except (TypeError, ValueError):
        return np.nan


def _note_txt(ln: dict, cote: Optional[str], prefixe: str = " · ") -> str:
    """« · note 2/5 », « · note 2,5/5 »."""
    n = _note(ln, cote)
    if math.isnan(n):
        return ""
    return f"{prefixe}note {int(n) if n == int(n) else str(n).replace('.', ',')}/5"


def modele_du_range(ln: dict) -> str:
    """Distribution si le haut a plus de touches que le bas, accumulation dans le cas inverse."""
    th, tb = ln["haut_touches"], ln["bas_touches"]
    return "distribution" if th > tb else "accumulation" if tb > th else "à définir"


def ligne_tableau(ln: dict, cote: str) -> str:
    icone = "📉" if cote == "haut" else "📈"
    pos = ln["position"]
    pos_txt = f"{pos:.2f}".replace(".", ",") if not math.isnan(pos) else ""
    t2 = ln.get(f"{cote}_touche2_date")
    touches = f"{ln[f'{cote}_touches']}" + (f" (2e le {t2})" if isinstance(t2, str) and t2 else "")
    note = _note_txt(ln, cote, prefixe="").removeprefix("note ") or "—"
    return (f"| {icone} **{ln['actif']}** ({ln.get('nom') or nom(ln['actif'])}) | {ln['ut']} · {_type(ln)} | {mr.MODELE[cote]} | {touches} | {note} | "
            f"{_date(ln.get(f'{cote}_alerte_ts')) or '—'} | {_p(ln['haut'])}{_etendu(ln, 'haut')} | {_p(ln['milieu'])} | "
            f"{_p(ln['bas'])}{_etendu(ln, 'bas')} | "
            f"{_p(ln['ext_haut'])} / {_p(ln['ext_bas'])} | {_zone_txt(ln, cote)} | {_p(ln['cours'])} ({pos_txt}) | "
            f"{_mouvement_txt(ln) or '—'} | {_range_txt(ln).removeprefix('range : ')} |")


ENTETE = ("| Actif | UT | Modèle | Touches | Note | Alerte | Haut (0) | Milieu (0,5) | Bas (1) | -0,3 / 1,3 | "
          "Zone · liquidité | Cours (position) | Gros mouvement avant | Range (points du Zig Zag) |\n"
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")


def rapport(lignes: list[dict], nouvelles: list[dict], maintenant: pd.Timestamp, n_actifs: int,
            erreurs: list[str], recent_jours: int = JOURS_ALERTE, methode: Optional[list[dict]] = None) -> str:
    vivants = [ln for ln in lignes if ln["vivant"]]
    a_signaler = alertes(lignes, maintenant, recent_jours)
    ids_nouvelles = {a["id"] for a in nouvelles}
    attente = []      # 2e touche faite, retour au milieu attendu
    actives = []      # alerte plus ancienne, range toujours vivant
    for ln in vivants:
        for cote in mr.COTES:
            if not cote_suivie(ln, cote):            # actions : pas de distribution
                continue
            t, arme, al = ln[f"{cote}_touches"], ln[f"{cote}_retour_milieu"], ln[f"{cote}_alerte_ts"]
            if t == 2 and not arme:
                attente.append((ln, cote))
            elif (al is not None and t == 2 and maintenant - pd.Timedelta(days=SUIVI_SIGNALES) <= al
                  < maintenant - pd.Timedelta(days=recent_jours)):
                actives.append((ln, cote))
    out = [
        "# Ranges — modèles d'accumulation et de distribution",
        "",
        f"_Mis à jour le {maintenant.tz_convert('Europe/Paris').strftime('%d/%m/%Y à %H h %M')} (Paris) — "
        f"{n_actifs} actifs (S&P 500, Euro Stoxx 50 coté à New York et cryptos), ranges en D : un range par jambe du Zig Zag, d'au moins 10 % ; "
        f"gros mouvement (au moins 3 fois un mouvement habituel) signalé. Actions Alpaca ajustées des "
        f"dividendes, séance de New York ; cryptos Binance (paires USDT) ; seules les bougies terminées comptent._",
        "",
        f"> {AVERTISSEMENT}",
        "",
        "## 📲 Notification : méthode du 17/12/2026 (sans BOS)",
        "",
        "_Baisse (ou hausse) de plus de 10 %, range du point le plus bas (ou haut) au rebond, validé au retour "
        "au 0,5 ; cherché à partir du 4h (8h pour les cryptos), vue la plus haute (4h, 8h, D, 2D, 3D, 5D, W) où il "
        "reste visible ; 2 touches + retour au "
        "0,5, 3e touche attendue. Les tableaux suivants gardent aussi les ranges des anciennes règles._",
        "",
    ]
    methode = sorted(methode or [], key=lambda ln: (-(_note(ln, cote_modele(ln)) if not math.isnan(
        _note(ln, cote_modele(ln))) else -1), ln["actif"]))
    out += ([ENTETE] + [ligne_tableau(ln, cote_modele(ln)) for ln in methode] if methode else ["Aucun."])
    out += ["", f"## 🔔 Alertes : 2 touches + retour au milieu ({recent_jours} derniers jours)", ""]
    if a_signaler:
        out += [ENTETE] + [ligne_tableau(a, a["cote"]) + (" 🆕" if a["id"] in ids_nouvelles else "")
                           for a in a_signaler]
    else:
        out.append("Aucune.")
    out += ["", "## ⏳ 2e touche faite, retour au milieu attendu", "",
            "_Pas encore d'alerte : elle partira si le prix revient au 0,5 sans tuer le range._", ""]
    out += ([ENTETE] + [ligne_tableau(ln, c) for ln, c in sorted(attente, key=lambda x: x[0]["actif"])]
            if attente else ["Aucun."])
    out += ["", f"## Modèles signalés ces {SUIVI_SIGNALES} derniers jours, 3e touche attendue", ""]
    out += ([ENTETE] + [ligne_tableau(ln, c) for ln, c in sorted(actives, key=lambda x: (x[0]["ut"], x[0]["actif"]))]
            if actives else ["Aucun."])
    par_ut = {ut: sum(1 for ln in vivants if ln["ut"] == ut) for ut in UTS}
    out += ["", "## Synthèse", "",
            f"- Ranges vivants : {', '.join(f'{n} en {ut}' for ut, n in par_ut.items())} "
            f"(détail de tous les ranges dans `ranges.csv`).",
            f"- Alertes des {recent_jours} derniers jours : {len(a_signaler)} (dont {len(nouvelles)} nouvelle(s)).",
            f"- 2e touche en attente du retour au milieu : {len(attente)}."]
    if erreurs:
        out += [f"- ⚠️ Actifs non analysés ({len(erreurs)}) : {', '.join(erreurs[:30])}"
                + (" …" if len(erreurs) > 30 else "")]
    out += ["", "## Comment lire", "",
            "- **Haut (0), Milieu (0,5), Bas (1)** : niveaux du retracement de Fibonacci du range, après "
            "décalage éventuel du haut ou du bas. **-0,3 / 1,3** : une clôture au-delà tue le range.",
            "- **Position** : où est le dernier cours dans le range (0 = au haut, 1 = au bas).",
            "- **Note (sur 5)** : chance que le prix aille chercher la 3e touche (zone, liquidité ou extrême, "
            "le plus proche du milieu) dans le temps qui reste, vu sa volatilité habituelle ; le temps qui "
            "reste va jusqu'à l'écart entre la 1re et la 2e touche. Un point de moins quand la 3e touche ne "
            "peut plus arriver dans le 1/3 (espace temps 2/3 - 1/3).",
            "- **Zone** : zone d'offre (distribution) ou de demande (accumulation) du haut (ou du bas) actuel "
            "du range, recalculée quand il se décale, avec "
            "l'unité de temps où elle a été trouvée. **Liquidité** : premier sommet (ou creux) intermédiaire "
            "entre la touche et le retour au milieu, situé entre 0 et 0,25 (ou 0,75 et 1).",
            "- **Gros mouvement avant** : la hausse ou la baisse (au moins 3 fois un mouvement habituel de "
            "l'actif) juste avant le range ; seul le premier range qui la suit est suivi.",
            "- **Deux ranges par gros mouvement** : « après le mouvement » (de sa fin à l'extrême de la première "
            "réaction) et « dernière jambe » (dernière jambe du Zig Zag qui le termine).",
            "- **Range** : dates des deux points qui ont formé le range, "
            "à reprendre dans l'outil Fibonacci de TradingView.",
            "- Règles complètes : `docs/REGLES.md`.", ""]
    return "\n".join(out)


def message_notification(nouvelles: list[dict], lien: Optional[str], max_lignes: int = 25) -> tuple[str, str]:
    """Titre et texte de la notification : une ligne par alerte, regroupées par unité de temps."""
    titre = (f"Ranges : {len(nouvelles)} modèle à 2 touches" if len(nouvelles) == 1
             else f"Ranges : {len(nouvelles)} modèles à 2 touches")
    blocs = []
    montrees = 0
    for ut in UTS:
        du_ut = sorted((a for a in nouvelles if a["ut"] == ut), key=lambda a: (a["cote"], a["actif"]))
        if not du_ut:
            continue
        lignes = [f"**{ut}**"]
        for a in du_ut:
            if montrees == max_lignes:
                break
            apres = _mouvement_txt(a, court=True)
            lignes.append(f"{a['actif'].split('/')[0]} · {a['modele']} · {_type(a)} · {_dates(a)}"
                          f"{' · ' + apres if apres else ''}")
            montrees += 1
        blocs.append("\n".join(lignes))
    if len(nouvelles) > montrees:
        blocs.append(f"… et {len(nouvelles) - montrees} autres dans le rapport.")
    if lien:
        blocs.append(f"Rapport complet (zones, liquidité, dates) : {lien}")
    return titre, "\n\n".join(blocs)


def message_ranges_en_cours(lignes: list[dict], maintenant: pd.Timestamp, titre: str = "Ranges en cours",
                            recent_jours: int = JOURS_ALERTE) -> tuple[str, str]:
    """Tous les ranges vivants, une ligne chacun avec les dates du haut et du bas, et les touches de chaque
    côté : 🔔 alerte récente (2 touches + retour au milieu), ⏳ touche en cours, retour au milieu attendu."""
    limite = maintenant - pd.Timedelta(days=recent_jours)

    def etat(ln, cote):
        t, arme, al = ln[f"{cote}_touches"], ln[f"{cote}_retour_milieu"], ln.get(f"{cote}_alerte_ts")
        if al is not None and not (isinstance(al, float) and math.isnan(al)) and pd.Timestamp(al) >= limite:
            return f"🔔{t}"
        return f"⏳{t}" if t >= 2 and not arme else str(t)

    vivants = [ln for ln in lignes if ln["vivant"]]
    blocs = []
    for ut in UTS:
        du_ut = sorted((ln for ln in vivants if ln["ut"] == ut), key=lambda ln: ln["actif"])
        if du_ut:
            blocs.append("\n".join([f"**{ut}**"] + [
                f"{ln['actif'].split('/')[0]} · {modele_du_range(ln)} · {_type(ln)} · {_dates(ln)} · "
                f"touches haut {etat(ln, 'haut')} / bas {etat(ln, 'bas')}" for ln in du_ut]))
    blocs.append("Distribution : plus de touches en haut · accumulation : plus de touches en bas "
                 "(modèle complet à la 3e touche)\n"
                 "🔔 2 touches + retour au milieu (alerte) · ⏳ touche en cours, retour au milieu attendu")
    return f"{titre} ({len(vivants)})", "\n\n".join(blocs)


def cle_range(ln: dict) -> str:
    """Identité d'un range d'un jour à l'autre."""
    return f"{ln['actif']}|{ln['ut']}|{ln.get('type_range', 'apres')}|{ln['debut_impulsion']}|{ln['fin_impulsion']}"


def cote_modele(ln: dict) -> Optional[str]:
    """Côté qui a fait 2 touches suivies d'un retour au milieu, l'autre côté n'en ayant qu'une, ou ayant
    déjà complété son modèle (3 touches) (« haut » = distribution, « bas » = accumulation) ; None sinon.
    Un côté dont la 3e touche tarde trop (espace temps 2/3 - 1/3 dépassé) n'est plus un modèle."""
    for cote, autre in (("haut", "bas"), ("bas", "haut")):
        if (ln[f"{cote}_touches"] == 2 and ln[f"{cote}_retour_milieu"]
                and (ln[f"{autre}_touches"] == 1 or ln[f"{autre}_touches"] >= mr.TOUCHES_MODELE)
                and ln.get(f"{cote}_alerte_ts") is not None
                and not ln.get(f"{cote}_trop_tard", False)):
            return cote
        # 3e touche faite à l'heure, stop pas trop loin : encore affiché, note 5/5 (17/12/2026)
        if (ln.get(f"{cote}_touche3_en_cours") and ln[f"{autre}_touches"] == 1
                and ln.get(f"{cote}_alerte_ts") is not None):
            return cote
    return None


def cote_suivie(ln: dict, cote: str) -> bool:
    """Actions : seulement l'accumulation (2 touches en bas). Cryptos : accumulation et distribution."""
    return ln.get("classe") == "crypto" or cote == "bas"


def modeles_en_cours(lignes: list[dict], range_min: float = mr.RANGE_MIN) -> list[dict]:
    """Ranges à envoyer : valides et vivants, d'au moins 10 % (extension comprise), avec 2 touches d'un
    côté suivies d'un retour au milieu et 1 touche de l'autre côté ; accumulations seulement pour les
    actions, accumulations et distributions pour les cryptos."""
    out = []
    for ln in lignes:
        cote = cote_modele(ln) if ln["vivant"] else None
        if cote is not None and cote_suivie(ln, cote) and ln.get("taille", 1.0) >= range_min:
            out.append(ln)
    return out


def messages_modeles(modeles: list[dict], maintenant: pd.Timestamp, veille: Optional[set] = None,
                     lien: Optional[str] = None, recent_jours: int = JOURS_ALERTE,
                     max_octets: int = 3700) -> list[tuple[str, str]]:
    """Notifications de la nuit, dans l'ordre de lecture : D d'abord, puis 4h. Un modèle par ligne,
    « BSX (Boston Scientific) · distribution · … », 🆕 devant ceux qui n'étaient pas dans la liste de la
    veille (en tête de chaque unité de temps). Chaque unité de temps a ses propres messages, découpés selon
    la limite de ntfy (4 096 octets par message) ; la légende et le lien du rapport sont dans le premier."""
    veille = veille or set()

    def ligne(ln):
        nouveau = "🆕 " if cle_range(ln) not in veille else ""
        cote = cote_modele(ln) or ("haut" if ln["haut_touches"] > ln["bas_touches"] else "bas")
        gros = f" · {_type(ln)}" if ln.get("type_range") else ""
        return (f"{nouveau}{ln['actif'].split('/')[0]} ({ln.get('nom') or nom(ln['actif'])}) · "
                f"{mr.MODELE[cote]} · {_range_txt(ln)}{_touche2_txt(ln, cote)}{gros}{_note_txt(ln, cote)}")

    legende = ("🆕 pas dans la liste d'hier · ranges valides d'au moins 10 % : 2 touches d'un côté suivies "
               "d'un retour au milieu, 1 touche de l'autre · modèle complet à la 3e touche")
    if lien:
        legende += f"\nRapport complet : {lien}"
    messages = []
    for ut in UTS:
        du_ut = sorted((ln for ln in modeles if ln["ut"] == ut),
                       key=lambda ln: (cle_range(ln) in veille, ln["actif"]))
        if not du_ut:
            continue
        lignes_ut = [ligne(ln) for ln in du_ut]
        reserve = 0 if messages else len(("\n\n" + legende).encode())   # légende dans le 1er message
        corps, courant = [], []
        for txt in lignes_ut:
            limite = max_octets - (0 if corps else reserve)
            if courant and len("\n".join(courant + [txt]).encode()) > limite:
                corps.append("\n".join(courant))
                courant = []
            courant.append(txt)
        corps.append("\n".join(courant))
        if not messages:
            corps[0] += "\n\n" + legende
        n_nouveaux = sum(cle_range(ln) not in veille for ln in du_ut)
        base = f"{ut} : {len(du_ut)} modèle{'s' if len(du_ut) > 1 else ''} (dont {n_nouveaux} 🆕)"
        messages += [(base if len(corps) == 1 else f"{base} — {i}/{len(corps)}", c)
                     for i, c in enumerate(corps, 1)]
    return messages


def modeles_forte_baisse(modeles: list[dict]) -> list[dict]:
    """Modèles en cours (vue D) dont le range part du plus bas d'une forte baisse, par une seule jambe."""
    return [ln for ln in modeles if ln["ut"] == "D" and pd.notna(ln.get("forte_baisse", np.nan))]


def sens_du_bos(cote: Optional[str]) -> str:
    """Accumulation (côté bas) : BOS haussier ; distribution (côté haut) : BOS baissier."""
    return "haussier" if cote == "bas" else "baissier"


def modeles_bos(modeles: list[dict]) -> list[dict]:
    """Modèles en cours (vue D) validés par un BOS (10/12/2026) : BOS haussier pour une accumulation,
    baissier pour une distribution, sur le range ou après lui."""
    out = []
    for ln in modeles:
        quand = ln.get(f"bos_{sens_du_bos(cote_modele(ln))}_le")
        if ln["ut"] == "D" and isinstance(quand, str) and quand:
            out.append(ln)
    return out


def _sens_et_touche(ln: dict, cote: Optional[str]) -> tuple[str, str]:
    """(« · distribution · vue W », « · 3e touche faite le 14/12/26 · BOS 49,81 ») ; « distribution » seulement
    pour une distribution (les actions sont toujours en accumulation)."""
    sens = " · distribution" if cote == "haut" else ""
    if ln.get("ut") not in (None, "D"):
        sens += f" · vue {ln['ut']}"                 # méthode du 17/12/2026 : la vue du range
    faite = ""
    if cote and ln.get(f"{cote}_touche3_en_cours"):
        faite = f" · 3e touche faite le {ln.get(f'{cote}_touche3_date')}"
        if ln.get(f"{cote}_bos_casse_le"):
            faite += f" · BOS cassé le {ln[f'{cote}_bos_casse_le'][:5]}"
        elif not (isinstance(ln.get(f"{cote}_bos"), float) and math.isnan(ln[f"{cote}_bos"])) and ln.get(f"{cote}_bos") is not None:
            faite += f" · BOS {_p(ln[f'{cote}_bos'])}"
    return sens, faite


def _note_d_hier(ln: dict, cote: Optional[str], hier: float) -> str:
    """« (hier 3/5) » si la note a changé depuis hier."""
    n = _note(ln, cote)
    if (isinstance(hier, float) and math.isnan(hier)) or math.isnan(n) or n == hier:
        return ""
    return f" (hier {_note_txt({'x_note': hier}, 'x', '').replace('note ', '')})"


def ligne_courte(ln: dict, cote: Optional[str], nouveau: str = "", hier: float = np.nan) -> str:
    """Ligne de notification (11/12/2026) : seulement le bas et le haut du range, et la note.
    « • 🆕 ABT (Abbott Laboratories) · bas 28/10/26 → haut 05/11/26 · note 4/5 »."""
    sens, faite = _sens_et_touche(ln, cote)
    return (f"• {nouveau}{ln['actif'].split('/')[0]} ({ln.get('nom') or nom(ln['actif'])}){sens} · "
            f"{_range_txt(ln).replace('range : ', '')}{faite}{_note_txt(ln, cote)}{_note_d_hier(ln, cote, hier)}")


def gras(texte: str) -> str:
    """Lettres et chiffres en gras Unicode (« DHI » -> « 𝗗𝗛𝗜 ») : s'affiche en gras sur tous les téléphones, même
    là où ntfy ne met pas en forme le Markdown."""
    def lettre(c):
        for debut, fin, gras_debut in (("A", "Z", 0x1D5D4), ("a", "z", 0x1D5EE), ("0", "9", 0x1D7EC)):
            if debut <= c <= fin:
                return chr(gras_debut + ord(c) - ord(debut))
        return c
    return "".join(map(lettre, texte))


def lignes_zone_liquidite(ln: dict, cote: Optional[str]) -> str:
    """Les niveaux où la 3e touche est attendue, avec la vue où ils ont été trouvés (29/12/2026) :
    « Zone de demande : 109,73 – 123,20 (vue W)
      Liquidité : 128,06 (vue D) » ; « zone d'offre » pour une distribution, « aucune » s'il n'y en a pas."""
    def niveau(cle: str, *prix: str) -> str:
        ut = ln.get(f"{cote}_{cle}_ut")
        if not (isinstance(ut, str) and ut):
            return "aucune"
        return f"{' – '.join(_p(ln[f'{cote}_{x}']) for x in prix)} (vue {ut})"
    zone = "Zone d'offre" if cote == "haut" else "Zone de demande"
    return (f"{zone} : {niveau('zone', 'zone_bas', 'zone_haut')}\n"
            f"Liquidité : {niveau('liquidite', 'liquidite')}")


def fiche(ln: dict, cote: Optional[str], nouveau: str = "", hier: float = np.nan, autres: str = "",
          rr: str = "", approche: bool = False) -> str:
    """Fiche de notification (22/12/2026) : le nom en gras et la note seuls sur la 1re ligne, le détail dessous.
    « 🆕 𝗗𝗛𝗜 · D. R. Horton · 5,5/5
      vue W · bas sem. 18/05/26 → haut sem. 22/06/26 · 3e touche faite le 21/12/26 · BOS 133,35 · R:R 6,5 ».
    👀 (`approche`) : la vue toujours écrite (D compris), puis la zone et la liquidité visées (29/12/2026)."""
    sens, faite = _sens_et_touche(ln, cote)
    if approche and ln.get("ut") == "D":
        sens += " · vue D"
    tete = (f"{nouveau}{gras(ln['actif'].split('/')[0])} · {ln.get('nom') or nom(ln['actif'])}"
            f"{_note_txt(ln, cote).replace('note ', '')}{_note_d_hier(ln, cote, hier)}")
    detail = f"{sens} · {_range_txt(ln).replace('range : ', '')}{autres}{faite}{rr}"
    niveaux = f"\n{lignes_zone_liquidite(ln, cote)}" if approche else ""
    return f"{tete}\n{detail.removeprefix(' · ')}{niveaux}"


def _message_liste(modeles: list[dict], veille: Optional[set], lien: Optional[str], titre: str, pied: str,
                   max_octets: int = 3700, notes_hier: Optional[dict] = None) -> Optional[tuple[str, str]]:
    """Une ligne par modèle (2e touche + retour au 0,5, 3e touche attendue), meilleures notes en haut."""
    if not modeles:
        return None
    veille = veille or set()

    def ordre(ln):
        n = _note(ln, cote_modele(ln))
        return (-(n if not math.isnan(n) else -1), cle_range(ln) in veille, ln["actif"])

    lignes = []
    for ln in sorted(modeles, key=ordre):
        cote = cote_modele(ln)
        nouveau = "🆕 " if cle_range(ln) not in veille else ""
        lignes.append(ligne_courte(ln, cote, nouveau, (notes_hier or {}).get(cle_range(ln), np.nan)))
    if lien:
        pied += f"\nRapport complet : {lien}"
    corps, gardees = "", 0
    for k in range(len(lignes)):
        essai = "\n".join(lignes[:k + 1]) + "\n\n" + pied
        if len(essai.encode()) > max_octets:
            break
        corps, gardees = essai, k + 1
    if gardees < len(lignes):
        corps = "\n".join(lignes[:gardees]) + f"\n… et {len(lignes) - gardees} autres dans le rapport.\n\n" + pied
    n_nouveaux = sum(cle_range(ln) not in veille for ln in modeles)
    return (f"{titre} : {len(modeles)} modèle{'s' if len(modeles) > 1 else ''} (dont {n_nouveaux} 🆕)", corps)


def message_forte_baisse(fortes: list[dict], veille: Optional[set] = None, lien: Optional[str] = None,
                         max_octets: int = 3700) -> Optional[tuple[str, str]]:
    """Notification « après forte baisse » (du 18/11 au 10/12/2026, remplacée par le BOS)."""
    pied = (f"Après une baisse d'au moins {round(100 * mr.BAISSE_FORTE)} % : 2 touches + retour au 0,5, 3e touche "
            "attendue (vue D). Note /5 : chance d'aller chercher la 3e touche à temps.")
    return _message_liste(fortes, veille, lien, "Après forte baisse", pied, max_octets)


VUE_TROP_LONGUE = "M"   # 19/12/2026 : un range encore visible en vue M est trop long, il n'est pas affiché


def modeles_methode(modeles: list[dict]) -> list[dict]:
    """Modèles en cours de la méthode du 17/12/2026 (sans BOS), toutes vues sauf M (trop long, 19/12/2026)."""
    return [ln for ln in modeles if ln.get("type_range") in ms.TYPES.values() and ln.get("ut") != VUE_TROP_LONGUE]


NOTE_MIN_NOTIF = 4.0   # notification : note d'au moins 4/5 (3/5 le 18/12/2026), ou note qui a changé depuis hier
SEUIL_TXT = f"{NOTE_MIN_NOTIF:g}/5"


def notes_des_modeles(modeles: list[dict]) -> dict:
    """{range : note} des modèles, gardé pour le lendemain (pour voir si une note a changé)."""
    out = {}
    for ln in modeles:
        n = _note(ln, cote_modele(ln))
        if not math.isnan(n):
            out[cle_range(ln)] = n
    return out


def a_notifier(ln: dict, notes_hier: Optional[dict] = None) -> bool:
    """Un modèle est envoyé si sa note est d'au moins 4/5 (NOTE_MIN_NOTIF), ou si elle a changé depuis la veille."""
    n = _note(ln, cote_modele(ln))
    if math.isnan(n):
        return False
    hier = (notes_hier or {}).get(cle_range(ln))
    return n >= NOTE_MIN_NOTIF or (hier is not None and hier != n)


def message_methode(modeles: list[dict], veille: Optional[set] = None, lien: Optional[str] = None,
                    max_octets: int = 3700, notes_hier: Optional[dict] = None) -> Optional[tuple[str, str]]:
    """Notification de la nuit (17/12/2026) : modèles de la méthode sans BOS. Depuis le 18/12/2026, seulement
    ceux qui ont au moins 4/5 (3/5 le 18/12), et ceux dont la note a changé depuis la veille (« (hier 2/5) »)."""
    if not modeles:
        return None
    envoyes = [ln for ln in modeles if a_notifier(ln, notes_hier)]
    caches = len(modeles) - len(envoyes)
    pied = ("Après une baisse (ou une hausse) de plus de 10 %, sans BOS : range du point le plus bas (ou haut) "
            "au rebond, 2 touches + retour au 0,5, 3e touche attendue. Vue : la plus haute où le range reste "
            "visible. Note /5 : chance d'aller chercher la 3e touche à temps (5/5 quand elle est faite et que le "
            "prix n'est pas reparti au-delà du 0,25), + 0,5 si le range fait au moins 30 %.")
    if caches:
        pied += f"\n{caches} autre{'s' if caches > 1 else ''} sous {SEUIL_TXT} sans changement de note : dans le rapport."
    if not envoyes:
        corps = pied + (f"\nRapport complet : {lien}" if lien else "")
        return f"Baisse/hausse de 10 % : aucun modèle à {SEUIL_TXT} ou plus", corps
    return _message_liste(envoyes, veille, lien, "Baisse/hausse de 10 %", pied, max_octets, notes_hier)


def messages_methode(modeles: list[dict], veille: Optional[set] = None, lien: Optional[str] = None,
                     max_octets: int = 3700, notes_hier: Optional[dict] = None) -> list[tuple[str, str]]:
    """La notification de la méthode découpée en plusieurs messages (18/12/2026) : tous les modèles à 4/5 ou
    plus (et ceux dont la note a changé), meilleures notes d'abord, au plus `max_octets` par message (limite
    de ntfy : 4 096 octets). La légende et le lien du rapport sont à la fin du 1er message. Dans l'ordre de
    lecture : à envoyer avec ordre_d_envoi."""
    un = message_methode(modeles, veille, None, 10 ** 9, notes_hier)   # sans limite : toutes les lignes
    if un is None:
        return []
    titre, corps = un
    if "\n\n" not in corps:                       # aucun modèle à 4/5 ou plus : la légende seule
        return [(titre, corps + (f"\nRapport complet : {lien}" if lien else ""))]
    lignes, pied = corps.split("\n\n", 1)
    lignes = lignes.split("\n")
    if lien:
        pied += f"\nRapport complet : {lien}"
    paquets, courant = [], []
    for ligne in lignes:
        limite = max_octets - (len(("\n\n" + pied).encode()) if not paquets else 0)
        if courant and len("\n".join(courant + [ligne]).encode()) > limite:
            paquets.append(courant)
            courant = []
        courant.append(ligne)
    paquets.append(courant)
    n = len(paquets)
    out = []
    for k, paquet in enumerate(paquets, 1):
        t = titre if n == 1 else (titre.replace(" : ", f" ({k}/{n}) : ", 1) if k == 1
                                  else f"Baisse/hausse de 10 % ({k}/{n})")
        out.append((t, "\n".join(paquet) + ("\n\n" + pied if k == 1 else "")))
    return out


def message_bos(modeles: list[dict], veille: Optional[set] = None, lien: Optional[str] = None,
                max_octets: int = 3700) -> Optional[tuple[str, str]]:
    """Notification de la nuit (10/12/2026) : modèles validés par un BOS."""
    pied = ("Range validé par un BOS : 2 touches + retour au 0,5, 3e touche attendue (vue D). "
            "Note /5 : chance d'aller chercher la 3e touche à temps.")
    return _message_liste(modeles, veille, lien, "Après BOS", pied, max_octets)


# =============================================================================
# Notification de la nuit (19/12/2026, soir) : 🎯 zone touchée à R:R 3 ou plus, et 👀 en approche
# (avant, essai du 19/12/2026 : version A en 3 étapes, avec ✅ BOS cassé, et version B à moins de 5 % de la zone)
# =============================================================================

NOTE_MIN_ESSAI = 4.0      # modèles à 4/5 ou plus seulement
RR_MIN = 3.0              # 🎯 seulement si le trade a un R:R d'au moins 3 (backtest du 19/12/2026)
GAIN_MAX = 0.50           # 🎯 seulement si le gain visé (du BOS à l'objectif) est d'au plus 50 % (22/12/2026)


def rr_du_modele(ln: dict, cote: Optional[str]) -> float:
    """R:R du trade si le BOS casse : entrée au BOS, stop au point du stop (le 3e point, 21/12/2026),
    objectif l'autre côté du range (le haut pour une accumulation). NaN sans BOS ou sans stop."""
    try:
        e, s = float(ln.get(f"{cote}_bos")), float(ln.get(f"{cote}_stop"))
        t = float(ln.get("haut") if cote == "bas" else ln.get("bas"))
    except (TypeError, ValueError):
        return np.nan
    if any(math.isnan(x) for x in (e, s, t)):
        return np.nan
    risque, gain = (e - s, t - e) if cote == "bas" else (s - e, e - t)
    return gain / risque if risque > 0 and gain > 0 else np.nan


def _rr_txt(x: float) -> str:
    t = f"{x:.1f}".replace(".", ",")
    return t[:-2] if t.endswith(",0") else t


def etape_a(ln: dict) -> Optional[str]:
    """Version A : « approche » (3e touche pas encore faite), « zone » (zone touchée, BOS pas encore cassé et
    encore dans le temps), « bos » (BOS cassé : 3e touche validée) ; None sinon."""
    cote = cote_modele(ln)
    if cote is None:
        return None
    if not ln.get(f"{cote}_touche3_en_cours"):
        return "approche"
    if ln.get(f"{cote}_bos_casse_le"):
        return "bos"
    if ln.get(f"{cote}_bos_hors_temps"):
        return None
    return "zone"


def version_a(modeles: list[dict]) -> dict:
    """{"zone": […], "approche": […]} : modèles à 4/5 ou plus. 🎯 zone touchée (BOS pas encore cassé, encore dans
    le temps) seulement si son R:R est d'au moins 3 et son gain visé d'au plus 50 % (22/12/2026) ; 👀 en approche (pas encore de BOS, donc pas de R:R). Une
    fois le BOS cassé, le modèle passe une fois dans « BOS touché hier » (bos_touches, 01/01/2027), puis n'est plus envoyé."""
    out = {"zone": [], "approche": []}
    for ln in modeles:
        cote, e = cote_modele(ln), etape_a(ln)
        if e not in out or not _note(ln, cote) >= NOTE_MIN_ESSAI:
            continue
        if e == "zone" and not _passe_les_filtres(ln, cote):
            continue
        out[e].append(ln)
    return out


def _passe_les_filtres(ln: dict, cote: Optional[str]) -> bool:
    return bool(_note(ln, cote) >= NOTE_MIN_ESSAI and rr_du_modele(ln, cote) >= RR_MIN and _gain_du_modele(ln, cote) <= GAIN_MAX)


def _trade_du_modele(ln: dict) -> dict:
    """Ce qu'il faut garder d'un modèle pour dire, le lendemain, que son BOS a été touché."""
    cote = cote_modele(ln)
    return {"actif": ln["actif"], "nom": ln.get("nom") or nom(ln["actif"]), "ut": ln.get("ut"), "cote": cote,
            "note": _note(ln, cote), "range": _range_txt(ln).replace("range : ", ""), "bos": float(ln[f"{cote}_bos"]),
            "stop": float(ln[f"{cote}_stop"]), "objectif": float(ln["haut"] if cote == "bas" else ln["bas"])}


def cibles_du_jour(etapes: dict) -> list[dict]:
    """Les trades 🎯 de la notification, gardés dans l'état pour le lendemain (une fiche par trade)."""
    return [_trade_du_modele(ln) for ln, _ in regrouper_meme_touche(etapes.get("zone") or [])]


def suite_du_bos(actif: "Actif", t: dict, depuis: pd.Timestamp) -> Optional[dict]:
    """Le BOS du trade `t` a-t-il été touché (par une mèche) pendant une séance terminée après `depuis` ? None sinon.
    {"quand", "heure" (False si seul le jour est connu), "cours" (dernière clôture), "stop", "objectif"} : le stop ou
    l'objectif touché ensuite, d'après le 5 min ; sans 5 min, `stop` = passé sous le stop le même jour."""
    long = t["cote"] == "bas"
    d = actif.serie("D")
    d = d[d["end"] > depuis].reset_index(drop=True)

    def au_dela(df, prix, haut):
        return (df["high"] >= prix) if haut else (df["low"] <= prix)
    vus = np.flatnonzero(au_dela(d, t["bos"], long).to_numpy()) if len(d) else []
    if not len(vus):
        return None
    j = d.iloc[vus[0]]
    out = {"quand": j["start"], "heure": False, "cours": float(d["close"].iat[-1]), "objectif": False,
           "stop": bool(j["low"] < t["stop"] if long else j["high"] > t["stop"])}
    try:
        actif.http = http_binance() if actif.crypto else http_du_fil()
        cinq = actif.barres("5m", j["start"], d["end"].iat[-1])
    except Exception:  # noqa: BLE001 — la notification part même sans le 5 min
        cinq = pd.DataFrame()
    if cinq.empty:
        return out
    k0 = 0
    if not t.get("hier"):                       # 3e touche et BOS le même jour : le BOS compte après le point bas
        bas = np.flatnonzero(((cinq["low"] <= t["stop"] * (1 + 1e-9)) if long
                              else (cinq["high"] >= t["stop"] * (1 - 1e-9))).to_numpy())
        k0 = int(bas[0]) if len(bas) else 0
    vus = np.flatnonzero(au_dela(cinq, t["bos"], long).to_numpy()[k0:])
    if not len(vus):
        return out
    k = k0 + int(vus[0])
    suite = cinq.iloc[k + 1:]
    perdu = np.flatnonzero(((suite["low"] < t["stop"]) if long else (suite["high"] > t["stop"])).to_numpy())
    gagne = np.flatnonzero(au_dela(suite, t["objectif"], long).to_numpy())
    stop = bool(len(perdu)) and (not len(gagne) or perdu[0] <= gagne[0])
    return {**out, "quand": cinq["start"].iat[k], "heure": True, "stop": stop, "objectif": bool(len(gagne)) and not stop}


def bos_touches(methode: list[dict], actifs: list, etat: dict, maintenant: pd.Timestamp) -> list[dict]:
    """✅ BOS touché hier (01/01/2027) : les trades dont le BOS a été touché pendant une séance terminée depuis la
    notification d'avant (le samedi pour le vendredi ; rien le dimanche et le lundi pour une action). D'abord les 🎯 de
    la veille (même si le prix a refait un plus bas ensuite : Q du 24/12/2026), puis les modèles cassés qui n'y étaient pas
    (3e touche et BOS le même jour), avec les filtres des 🎯. Une fiche par action et par sens."""
    vus = etat.get("bos_vus_le") or etat.get("genere_le")
    depuis = pd.Timestamp(vus) if vus else maintenant - pd.Timedelta(days=1)
    par_nom = {a.symbole: a for a in actifs}
    trades = [{**t, "hier": True} for t in etat.get("cibles") or []]
    casses = [ln for ln in methode if etape_a(ln) == "bos" and _passe_les_filtres(ln, cote_modele(ln))]
    for ln, _ in regrouper_meme_touche(casses):
        jour = pd.to_datetime(ln[f"{cote_modele(ln)}_bos_casse_le"], format="%d/%m/%Y")
        fin = ((jour + pd.Timedelta(days=1)).tz_localize("UTC") if ln.get("classe") == "crypto"
               else (jour + pd.Timedelta(minutes=FERMETURE)).tz_localize(NY))
        if depuis < fin <= maintenant:
            trades.append({**_trade_du_modele(ln), "hier": False if "cibles" in etat else None})
    out, deja = [], set()
    for t in trades:
        cle = (t["actif"], t["cote"])
        if cle in deja or t["actif"] not in par_nom:
            continue
        suite = suite_du_bos(par_nom[t["actif"]], t, depuis)
        if suite is not None:
            deja.add(cle)
            out.append({**t, **suite, "stop_touche": suite["stop"], "stop": t["stop"],
                        "objectif_atteint": suite["objectif"], "objectif": t["objectif"]})
    return sorted(out, key=lambda t: (-t["note"], t["actif"]))


def fiche_bos_touche(t: dict) -> str:
    """« 𝗤 · Qnity Electronics · 4/5
      vue 2D · haut 11/11/26 → bas 25/11/26 · BOS 109,74 touché le 24/12 à 15h30 · stop 107,27 · objectif 129,92 · R:R 8,2
      ❌ Stop touché ensuite » (heure de Paris)."""
    long = t["cote"] == "bas"
    quand = pd.Timestamp(t["quand"]).tz_convert("Europe/Paris" if t["heure"] else "UTC")
    rr = abs(t["objectif"] - t["bos"]) / abs(t["bos"] - t["stop"]) if t["bos"] != t["stop"] else np.nan
    note = _note_txt({"x_note": t["note"]}, "x").replace("note ", "")
    detail = (f"{'' if long else 'distribution · '}vue {t['ut']} · {t['range']} · BOS {_p(t['bos'])} touché le {quand:%d/%m}"
              + (f" à {quand:%Hh%M}" if t["heure"] else "") + f" · stop {_p(t['stop'])} · objectif {_p(t['objectif'])}"
              + ("" if math.isnan(rr) else f" · R:R {_rr_txt(rr)}") + (" · pas dans 🎯 hier" if t["hier"] is False else ""))
    gain = round((t["cours"] / t["bos"] - 1) * (1 if long else -1) * 100, 1) + 0.0      # + 0.0 : pas de « -0,0 »
    if t["objectif_atteint"]:
        suite = "🏁 Objectif atteint"
    elif t["stop_touche"]:
        suite = "❌ Stop touché ensuite" if t["heure"] else "⚠️ Le prix a aussi touché le stop ce jour-là"
    else:
        suite = f"En cours : {_p(t['cours'])} ({f'{gain:+.1f}'.replace('.', ',')} % depuis le BOS)"
    return f"{gras(t['actif'].split('/')[0])} · {t['nom']}{note}\n{detail}\n{suite}"


def _decouper(titre: str, blocs: list[str], pied: str, lien: Optional[str],
              max_octets: int = 3700) -> list[tuple[str, str]]:
    """Messages d'au plus `max_octets` octets, une ligne vide entre les blocs, sans jamais couper un bloc ; la
    légende et le lien du rapport à la fin du 1er."""
    if lien:
        pied += f"\nRapport complet : {lien}"
    if not blocs:
        return [(titre, pied)]
    paquets, courant = [], []
    for bloc in blocs:
        limite = max_octets - (len(("\n\n" + pied).encode()) if not paquets else 0)
        if courant and len("\n\n".join(courant + [bloc]).encode()) > limite:
            paquets.append(courant)
            courant = []
        courant.append(bloc)
    paquets.append(courant)
    n = len(paquets)
    out = []
    for k, paquet in enumerate(paquets, 1):
        t = titre if n == 1 else (titre.replace(" : ", f" ({k}/{n}) : ", 1) if k == 1 else f"{titre.split(' : ')[0]} ({k}/{n})")
        out.append((t, "\n\n".join(paquet) + ("\n\n" + pied if k == 1 else "")))
    return out


def _ordre_note(ln: dict) -> tuple:
    n = _note(ln, cote_modele(ln))
    return (-(n if not math.isnan(n) else -1), ln["actif"], str(ln.get("ut")))


def _gain_du_modele(ln: dict, cote: Optional[str]) -> float:
    """Gain visé en % du BOS : du BOS à l'autre côté du range. NaN sans BOS."""
    try:
        e = float(ln.get(f"{cote}_bos"))
        t = float(ln.get("haut") if cote == "bas" else ln.get("bas"))
    except (TypeError, ValueError):
        return np.nan
    if math.isnan(e) or math.isnan(t) or e <= 0:
        return np.nan
    return (t - e) / e if cote == "bas" else (e - t) / e


def _debut_range(ln: dict) -> str:
    """Date du 1er point du range (« sem. 18/02/25 », « 23/06/26 »)."""
    d = ln.get("range_bas_date") if ln.get("range_premier") == "bas" else ln.get("range_haut_date")
    return d if isinstance(d, str) and d else str(ln.get("debut_impulsion") or "")


def regrouper_meme_touche(modeles: list[dict], touche: int = 3) -> list[tuple[dict, list[dict]]]:
    """Ranges d'un même actif qui partagent la même 3e touche (🎯) ou, avant la 3e touche, la même 2e touche
    (👀) (même côté, même prix) : un seul trade. On garde celui qui vise le plus loin (gain du BOS à l'autre côté
    du range ; sans BOS, l'autre côté le plus loin), puis le meilleur R:R, puis la meilleure note ; les autres sont
    rendus à part (20/12/2026). [(gardé, [autres…]), …]"""
    groupes: dict = {}
    for k, ln in enumerate(modeles):
        cote = cote_modele(ln)
        try:
            p = float(ln.get(f"{cote}_touche{touche}_prix"))
        except (TypeError, ValueError):
            p = np.nan
        cle = (ln["actif"], cote, round(p, 6)) if not math.isnan(p) else ("seul", k)
        groupes.setdefault(cle, []).append(ln)

    def score(ln):
        cote = cote_modele(ln)
        try:
            loin = float(ln.get("haut")) if cote == "bas" else -float(ln.get("bas"))
        except (TypeError, ValueError):
            loin = np.nan
        vals = (_gain_du_modele(ln, cote), loin, rr_du_modele(ln, cote), _note(ln, cote))
        return tuple(-(v if not math.isnan(v) else -1e9) for v in vals)

    out = []
    for lns in groupes.values():
        lns = sorted(lns, key=score)
        out.append((lns[0], lns[1:]))
    return out


def _autres_debuts(garde: dict, autres: list[dict]) -> str:
    """« (autre début de range : sem. 18/02/25) », la vue en plus si elle n'est pas celle de la ligne."""
    textes = []
    for ln in autres:
        t = _debut_range(ln)
        if ln.get("ut") != garde.get("ut"):
            t += f" en {ln.get('ut')}"
        if t and t not in textes:
            textes.append(t)
    if not textes:
        return ""
    return f" (autre{'s' if len(textes) > 1 else ''} début{'s' if len(textes) > 1 else ''} de range : {', '.join(textes)})"


# VIX (27/12/2026) : clôture de la veille, en haut de la notification. Cboe d'abord (à jour le soir même), FRED en
# secours (un jour de retard). Pour information : aucun modèle n'est ajouté ni retiré selon le VIX.
VIX_SOURCES = (("Cboe", "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv", "DATE", "CLOSE"),
               ("FRED", "https://fred.stlouisfed.org/graph/fredgraph.csv?id=VIXCLS", "observation_date", "VIXCLS"))
VIX_HAUT = 25.0           # au-dessus : 40 % de réussite contre 29 % en dessous (backtest sur 10 ans du 27/12/2026)
VIX_AGE_MAX = 7           # jours : une clôture plus ancienne n'est pas affichée


def lire_vix(contenu: bytes, col_jour: str, col_vix: str, maintenant: pd.Timestamp) -> tuple[pd.Timestamp, float]:
    """Dernière clôture d'un fichier CSV du VIX, d'un jour déjà fini ; ValueError si elle manque ou est trop ancienne."""
    df = pd.read_csv(io.BytesIO(contenu), usecols=[col_jour, col_vix])
    df = pd.DataFrame({"jour": pd.to_datetime(df[col_jour]), "vix": pd.to_numeric(df[col_vix], errors="coerce")})
    aujourdhui = maintenant.tz_convert(NY).tz_localize(None).normalize()
    df = df[(df["jour"] < aujourdhui) & (df["vix"] > 0)].sort_values("jour")
    if df.empty or (aujourdhui - df["jour"].iloc[-1]).days > VIX_AGE_MAX:
        raise ValueError("pas de clôture récente du VIX")
    return df["jour"].iloc[-1], float(df["vix"].iloc[-1])


def _telecharger_vix(url: str) -> bytes:
    """Fichier public, sans clé ; 20 s au plus pour ne pas retarder la notification."""
    req = urllib.request.Request(url, headers={"Accept": "text/csv", "User-Agent": "csv-client/1.0"})
    with urllib.request.urlopen(req, timeout=20) as rep:
        return rep.read()


def vix_de_la_veille(maintenant: pd.Timestamp) -> Optional[tuple[pd.Timestamp, float]]:
    """(jour, clôture) du VIX ; None si aucune source ne répond (la notification part quand même, sans le VIX)."""
    for source, url, col_jour, col_vix in VIX_SOURCES:
        try:
            jour, vix = lire_vix(_telecharger_vix(url), col_jour, col_vix, maintenant)
        except Exception as err:  # noqa: BLE001 — le VIX est un plus : il ne doit jamais bloquer la notification
            print(f"VIX : échec avec {source} ({type(err).__name__})", file=sys.stderr, flush=True)
            continue
        print(f"VIX : {vix:.2f} le {jour:%d/%m/%Y} ({source})", flush=True)
        return jour, vix
    return None


def ligne_vix(vix: Optional[tuple[pd.Timestamp, float]]) -> str:
    """« 📊 VIX : 𝟭𝟰,𝟴 (clôture du 24/12) », et un rappel quand il est à 25 ou plus ; « » sans VIX."""
    if vix is None:
        return ""
    jour, x = vix
    haut = f"\nÀ {VIX_HAUT:.0f} ou plus, les schémas ont mieux réussi sur 10 ans." if x >= VIX_HAUT else ""
    return f"📊 VIX : {gras(f'{x:.1f}'.replace('.', ','))} (clôture du {jour:%d/%m}){haut}"


def messages_version_a(etapes: dict, veille: Optional[set] = None, lien: Optional[str] = None,
                       max_octets: int = 3700, notes_hier: Optional[dict] = None,
                       entete_vix: str = "", touches: Optional[list[dict]] = None) -> list[tuple[str, str]]:
    """Notification de la nuit : le VIX (`entete_vix`), 🎯 zone touchée à R:R 3 ou plus (avec son R:R), ✅ BOS touché hier
    (`touches`, 01/01/2027), puis 👀 en approche (avec sa zone et sa liquidité) ; une fiche par trade."""
    veille, notes_hier = veille or set(), notes_hier or {}
    blocs, modeles = [], []
    for cle, entete in (("zone", f"🎯 Zone touchée, BOS pas encore cassé, R:R ≥ {_rr_txt(RR_MIN)}"),
                        ("touche", "✅ BOS touché hier"), ("approche", "👀 Zone bientôt touchée")):
        if cle == "touche":
            blocs += [(f"{entete} ({len(touches)})\n\n" if not k else "") + fiche_bos_touche(t)
                      for k, t in enumerate(touches or [])]
            continue
        if not etapes.get(cle):
            continue
        # une fiche par trade (20/12/2026) : 🎯 même 3e touche ; 👀 (pas encore de 3e touche) même 2e touche
        groupes = regrouper_meme_touche(etapes[cle], 3 if cle == "zone" else 2)
        tete = f"{entete} ({len(groupes)})\n\n"       # avec la 1re fiche : jamais seul en bas d'un message
        for ln, autres in sorted(groupes, key=lambda g: _ordre_note(g[0])):
            cote = cote_modele(ln)
            nouveau = "🆕 " if all(cle_range(x) not in veille for x in [ln] + autres) else ""
            rr = f" · R:R {_rr_txt(rr_du_modele(ln, cote))}" if cle == "zone" else ""
            blocs.append(tete + fiche(ln, cote, nouveau, notes_hier.get(cle_range(ln), np.nan),
                                      _autres_debuts(ln, autres), rr, approche=cle == "approche"))
            tete = ""
            modeles.append(ln)
    pied = (f"Modèles à 4/5 ou plus. 🎯 la zone (liquidité, zone de demande ou bas du range) est touchée et le BOS "
            f"n'est pas encore cassé ; gardé seulement si le R:R est d'au moins {_rr_txt(RR_MIN)} et le gain visé d'au "
            f"plus {GAIN_MAX * 100:.0f} % : entrée au BOS, "
            "stop sous le 3e point, objectif l'autre côté du range. Zone et liquidité cherchées jusqu'au 0,25. Le BOS "
            "doit casser "
            "avant la fin du temps (2e touche + écart entre la 1re et la 2e). 👀 3e touche pas encore faite : zone et "
            "liquidité où elle est attendue, avec la vue où elles ont été trouvées. ✅ BOS "
            "touché depuis la veille (heure de Paris). Plusieurs ranges avec la même 3e touche (🎯) ou la même 2e "
            "touche (👀) : une seule fiche, celle qui vise le plus loin, les autres débuts de range entre parenthèses.")
    if entete_vix and blocs:
        blocs[0] = f"{entete_vix}\n\n{blocs[0]}"
    if not modeles:
        return _decouper("Modèles TCT : aucun à 4/5 ou plus", blocs, f"{entete_vix}\n\n{pied}" if entete_vix and not blocs else pied,
                         lien, max_octets)
    k = sum(cle_range(ln) not in veille for ln in modeles)
    return _decouper(f"Modèles TCT : {len(modeles)} (dont {k} 🆕)", blocs, pied, lien, max_octets)


def ordre_d_envoi(messages: list) -> list:
    """ntfy affiche le dernier message reçu en haut : on envoie à l'envers pour que le 1er message du D
    se retrouve en haut du téléphone, et que la liste se lise de haut en bas (D, puis 4h)."""
    return list(reversed(messages))


def lire_etat(chemin: Optional[Path]) -> dict:
    if chemin is None or not Path(chemin).exists():
        return {}
    try:
        return json.loads(Path(chemin).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def nouvelles_alertes(alertes_recentes: list[dict], etat: dict) -> list[dict]:
    deja = set((etat.get("alertes_envoyees") or {}).keys())
    return [a for a in alertes_recentes if a["id"] not in deja]


def etat_suivant(etat: dict, envoyees: list[dict], maintenant: pd.Timestamp,
                 liste: Optional[list[str]] = None, liste_forte_baisse: Optional[list[str]] = None,
                 liste_bos: Optional[list[str]] = None, liste_methode: Optional[list[str]] = None,
                 notes_methode: Optional[dict] = None, cibles: Optional[list[dict]] = None) -> dict:
    garde = maintenant - pd.Timedelta(days=GARDE_ALERTES)
    memo = {k: v for k, v in (etat.get("alertes_envoyees") or {}).items() if pd.Timestamp(v, tz="UTC") >= garde}
    for a in envoyees:
        memo[a["id"]] = maintenant.strftime("%Y-%m-%d")
    # 🎯 de la notification, et séances déjà regardées pour « BOS touché hier » : inchangés si l'envoi a échoué
    bos = ({"cibles": cibles, "bos_vus_le": maintenant.strftime("%Y-%m-%dT%H:%M:%SZ")} if cibles is not None
           else {k: etat[k] for k in ("cibles", "bos_vus_le") if k in etat}
           or ({"bos_vus_le": etat["genere_le"]} if etat.get("genere_le") else {}))
    return {"genere_le": maintenant.strftime("%Y-%m-%dT%H:%M:%SZ"), "alertes_envoyees": memo, **bos,
            "liste": sorted(liste) if liste is not None else etat.get("liste", []),
            "liste_forte_baisse": (sorted(liste_forte_baisse) if liste_forte_baisse is not None
                                   else etat.get("liste_forte_baisse", [])),
            "liste_bos": sorted(liste_bos) if liste_bos is not None else etat.get("liste_bos", []),
            "liste_methode": (sorted(liste_methode) if liste_methode is not None
                              else etat.get("liste_methode", [])),
            "notes_methode": (dict(sorted(notes_methode.items())) if notes_methode is not None
                              else etat.get("notes_methode", {}))}


# =============================================================================
# Programme
# =============================================================================

def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Scanner des ranges (modèles d'accumulation / distribution)")
    ap.add_argument("--symboles", help="liste séparée par des virgules (ex. JNJ,AAPL,BTC/USDT) ; défaut : tout l'univers")
    ap.add_argument("--cryptos", type=int, default=NB_CRYPTOS, help="nombre de cryptos de l'univers")
    ap.add_argument("--etat", type=Path, help="état du passage précédent (alertes déjà envoyées)")
    ap.add_argument("--sortie", type=Path, default=OUT)
    ap.add_argument("--notifier", action="store_true", help="envoie les nouvelles alertes sur le téléphone (ntfy)")
    ap.add_argument("--lien", help="adresse du rapport, ajoutée à la notification")
    ap.add_argument("--jours", type=int, default=JOURS_ALERTE, help="ancienneté maximale d'une alerte envoyée")
    ap.add_argument("--mouvement-min", type=float, default=mr.MOUVEMENT_MIN,
                    help="taille d'un gros mouvement, en mouvements habituels (0 : tous les ranges)")
    args = ap.parse_args(argv)

    maintenant = pd.Timestamp.now(tz="UTC").floor("min")
    europe_us = univers_europe_us()
    if args.symboles:
        demandes = [s.strip().upper() for s in args.symboles.split(",") if s.strip()]
        actions = [s for s in demandes if "/" not in s]
        cryptos = [s for s in demandes if "/" in s]
    else:
        actions = univers_actions()
        actions += [s for s in europe_us if s not in actions]
        cryptos = univers_crypto(n=args.cryptos)
    n_europe = sum(s in europe_us for s in actions)
    print(f"Univers : {len(actions)} actions (dont {n_europe} de l'Euro Stoxx 50 cotées à New York), "
          f"{len(cryptos)} cryptos ({', '.join(cryptos)})", flush=True)

    actifs = charger_actifs(actions, cryptos, maintenant)
    lignes: list[dict] = []
    erreurs: list[str] = []
    debut = time.monotonic()

    def analyser(actif: Actif) -> tuple[list[dict], Optional[str]]:
        actif.http = http_binance() if actif.crypto else http_du_fil()
        try:
            return analyser_actif(actif, args.jours, mouvement_min=args.mouvement_min or None), None
        except Exception:  # noqa: BLE001 — un actif en échec ne doit pas arrêter le scanner
            return [], traceback.format_exc()
        finally:
            actif._cinq.clear()

    with ThreadPoolExecutor(TRAVAILLEURS) as ex:
        for i, (actif, (res, err)) in enumerate(zip(actifs, ex.map(analyser, actifs)), 1):
            lignes += res
            if err:
                erreurs.append(actif.symbole)
                print(f"{actif.symbole} : échec de l'analyse\n{err}", file=sys.stderr)
            if i % 50 == 0 or i == len(actifs):
                print(f"Analyse : {i}/{len(actifs)} ({time.monotonic() - debut:.0f} s)", flush=True)
    erreurs += sorted(set(actions + cryptos) - {a.symbole for a in actifs})

    recentes = alertes(lignes, maintenant, args.jours)
    etat = lire_etat(args.etat)
    nouvelles = nouvelles_alertes(recentes, etat)
    args.sortie.mkdir(parents=True, exist_ok=True)
    modeles = modeles_en_cours(lignes)
    methode = modeles_methode(modeles)
    (args.sortie / "rapport_ranges.md").write_text(
        rapport(lignes, nouvelles, maintenant, len(actifs), erreurs, args.jours, methode), encoding="utf-8")
    # toutes les colonnes de toutes les lignes (les ranges de la méthode en ont de plus : mouvement_10, vues…)
    cols = list(dict.fromkeys(c for ln in lignes for c in ln if not c.endswith("_ts")))
    pd.DataFrame(lignes, columns=cols or None).to_csv(args.sortie / "ranges.csv", index=False)
    # Notification de la nuit (depuis le 17/12/2026) : seulement les modèles de la méthode sans BOS (baisse
    # ou hausse de plus de 10 %, vue la plus haute). Avant : BOS (10/12), forte baisse (18/11). Les autres
    # restent dans le rapport ; rien n'est envoyé s'il n'y en a pas.
    fortes = modeles_forte_baisse(modeles)
    avec_bos = modeles_bos(modeles)
    # Depuis le 18/12/2026 : plusieurs messages si besoin, pour recevoir tous les modèles à 4/5 ou plus
    # Depuis le 19/12/2026 (soir) : 🎯 zone touchée à R:R 3 ou plus, et 👀 en approche, modèles à 4/5 ou plus
    # (avant : essai version A en 3 étapes et version B)
    veille = set(etat.get("liste_methode") or [])
    notes_hier = etat.get("notes_methode") or {}
    etapes = version_a(methode)
    try:
        touches = bos_touches(methode, actifs, etat, maintenant)
    except Exception:  # noqa: BLE001 — la notification part même si cette case échoue
        print(f"BOS touché hier : échec\n{traceback.format_exc()}", file=sys.stderr)
        touches = []
    print(f"BOS touchés depuis la notification d'avant : {', '.join(t['actif'] for t in touches) or 'aucun'}", flush=True)
    a_lire = messages_version_a(etapes, veille, args.lien, notes_hier=notes_hier,
                                entete_vix=ligne_vix(vix_de_la_veille(maintenant)), touches=touches)
    with open(args.sortie / "rapport_ranges.md", "a", encoding="utf-8") as f:
        f.write("\n\n## Notification de la nuit (🎯 R:R 3 ou plus, ✅ BOS touché hier, 👀 en approche)\n\n"
                + "\n\n".join(f"### {t}\n\n" + m.replace("\n", "  \n") for t, m in a_lire) + "\n")
    (args.sortie / "notification.md").write_text(
        "\n\n".join(f"# {t}\n\n{m}" for t, m in a_lire) or "Aucun modèle (méthode du 17/12/2026) : pas de notification.",
        encoding="utf-8")
    envoye = True
    if args.notifier:
        for k, (titre, texte) in enumerate(ordre_d_envoi(a_lire)):
            if k:
                time.sleep(5)                      # plusieurs messages : ne pas déclencher le quota de ntfy
            ok = notifier.send(titre, texte, click=args.lien)
            print(f"Notification ntfy : « {titre} » ({len(texte.encode())} octets) : {'acceptée' if ok else 'ÉCHEC'}",
                  flush=True)
            envoye = ok and envoye
    # La liste n'est retenue comme « liste d'hier » que si elle a bien été envoyée
    liste = [cle_range(ln) for ln in modeles] if envoye else None
    liste_fb = [cle_range(ln) for ln in fortes] if envoye else None
    liste_bos = [cle_range(ln) for ln in avec_bos] if envoye else None
    liste_methode = [cle_range(ln) for ln in methode] if envoye else None
    notes_methode = notes_des_modeles(methode) if envoye else None
    suivant = etat_suivant(etat, nouvelles if envoye else [], maintenant, liste, liste_fb, liste_bos,
                           liste_methode, notes_methode, cibles_du_jour(etapes) if envoye else None)
    (args.sortie / "etat_ranges.json").write_text(json.dumps(suivant, ensure_ascii=False, indent=1),
                                                  encoding="utf-8")
    print(f"{len(recentes)} alerte(s) récente(s), {len(nouvelles)} nouvelle(s) ; rapport : "
          f"{args.sortie / 'rapport_ranges.md'}")
    # Trop d'actifs en échec : données manquantes, le passage est signalé en échec
    return 1 if len(erreurs) > max(10, 0.1 * (len(actions) + len(cryptos))) else 0


if __name__ == "__main__":
    sys.exit(main())
