#!/usr/bin/env python3
"""Analyse de l'historique complet des contrats de partage (collecte des contrats).

Questions traitées :
  1. Victimes absentes des transactions publiées : expéditeurs des dépôts d'ETH
     (fonctions « Claim », « Verify »… payantes) et sources des jetons remis au contrat.
  2. Place des transactions publiées dans l'historique : quels types de transactions
     l'article a retenus ou laissés de côté.
  3. Où va l'ETH qui sort des contrats : opérateurs, affiliés, autres contrats de la
     liste (contrats relais) ou adresses absentes des listes.
  4. Durée de vie des contrats.
Les contrats étant collectés dans un ordre aléatoire, les totaux sont extrapolés
(× 1 910 / nombre de contrats analysés) tant que la collecte n'est pas terminée.
"""

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

import analyse
import donnees

ZERO = "0x" + "0" * 40
NB_CONTRATS = 1910
# Période de l'article : du 1er mars 2023 au 1er avril 2025 inclus (UTC).
DEBUT_ARTICLE = int(datetime(2023, 3, 1, tzinfo=timezone.utc).timestamp())
FIN_ARTICLE = int(datetime(2025, 4, 2, tzinfo=timezone.utc).timestamp())
SEUIL_POUSSIERE = 10**15  # 0,001 ETH
VICTIMES_ARTICLE = 76582


