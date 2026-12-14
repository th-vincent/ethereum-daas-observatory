#!/usr/bin/env python3
"""Victimes des transactions publiées : combien de distinctes, et qui revient le plus ?

Mêmes règles que analyse.py : un robot (expéditeur d'au moins SEUIL_ROBOT transactions
publiées) qui vide une tirelire compte pour une victime par transaction. Une « victime »
qui revient encore dans des dizaines de transactions reste suspecte.
"""

import collections

import analyse
import donnees

SEUIL = 50  # nombre de transactions au-delà duquel une « victime » est suspecte


def main():
    listes = donnees.lire_listes()
    transactions = donnees.lire_transactions()
    robots = analyse.robots(transactions)
    nb_tx = collections.Counter()
    par_robot = collections.Counter()
    resultats = {tx: analyse.analyser_transaction(e, listes, robots)
                 for tx, e in transactions.items()}
    # Victimes B2 (jetons stockés dans un contrat), comme dans analyse.py.
    for tx, victimes in analyse.victimes_jetons_stockes(
            transactions, resultats, listes, donnees.lire_contrats()).items():
        if victimes:
            resultats[tx].update(victimes=victimes, origine_victime="jetons_stockes")
    for tx, e in transactions.items():
        r = resultats[tx]
        for v in r["victimes"]:
            nb_tx[v] += 1
        if r["origine_victime"] == "robot" and r["victimes"]:
            par_robot[e["expediteur"]] += 1

    print("Victimes distinctes :", len(nb_tx))
    print(f"  dont une par tx de robot : {sum(par_robot.values())} "
          f"({len(par_robot)} robots non listés ; {len(robots)} expéditeurs initient ≥ {analyse.SEUIL_ROBOT} tx)")
    for robot, n in par_robot.most_common():
        print(f"    {robot} : {n} tx")
    print("Victimes x transactions (non distinct) :", sum(nb_tx.values()))
    print("\n20 « victimes » présentes dans le plus de transactions :")
    for v, n in nb_tx.most_common(20):
        print(f"  {v} : {n} tx  https://etherscan.io/address/{v}")
    recurrentes = [v for v, n in nb_tx.items() if n >= SEUIL]
    print(f"\n« Victimes » présentes dans {SEUIL} tx ou plus : {len(recurrentes)} adresses, "
          f"{sum(nb_tx[v] for v in recurrentes)} tx")


if __name__ == "__main__":
    main()
