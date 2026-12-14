# ethereum-daas-observatory

Reproduction des résultats du papier IMC 2025 « Unmasking the Shadow Economy: A Deep Dive
into Drainer-as-a-Service Phishing on Ethereum » (He et al.) à partir de leur dataset
publié (https://github.com/blocksecteam/DaaS_dataset). Projet étudiant, CentraleSupélec,
3A cyber.

## Démarche

1. **Collecte** (`collecte/`, via GitHub Actions et l'API Routescan) : le détail des
   87 077 transactions de partage publiées, et l'historique complet des 1 910 contrats
   de partage.
2. **Analyse** (`analyse/`) : recalcul des indicateurs du papier (gains des opérateurs et
   des affiliés, victimes, ratios de partage) et comparaison avec ses chiffres.

## Lancer l'analyse

Python 3 standard, sans dépendance. Depuis la racine du dépôt :

```bash
git clone --depth 1 https://github.com/blocksecteam/DaaS_dataset donnees_article
python3 analyse/prix.py         # prix en dollars (cache : donnees/prix/prix.json)
python3 analyse/analyse.py      # transactions publiées → resultats/analyse_bilan.json
python3 analyse/contrats.py     # historique des contrats → resultats/contrats_bilan.json
python3 analyse/sources_eth.py  # origine de l'ETH versé aux opérateurs et affiliés
```

`resultats/analyse_transactions.csv` (une ligne par transaction) est régénéré par
`analyse.py` et n'est pas versionné (environ 30 Mo).

## Principaux résultats (collecte complète : 87 077 transactions, 1 910 contrats)

| Indicateur | Ce dépôt | Papier |
|---|---|---|
| Gains des affiliés | 109,8 M$ | 111,9 M$ |
| Gains des opérateurs | 18,9 M$ | 23,1 M$ |
| Victimes | 74 944 (dont 18 942 tx de robots, 8 694 contrats de dépôt jetables, 3 531 sources de jetons stockés) | 76 582 |
| Victimes ayant perdu moins de 1 000 $ | 84,1 % | 83,5 % |
| Période | 2023-03-01 → 2025-04-02 | 2023-03-01 → 2025-04-01 |

Détails de méthode : `analyse/README.md` et `collecte/README.md`.
