#!/usr/bin/env python3
"""Relecture locale : candidats par contrat, débits observés et gains par acteur.

Complément au dépôt de Théotime. Aucun appel réseau, aucun fichier source modifié.
Une adresse candidate ne devient confirmée qu'après une annotation manuelle.
"""
import argparse
import bisect
import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

ZERO = '0x' + '0' * 40
DEBUT = int(datetime(2023, 3, 1, tzinfo=timezone.utc).timestamp())
FIN = int(datetime(2025, 4, 2, tzinfo=timezone.utc).timestamp())  # borne exclue


def jour(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime('%Y-%m-%d')


def valeur_usd(prix, ts, actif, quantite, decimales=None):
    """Un prix absent reste None. Les quantités restent entières jusqu'à conversion."""
    if actif.startswith('nft:'):
        return None
    cle = 'coingecko:ethereum' if actif == 'eth' else 'ethereum:' + actif
    info = prix.get(jour(ts), {}).get(cle, {})
    if info.get('price') is None:
        return None
    d = 18 if actif == 'eth' else decimales
    if d in (None, ''):
        d = info.get('decimals')
    if d in (None, ''):
        return None
    if actif != 'eth' and info.get('decimals') is not None:
        if int(d) != int(info['decimals']):
            return None  # désaccord de métadonnées à examiner
    return Decimal(quantite) / Decimal(10) ** int(d) * Decimal(str(info['price']))


def actif_jeton(t):
    if t['norme'] == 'erc20':
        return t['jeton']
    return 'nft:' + t['jeton'] + ':' + str(t.get('id', ''))


def mouvements(e):
    for t in e.get('eth_internes', []):
        if not t['erreur'] and int(t['wei']) > 0:
            yield 'eth', t['de'], t['vers'], int(t['wei'])
    for t in e.get('transferts', []):
        if t['norme'] == 'erc20' and int(t['quantite']) > 0:
            yield t['jeton'], t['de'], t['vers'], int(t['quantite'])


def lire_validations(chemin):
    if chemin is None:
        return {}
    with Path(chemin).open(encoding='utf-8-sig', newline='') as f:
        lignes = list(csv.DictReader(f, delimiter=';'))
    resultat = {}
    for l in lignes:
        statut = l.get('statut', '').strip().lower()
        if statut not in ('confirme', 'ecarte', 'a_examiner'):
            raise ValueError('Statut attendu : confirme, ecarte ou a_examiner.')
        if statut != 'a_examiner' and not l.get('justification', '').strip():
            raise ValueError('Une confirmation ou exclusion nécessite une justification.')
        if l['id'] in resultat:
            raise ValueError('Identifiant répété dans les validations : ' + l['id'])
        resultat[l['id']] = l
    return resultat


def construire(transactions, contrats, listes, prix, horloge, fenetre=3600, validations=None):
    """Construit les observations ; ne transforme pas une heuristique en preuve de vol."""
    validations = validations or {}
    acteurs = listes['operateurs'] | listes['affilies']
    exclus = acteurs | listes['contrats'] | {ZERO, ''}
    observations, partages = {}, defaultdict(list)
    gains = defaultdict(lambda: {'usd': Decimal(0), 'sans_prix': 0, 'tx': set()})
    filtres = Counter()

    def ajouter(c, source, tx, actif, q, ts, motif, decimales=None, origine_date='lot_contrat'):
        if source in exclus:
            filtres['source_connue_ou_nulle'] += 1
            return
        if q <= 0:
            filtres['quantite_non_positive'] += 1
            return
        if ts is None or not DEBUT <= ts < FIN:
            filtres['hors_periode_ou_date_absente'] += 1
            return
        cle = (c, source, tx, actif)
        if cle not in observations:
            ident = hashlib.sha256('|'.join(cle).encode()).hexdigest()[:24]
            observations[cle] = dict(id=ident, contrat=c, adresse=source,
                                     transaction=tx, actif=actif, quantite=0,
                                     ts=ts, decimales=decimales, motifs=set(), origines_date=set())
        ligne = observations[cle]
        ligne['quantite'] += q  # préserve plusieurs événements légitimes identiques
        ligne['motifs'].add(motif)
        ligne['origines_date'].add(origine_date)

    # 1. Débits directs vers les bénéficiaires publiés et flux reçus par ces acteurs.
    for e in transactions.values():
        if e.get('succes') is False:
            filtres['transaction_echouee'] += 1
            continue
        ts = horloge.date(e['bloc'], e.get('horodatage'))
        if ts is None or not DEBUT <= ts < FIN:
            filtres['transaction_hors_periode_ou_date_absente'] += 1
            continue
        c = e['appele'] if e.get('appele') in listes['contrats'] else 'non_attribue'
        groupes = defaultdict(lambda: {'q': 0, 'roles': set()})
        for actif, source, vers, q in mouvements(e):
            if vers not in acteurs or source in acteurs:
                continue
            role = 'operateur' if vers in listes['operateurs'] else 'affilie'
            g = gains[(vers, role)]
            v = valeur_usd(prix, ts, actif, q)
            g['sans_prix'] += v is None
            g['usd'] += v if v is not None else Decimal(0)
            g['tx'].add(e['tx'])
            p = groupes[(source, actif)]
            p['q'] += q
            p['roles'].add(role)
            if source not in exclus:
                motif = 'debit_erc20_direct' if actif != 'eth' else 'source_eth_interne_a_examiner'
                ajouter(c, source, e['tx'], actif, q, ts, motif,
                        origine_date='lot_transaction' if e.get('horodatage') else 'horloge_bloc')
        for (source, actif), p in groupes.items():
            if source in listes['contrats'] and len(p['roles']) == 2:
                partages[(source, actif, p['q'])].append((ts, e['tx']))

    # 2. Dépôts des historiques. La redistribution contrat → acteurs n'est pas un dépôt.
    for c, e in contrats.items():
        recues = [t for t in e['transactions'] if t['vers'] == c and not t['erreur']]
        appels = {t['tx'] for t in recues}
        retours = {(t['tx'], t['vers']) for t in e['jetons']
                   if t['de'] == c and int(t.get('quantite', 1)) > 0}
        retours |= {(t['tx'], t['vers']) for t in e['eth_internes']
                    if t['de'] == c and not t['erreur'] and int(t['wei']) > 0}
        vus = set()
        for t in recues:
            if t['tx'] in vus:
                continue
            vus.add(t['tx'])  # une transaction racine ne figure qu'une fois
            q = int(t['wei'])
            if q > 0:
                ajouter(c, t['de'], t['tx'], 'eth', q, t['ts'], 'depot_eth')
        for t in e['jetons']:
            if t['vers'] != c:
                continue
            motif = 'depot_jeton_appel_direct' if t['tx'] in appels else 'depot_jeton_indirect'
            if (t['tx'], t['de']) in retours:
                motif = 'contrepartie_ou_remboursement_a_examiner'
            ajouter(c, t['de'], t['tx'], actif_jeton(t), int(t.get('quantite', 1)),
                    t['ts'], motif, t.get('decimales'))

    # 3. Pistes dépôt → partage : même contrat, même actif, même quantité, fenêtre explicite.
    for p in partages.values():
        p.sort()
    lignes = []
    for o in observations.values():
        pistes = partages.get((o['contrat'], o['actif'], o['quantite']), [])
        a = bisect.bisect_left(pistes, (o['ts'], ''))
        b = bisect.bisect_right(pistes, (o['ts'] + fenetre, 'z'))
        est_depot = any(m.startswith('depot_') for m in o['motifs'])
        retenues = [(ts, tx) for ts, tx in pistes[a:b] if tx != o['transaction']] if est_depot else []
        liens = [tx for _, tx in retenues]
        v = valeur_usd(prix, o['ts'], o['actif'], o['quantite'], o['decimales'])
        validation = validations.get(o['id'], {})
        lignes.append({
            'id': o['id'], 'contrat': o['contrat'], 'adresse': o['adresse'],
            'transaction': o['transaction'], 'date_utc': jour(o['ts']), 'actif': o['actif'],
            'horodatage_utc': datetime.fromtimestamp(o['ts'], timezone.utc).isoformat(),
            'origine_date': '|'.join(sorted(o['origines_date'])),
            'quantite_brute': str(o['quantite']), 'motif': '|'.join(sorted(o['motifs'])),
            'usd_connu': str(v) if v is not None else '',
            'valorisation': 'connue' if v is not None else 'inconnue',
            'pistes_partage': '|'.join(liens),
            'delais_pistes_secondes': '|'.join(str(ts - o['ts']) for ts, _ in retenues),
            'statut': validation.get('statut', 'a_examiner'),
            'justification': validation.get('justification', ''),
            'lien': 'https://etherscan.io/tx/' + o['transaction'],
        })
    ids = {l['id'] for l in lignes}
    if set(validations) - ids:
        raise ValueError('Des validations ne correspondent pas à ces données ou paramètres.')
    return lignes, gains, dict(filtres)


def agreger(lignes, gains, contrats):
    par_c, par_a = defaultdict(list), defaultdict(list)
    for l in lignes:
        par_c[l['contrat']].append(l)
        par_a[l['adresse']].append(l)

    def resume(groupe):
        gardees = [l for l in groupe if l['statut'] != 'ecarte']
        confirmees = [l for l in gardees if l['statut'] == 'confirme']
        return {
            'candidats_distincts': len({l['adresse'] for l in gardees}),
            'adresses_confirmees_manuellement': len({l['adresse'] for l in confirmees}),
            'observations': len(gardees),
            'transactions_debits_distinctes': len({l['transaction'] for l in gardees}),
            'debits_usd_connus_candidats': str(sum((Decimal(l['usd_connu']) for l in gardees if l['usd_connu']), Decimal(0))),
            'debits_sans_valorisation': sum(not l['usd_connu'] for l in gardees),
            'debits_confirmes_usd_connus': str(sum((Decimal(l['usd_connu']) for l in confirmees if l['usd_connu']), Decimal(0))),
            'debits_confirmes_sans_valorisation': sum(not l['usd_connu'] for l in confirmees),
            'valorisation_debits_confirmes': ('aucun_debit_confirme' if not confirmees else
                                             'partielle' if any(not l['usd_connu'] for l in confirmees) else 'complete'),
            'pistes_depot_partage': sum(bool(l['pistes_partage']) for l in gardees),
            'observations_ecartees_manuellement': len(groupe) - len(gardees),
        }

    cs = [{'contrat': c, **resume(par_c[c])} for c in sorted(set(contrats) | set(par_c))]
    ads = [{'adresse': a, 'nombre_contrats': len({l['contrat'] for l in ls if l['statut'] != 'ecarte'}),
            **resume(ls)} for a, ls in sorted(par_a.items())]
    acteurs = [{'adresse': a, 'role': role, 'transactions': len(g['tx']),
                'gains_usd_connus': str(g['usd']), 'versements_sans_prix': g['sans_prix']}
               for (a, role), g in sorted(gains.items())]
    return cs, ads, acteurs, resume(lignes)


def ecrire_csv(chemin, lignes):
    if not lignes:
        return
    with chemin.open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(lignes[0]), delimiter=';')
        w.writeheader()
        w.writerows(lignes)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--projet', type=Path, default=Path.cwd())
    p.add_argument('--sortie', type=Path, default=Path('resultats_audit'))
    p.add_argument('--fenetre-secondes', type=int, default=3600)
    p.add_argument('--validations', type=Path)
    args = p.parse_args()
    if args.fenetre_secondes < 0:
        p.error('La fenêtre doit être positive ou nulle.')
    root = args.projet.resolve()
    if not (root / 'analyse/donnees.py').exists():
        p.error('Lancer depuis la racine du dépôt ou préciser --projet.')
    sys.path.insert(0, str(root / 'analyse'))
    import donnees
    print('Lecture des listes et des lots locaux…', flush=True)
    listes = donnees.lire_listes()
    txs, cs = donnees.lire_transactions(), donnees.lire_contrats()
    f_prix = root / 'donnees/prix/prix.json'
    prix = json.loads(f_prix.read_text()) if f_prix.exists() else {}
    observations, gains, filtres = construire(txs, cs, listes, prix, donnees.Horloge(txs),
                                             args.fenetre_secondes, lire_validations(args.validations))
    par_c, par_a, acteurs, bilan = agreger(observations, gains, cs)
    sortie = args.sortie.resolve()
    sortie.mkdir(parents=True, exist_ok=True)
    ecrire_csv(sortie / 'observations.csv', observations)
    ecrire_csv(sortie / 'par_contrat.csv', par_c)
    ecrire_csv(sortie / 'par_adresse.csv', par_a)
    ecrire_csv(sortie / 'gains_par_acteur.csv', acteurs)
    bilan.update(transactions_chargees=len(txs), contrats_charges=len(cs), filtres=filtres,
                 periode_utc=['2023-03-01', '2025-04-01 inclus'],
                 fenetre_pistes_secondes=args.fenetre_secondes,
                 note='Candidats et débits observés ; aucune victime automatiquement confirmée.')
    (sortie / 'bilan.json').write_text(json.dumps(bilan, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(bilan, ensure_ascii=False, indent=2))
    print('Tableaux :', sortie)


if __name__ == '__main__':
    main()
