#!/usr/bin/env python3
"""
Étape 1 de l'étude : MESURER les dépôts.

Pour chaque dépôt de la liste DEPOTS, le script :
  1. clone l'historique (sans les fichiers : "clone partiel", rapide et léger) ;
  2. compte les commits, les commits de fusion et les tags de version ;
  3. tire au hasard N fusions et, pour chacune, mesure
       - la durée de vie de la branche fusionnée (en jours),
       - si la fusion produit un CONFLIT (en la rejouant avec `git merge-tree`).

Résultats écrits dans le dossier resultats/ (fichiers CSV), lus ensuite par analyse.py.

Prérequis : Python 3.9+, Git >= 2.38 (pour `git merge-tree --write-tree`), accès à GitHub.
Usage     : python3 mesure.py            (tous les dépôts)
            python3 mesure.py flask      (un seul dépôt, pour tester)
            python3 mesure.py --n 30     (30 fusions par dépôt au lieu de 100)
"""
import csv
import random
import statistics
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

# --------------------------------------------------------------------------
# CONFIGURATION : à adapter si besoin
# --------------------------------------------------------------------------
# groupe : "gitflow" (branche develop / release) ou "principale" (branche main)
# debut / fin : période analysée (AAAA-MM-JJ). On choisit une période où le
# dépôt faisait de vraies fusions (commits de fusion), sinon rien à rejouer.
DEPOTS = [
    {"nom": "PrestaShop",    "url": "https://github.com/PrestaShop/PrestaShop.git",
     "groupe": "gitflow",   "debut": "2023-12-18", "fin": "2026-12-18"},
    {"nom": "magento2",      "url": "https://github.com/magento/magento2.git",
     "groupe": "gitflow",   "debut": "2023-12-18", "fin": "2026-12-18"},
    {"nom": "gitextensions", "url": "https://github.com/gitextensions/gitextensions.git",
     "groupe": "gitflow",   "debut": "2015-01-01", "fin": "2020-12-31"},
    {"nom": "flask",         "url": "https://github.com/pallets/flask.git",
     "groupe": "principale", "debut": "2023-12-18", "fin": "2026-12-18"},
    {"nom": "vue-core",      "url": "https://github.com/vuejs/core.git",
     "groupe": "principale", "debut": "2023-12-18", "fin": "2026-12-18"},
    {"nom": "pandas",        "url": "https://github.com/pandas-dev/pandas.git",
     "groupe": "principale", "debut": "2023-12-18", "fin": "2026-12-18"},
]
N_FUSIONS = 100          # nombre de fusions tirées au hasard par dépôt
SEUIL_MIN_FUSIONS = 30   # en dessous, on ne mesure pas les conflits : avec si peu de fusions,
                         # ce ne sont plus des fusions ordinaires (ex. synchronisations de
                         # branches de maintenance) et le taux de conflit serait trompeur
GRAINE = 42              # graine du tirage au hasard : les résultats sont reproductibles

DOSSIER_CLONES = Path("clones")
DOSSIER_RESULTATS = Path("resultats")


# --------------------------------------------------------------------------
# Petites fonctions utilitaires
# --------------------------------------------------------------------------
def git(depot: Path, *args: str, timeout: int = 600, check: bool = True):
    """Lance une commande git dans un dépôt et renvoie le résultat."""
    res = subprocess.run(["git", "-C", str(depot), *args], capture_output=True,
                         text=True, timeout=timeout)
    if check and res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} a échoué : {res.stderr.strip()}")
    return res


def cloner(d: dict) -> Path:
    """Clone partiel 'nu' : tout l'historique des commits, sans les fichiers."""
    chemin = DOSSIER_CLONES / f"{d['nom']}.git"
    if not chemin.exists():
        print(f"  clonage de {d['url']} (peut prendre quelques minutes)...")
        DOSSIER_CLONES.mkdir(exist_ok=True)
        subprocess.run(["git", "clone", "--bare", "--filter=tree:0", "-q",
                        d["url"], str(chemin)], check=True, timeout=3000)
    return chemin


def liste_fusions(depot: Path, debut: str, fin: str):
    """Renvoie les commits de fusion à 2 parents de la période."""
    sortie = git(depot, "log", "--merges", f"--since={debut}", f"--until={fin}",
                 "--format=%H %P %ct").stdout.splitlines()
    fusions = []
    for ligne in sortie:
        morceaux = ligne.split()
        if len(morceaux) == 4:                      # hash + 2 parents + date
            fusions.append({"hash": morceaux[0], "p1": morceaux[1],
                            "p2": morceaux[2], "date": int(morceaux[3])})
    return fusions


