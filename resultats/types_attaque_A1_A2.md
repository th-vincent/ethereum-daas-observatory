# Attaques A1 (Claim ETH) et A2 (ERC-20 direct) : part et pertes

Données : les 87 077 transactions de partage publiées par le papier, toutes collectées
(état du 2026-12-14). Les pertes totales valorisées sont de 128,6 M$.

## Les deux types

- **A1, Claim ETH.** La victime appelle elle-même une fonction du contrat de la liste,
  `claim()` (7 224 tx) ou `claimRewards()` (1 119 tx), en envoyant de l'ETH. Le contrat
  reverse tout de suite l'ETH à l'opérateur et à l'affilié, dans la même transaction.
  C'est le contrat « classique » où la victime croit réclamer une récompense.
- **A2, ERC-20 direct (transferFrom).** La victime a d'abord signé une autorisation sur
  ses jetons. Un robot du drainer appelle ensuite `multicall` sur le contrat, qui fait
  `transferFrom` de la victime directement vers l'opérateur et l'affilié.

## Chiffres

| | A1 : Claim ETH | A2 : ERC-20 direct |
|---|---|---|
| Transactions | 8 343 (9,6 % des 87 077) | 45 476 (52,2 %) |
| Victimes distinctes | 7 796 | 37 076 |
| Pertes | 3,05 M$ (2,4 % des 128,6 M$) | 97,3 M$ (75,7 %) |
| Perte moyenne par victime | 391 $ | 2 625 $ |
| Perte médiane par victime | 26 $ | 153 $ |
| Victimes ayant perdu moins de 1 000 $ | 97,2 % | 77,8 % |

435 victimes ont subi les deux types d'attaque.

À eux deux, A1 et A2 couvrent 62 % des transactions et 78 % des pertes. Le reste
correspond aux attaques en deux temps (tirelires B1, jetons stockés B2, dépôts CREATE2
B5) et à 1,5 % de transactions sans victime identifiée.

**Lecture.** A2 représente la moitié des transactions mais les trois quarts des pertes.
Une autorisation sur des jetons permet de vider tout un solde, souvent en stablecoins,
alors qu'avec A1 la victime ne perd que l'ETH qu'elle a envoyé elle-même. La moitié des
victimes A1 ont perdu moins de 26 $.

## Méthode

- **Type de chaque transaction**, d'après la colonne `origine_victime` de
  `resultats/analyse_transactions.csv` (produite par `analyse/analyse.py`) :
  - `expediteur` : A1. Tous les versements sont en ETH et la victime est l'expéditeur
    de la transaction.
  - `jetons` : A2. La victime est la source des jetons versés à l'opérateur et à
    l'affilié.
- **Fonctions appelées en A1** : prises dans l'historique des contrats
  (`donnees/contrats/lots`, champ `fonction` des transactions reçues par le contrat).
- **Pertes** : montant partagé entre l'opérateur et l'affilié (`usd_operateur` +
  `usd_affilie`), au prix du jour (midi UTC, DefiLlama). C'est la même base que les gains
  de `analyse.py`. Quand une transaction a plusieurs victimes, la perte est répartie à
  parts égales entre elles.

## Limites

- Les pertes A2 sont un peu sous-estimées : la plupart des 4 044 versements ERC-20 sans
  prix connu sont en A2.
- On ne peut pas distinguer `approve`, `permit` et Permit2 : il faudrait l'`input` des
  transactions, qui n'est pas collecté.
