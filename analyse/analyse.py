#!/usr/bin/env python3
"""Recalcule les chiffres de l'article IMC 2025 à partir des transactions déjà collectées.

Utilisable à tout moment de la collecte : les transactions étant collectées dans un ordre
aléatoire, l'analyse porte sur un échantillon aléatoire et les totaux sont extrapolés.

Méthode (article, §4.2, §4.3 et §5.1) :
  - versement : transfert d'ETH (interne) ou d'ERC-20 vers un opérateur ou un affilié
    publié, depuis une adresse qui n'en est pas un ;
  - paire de partage : versements d'un même actif, depuis une même adresse, vers un
    opérateur et un affilié ; part opérateur = montant opérateur / total ;
  - gains : somme des versements (ce que reçoivent opérateurs et affiliés) ;
  - victimes : sources des jetons volés (ERC-20 ou NFT) envoyés aux comptes DaaS ;
    à défaut, l'expéditeur de la transaction (cas ETH, où la victime envoie elle-même).
    Si cet expéditeur est un robot (il initie au moins SEUIL_ROBOT transactions publiées :
    retrait d'un contrat tirelire), la victime n'est pas identifiable et chaque
    transaction compte pour une victime distincte. Si c'est un opérateur listé qui vide un
    contrat de dépôt à usage unique (hors liste), la victime est ce contrat de dépôt.
    Si le versement d'ERC-20 part d'un contrat de la liste qui stockait les jetons (B2),
    les victimes sont celles qui avaient envoyé ce jeton au contrat juste avant
    (historique des contrats).
Les NFT ne sont pas valorisés : l'article indique qu'ils sont revendus et que c'est
l'ETH obtenu qui est partagé, donc déjà compté.
"""

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal

import donnees

ETH = "eth"
ZERO = "0x" + "0" * 40
RATIOS_CONNUS = (10, 12.5, 15, 17.5, 20, 25, 30, 33, 40)  # part opérateur, en %
ARTICLE = {
    "transactions": 87077,
    "gains_operateurs_usd": 23.1e6,
    "gains_affilies_usd": 111.9e6,
    "victimes": 76582,
    "debut": "2023-03-01",
    "fin": "2025-04-01",
}
SEUIL_ROBOT = 10  # tx initiées à partir desquelles un expéditeur est un robot. Vérifié
# sur 85 253 tx : les vraies victimes font au plus 8 `claim` avec ETH ; les robots (≥ 32 tx)
# ne font que des `withdraw` sans ETH. Tout seuil entre 9 et 32 donne le même résultat.
SEUIL_SOURCE_STOCKEE = 5  # une source rattachée à ≥ 5 versements B2 n'est pas une victime
# (contrats de staking, distributeurs… ; vérifié à la main sur les plus fréquentes)
CLE_PRIX_ETH = "coingecko:ethereum"
FICHIER_PRIX = donnees.RACINE / "donnees" / "prix" / "prix.json"


# --------------------------------------------------------------------------- par transaction

def flux(e):
    """Mouvements d'actifs fongibles : (actif, de, vers, quantité entière)."""
    for i in e["eth_internes"]:
        if not i["erreur"] and int(i["wei"]) > 0:
            yield ETH, i["de"], i["vers"], int(i["wei"])
    for t in e["transferts"]:
        if t["norme"] == "erc20" and int(t["quantite"]) > 0:
            yield t["jeton"], t["de"], t["vers"], int(t["quantite"])


def robots(transactions):
    """Expéditeurs qui initient au moins SEUIL_ROBOT transactions publiées.

    Seuls ceux absents des listes comptent une victime par transaction : un opérateur
    listé qui initie la transaction n'est pas traité comme un robot (pas de victime).
    """
    nb = Counter(e["expediteur"] for e in transactions.values() if e["expediteur"])
    return frozenset(a for a, n in nb.items() if n >= SEUIL_ROBOT)


