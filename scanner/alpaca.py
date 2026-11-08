# -*- coding: utf-8 -*-
"""
alpaca.py — Accès réseau et cours Alpaca (bibliothèque standard, débit limité, reprises sur erreur)
==================================================================================================

Clés lues dans les variables d'environnement ALPACA_API_KEY_ID et ALPACA_API_SECRET_KEY (compte
d'essai « Paper » gratuit : https://alpaca.markets). Offre gratuite : 200 requêtes par minute ;
cours de toutes les bourses américaines (« sip ») disponibles 15 minutes après.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
ALPACA_DATA = "https://data.alpaca.markets/v2/stocks/{kind}"


class HttpError(RuntimeError):
    def __init__(self, status: int, url: str, body: str = ""):
        super().__init__(f"HTTP {status} sur {url} {body[:200]}")
        self.status = status
        self.body = body


@dataclass
class Http:
    """Client HTTP minimal : en-têtes fixes, intervalle minimal entre deux appels, reprises."""

    headers: dict = field(default_factory=dict)
    min_interval: float = 0.0
    retries: int = 4
    _last: float = 0.0

    def request(self, url: str, data: Optional[bytes] = None, headers: Optional[dict] = None,
                method: Optional[str] = None) -> bytes:
        for attempt in range(self.retries + 1):
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            req = urllib.request.Request(url, data=data, headers={**self.headers, **(headers or {})}, method=method)
            try:
                with urllib.request.urlopen(req, timeout=120) as resp:
                    # Lecture par morceaux : le délai de 120 s ne vaut que par appel réseau, un serveur
                    # qui distille ses octets pourrait sinon bloquer indéfiniment.
                    deadline = time.monotonic() + 300
                    chunks = []
                    while chunk := resp.read(64 * 1024):
                        chunks.append(chunk)
                        if time.monotonic() > deadline:
                            raise TimeoutError(f"téléchargement trop long (> 300 s) : {url}")
                    body = b"".join(chunks)
                    # read(n) ne signale pas une connexion coupée en route (contrairement à read()) :
                    # on compare à la taille annoncée, sinon une archive tronquée serait gardée.
                    expected = resp.headers.get("Content-Length")
                    if expected and expected.isdigit() and len(body) < int(expected):
                        raise http.client.IncompleteRead(body, int(expected) - len(body))
                    return body
            except urllib.error.HTTPError as err:
                body = err.read().decode("utf-8", "replace") if err.fp else ""
                if err.code in (429, 500, 502, 503, 504) and attempt < self.retries:
                    time.sleep(min(600, 30 * 2 ** attempt))
                    continue
                raise HttpError(err.code, url, body) from None
            except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError):
                # Coupure réseau, y compris une réponse tronquée (IncompleteRead) : on recommence.
                if attempt < self.retries:
                    time.sleep(10 * 2 ** attempt)
                    continue
                raise
        raise RuntimeError("inaccessible")

    def get(self, url: str, params: Optional[dict] = None, headers: Optional[dict] = None) -> bytes:
        if params:
            url = f"{url}?{urlencode(params)}"
        return self.request(url, headers=headers)

    def post_json(self, url: str, payload) -> object:
        body = self.request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"},
                            method="POST")
        return json.loads(body)



def alpaca_credentials() -> tuple[str, str]:
    """(identifiant, secret). Un identifiant Alpaca commence par PK (essai) ou AK (réel) et est plus
    court que le secret : deux clés saisies à l'envers dans les réglages sont remises dans l'ordre."""
    key = os.environ.get("ALPACA_API_KEY_ID", "").strip()
    secret = os.environ.get("ALPACA_API_SECRET_KEY", "").strip()
    looks_like_id = lambda v: v[:2] in ("PK", "AK") and len(v) <= 32
    if key and secret and looks_like_id(secret) and not looks_like_id(key):
        key, secret = secret, key
    return key, secret


def alpaca_http() -> Http:
    key, secret = alpaca_credentials()
    if not key or not secret:
        sys.exit("ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY absents (variables d'environnement).")
    # Offre gratuite : 200 requêtes par minute.
    return Http(headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret, "Accept": "application/json",
                         "User-Agent": "FlowFund-Research/1.0"}, min_interval=0.32)


def alpaca_query(http: Http, kind: str, symbols: list[str], params: dict) -> dict[str, list[dict]]:
    """Barres ou transactions de plusieurs titres, page par page (10 000 lignes au plus par page).
    Un symbole refusé (« invalid symbol », ex. un code CUSIP resté sans symbole boursier) est retiré de
    la liste au lieu de faire échouer tout le lot ; il est simplement absent du résultat."""
    out: dict[str, list[dict]] = {}
    symbols = [s for s in symbols if re.fullmatch(r"[A-Z][A-Z0-9.]{0,9}", s) and not s[1:].isdigit()]
    token = None
    while symbols:
        query = {"symbols": ",".join(symbols), "limit": 10000, "feed": "sip", **params}
        if token:
            query["page_token"] = token
        try:
            page = json.loads(http.get(ALPACA_DATA.format(kind=kind), params=query))
        except HttpError as err:
            bad = re.search(r"invalid symbol: ([^\"\s]+)", getattr(err, "body", "") or "")
            if err.status != 400 or not bad or bad.group(1) not in symbols:
                raise
            symbols = [s for s in symbols if s != bad.group(1)]
            continue
        for sym, rows in (page.get(kind) or {}).items():
            out.setdefault(sym, []).extend(rows)
        token = page.get("next_page_token")
        if not token:
            return out
    return out


