#!/usr/bin/env python3
"""
Étape 1 (version 2) : MESURER les dépôts, pull request par pull request.

Changements par rapport à la version 1 :
  * On ne mesure QUE des pull requests (PR). Les fusions de synchronisation de
    branches (ex. "Merge branch 'stable'", "Merge branch '2.4-develop'") sont
    exclues : ce ne sont pas des branches de fonctionnalité.
  * Deux sortes de PR sont reconnues, ce qui permet de traiter tous les dépôts
    de la même façon :
       - "fusion"  : la PR a été intégrée par un commit de fusion à 2 parents
                     (message "Merge pull request #N" ou titre se terminant par (#N)) ;
       - "squash"  : la PR a été écrasée en un seul commit (titre se terminant
                     par (#N)). On retrouve alors la branche d'origine grâce à la
                     référence refs/pull/N/head que GitHub conserve.
  * Pour chaque PR de l'échantillon, on mesure :
       - la durée apparente de développement : du premier commit de la PR à son intégration ;
       - la DIVERGENCE : nombre de commits arrivés dans la branche cible pendant que la PR
         était en cours ;
       - le CHEVAUCHEMENT : nombre de fichiers modifiés à la fois par la PR et par la branche
         cible depuis le point de départ de la PR (risque de conflit : plus ce nombre est
         élevé, plus un conflit était possible) ;
       - le CONFLIT NON RÉSOLU : la fusion finale produit-elle un conflit ? (rejeu avec
         `git merge-tree`, rien n'est modifié). Attention : GitHub interdit de fusionner une PR
         en conflit, donc ce taux est naturellement bas ; il ne remplace pas le chevauchement.

Résultats : dossier resultats/ (fichiers CSV), lus ensuite par analyse.py.

Prérequis : Python 3.9+, Git >= 2.38, accès à GitHub.
Usage     : python3 mesure.py                  (tous les dépôts)
            python3 mesure.py flask vue-core   (certains dépôts seulement)
            python3 mesure.py --n 30           (30 PR par dépôt au lieu de 100)
Les clones du dossier clones/ (créés par la version 1) sont réutilisés.
"""
import csv
import random
import re
import statistics
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

# --------------------------------------------------------------------------
# CONFIGURATION
# --------------------------------------------------------------------------
DEPOTS = [
    {"nom": "PrestaShop",    "url": "https://github.com/PrestaShop/PrestaShop.git",
     "groupe": "gitflow",    "debut": "2023-12-18", "fin": "2026-12-18"},
    {"nom": "magento2",      "url": "https://github.com/magento/magento2.git",
     "groupe": "gitflow",    "debut": "2023-12-18", "fin": "2026-12-18"},
    {"nom": "gitextensions", "url": "https://github.com/gitextensions/gitextensions.git",
     "groupe": "gitflow",    "debut": "2015-01-01", "fin": "2020-12-31"},
    {"nom": "flask",         "url": "https://github.com/pallets/flask.git",
     "groupe": "principale", "debut": "2023-12-18", "fin": "2026-12-18"},
    {"nom": "vue-core",      "url": "https://github.com/vuejs/core.git",
     "groupe": "principale", "debut": "2023-12-18", "fin": "2026-12-18"},
    {"nom": "pandas",        "url": "https://github.com/pandas-dev/pandas.git",
     "groupe": "principale", "debut": "2023-12-18", "fin": "2026-12-18"},
]
N_PR = 100        # nombre de PR tirées au hasard par dépôt
GRAINE = 42       # graine du tirage au hasard : résultats reproductibles

DOSSIER_CLONES = Path("clones")
DOSSIER_RESULTATS = Path("resultats")

# Fichiers d'accompagnement ignorés dans le calcul du chevauchement : modifiés par presque
# toutes les PR sans que cela traduise un vrai risque de conflit de code (journaux de
# modifications, fichiers de verrouillage de dépendances, traductions). A citer dans la méthode.
RE_FICHIERS_IGNORES = re.compile(
    r"(^|/)(CHANGES|CHANGELOG|HISTORY|NEWS)(\.[A-Za-z]+)?$"
    r"|whatsnew"
    r"|(^|/)(package-lock\.json|pnpm-lock\.yaml|yarn\.lock|composer\.lock|poetry\.lock|uv\.lock|Pipfile\.lock|Cargo\.lock)$"
    r"|\.(xlf|po|pot)$"
    r"|(^|/)(translations?|i18n|locales?)/",
    re.IGNORECASE)

# Reconnaissance des PR dans les messages de commit
RE_PR_FUSION = re.compile(r"^Merge pull request #(\d+)")
RE_PR_TITRE = re.compile(r"\(#(\d+)\)\s*$")