def analyser_transaction(e, listes, robots=frozenset()):
    op, aff, contrats = listes["operateurs"], listes["affilies"], listes["contrats"]
    daas = op | aff
    attaquants = daas | contrats

    # Versements vers opérateurs / affiliés, regroupés par (actif, source).
    groupes = defaultdict(lambda: {"op": 0, "aff": 0, "op_adr": set(), "aff_adr": set()})
    for actif, de, vers, q in flux(e):
        if vers not in daas or de in daas:
            continue
        g = groupes[(actif, de)]
        if vers in op:  # une adresse dans les deux listes est traitée comme opérateur
            g["op"] += q
            g["op_adr"].add(vers)
        else:
            g["aff"] += q
            g["aff_adr"].add(vers)

    paires = []
    for (actif, source), g in groupes.items():
        total = g["op"] + g["aff"]
        paires.append({
            "actif": actif, "source": source, "op": g["op"], "aff": g["aff"],
            "complete": g["op"] > 0 and g["aff"] > 0,
            "part_op": float(Decimal(g["op"]) * 100 / total) if total else None,
            "op_adr": sorted(g["op_adr"]), "aff_adr": sorted(g["aff_adr"]),
        })

    # Victimes : sources des jetons (ERC-20 ou NFT) remis aux comptes DaaS ou aux contrats.
    victimes_jetons = {t["de"] for t in e["transferts"]
                       if t["vers"] in attaquants and t["de"] not in attaquants and t["de"] != ZERO}
    victimes, origine_victime = set(victimes_jetons), "jetons"
    if not groupes:
        victimes = set()  # aucun versement aux comptes DaaS : pas de vol confirmé
    elif not victimes and all(actif == ETH for actif, _ in groupes):
        # Cas ETH : la victime envoie elle-même l'ETH au contrat. Ne s'applique pas quand
        # un contrat reverse des jetons déjà volés : l'expéditeur est alors un robot de
        # l'opérateur (absent des listes), pas une victime.
        origine_victime = "expediteur"
        if e["expediteur"] in robots and e["expediteur"] not in attaquants:
            # Retrait d'une tirelire par un robot : victime inconnue, une par transaction.
            origine_victime = "robot"
            victimes = {f"{e['expediteur']}#{e['tx']}"}
        elif e["expediteur"] in op:
            # Un opérateur listé vide des contrats de dépôt à usage unique (un par victime :
            # la victime y a envoyé son ETH via claim()). Victime = le contrat de dépôt.
            sources = {p["source"] for p in paires if p["source"] not in contrats}
            if sources:
                origine_victime = "depot_jetable"
                victimes = sources
        elif e["expediteur"] and e["expediteur"] not in attaquants:
            victimes = {e["expediteur"]}

    actifs = {p["actif"] == ETH for p in paires}
    cas = {frozenset(): "aucun", frozenset({True}): "eth",
           frozenset({False}): "erc20"}.get(frozenset(actifs), "eth+erc20")
    return {"paires": paires, "victimes": victimes, "victimes_jetons": victimes_jetons,
            "origine_victime": origine_victime, "cas": cas}


# --------------------------------------------------------------------------- prix

def victimes_jetons_stockes(transactions, resultats, listes, contrats_hist):
    """Victimes des versements B2 : jetons ERC-20 stockés dans un contrat de la liste.

    Dans une tx sans victime visible, le contrat lui-même verse les jetons à l'opérateur
    et à l'affilié ; la victime les lui avait envoyés dans une transaction antérieure.
    On rattache chaque versement aux arrivées du même jeton dans le contrat depuis le
    versement précédent de ce jeton (historique des contrats). Renvoie {tx: victimes}.
    """
    attaquants = listes["operateurs"] | listes["affilies"] | listes["contrats"]
    cibles = []  # (tx, contrat, jeton, bloc)
    for tx, r in resultats.items():
        if r["victimes"] or r["cas"] != "erc20":
            continue
        for p in r["paires"]:
            if p["source"] in listes["contrats"] and p["source"] in contrats_hist:
                cibles.append((tx, p["source"], p["actif"], transactions[tx]["bloc"]))
    arrivees, sorties = defaultdict(list), defaultdict(list)
    for c in {c for _, c, _, _ in cibles}:
        for j in contrats_hist[c]["jetons"]:
            if j["norme"] != "erc20":
                continue
            if j["vers"] == c and j["de"] not in attaquants and j["de"] != ZERO:
                arrivees[(c, j["jeton"])].append((j["bloc"], j["de"]))
            elif j["de"] == c:
                sorties[(c, j["jeton"])].append(j["bloc"])
    liens = defaultdict(set)
    for tx, c, jeton, bloc in cibles:
        precedent = max((b for b in sorties[(c, jeton)] if b < bloc), default=-1)
        liens[tx] |= {de for b, de in arrivees[(c, jeton)] if precedent <= b <= bloc}
    frequence = Counter(de for v in liens.values() for de in v)
    return {tx: {de for de in v if frequence[de] < SEUIL_SOURCE_STOCKEE}
            for tx, v in liens.items()}


def charger_prix():
    if not FICHIER_PRIX.exists():
        return None
    return json.loads(FICHIER_PRIX.read_text(encoding="utf-8"))


