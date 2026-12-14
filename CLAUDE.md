# ethereum-daas-observatory

Reproduction des résultats du papier IMC 2025 « Unmasking the Shadow Economy: A Deep Dive
into Drainer-as-a-Service Phishing on Ethereum » (He et al.), à partir du dataset publié
https://github.com/blocksecteam/DaaS_dataset. Projet étudiant (CentraleSupélec, 3A cyber).
Langue de travail : français.

## Chiffres du papier à reproduire

| Indicateur | Papier |
|---|---|
| Contrats / opérateurs / affiliés / transactions de partage | 1 910 / 56 / 6 087 / 87 077 |
| Période | 1er mars 2023 → 1er avril 2025 |
| Gains opérateurs / affiliés | 23,1 M$ / 111,9 M$ |
| Victimes (comptes distincts) | 76 582 |
| Victimes ayant perdu < 1 000 $ | 83,5 % |
| Ratios (échantillon de 5 099 tx, 30 contrats) | opérateur 20 % : 46,0 % ; 15 % : 19,3 % ; 17,5 % : 9,2 % |
| Familles (Tableau 2) | Angel 53,1 M$, Inferno 59,0 M$, Pink 14,7 M$, Ace 3,1 M$… |

Définition du papier (§5.1) : transaction de partage = exactement deux transferts depuis la
même adresse, ratio connu (part opérateur 10, 12,5, 15, 17,5, 20, 25, 30, 33 ou 40 %),
opérateur = plus petite part. Le papier ne décrit PAS comment il compte les victimes ni les
versements différés.

## Structure du repo

```
.github/workflows/collecte.yml            collecte des 87 077 transactions publiées
.github/workflows/collecte-contrats.yml   collecte de l'historique des 1 910 contrats
collecte/collecte.py                      sous-commandes : collecter, collecter-contrats,
                                          ranger [--contrats], bilan, bilan-contrats
analyse/donnees.py                        lecture commune (listes, lots, Horloge bloc→date)
analyse/prix.py                           prix du jour via DefiLlama (cache donnees/prix/prix.json)
analyse/analyse.py                        analyse des transactions publiées
analyse/contrats.py                       analyse de l'historique des contrats
donnees_article/                          clone du dataset du papier (gitignoré)
donnees/collecte/lots/*.jsonl.gz          une ligne JSON par transaction publiée
donnees/contrats/lots/*.jsonl.gz          une ligne JSON par contrat
resultats/                                sorties des analyses (CSV « ; », JSON)
```

Python standard uniquement (pas de dépendances). Lancer les scripts depuis la racine.
`git clone --depth 1 https://github.com/blocksecteam/DaaS_dataset donnees_article` en local.

## Collecte (GitHub Actions, API Routescan sans clé)

- API : `https://api.routescan.io/v2/network/mainnet/evm/1/etherscan/api` (compatible
  Etherscan), 0,55 s entre appels. Mon environnement Claude ne pouvait pas la joindre ;
  GitHub Actions et la machine locale le peuvent.
- Reprise automatique : ordre aléatoire fixé (graine 2025) → toute collecte partielle est
  un échantillon aléatoire ; les erreurs sont retentées au lancement suivant.
- Matrice de partitions, job `enregistrer` qui range, fait le bilan et commite. Les deux
  workflows partagent le groupe de concurrence `collecte-daas`.
- En cas de conflit sur `suivi.json`, le commit fait `git pull --rebase -X theirs` puis
  recalcule le bilan. Ne pas commiter `suivi.json` généré en local.
- Lancement raté récupérable : `gh run download <id> -p 'lot-p*' -D lots_bruts`, puis
  `ranger`, `bilan`, commit.

État au 2026-12-14 : COLLECTE TERMINÉE. Transactions 87 077 / 87 077 (100 %, 0 erreur) ;
contrats 1 910 / 1 910 (100 %). Plus d'extrapolation (facteur ×1,0). Le contrat `0x000037bb…` échouait sur
le délai de 20 s (`txlist` de 10 000 lignes ≈ 31 s) : délai passé à 120 s, contrat
collecté en local et rangé dans `donnees/contrats/lots/local-37bb.jsonl.gz`.
`resultats/analyse_transactions.csv` (30 Mo) n'est plus versionné.

## Formats

Transaction (`donnees/collecte/lots`) : `tx, statut, bloc, horodatage (seulement si ETH
interne), expediteur, appele, succes, eth_internes[{de,vers,wei,type,erreur}],
transferts[{norme erc20|erc721|erc1155, jeton, de, vers, quantite, id}], autres_logs`.

Contrat (`donnees/contrats/lots`) : `contrat, statut, creation{createur,tx},
transactions[{tx,bloc,ts,de,vers,wei,erreur,methode,fonction}], eth_internes[...],
jetons[{tx,bloc,ts,norme,jeton,de,vers,symbole,quantite,decimales,id}], avertissements`.
Le champ `input` des transactions N'EST PAS collecté (il faudrait une collecte ciblée des
dépôts pour relier victime ↔ affilié, paramètre de `claimRewards(affiliate)`).

