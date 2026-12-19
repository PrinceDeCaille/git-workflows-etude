#!/usr/bin/env python3
"""
Étape 2 de l'étude : ANALYSER les mesures (statistiques + graphiques).

Lit les fichiers CSV produits par mesure.py (dossier resultats/) et produit :
  - resultats/graphique_duree_vie.png    (durée de vie des branches)
  - resultats/graphique_conflits.png     (taux de fusions en conflit)
  - resultats/graphique_tags.png         (rythme de livraison)
  - resultats/tests_statistiques.txt     (chiffres à citer dans le rapport)

Usage : python3 analyse.py
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")                      # pas de fenêtre : on enregistre des images
import matplotlib.pyplot as plt
import pandas as pd
from scipy import stats

RES = Path("resultats")
COULEURS = {"gitflow": "#c0392b", "principale": "#2874a6"}
NOMS = {"gitflow": "Type Gitflow (develop / release)", "principale": "Branche principale (main)"}


def main():
    resume = pd.read_csv(RES / "resume.csv")
    tags = pd.read_csv(RES / "tags_par_annee.csv")

    # Regroupe toutes les fusions analysées dans un seul tableau
    morceaux = []
    for _, ligne in resume.iterrows():
        fichier = RES / f"fusions_{ligne['depot']}.csv"
        if fichier.exists():
            t = pd.read_csv(fichier)
            if len(t):
                t["depot"], t["groupe"] = ligne["depot"], ligne["groupe"]
                morceaux.append(t)
    fusions = pd.concat(morceaux, ignore_index=True) if morceaux else pd.DataFrame()

    rapport = []
    rapport.append("RÉSUMÉ PAR DÉPÔT\n" + resume.to_string(index=False))

    if len(fusions):
        # ---- H1 : conflits et durée de vie, groupe contre groupe -------------
        par_groupe = fusions.groupby("groupe").agg(
            fusions=("conflit", "size"),
            conflits=("conflit", "sum"),
            taux_conflit_pct=("conflit", lambda s: round(100 * s.mean(), 1)),
            duree_vie_mediane_j=("duree_vie_jours", "median"),
        )
        rapport.append("\nRÉSUMÉ PAR GROUPE\n" + par_groupe.to_string())

        if {"gitflow", "principale"} <= set(fusions["groupe"]):
            g = fusions[fusions["groupe"] == "gitflow"]
            p = fusions[fusions["groupe"] == "principale"]

            # Test sur la durée de vie : Mann-Whitney (ne suppose pas de loi normale)
            dg, dp = g["duree_vie_jours"].dropna(), p["duree_vie_jours"].dropna()
            u = stats.mannwhitneyu(dg, dp, alternative="two-sided")
            # Taille d'effet : probabilité qu'une branche Gitflow vive plus longtemps
            effet = u.statistic / (len(dg) * len(dp))
            rapport.append(
                "\nDURÉE DE VIE DES BRANCHES (Mann-Whitney)\n"
                f"  médiane Gitflow = {dg.median():.1f} j ; médiane principale = {dp.median():.1f} j\n"
                f"  U = {u.statistic:.0f} ; p = {u.pvalue:.4f} ; "
                f"probabilité qu'une branche Gitflow soit plus longue = {effet:.2f}")

            # Test sur les conflits : Fisher exact (tableau 2x2)
            table = [[int(g["conflit"].sum()), int((1 - g["conflit"]).sum())],
                     [int(p["conflit"].sum()), int((1 - p["conflit"]).sum())]]
            odds, pval = stats.fisher_exact(table)
            rapport.append(
                "\nTAUX DE CONFLIT (test exact de Fisher)\n"
                f"  Gitflow : {table[0][0]}/{sum(table[0])} en conflit ; "
                f"principale : {table[1][0]}/{sum(table[1])} en conflit\n"
                f"  odds ratio = {odds:.2f} ; p = {pval:.4f}")
            rapport.append(
                "\nLECTURE : p < 0,05 signifie que la différence est peu probablement due au hasard. "
                "Ce n'est PAS une preuve de causalité : d'autres facteurs (taille de l'équipe, "
                "type de projet) peuvent expliquer l'écart.")
        else:
            rapport.append("\n(Un seul groupe de dépôts mesuré : pas de comparaison possible.)")

        # ---- Graphique 1 : durée de vie (échelle logarithmique) ---------------
        ordre = list(resume[resume["fusions_analysees"] > 0]["depot"])
        donnees = [fusions[fusions["depot"] == d]["duree_vie_jours"].dropna().clip(lower=0.01)
                   for d in ordre]
        fig, ax = plt.subplots(figsize=(8, 4.5))
        boites = ax.boxplot(donnees, patch_artist=True, showfliers=False)
        ax.set_xticks(range(1, len(ordre) + 1))      # compatible avec toutes les versions de matplotlib
        ax.set_xticklabels(ordre)
        for boite, d in zip(boites["boxes"], ordre):
            groupe = resume.loc[resume["depot"] == d, "groupe"].iloc[0]
            boite.set_facecolor(COULEURS[groupe])
            boite.set_alpha(0.7)
        ax.set_yscale("log")
        ax.set_ylabel("Durée de vie de la branche (jours, échelle log)")
        ax.set_title("Durée de vie des branches fusionnées")
        ax.legend(handles=[plt.Rectangle((0, 0), 1, 1, color=c, alpha=0.7) for c in COULEURS.values()],
                  labels=list(NOMS.values()), loc="upper right", fontsize=8)
        fig.tight_layout()
        fig.savefig(RES / "graphique_duree_vie.png", dpi=200)
        plt.close(fig)

        # ---- Graphique 2 : taux de conflit par dépôt --------------------------
        mesures = resume[resume["fusions_analysees"] > 0]
        fig, ax = plt.subplots(figsize=(8, 4.5))
        barres = ax.bar(mesures["depot"], mesures["taux_conflit_pct"].astype(float),
                        color=[COULEURS[g] for g in mesures["groupe"]], alpha=0.85)
        ax.bar_label(barres, fmt="%.1f %%")
        ax.set_ylabel("Fusions en conflit (%)")
        ax.set_title("Part des fusions qui produisent un conflit")
        fig.tight_layout()
        fig.savefig(RES / "graphique_conflits.png", dpi=200)
        plt.close(fig)

    # ---- Graphique 3 : rythme de livraison (tags par année) -------------------
    fig, ax = plt.subplots(figsize=(8, 4.5))
    for nom, t in tags.groupby("depot"):
        t = t[t["annee"] >= 2018].sort_values("annee")
        groupe = t["groupe"].iloc[0]
        ax.plot(t["annee"], t["nb_tags"], marker="o", label=nom,
                color=COULEURS[groupe], linestyle="-" if groupe == "gitflow" else "--")
    ax.set_ylabel("Tags de version par an")
    ax.set_title("Rythme de livraison (continu = Gitflow, tirets = branche principale)")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(RES / "graphique_tags.png", dpi=200)
    plt.close(fig)

    texte = "\n".join(rapport)
    (RES / "tests_statistiques.txt").write_text(texte, encoding="utf-8")
    print(texte)
    print("\nGraphiques enregistrés dans le dossier resultats/.")


if __name__ == "__main__":
    main()
