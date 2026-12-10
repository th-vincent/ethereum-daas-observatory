#!/usr/bin/env python3
"""D'où vient l'ETH versé aux opérateurs et affiliés dans les transactions publiées ?

Compare la source des versements d'ETH (adresse qui paie) avec la liste des contrats de
l'article. Sert à comprendre pourquoi les transactions publiées montrent plus d'ETH versé
aux affiliés que les sorties d'ETH des contrats collectés.
"""

from collections import Counter

import analyse
import donnees


def main():
    listes = donnees.lire_listes()
    transactions = donnees.lire_transactions()
    par_categorie = Counter()
    par_source = Counter()
    nb_tx = Counter()
    for e in transactions.values():
        vues = set()
        for p in analyse.analyser_transaction(e, listes)["paires"]:
            if p["actif"] != analyse.ETH:
                continue
            cat = "contrat de la liste" if p["source"] in listes["contrats"] else "hors liste"
            par_categorie[(cat, "op")] += p["op"]
            par_categorie[(cat, "aff")] += p["aff"]
            if cat == "hors liste":
                par_source[p["source"]] += p["op"] + p["aff"]
            vues.add(cat)
        for cat in vues:
            nb_tx[cat] += 1

    print(f"Transactions analysées : {len(transactions)}\n")
    print("Source des versements d'ETH | transactions | opérateurs (ETH) | affiliés (ETH)")
    for cat in ("contrat de la liste", "hors liste"):
        print(f"{cat:<28}| {nb_tx[cat]:>12} | {par_categorie[(cat, 'op')] / 1e18:>16.2f} | "
              f"{par_categorie[(cat, 'aff')] / 1e18:>14.2f}")
    if par_source:
        print("\nPrincipales sources hors liste (ETH versé) :")
        for adresse, wei in par_source.most_common(10):
            print(f"  {wei / 1e18:>10.2f} ETH  {adresse}  https://etherscan.io/address/{adresse}")


if __name__ == "__main__":
    main()