## Règles d'analyse retenues

- Versement = ETH interne ou ERC-20 vers un opérateur/affilié listé, depuis une adresse
  non listée. Paire = même actif, même source, vers opérateur ET affilié.
- Gains = ce que reçoivent opérateurs et affiliés, au prix du jour (midi UTC, DefiLlama).
  NFT non valorisés (revendus, l'ETH obtenu est déjà compté).
- Victime (transactions publiées) : sources des jetons remis aux comptes DaaS ; repli sur
  l'expéditeur SEULEMENT si tous les versements sont en ETH (sinon c'est un robot
  d'opérateur, ex. `0x0000db5c…0000`, `0xACE777…`).
- Robots (`SEUIL_ROBOT = 10` dans `analyse.py`) : expéditeur non listé qui initie ≥ 10 tx
  publiées. Ses tx sont des `withdraw` sans ETH qui vident une tirelire : victime
  inconnue, comptée une par tx (`robot#tx`). 7 robots, 18 529 tx. Vérifié : les vraies
  victimes font au plus 8 `claim` avec ETH, les robots ≥ 32 `withdraw` sans ETH.
- Dépôts jetables : quand un opérateur LISTÉ initie une tx ETH (6 opérateurs, ex.
  `0x000099b4…`, 9 058 tx, 2023-04 → 2024-11), l'ETH vient d'un petit contrat (379 o)
  à usage unique, hors liste : la victime y a envoyé son ETH via `claim()`, puis
  l'opérateur le vide et partage. Victime = ce contrat de dépôt (8 518 distincts). Aucun
  contrat en commun avec les tirelires des robots → pas de double comptage. Pour avoir
  l'adresse réelle de la victime : collecte ciblée (~8 700 appels txlist). Quelques
  « dépôts » servent plusieurs fois (`0xfbdd928b…` 60 tx, `0x0be6fa19…` 44,
  `0xf27d08d5…` 41) : comptés une seule victime chacun.
- Jetons stockés (B2, `victimes_jetons_stockes` dans `analyse.py`) : tx ERC-20 sans
  victime dont les jetons partent d'un contrat de la liste. On lit l'historique des
  contrats et on rattache chaque versement aux arrivées du même jeton dans ce contrat
  depuis le versement précédent de ce jeton ; victimes = ces expéditeurs. Sources
  rattachées à ≥ 5 versements écartées (`SEUIL_SOURCE_STOCKEE`, ex. `0x38d43a6c…`
  = SimpleStakingERC20). 3 798 tx, 3 531 sources. Ces arrivées sont presque toutes
  « indirectes » au sens de `contrats.py` (tx non adressée au contrat).
  `analyse.py` lit donc aussi `donnees/contrats/lots` (≈ 1 min 30 au total).
- `analyse/analyse_rapide.py` : victimes distinctes et détail par robot.
- Victime (contrats) : déposants d'ETH ; sources de jetons seulement dans les transactions
  qui appellent le contrat lui-même, hors contreparties d'échange (pools Uniswap). Les
  autres arrivées de jetons sont « indirectes, à examiner » (spam, échanges d'affiliés,
  transferts simples).
- `analyse.py` donne un intervalle à 90 % (bootstrap) sur les gains ; pas sur les victimes
  (comptage distinct non rééchantillonnable).

## Résultats obtenus

`analyse.py` sur les 87 077 tx (100 %) :
- affiliés 109,8 M$ vs 111,9 ✅ ; opérateurs 18,9 M$ vs 23,1 ❌ (il manque ~4,2 M$, stable
  depuis 79 % de collecte → écart de méthode). L'intervalle bootstrap n'a plus de sens
  pour comparer au papier (plus d'échantillon).
- victimes 74 944 vs 76 582 (−2,1 %) : sources de jetons + expéditeurs 43 597, robots
  18 942 (une par tx), dépôts jetables 8 694, B2 jetons stockés (3 798 tx, 3 531 sources,
  apport net ≈ 2 900) ; tx sans victime restantes : 1 269 (dont 699 sans aucun versement).
  Origines par tx : jetons 45 476, robot 18 942, dépôt jetable 9 249, expéditeur 8 343,
  jetons stockés 3 798, aucune 1 269.
- période 2023-03-01 → 2025-04-02 ✅ ; opérateur = plus petite part dans 100 % des paires ;
  ratios dominants 15 % puis 20 % ; victimes < 1 000 $ : 84,1 % (vs 83,5 %).
- cas : erc20 49 484, eth 36 894, aucun 699 ; 1 seule tx appelle un contrat hors liste ;
  ETH : opérateurs 807 / affiliés 10 965 ETH ; 4 044 versements ERC-20 sans prix.

Types A1 / A2 (`resultats/types_attaque_A1_A2.md`) : A1 8 343 tx (9,6 %), 7 796 victimes,
3,05 M$ (2,4 %), médiane 26 $ ; A2 45 476 tx (52,2 %), 37 076 victimes, 97,3 M$ (75,7 %),
médiane 153 $.

`sources_eth.py` : ETH versé aux affiliés depuis un contrat de la liste 8 961 ETH, hors
liste 2 004 ETH (hypothèse places de marché NFT écartée). `0x000037bb…` est la principale
source (≈ 57 % de l'ETH versé aux affiliés par les contrats).

`contrats.py` sur 1 910 contrats :
- déposants d'ETH dans la période 116 857 (dont 22 423 < 0,001 ETH) ; 10 130 uniquement
  hors période (surtout `0x000037bb…`, actif jusqu'en 2026) ; dépôts par année 2023 :
  64 937, 2024 : 52 015, 2025 : 17 994, 2026 : 3 776 ; victimes ERC-20 des tx publiées
  37 076 ; estimation combinée 146 523. Durée de vie médiane 1,2 j.
- 87 073 tx publiées retrouvées dans l'historique de leur contrat, 3 absentes.
- ETH entré 28 086 (dont 21 285 hors relais) ; sorties : affiliés 11 289, hors listes
  8 297, contrats de la liste 6 800, opérateurs 1 672. ATTENTION : flux d'ETH PAS encore
  filtrés par période (contrairement aux victimes).
- Principales destinations hors listes : `0x314c9dd4…` 320 ETH, `0xde3cc4b1…` 297,
  `0xcb0dec4e…` 283, `0x0000db5c…0000` (robot d'opérateur) 250, `0x442e7d5f…` 192,
  `0xfd582d41…` 191, `0x0b3e87a0…` 188, … `0x61e76440…` 97 (sortie Inferno d'août 2023),
  `0x0000553f…` (`inferno-drainer-4.eth`) 94.

## Typologie observée (non exhaustive)

- A1 Claim ETH : victime → contrat → op/aff dans la même tx (victime = expéditeur).
- A2 ERC-20 direct : `multicall` d'un robot, `transferFrom` victime → op/aff (victime =
  source des jetons) ; 92 % des tx ERC-20.
- B1 tirelire (Inferno, `withdraw(amount, recipient)`) : dépôts accumulés, affiliés payés
  plus tard un par un, l'opérateur se paie à part (souvent hors listes).
- B2 jetons en deux temps : victime → contrat, puis partage (parfois après échange Uniswap
  USDT→WETH). Ex. `0x7936f01d…` : le robot `0x0000db5c…` appelle `multicall` sur
  `0x0000d67f…`, qui verse des BTT à l'opérateur `0xc9841a1d…` et à l'affilié
  `0x889092c1…`. Victimes retrouvées via l'historique des contrats (voir règles).
- B3 façades jetables (créateurs différents) qui renvoient tout à un contrat central, ex.
  `0x000037bb05b2cef17c6469f4bcdb198826ce0000` (≥ 3 façades : `0x86a24746…`,
  `0x0000ea1d…`, `0xb3c91952…`).
- B4 NFT revendus (seulement 6 tx publiées avec un NFT).
- B5 dépôt sur une adresse CREATE2 précalculée : la victime envoie son ETH (`claim()`) à
  une adresse sans code ; un opérateur LISTÉ déploie ensuite le contrat (379 o, hors des
  1 910), qui reverse tout à l'affilié et à l'opérateur. Ex. `0x3b449a09…` (opérateur
  `0x0000e53a…`, dépôt `0x96adcf44…`, affilié `0x9744d237…`) et `0x134fb20e…` (opérateur
  `0x000099b4…`, dépôt `0xdd34133e…`, affilié `0x227a9434…`). Compté dans `analyse.py`
  comme « dépôt jetable » (victime = contrat de dépôt, 8 518). Invisible pour
  `contrats.py` (déposants absents des ~117 000).
- Régularisation d'affilié : l'affilié renvoie des fonds au contrat pour payer la
  commission (ex. Ace Drainer `0x4d804a48…` puis `0x7e124f41…`, publiée) → risque de
  double comptage dans le papier.

## Travail en cours / prochaines étapes

1. Filtrer par période (2023-03-01 → 2025-04-01) les flux d'ETH de `contrats.py`, puis
   identifier les principales destinations hors listes (opérateurs non listés ?) et les
   convertir en dollars pour expliquer les ~4,3 M$ manquants aux opérateurs.
2. Victimes : 74 944 vs 76 582 ; écart restant ≈ 1 600. Pistes : 1 269 tx sans victime
   (dont 699 sans versement) ; adresses réelles derrière les 8 694 dépôts jetables
   (collecte ciblée, peut dédoublonner) ; comparer avec les ~117 000 déposants des contrats.
3. Plus tard : 4 044 versements ERC-20 sans prix ; collecte ciblée de l'`input` des dépôts
   (victime ↔ affilié, chiffres par affilié et par famille).