# --------------------------------------------------------------------------
# Utilitaires Git
# --------------------------------------------------------------------------
def git(depot: Path, *args: str, timeout: int = 600, check: bool = True):
    # encoding="utf-8" est indispensable sous Windows : sinon Python décode avec cp1252
    # et plante sur les messages de commit contenant des emojis ou des caractères spéciaux.
    res = subprocess.run(["git", "-C", str(depot), *args], capture_output=True,
                         encoding="utf-8", errors="replace", timeout=timeout)
    if check and res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} a échoué : {res.stderr.strip()}")
    return res


def verifier_git():
    out = subprocess.run(["git", "--version"], capture_output=True,
                         encoding="utf-8", errors="replace").stdout
    m = re.search(r"(\d+)\.(\d+)", out)
    if not m or (int(m.group(1)), int(m.group(2))) < (2, 38):
        sys.exit(f"Git >= 2.38 requis (version détectée : {out.strip()}).")


def cloner(d: dict) -> Path:
    chemin = DOSSIER_CLONES / f"{d['nom']}.git"
    if not chemin.exists():
        print(f"  clonage de {d['url']} (peut prendre quelques minutes)...")
        DOSSIER_CLONES.mkdir(exist_ok=True)
        subprocess.run(["git", "clone", "--bare", "--filter=tree:0", "-q",
                        d["url"], str(chemin)], check=True, timeout=3000)
    return chemin


# --------------------------------------------------------------------------
# Inventaire des PR d'un dépôt
# --------------------------------------------------------------------------
def inventaire(depot: Path, debut: str, fin: str):
    """Renvoie (liste des PR, nombre de fusions de synchronisation exclues)."""
    prs, exclues = [], 0

    # 1) Commits de fusion à 2 parents
    lignes = git(depot, "log", "--merges", f"--since={debut}", f"--until={fin}",
                 "--format=%H|%P|%ct|%s").stdout.splitlines()
    for ligne in lignes:
        h, parents, date, sujet = ligne.split("|", 3)
        parents = parents.split()
        if len(parents) != 2:
            continue
        m = RE_PR_FUSION.match(sujet) or RE_PR_TITRE.search(sujet)
        if m:
            prs.append({"type": "fusion", "pr": int(m.group(1)), "commit": h,
                        "base": parents[0], "tete": parents[1], "date": int(date)})
        else:
            exclues += 1          # fusion de synchronisation de branches

    # 2) Commits à un seul parent dont le titre se termine par (#N) : PR écrasées
    lignes = git(depot, "log", "--no-merges", f"--since={debut}", f"--until={fin}",
                 "--format=%H|%P|%ct|%s").stdout.splitlines()
    for ligne in lignes:
        h, parents, date, sujet = ligne.split("|", 3)
        parents = parents.split()
        m = RE_PR_TITRE.search(sujet)
        if m and len(parents) == 1:
            prs.append({"type": "squash", "pr": int(m.group(1)), "commit": h,
                        "base": parents[0], "tete": None, "date": int(date)})
    return prs, exclues


def recuperer_tetes(depot: Path, echantillon):
    """Télécharge refs/pull/N/head pour les PR écrasées de l'échantillon."""
    a_recuperer = [p for p in echantillon if p["type"] == "squash"]
    for i in range(0, len(a_recuperer), 20):
        lot = a_recuperer[i:i + 20]
        refspecs = [f"+refs/pull/{p['pr']}/head:refs/pr/{p['pr']}" for p in lot]
        res = git(depot, "fetch", "-q", "origin", *refspecs, timeout=900, check=False)
        if res.returncode != 0:                    # une référence manque : on les prend une à une
            for p, spec in zip(lot, refspecs):
                git(depot, "fetch", "-q", "origin", spec, timeout=300, check=False)
    for p in a_recuperer:
        r = git(depot, "rev-parse", "-q", "--verify", f"refs/pr/{p['pr']}", check=False)
        p["tete"] = r.stdout.strip() or None


# --------------------------------------------------------------------------
# Mesures sur une PR
# --------------------------------------------------------------------------
def duree_developpement(depot: Path, p: dict):
    """Jours entre le premier commit propre à la PR et son intégration, et nb de commits."""
    res = git(depot, "log", "--format=%at", f"{p['base']}..{p['tete']}", timeout=180, check=False)
    dates = [int(x) for x in res.stdout.split()]
    if not dates:
        return None, 0
    return max(0.0, (p["date"] - min(dates)) / 86400), len(dates)


def chevauchement(depot: Path, p: dict):
    """(divergence, fichiers PR, fichiers cible, fichiers communs) ; None si indisponible."""
    mb = git(depot, "merge-base", p["base"], p["tete"], timeout=120, check=False).stdout.strip()
    if not mb:
        return None
    div = git(depot, "rev-list", "--count", f"{p['tete']}..{p['base']}", timeout=180, check=False)
    f_pr = git(depot, "diff", "--name-only", mb, p["tete"], timeout=300, check=False)
    f_base = git(depot, "diff", "--name-only", mb, p["base"], timeout=300, check=False)
    if f_pr.returncode != 0 or f_base.returncode != 0:
        return None
    set_pr = {f for f in f_pr.stdout.split("\n") if f and not RE_FICHIERS_IGNORES.search(f)}
    set_base = {f for f in f_base.stdout.split("\n") if f and not RE_FICHIERS_IGNORES.search(f)}
    return int(div.stdout.strip() or 0), len(set_pr), len(set_base), len(set_pr & set_base)