def jour(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


def eth(wei):
    return wei / 10**18


def categorie(adresse, listes):
    if adresse in listes["operateurs"]:
        return "operateurs"
    if adresse in listes["affilies"]:
        return "affilies"
    if adresse in listes["contrats"]:
        return "contrats_liste"
    return "hors_listes"


def nom_fonction(t):
    if t["methode"].startswith("0x60806040") and not t["fonction"]:
        return "(création du contrat)"
    return (t["fonction"] or t["methode"] or "?") + (" + ETH" if int(t["wei"]) else "")


def analyser_contrat(e, listes):
    c = e["contrat"]
    attaquants = listes["operateurs"] | listes["affilies"] | listes["contrats"]
    publiees = listes["transactions"]

    # Transactions reçues par le contrat, par fonction appelée.
    recues = [t for t in e["transactions"] if t["vers"] == c and not t["erreur"]]
    fonctions = Counter(nom_fonction(t) for t in recues)

    # 1. Victimes vues depuis le contrat.
    depots_tous = [t for t in recues if int(t["wei"]) > 0 and t["de"] not in attaquants]
    # Seuls les dépôts faits pendant la période de l'article sont comparables à ses chiffres.
    depots = [t for t in depots_tous if DEBUT_ARTICLE <= t["ts"] < FIN_ARTICLE]
    deposants = {t["de"] for t in depots}
    deposants_hors_periode = {t["de"] for t in depots_tous} - deposants
    montant_par_deposant = defaultdict(int)
    for t in depots:
        montant_par_deposant[t["de"]] += int(t["wei"])
    annees = Counter(jour(t["ts"])[:4] for t in depots_tous)
    # Sources de jetons retenues comme victimes : seulement dans les transactions qui
    # appellent le contrat lui-même (le contrat prend les jetons grâce à l'autorisation
    # de la victime). Sont écartés :
    #  - les jetons arrivés par une transaction adressée à un autre contrat, par exemple
    #    un affilié qui échange ses USDT sur Uniswap et fait livrer le WETH au contrat
    #    (la source apparente est alors le pool Uniswap) ;
    #  - les contreparties d'un échange fait par le contrat (adresse qui envoie des jetons
    #    au contrat et en reçoit de lui dans la même transaction).
    appels_directs = {t["tx"] for t in recues}
    contreparties = {(j["tx"], j["vers"]) for j in e["jetons"] if j["de"] == c} | \
                    {(i["tx"], i["vers"]) for i in e["eth_internes"] if i["de"] == c}
    sources_jetons = {j["de"] for j in e["jetons"]
                      if j["vers"] == c and j["de"] not in attaquants and j["de"] != ZERO
                      and j["tx"] in appels_directs
                      and (j["tx"], j["de"]) not in contreparties}
    # Jetons arrivés hors appel direct : échanges d'affiliés, jetons-spam envoyés en masse,
    # ou victimes ayant fait un simple transfert. Non comptés, à examiner.
    sources_indirectes = {j["de"] for j in e["jetons"]
                          if j["vers"] == c and j["de"] not in attaquants and j["de"] != ZERO
                          and j["tx"] not in appels_directs}

    # 2. Transactions publiées dans l'historique.
    ids = {t["tx"] for t in e["transactions"]} | {i["tx"] for i in e["eth_internes"]} | \
          {j["tx"] for j in e["jetons"]}
    types_tx = Counter()
    for t in recues:
        types_tx[(nom_fonction(t), "publiée" if t["tx"] in publiees else "non publiée")] += 1

    # 3. Flux d'ETH.
    entree = sum(int(t["wei"]) for t in recues) + sum(
        int(i["wei"]) for i in e["eth_internes"] if i["vers"] == c and not i["erreur"])
    entree_depuis_contrats = sum(
        int(i["wei"]) for i in e["eth_internes"]
        if i["vers"] == c and not i["erreur"] and i["de"] in listes["contrats"])
    sorties = Counter()
    relais = Counter()
    hors_listes = Counter()
    for i in e["eth_internes"]:
        if i["de"] != c or i["erreur"] or int(i["wei"]) == 0:
            continue
        cat = categorie(i["vers"], listes)
        sorties[cat] += int(i["wei"])
        if cat == "contrats_liste":
            relais[i["vers"]] += int(i["wei"])
        elif cat == "hors_listes":
            hors_listes[i["vers"]] += int(i["wei"])

    # 4. Durée de vie.
    dates = [x["ts"] for x in e["transactions"] + e["eth_internes"] + e["jetons"]]
    return {
        "contrat": c,
        "createur": (e.get("creation") or {}).get("createur", ""),
        "debut": min(dates) if dates else None,
        "fin": max(dates) if dates else None,
        "nb_transactions": len(e["transactions"]),
        "fonctions": fonctions,
        "depots": len(depots),
        "deposants": deposants,
        "deposants_hors_periode": deposants_hors_periode,
        "montant_par_deposant": montant_par_deposant,
        "depots_par_annee": annees,
        "sources_jetons": sources_jetons,
        "sources_indirectes": sources_indirectes,
        "ids": ids,
        "nb_publiees": len(ids & publiees),
        "types_tx": types_tx,
        "eth_entre": entree,
        "eth_entre_depuis_contrats": entree_depuis_contrats,
        "eth_sorti": sorties,
        "relais": relais,
        "hors_listes": hors_listes,
    }


def analyser(contrats, listes, transactions):
    resultats = [analyser_contrat(e, listes) for e in contrats.values()]
    n = len(resultats)
    facteur = NB_CONTRATS / n

    victimes_contrats = set().union(*(r["deposants"] | r["sources_jetons"] for r in resultats))
    deposants = set().union(*(r["deposants"] for r in resultats))
    hors_periode = set().union(*(r["deposants_hors_periode"] for r in resultats)) - deposants
    montants = defaultdict(int)
    depots_par_annee = Counter()
    for r in resultats:
        for a, w in r["montant_par_deposant"].items():
            montants[a] += w
        depots_par_annee.update(r["depots_par_annee"])
    poussiere = sum(1 for w in montants.values() if w < SEUIL_POUSSIERE)
    # ETH venu de l'extérieur : on retire ce que les contrats se renvoient entre eux
    # (façades → contrat central), sinon il est compté deux fois.
    eth_entre_externe = sum(r["eth_entre"] - r["eth_entre_depuis_contrats"] for r in resultats)
    types = Counter()
    fonctions = Counter()
    sorties = Counter()
    hors_listes = Counter()
    for r in resultats:
        types.update(r["types_tx"])
        fonctions.update(r["fonctions"])
        sorties.update(r["eth_sorti"])
        hors_listes.update(r["hors_listes"])
    eth_entre = sum(r["eth_entre"] for r in resultats)

    # Transactions publiées collectées dont le contrat appelé est analysé : sont-elles
    # bien dans son historique ?
    par_contrat = {r["contrat"]: r["ids"] for r in resultats}
    trouvees = absentes = 0
    for t in transactions.values():
        ids = par_contrat.get(t.get("appele"))
        if ids is not None:
            if t["tx"] in ids:
                trouvees += 1
            else:
                absentes += 1

    # Victimes ERC-20 vues dans les transactions publiées (échantillon de la collecte 1).
    victimes_tx = set()
    for t in transactions.values():
        victimes_tx |= analyse.analyser_transaction(t, listes)["victimes_jetons"]
    facteur_tx = analyse.ARTICLE["transactions"] / len(transactions) if transactions else None
    nouvelles_tx = victimes_tx - victimes_contrats

    durees = sorted((r["fin"] - r["debut"]) / 86400 for r in resultats if r["debut"])
    bilan = {
        "date_analyse_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "contrats_analyses": n,
        "facteur_extrapolation": round(facteur, 2),
        "periode": [jour(min(r["debut"] for r in resultats if r["debut"])),
                    jour(max(r["fin"] for r in resultats if r["fin"]))],
        "duree_vie_jours": {"mediane": round(durees[len(durees) // 2], 1) if durees else None,
                            "max": round(durees[-1], 1) if durees else None},
        "fonctions_recues": dict(fonctions.most_common(12)),
        "transactions_recues_par_type": {f"{k[0]} | {k[1]}": v for k, v in types.most_common(20)},
        "publiees_retrouvees_dans_historique": {"trouvees": trouvees, "absentes": absentes},
        "eth_entre": eth(eth_entre),
        "eth_entre_hors_relais": eth(eth_entre_externe),
        "eth_sorti_par_destination": {k: eth(v) for k, v in sorties.items()},
        "principales_destinations_hors_listes": {a: eth(v) for a, v in hors_listes.most_common(10)},
        "victimes": {
            "deposants_eth": len(deposants),
            "deposants_hors_periode_seulement": len(hors_periode),
            "deposants_moins_0001_eth": poussiere,
            "depots_par_annee": dict(sorted(depots_par_annee.items())),
            "sources_jetons_vers_contrats": len(victimes_contrats - deposants),
            "sources_indirectes_non_comptees": len(set().union(
                *(r["sources_indirectes"] for r in resultats)) - victimes_contrats),
            "total_contrats": len(victimes_contrats),
            "total_contrats_extrapole": round(len(victimes_contrats) * facteur),
            "jetons_transactions_publiees": len(victimes_tx),
            "dont_absentes_des_contrats": len(nouvelles_tx),
            "estimation_combinee": round(len(victimes_contrats) * facteur
                                         + len(nouvelles_tx) * (facteur_tx or 0)),
            "article": VICTIMES_ARTICLE,
        },
    }
    return bilan, resultats


def lignes_csv(resultats):
    for r in sorted(resultats, key=lambda r: -r["nb_transactions"]):
        s = r["eth_sorti"]
        yield {
            "contrat": r["contrat"], "createur": r["createur"],
            "debut": jour(r["debut"]) if r["debut"] else "",
            "fin": jour(r["fin"]) if r["fin"] else "",
            "nb_transactions": r["nb_transactions"],
            "nb_publiees": r["nb_publiees"],
            "depots_eth": r["depots"], "deposants": len(r["deposants"]),
            "sources_jetons": len(r["sources_jetons"]),
            "sources_indirectes": "|".join(sorted(r["sources_indirectes"])),
            "eth_entre": f"{eth(r['eth_entre']):.6f}",
            "eth_vers_operateurs": f"{eth(s['operateurs']):.6f}",
            "eth_vers_affilies": f"{eth(s['affilies']):.6f}",
            "eth_vers_contrats_liste": f"{eth(s['contrats_liste']):.6f}",
            "eth_hors_listes": f"{eth(s['hors_listes']):.6f}",
            "relais_vers": "|".join(r["relais"]),
            "fonctions": ", ".join(f"{k} ×{v}" for k, v in r["fonctions"].most_common(4)),
            "lien": f"https://etherscan.io/address/{r['contrat']}",
        }


def afficher(b):
    v = b["victimes"]
    print(f"Contrats analysés : {b['contrats_analyses']} sur {NB_CONTRATS} "
          f"(extrapolation ×{b['facteur_extrapolation']})")
    print(f"Période : {b['periode'][0]} → {b['periode'][1]} ; durée de vie médiane "
          f"{b['duree_vie_jours']['mediane']} j, max {b['duree_vie_jours']['max']} j")
    print("\nTransactions reçues par les contrats (fonction | publiée ou non) :")
    for k, n in b["transactions_recues_par_type"].items():
        print(f"  {n:>7}  {k}")
    p = b["publiees_retrouvees_dans_historique"]
    if p["trouvees"] or p["absentes"]:
        print(f"Transactions publiées retrouvées dans l'historique de leur contrat : "
              f"{p['trouvees']} (absentes : {p['absentes']})")
    print(f"\nETH entré dans les contrats : {b['eth_entre']:.2f} ETH, dont "
          f"{b['eth_entre_hors_relais']:.2f} ETH venus de l'extérieur (hors relais entre contrats) ;"
          " sorti vers :")
    for k, x in sorted(b["eth_sorti_par_destination"].items(), key=lambda kv: -kv[1]):
        print(f"  {x:>12.2f} ETH  {k}")
    if b["principales_destinations_hors_listes"]:
        print("Principales destinations hors listes :")
        for a, x in b["principales_destinations_hors_listes"].items():
            print(f"  {x:>12.2f} ETH  {a}")
    print("\nVictimes")
    print(f"  déposants d'ETH (période de l'article)      : {v['deposants_eth']}"
          f"  dont {v['deposants_moins_0001_eth']} ayant déposé moins de 0,001 ETH")
    print(f"  déposants uniquement hors période (exclus)  : {v['deposants_hors_periode_seulement']}")
    print(f"  dépôts par année (toutes périodes)          : {v['depots_par_annee']}")
    print(f"  autres (jetons pris par le contrat)         : {v['sources_jetons_vers_contrats']}")
    print(f"  non comptées (jetons arrivés autrement)     : {v['sources_indirectes_non_comptees']}"
          "  ← échanges, spam ou transferts simples : à examiner")
    print(f"  total contrats (extrapolé ×{b['facteur_extrapolation']}){'':<{max(0, 13 - len(str(b['facteur_extrapolation'])))}}: "
          f"{v['total_contrats']} → {v['total_contrats_extrapole']}")
    print(f"  victimes ERC-20 des transactions publiées : {v['jetons_transactions_publiees']} "
          f"(dont {v['dont_absentes_des_contrats']} absentes des contrats)")
    print(f"  estimation combinée                         : {v['estimation_combinee']} "
          f"(article : {v['article']})")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--contrats", default=str(donnees.LOTS_CONTRATS))
    parser.add_argument("--lots", default=str(donnees.LOTS), help="lots des transactions")
    args = parser.parse_args()
    try:
        listes = donnees.lire_listes()
        contrats = donnees.lire_contrats(args.contrats)
        transactions = donnees.lire_transactions(args.lots)
    except OSError as erreur:
        sys.exit(f"Lecture impossible : {erreur}")
    if not contrats:
        sys.exit("Aucun contrat collecté : lancer d'abord la collecte des contrats (et git pull).")

    bilan, resultats = analyser(contrats, listes, transactions)
    donnees.RESULTATS.mkdir(exist_ok=True)
    (donnees.RESULTATS / "contrats_bilan.json").write_text(
        json.dumps(bilan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lignes = list(lignes_csv(resultats))
    with open(donnees.RESULTATS / "contrats.csv", "w", encoding="utf-8-sig", newline="") as f:
        tableau = csv.DictWriter(f, fieldnames=list(lignes[0]), delimiter=";")
        tableau.writeheader()
        tableau.writerows(lignes)
    afficher(bilan)
    print(f"\nDétail par contrat : {donnees.RESULTATS / 'contrats.csv'}")


if __name__ == "__main__":
    main()