def jour(horodatage):
    return datetime.fromtimestamp(horodatage, timezone.utc).strftime("%Y-%m-%d")


def cle_prix(actif):
    return CLE_PRIX_ETH if actif == ETH else "ethereum:" + actif


def besoins_prix(transactions, listes):
    """Couples (jour, clé d'actif) à valoriser : utilisé par prix.py."""
    horloge = donnees.Horloge(transactions)
    besoins = defaultdict(set)
    for e in transactions.values():
        ts = horloge.date(e["bloc"], e.get("horodatage"))
        if ts is None:
            continue
        for p in analyser_transaction(e, listes)["paires"]:
            besoins[jour(ts)].add(cle_prix(p["actif"]))
    return besoins


def valeur_usd(prix, j, actif, quantite):
    """None si l'actif n'a pas de prix ce jour-là."""
    info = (prix or {}).get(j, {}).get(cle_prix(actif))
    if not info or info.get("price") is None:
        return None
    decimales = 18 if actif == ETH else info.get("decimals")
    if decimales is None:
        return None
    return float(Decimal(quantite) / (Decimal(10) ** int(decimales))) * float(info["price"])


# --------------------------------------------------------------------------- agrégation

def ratio_proche(part):
    if part is None:
        return "?"
    proche = min(RATIOS_CONNUS, key=lambda r: abs(r - part))
    return f"{proche:g} %" if abs(proche - part) <= 0.6 else "autre"


def analyser(transactions, listes, contrats_hist=None):
    horloge = donnees.Horloge(transactions)
    prix = charger_prix()
    lignes, cas, ratios = [], Counter(), Counter()
    roles_par_montant = Counter()
    eth = {"op": 0, "aff": 0}
    usd = {"op": 0.0, "aff": 0.0}
    non_valorise = Counter()
    pertes_victimes = defaultdict(float)
    victimes_toutes, origine = set(), Counter()
    dates = []
    par_tx = []  # (usd opérateurs, usd affiliés, victimes) pour le bootstrap
    appele_liste = Counter()
    liste_robots = robots(transactions)
    depots_jetables = set()
    resultats = {tx: analyser_transaction(e, listes, liste_robots)
                 for tx, e in transactions.items()}
    jetons_stockes = victimes_jetons_stockes(transactions, resultats, listes,
                                             contrats_hist or {})
    for tx, victimes in jetons_stockes.items():
        if victimes:
            resultats[tx]["victimes"] = victimes
            resultats[tx]["origine_victime"] = "jetons_stockes"

    for e in transactions.values():
        r = resultats[e["tx"]]
        ts = horloge.date(e["bloc"], e.get("horodatage"))
        j = jour(ts) if ts else None
        if ts:
            dates.append(ts)
        cas[r["cas"]] += 1
        appele_liste[e["appele"] in listes["contrats"]] += 1
        origine[r["origine_victime"] if r["victimes"] else "aucune"] += 1
        victimes_toutes |= r["victimes"]
        if r["origine_victime"] == "depot_jetable":
            depots_jetables |= r["victimes"]

        usd_tx = {"op": 0.0, "aff": 0.0}
        for p in r["paires"]:
            if p["complete"]:
                ratios[ratio_proche(p["part_op"])] += 1
                roles_par_montant["petit = opérateur" if p["op"] < p["aff"]
                                  else "petit = affilié" if p["op"] > p["aff"]
                                  else "parts égales"] += 1
            if p["actif"] == ETH:
                eth["op"] += p["op"]
                eth["aff"] += p["aff"]
            for role in ("op", "aff"):
                if not p[role]:
                    continue
                if prix is None:
                    continue
                v = valeur_usd(prix, j, p["actif"], p[role]) if j else None
                if v is None:
                    non_valorise[ETH if p["actif"] == ETH else "erc20"] += 1
                else:
                    usd_tx[role] += v
        usd["op"] += usd_tx["op"]
        usd["aff"] += usd_tx["aff"]
        par_tx.append((usd_tx["op"], usd_tx["aff"], r["victimes"]))
        for victime in r["victimes"]:  # perte répartie entre les victimes de la transaction
            pertes_victimes[victime] += (usd_tx["op"] + usd_tx["aff"]) / len(r["victimes"])

        premiere = next((p for p in r["paires"] if p["complete"]), None)
        lignes.append({
            "transaction": e["tx"], "date": j or "", "cas": r["cas"],
            "contrat_appele": e["appele"],
            "appele_dans_liste": "oui" if e["appele"] in listes["contrats"] else "non",
            # D'où partent les versements : la victime (ERC-20 standard) ou un contrat
            # (ETH, vol en deux temps). Clé de jointure avec resultats/contrats.csv.
            "source_fonds": "|".join(sorted({p["source"] for p in r["paires"]})),
            "nb_paires": sum(p["complete"] for p in r["paires"]),
            "part_operateur_pct": f"{premiere['part_op']:.2f}" if premiere else "",
            "ratio": ratio_proche(premiere["part_op"]) if premiere else "",
            "eth_operateur": str(Decimal(sum(p["op"] for p in r["paires"] if p["actif"] == ETH)) / 10**18),
            "eth_affilie": str(Decimal(sum(p["aff"] for p in r["paires"] if p["actif"] == ETH)) / 10**18),
            "usd_operateur": f"{usd_tx['op']:.2f}" if prix else "",
            "usd_affilie": f"{usd_tx['aff']:.2f}" if prix else "",
            "victimes": "|".join(sorted(r["victimes"])),
            "origine_victime": r["origine_victime"] if r["victimes"] else "",
            "lien": f"https://etherscan.io/tx/{e['tx']}",
        })

    n = len(transactions)
    facteur = ARTICLE["transactions"] / n
    victimes_moins_1000 = (sum(v < 1000 for v in pertes_victimes.values()) / len(pertes_victimes)
                           if prix and pertes_victimes else None)
    bilan = {
        "date_analyse_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "transactions_analysees": n,
        "part_du_dataset_pct": round(100 * n / ARTICLE["transactions"], 2),
        "facteur_extrapolation": round(facteur, 2),
        "periode": [jour(min(dates)), jour(max(dates))] if dates else None,
        "cas": dict(cas),
        "contrat_appele_dans_liste": {"oui": appele_liste[True], "non": appele_liste[False]},
        "ratios_part_operateur": dict(ratios.most_common()),
        "roles_selon_montants": dict(roles_par_montant),
        "gains_eth": {k: float(Decimal(v) / 10**18) for k, v in eth.items()},
        "prix_disponibles": prix is not None,
        "gains_usd_echantillon": usd if prix else None,
        "gains_usd_extrapoles": {k: v * facteur for k, v in usd.items()} if prix else None,
        "versements_non_valorises": dict(non_valorise),
        "victimes_echantillon": len(victimes_toutes),
        "victimes_extrapolees_naif": round(len(victimes_toutes) * facteur),
        "origine_victime": dict(origine),
        "robots": {"seuil_tx": SEUIL_ROBOT, "adresses": len(liste_robots),
                   "victimes_comptees_une_par_tx": origine["robot"]},
        "depots_jetables": {"tx": origine["depot_jetable"],
                            "contrats_distincts": len(depots_jetables)},
        "jetons_stockes": {"tx": origine["jetons_stockes"],
                           "victimes": len(set().union(*jetons_stockes.values())),
                           "historique_contrats": bool(contrats_hist)},
        "victimes_perte_moins_1000_usd_pct": round(100 * victimes_moins_1000, 1)
        if victimes_moins_1000 is not None else None,
        "intervalles_90pct": bootstrap(par_tx, facteur, prix is not None),
    }
    return bilan, lignes