def rejouer(depot: Path, p: dict):
    """(conflit ?, nb de fichiers en conflit) ; (None, None) si la mesure échoue."""
    res = git(depot, "merge-tree", "--write-tree", "--name-only", p["base"], p["tete"],
              timeout=300, check=False)
    if res.returncode == 0:
        return False, 0
    if res.returncode == 1:
        fichiers = []
        for ligne in res.stdout.splitlines()[1:]:
            if ligne == "":
                break
            fichiers.append(ligne)
        return True, len(fichiers)
    return None, None


# --------------------------------------------------------------------------
# Mesure d'un dépôt
# --------------------------------------------------------------------------
def mesurer(d: dict, n: int):
    print(f"\n=== {d['nom']} ({d['groupe']}) ===")
    depot = cloner(d)
    debut, fin = d["debut"], d["fin"]

    commits = int(git(depot, "rev-list", "--count", f"--since={debut}",
                      f"--until={fin}", "HEAD").stdout)
    prs, exclues = inventaire(depot, debut, fin)
    comptes = Counter(p["type"] for p in prs)
    print(f"  commits : {commits} ; PR repérées : {len(prs)} "
          f"(fusion : {comptes['fusion']}, squash : {comptes['squash']}) ; "
          f"fusions de synchronisation exclues : {exclues}")

    # Tags de version par année
    dates_tags = git(depot, "for-each-ref", "--format=%(creatordate:short)",
                     "refs/tags").stdout.split()
    with open(DOSSIER_RESULTATS / "tags_par_annee.csv", "a", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        for annee, nb in sorted(Counter(t[:4] for t in dates_tags).items()):
            w.writerow([d["nom"], d["groupe"], annee, nb])
    tags_periode = sum(1 for t in dates_tags if debut <= t <= fin)

    # Échantillon aléatoire de PR (sans doublon de numéro)
    uniques = {p["pr"]: p for p in prs}
    echantillon = []
    if uniques:
        random.seed(GRAINE)
        echantillon = random.sample(sorted(uniques.values(), key=lambda p: p["pr"]),
                                    min(n, len(uniques)))
        print(f"  échantillon : {len(echantillon)} PR")
        recuperer_tetes(depot, echantillon)

    lignes, conflits, durees, chevauch, diverg, ignorees = [], [], [], [], [], 0
    for i, p in enumerate(echantillon, 1):
        if not p["tete"]:
            ignorees += 1
            continue
        conflit, nb_fichiers = rejouer(depot, p)
        if conflit is None:
            ignorees += 1
            continue
        duree, nb_commits = duree_developpement(depot, p)
        chev = chevauchement(depot, p)
        div, f_pr, f_base, communs = chev if chev else ("", "", "", "")
        lignes.append([p["pr"], p["type"], datetime.fromtimestamp(p["date"], timezone.utc).date(),
                       "" if duree is None else round(duree, 3), nb_commits,
                       div, f_pr, f_base, communs,
                       int(conflit), nb_fichiers])
        conflits.append(conflit)
        if duree is not None:
            durees.append(duree)
        if chev:
            diverg.append(div)
            chevauch.append(communs)
        if i % 10 == 0:
            print(f"  {i}/{len(echantillon)} PR analysées")
    if ignorees:
        print(f"  {ignorees} PR ignorées (branche introuvable ou erreur de mesure)")

    with open(DOSSIER_RESULTATS / f"pr_{d['nom']}.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["pr", "type", "date_integration", "duree_jours", "nb_commits",
                    "divergence_commits", "fichiers_pr", "fichiers_cible", "fichiers_communs",
                    "conflit", "fichiers_en_conflit"])
        w.writerows(lignes)

    return {
        "depot": d["nom"], "groupe": d["groupe"], "debut": debut, "fin": fin,
        "commits": commits, "pr_reperees": len(prs),
        "pr_fusion": comptes["fusion"], "pr_squash": comptes["squash"],
        "fusions_sync_exclues": exclues, "tags_periode": tags_periode,
        "pr_analysees": len(conflits),
        "taux_chevauchement_pct": round(100 * sum(1 for c in chevauch if c > 0) / len(chevauch), 1) if chevauch else "",
        "divergence_mediane_commits": statistics.median(diverg) if diverg else "",
        "taux_conflit_pct": round(100 * sum(conflits) / len(conflits), 1) if conflits else "",
        "duree_mediane_j": round(statistics.median(durees), 3) if durees else "",
    }


def main():
    verifier_git()
    args = sys.argv[1:]
    n = N_PR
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