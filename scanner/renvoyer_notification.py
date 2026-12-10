# -*- coding: utf-8 -*-
"""
renvoyer_notification.py — Renvoie la notification « après BOS » du dernier rapport
============================================================================================

Lit `ranges.csv` (branche ranges-rapport), reconstruit le message « Après BOS » et l'envoie
sur ntfy. Liste ensuite les messages que ntfy.sh garde en mémoire sur le sujet (12 dernières heures),
pour vérifier que l'envoi a bien été reçu par le serveur. Le nom du sujet n'est jamais affiché.

    NTFY_TOPIC=... python scanner/renvoyer_notification.py --csv ranges.csv
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

import pandas as pd

import notifier
import scanner_ranges as sr

TEXTE = ("nom", "range_premier", "type_range", "sens_mort", "mort_le", "classe", "ut", "bos_haussier_le",
         "bos_baissier_le")


def lire_lignes(chemin: str) -> list[dict]:
    """Lignes du rapport, avec les champs que le scanner attend (dates d'alerte en Timestamp)."""
    lignes = pd.read_csv(chemin).to_dict("records")
    for ln in lignes:
        for cote in ("haut", "bas"):
            v = ln.get(f"{cote}_alerte_le")
            ln[f"{cote}_alerte_ts"] = pd.Timestamp(v, tz="UTC") if isinstance(v, str) and v else None
        for k, v in list(ln.items()):
            if isinstance(v, float) and v != v and (k.endswith("_date") or k in TEXTE):
                ln[k] = ""
    return lignes


def messages_en_memoire(topic: str) -> list[dict]:
    """Messages gardés par ntfy.sh sur le sujet depuis 12 h (ntfy.sh ne garde rien au-delà)."""
    with urllib.request.urlopen(f"{notifier.SERVER}/{topic}/json?poll=1&since=all", timeout=30) as r:
        lignes = r.read().decode("utf-8").splitlines()
    return [m for m in (json.loads(x) for x in lignes if x.strip()) if m.get("event") == "message"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", required=True, help="ranges.csv du dernier rapport")
    ap.add_argument("--lien", help="adresse du rapport, ajoutée à la notification")
    args = ap.parse_args(argv)

    lignes = lire_lignes(args.csv)
    avec_bos = sr.modeles_bos(sr.modeles_en_cours(lignes))
    m = sr.message_bos(avec_bos, {sr.cle_range(ln) for ln in avec_bos}, args.lien)  # renvoi : pas de 🆕
    if m is None:
        print("Aucun modèle validé par un BOS dans ce rapport : rien à renvoyer.")
    else:
        titre, texte = f"Renvoi — {m[0]}", m[1]
        ok = notifier.send(titre, texte, click=args.lien)
        print(f"Notification ntfy : « {titre} » ({len(texte.encode())} octets) : {'acceptée' if ok else 'ÉCHEC'}")
        if not ok:
            return 1

    topic = (os.environ.get("NTFY_TOPIC") or "").strip()
    if topic:
        try:
            gardes = messages_en_memoire(topic)
        except Exception as err:  # noqa: BLE001
            print(f"Lecture des messages ntfy impossible : {err}", file=sys.stderr)
            return 0
        print(f"Messages gardés par ntfy.sh sur le sujet (12 dernières heures) : {len(gardes)}")
        for g in gardes:
            quand = pd.Timestamp(g["time"], unit="s", tz="UTC").tz_convert("Europe/Paris").strftime("%d/%m %H:%M")
            print(f"  {quand} (Paris) · {g.get('title', '')} · {len(g.get('message', '').encode())} octets")
    return 0


if __name__ == "__main__":
    sys.exit(main())