def bootstrap(par_tx, facteur, avec_prix, tirages=300, graine=7):
    """Intervalle à 90 % des gains extrapolés, par rééchantillonnage des transactions.

    Mesure seulement l'incertitude due au tirage de l'échantillon, pas les biais de méthode.
    Pas d'intervalle pour les victimes : un nombre de victimes distinctes ne se prête pas
    au rééchantillonnage avec remise (les tirages répétés le font baisser artificiellement).
    """
    import random
    hasard = random.Random(graine)
    n = len(par_tx)
    valeurs = defaultdict(list)
    for _ in range(tirages):
        tirage = [par_tx[hasard.randrange(n)] for _ in range(n)]
        if avec_prix:
            valeurs["op"].append(sum(t[0] for t in tirage) * facteur)
            valeurs["aff"].append(sum(t[1] for t in tirage) * facteur)
    bornes = {}
    for cle, v in valeurs.items():
        v.sort()
        bornes[cle] = [v[int(0.05 * tirages)], v[int(0.95 * tirages) - 1]]
    return bornes


# --------------------------------------------------------------------------- affichage

def millions(x):
    return f"{x / 1e6:,.1f} M$".replace(",", " ")


def afficher(bilan):
    b, a = bilan, ARTICLE
    print(f"Transactions analysées : {b['transactions_analysees']} "
          f"({b['part_du_dataset_pct']} % du dataset, extrapolation ×{b['facteur_extrapolation']})")
    if b["periode"]:
        print(f"Période observée       : {b['periode'][0]} → {b['periode'][1]}  "
              f"(article : {a['debut']} → {a['fin']})")
    print(f"Cas                    : {b['cas']}")
    print(f"Contrat appelé listé   : {b['contrat_appele_dans_liste']}")
    print(f"Part de l'opérateur    : {b['ratios_part_operateur']}")
    print(f"Rôles selon montants   : {b['roles_selon_montants']}")
    print(f"Gains en ETH (natif)   : opérateurs {b['gains_eth']['op']:.2f} ETH, "
          f"affiliés {b['gains_eth']['aff']:.2f} ETH")
    print()
    ic = b["intervalles_90pct"]
    print("Indicateur                | Échantillon | Extrapolé  | Intervalle à 90 %       | Article")
    print("--------------------------|-------------|------------|-------------------------|----------")
    if b["prix_disponibles"]:
        for cle, nom in (("op", "Gains opérateurs"), ("aff", "Gains affiliés")):
            article = a["gains_operateurs_usd" if cle == "op" else "gains_affilies_usd"]
            intervalle = f"{millions(ic[cle][0])} – {millions(ic[cle][1])}"
            print(f"{nom:<26}| {millions(b['gains_usd_echantillon'][cle]):>11} | "
                  f"{millions(b['gains_usd_extrapoles'][cle]):>10} | {intervalle:<23} | "
                  f"{millions(article)}")
    else:
        print("Gains en dollars          | (lancer d'abord analyse/prix.py)")
    print(f"{'Victimes (naïf)':<26}| {b['victimes_echantillon']:>11} | "
          f"{b['victimes_extrapolees_naif']:>10} | {'—':<23} | {a['victimes']}")
    r = b["robots"]
    print(f"{'  dont tx de robots':<26}| {r['victimes_comptees_une_par_tx']:>11} | "
          f"{'':>10} | {'':<23} |  (une victime par tx de robot non listé)")
    d = b["depots_jetables"]
    print(f"{'  dont dépôts jetables':<26}| {d['contrats_distincts']:>11} | "
          f"{'':>10} | {'':<23} |  (contrats de dépôt vidés par un opérateur listé)")
    js = b["jetons_stockes"]
    print(f"{'  dont tx B2 rattachées':<26}| {js['tx']:>11} | "
          f"{'':>10} | {'':<23} |  (jetons stockés dans un contrat ; "
          f"{js['victimes']} sources)" if js["historique_contrats"] else
          "  (B2 non rattachés : historique des contrats absent)")
    if b["victimes_perte_moins_1000_usd_pct"] is not None:
        print(f"{'Victimes < 1 000 $':<26}| {b['victimes_perte_moins_1000_usd_pct']:>9} % | "
              f"{'':>10} | {'':<23} | 83.5 %")
    if b["versements_non_valorises"]:
        print(f"\nVersements sans prix : {b['versements_non_valorises']}")
    print("\nNB : les intervalles ne mesurent que le hasard de l'échantillon, pas les biais de")
    print("méthode. Les victimes ne sont comptées ici que dans les transactions publiées :")
    print("voir analyse/contrats.py pour celles qui n'apparaissent que dans les contrats.")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--lots", default=str(donnees.LOTS), help="dossier des lots collectés")
    args = parser.parse_args()
    try:
        listes = donnees.lire_listes()
        transactions = donnees.lire_transactions(args.lots)
    except OSError as erreur:
        sys.exit(f"Lecture impossible : {erreur}")
    if not transactions:
        sys.exit("Aucune transaction collectée : lancer d'abord la collecte (et git pull).")

    # Historique des contrats : sert à retrouver les victimes des jetons stockés (B2).
    contrats_hist = (donnees.lire_contrats() if donnees.LOTS_CONTRATS.exists() else {})
    bilan, lignes = analyser(transactions, listes, contrats_hist)
    donnees.RESULTATS.mkdir(exist_ok=True)
    (donnees.RESULTATS / "analyse_bilan.json").write_text(
        json.dumps(bilan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with open(donnees.RESULTATS / "analyse_transactions.csv", "w", encoding="utf-8-sig",
              newline="") as f:
        tableau = csv.DictWriter(f, fieldnames=list(lignes[0]), delimiter=";")
        tableau.writeheader()
        tableau.writerows(sorted(lignes, key=lambda l: (l["cas"] != "aucun", l["date"])))
    afficher(bilan)
    print(f"\nDétail : {donnees.RESULTATS / 'analyse_transactions.csv'} "
          "(les transactions « aucun » en premier, à examiner)")


if __name__ == "__main__":
    main()