def duree_vie_branche(depot: Path, f: dict):
    """Jours entre le 1er commit propre à la branche fusionnée et la fusion."""
    res = git(depot, "log", "--format=%at", f"{f['p1']}..{f['p2']}",
              timeout=120, check=False)
    dates = [int(x) for x in res.stdout.split()]
    if not dates:
        return None
    return max(0.0, (f["date"] - min(dates)) / 86400)


def rejouer_fusion(depot: Path, f: dict):
    """Rejoue la fusion sans rien modifier. Renvoie (conflit?, nb fichiers en conflit)."""
    res = git(depot, "merge-tree", "--write-tree", "--name-only",
              f["p1"], f["p2"], timeout=300, check=False)
    if res.returncode == 0:
        return False, 0
    if res.returncode == 1:                          # code 1 = conflits
        lignes = res.stdout.splitlines()[1:]         # 1re ligne = identifiant d'arbre
        fichiers = []
        for ligne in lignes:
            if ligne == "":
                break                                # puis viennent des messages
            fichiers.append(ligne)
        return True, len(fichiers)
    return None, None                                # autre erreur : on ignore


# --------------------------------------------------------------------------
# Mesure d'un dépôt
# --------------------------------------------------------------------------
def mesurer(d: dict, n: int):
    print(f"\n=== {d['nom']} ({d['groupe']}) ===")
    depot = cloner(d)
    debut, fin = d["debut"], d["fin"]

    commits = int(git(depot, "rev-list", "--count", f"--since={debut}",
                      f"--until={fin}", "HEAD").stdout)
    fusions = liste_fusions(depot, debut, fin)
    print(f"  commits sur la période : {commits} ; fusions : {len(fusions)}")

    # Tags de version par année (rythme de livraison)
    dates_tags = git(depot, "for-each-ref", "--format=%(creatordate:short)",
                     "refs/tags").stdout.split()
    tags_par_an = Counter(t[:4] for t in dates_tags)
    tags_periode = sum(1 for t in dates_tags if debut <= t <= fin)
    with open(DOSSIER_RESULTATS / "tags_par_annee.csv", "a", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        for annee, nb in sorted(tags_par_an.items()):
            w.writerow([d["nom"], d["groupe"], annee, nb])

    # Échantillon de fusions
    lignes, conflits, durees = [], [], []
    if len(fusions) >= SEUIL_MIN_FUSIONS:
        random.seed(GRAINE)
        echantillon = random.sample(fusions, min(n, len(fusions)))
        for i, f in enumerate(echantillon, 1):
            duree = duree_vie_branche(depot, f)
            conflit, nb_fichiers = rejouer_fusion(depot, f)
            if conflit is None:
                continue
            lignes.append([f["hash"][:10],
                           datetime.fromtimestamp(f["date"], timezone.utc).date(),
                           "" if duree is None else round(duree, 2),
                           int(conflit), nb_fichiers])
            conflits.append(conflit)
            if duree is not None:
                durees.append(duree)
            if i % 10 == 0:
                print(f"  {i}/{len(echantillon)} fusions analysées")
    else:
        print(f"  moins de {SEUIL_MIN_FUSIONS} fusions : conflits non mesurés "
              "(dépôt qui écrase ses branches, voir 'squash merge' dans le rapport)")

    with open(DOSSIER_RESULTATS / f"fusions_{d['nom']}.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["fusion", "date", "duree_vie_jours", "conflit", "fichiers_en_conflit"])
        w.writerows(lignes)

    return {
        "depot": d["nom"], "groupe": d["groupe"], "debut": debut, "fin": fin,
        "commits": commits, "fusions": len(fusions),
        "part_fusions_pct": round(100 * len(fusions) / commits, 1) if commits else 0,
        "tags_periode": tags_periode,
        "fusions_analysees": len(conflits),
        "taux_conflit_pct": round(100 * sum(conflits) / len(conflits), 1) if conflits else "",
        "duree_vie_mediane_j": round(statistics.median(durees), 2) if durees else "",
    }


def main():
    args = sys.argv[1:]
    n = N_FUSIONS
    if "--n" in args:
        i = args.index("--n")
        n = int(args[i + 1])
        del args[i:i + 2]
    choisis = [d for d in DEPOTS if not args or d["nom"] in args]
    if not choisis:
        sys.exit(f"Aucun dépôt ne correspond à {args}. Noms possibles : "
                 + ", ".join(d["nom"] for d in DEPOTS))

    DOSSIER_RESULTATS.mkdir(exist_ok=True)
    with open(DOSSIER_RESULTATS / "tags_par_annee.csv", "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerow(["depot", "groupe", "annee", "nb_tags"])

    resume = [mesurer(d, n) for d in choisis]
    with open(DOSSIER_RESULTATS / "resume.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(resume[0].keys()))
        w.writeheader()
        w.writerows(resume)
    print("\nTerminé. Résultats dans le dossier resultats/ (resume.csv en premier).")


if __name__ == "__main__":
    main()
