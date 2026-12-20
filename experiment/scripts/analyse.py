#!/usr/bin/env python3
"""
Étape 2 (version 2) : ANALYSER les mesures (statistiques + graphiques).

Lit les fichiers de resultats/ produits par mesure.py (version 2) et produit :
  - resultats/graphique_duree.png          durée apparente de développement des PR
  - resultats/graphique_chevauchement.png  risque de conflit (chevauchement) et conflits non résolus
  - resultats/graphique_tags.png           rythme de livraison (tags par an)
  - resultats/tableau_par_depot.csv        tableau à reprendre dans le rapport
  - resultats/tests_statistiques.txt       chiffres à citer + test de robustesse

PRINCIPE : les résultats sont donnés DÉPÔT PAR DÉPÔT (avec intervalle de confiance à 95 %).
La comparaison des deux groupes n'est qu'indicative : trois dépôts contre trois ne permettent
pas de généraliser. Le test de robustesse recalcule la comparaison en retirant un dépôt à la
fois : si le sens du résultat change, il ne faut pas s'y fier.

Usage : python3 analyse.py
"""
import math
from datetime import date
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from scipy import stats

RES = Path("resultats")
COULEURS = {"gitflow": "#c0392b", "principale": "#2874a6"}
NOMS = {"gitflow": "Type Gitflow (develop / release)", "principale": "Branche principale (main)"}


def wilson(k: int, n: int, z: float = 1.96):
    """Intervalle de confiance à 95 % d'une proportion (méthode de Wilson), en %."""
    if n == 0:
        return float("nan"), float("nan")
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    marge = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return 100 * max(0, centre - marge), 100 * min(1, centre + marge)


def charger():
    resume = pd.read_csv(RES / "resume.csv")
    tags = pd.read_csv(RES / "tags_par_annee.csv")
    morceaux = []
    for _, r in resume.iterrows():
        f = RES / f"pr_{r['depot']}.csv"
        if f.exists():
            t = pd.read_csv(f)
            if len(t):
                t["depot"], t["groupe"] = r["depot"], r["groupe"]
                morceaux.append(t)
    pr = pd.concat(morceaux, ignore_index=True)
    pr["chevauche"] = (pr["fichiers_communs"].fillna(0) > 0).astype(int)
    return resume, pr, tags


def comparer(pr: pd.DataFrame):
    """Compare les deux groupes ; renvoie un dictionnaire de résultats (ou None)."""
    g, p = pr[pr["groupe"] == "gitflow"], pr[pr["groupe"] == "principale"]
    if g.empty or p.empty:
        return None
    out = {}
    for nom, col in [("duree", "duree_jours"), ("divergence", "divergence_commits")]:
        a, b = g[col].dropna(), p[col].dropna()
        u = stats.mannwhitneyu(a, b, alternative="two-sided")
        out[nom] = (a.median(), b.median(), u.pvalue)
    tg = [[int(g["chevauche"].sum()), int(len(g) - g["chevauche"].sum())],
          [int(p["chevauche"].sum()), int(len(p) - p["chevauche"].sum())]]
    out["chevauchement"] = (100 * g["chevauche"].mean(), 100 * p["chevauche"].mean(),
                            stats.fisher_exact(tg)[1])
    return out


def main():
    resume, pr, tags = charger()
    rapport = []

    # ---- Tableau par dépôt --------------------------------------------------------
    lignes = []
    for _, r in resume.iterrows():
        t = pr[pr["depot"] == r["depot"]]
        if t.empty:
            continue
        n = len(t)
        k_chev, k_conf = int(t["chevauche"].sum()), int(t["conflit"].sum())
        lo, hi = wilson(k_chev, n)
        lo2, hi2 = wilson(k_conf, n)
        q1, q3 = t["duree_jours"].quantile([0.25, 0.75])
        annees = (date.fromisoformat(r["fin"]) - date.fromisoformat(r["debut"])).days / 365.25
        lignes.append({
            "depot": r["depot"], "groupe": r["groupe"], "PR_analysees": n,
            "PR_reperees": int(r["pr_reperees"]), "syncs_exclues": int(r["fusions_sync_exclues"]),
            "duree_mediane_j": round(t["duree_jours"].median(), 2),
            "duree_Q1_j": round(q1, 2), "duree_Q3_j": round(q3, 2),
            "divergence_mediane": t["divergence_commits"].median(),
            "chevauchement_%": round(100 * k_chev / n, 1),
            "chevauchement_IC95": f"[{lo:.0f} ; {hi:.0f}]",
            "conflit_non_resolu_%": round(100 * k_conf / n, 1),
            "conflit_IC95": f"[{lo2:.0f} ; {hi2:.0f}]",
            "tags_par_an": round(r["tags_periode"] / annees, 1),
        })
    tab = pd.DataFrame(lignes)
    tab.to_csv(RES / "tableau_par_depot.csv", index=False)
    rapport.append("RÉSULTATS PAR DÉPÔT (IC95 = intervalle de confiance à 95 %)\n" + tab.to_string(index=False))

    # ---- Comparaison des groupes + robustesse -----------------------------------
    glob = comparer(pr)
    if glob:
        rapport.append("\nCOMPARAISON DES GROUPES (INDICATIVE : 3 dépôts contre 3)")
        noms = {"duree": "Durée apparente de développement (jours, médiane)",
                "divergence": "Divergence (commits, médiane)",
                "chevauchement": "Chevauchement de fichiers (% de PR)"}
        for cle, lib in noms.items():
            a, b, pv = glob[cle]
            rapport.append(f"  {lib} : Gitflow = {a:.1f} ; branche principale = {b:.1f} ; p = {pv:.4f}")

        rapport.append("\nTEST DE ROBUSTESSE : on retire un dépôt à la fois")
        for cle, lib in noms.items():
            sens, pvals = [], []
            for depot in pr["depot"].unique():
                sub = comparer(pr[pr["depot"] != depot])
                if sub:
                    a, b, pv = sub[cle]
                    sens.append(a > b)
                    pvals.append(pv)
            stable = all(sens) or not any(sens)
            rapport.append(f"  {lib} : sens du résultat "
                           f"{'STABLE' if stable else 'INSTABLE'} dans {len(sens)} retraits ; "
                           f"p entre {min(pvals):.4f} et {max(pvals):.4f}")
        rapport.append(
            "\nLECTURE : un résultat 'INSTABLE' dépend d'un seul dépôt : ne pas le présenter comme "
            "une différence entre méthodes de travail. Même un résultat stable ne prouve pas que "
            "Gitflow en est la cause (taille de l'équipe, nature du projet, culture de relecture).")

    texte = "\n".join(rapport)
    (RES / "tests_statistiques.txt").write_text(texte, encoding="utf-8")
    print(texte)

    ordre = list(tab["depot"])
    groupe_de = dict(zip(tab["depot"], tab["groupe"]))
    couleurs = [COULEURS[groupe_de[d]] for d in ordre]
    legende = [plt.Rectangle((0, 0), 1, 1, color=c, alpha=0.8) for c in COULEURS.values()]

    # ---- Graphique 1 : durée (échelle log) ---------------------------------------
    fig, ax = plt.subplots(figsize=(8.5, 4.8))
    donnees = [pr[pr["depot"] == d]["duree_jours"].dropna().clip(lower=0.01) for d in ordre]
    boites = ax.boxplot(donnees, patch_artist=True, showfliers=False)
    ax.set_xticks(range(1, len(ordre) + 1))
    ax.set_xticklabels(ordre)
    for b, c in zip(boites["boxes"], couleurs):
        b.set_facecolor(c)
        b.set_alpha(0.75)
    for m in boites["medians"]:
        m.set_color("black")
    ax.set_yscale("log")
    ax.set_ylabel("Durée entre le 1er commit et l'intégration (jours, échelle log)")
    ax.set_title("Durée apparente de développement des pull requests")
    ax.legend(legende, list(NOMS.values()), loc="upper right", fontsize=8)
    fig.tight_layout()
    fig.savefig(RES / "graphique_duree.png", dpi=200)
    plt.close(fig)

    # ---- Graphique 2 : chevauchement et conflits non résolus --------------------------
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.6), sharey=True)
    ymax = 0.0
    for ax, col, ic, titre in [(axes[0], "chevauchement_%", "chevauchement_IC95", "PR dont des fichiers chevauchent\nceux de la branche cible"),
                               (axes[1], "conflit_non_resolu_%", "conflit_IC95", "Intégrations avec un conflit\nnon résolu")]:
        vals = tab[col].astype(float).tolist()
        bornes = [[float(x) for x in s.strip("[]").split(";")] for s in tab[ic]]
        err = [[v - b[0] for v, b in zip(vals, bornes)], [b[1] - v for v, b in zip(vals, bornes)]]
        ax.bar(ordre, vals, color=couleurs, alpha=0.85, yerr=err, capsize=4)
        for i, (v, b) in enumerate(zip(vals, bornes)):       # valeur écrite au-dessus de l'intervalle
            ax.text(i, b[1] + 1.2, f"{v:.0f} %", ha="center", fontsize=9, fontweight="bold")
        ymax = max(ymax, max(b[1] for b in bornes))
        ax.set_title(titre, fontsize=10)
        ax.tick_params(axis="x", rotation=30)
    axes[0].set_ylim(0, ymax + 9)                      # axes partagés : limite commune aux deux graphiques
    axes[0].set_ylabel("Part des PR analysées (%), avec IC à 95 %")
    axes[1].legend(legende, list(NOMS.values()), loc="upper right", fontsize=8)
    fig.tight_layout()
    fig.savefig(RES / "graphique_chevauchement.png", dpi=200)
    plt.close(fig)

    # ---- Graphique 3 : tags par an -----------------------------------------------
    fig, ax = plt.subplots(figsize=(8.5, 4.6))
    barres = ax.bar(ordre, tab["tags_par_an"], color=couleurs, alpha=0.85)
    ax.bar_label(barres, fmt="%.1f", padding=2, fontsize=9)
    ax.set_ylabel("Tags de version par an (moyenne sur la période)")
    ax.set_title("Rythme de livraison")
    ax.legend(legende, list(NOMS.values()), loc="upper left", fontsize=8)
    ax.tick_params(axis="x", rotation=20)
    fig.tight_layout()
    fig.savefig(RES / "graphique_tags.png", dpi=200)
    plt.close(fig)

    print("\nGraphiques et tableau enregistrés dans le dossier resultats/.")


if __name__ == "__main__":
    main()
