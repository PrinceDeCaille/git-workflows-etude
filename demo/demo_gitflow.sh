#!/usr/bin/env bash
# =============================================================================
# Démonstration pratique de Gitflow (sans extension git-flow : uniquement Git)
#
# Usage :
#   ./demo_gitflow.sh              -> déroule tout d'un coup
#   PAUSE=1 ./demo_gitflow.sh      -> s'arrête à chaque étape (pour l'oral)
#   ./demo_gitflow.sh githubflow   -> même projet avec GitHub Flow (comparaison)
#
# Le script crée un dépôt jetable dans un dossier temporaire : il ne touche
# à aucun de vos projets. Il nécessite Git >= 2.28.
# =============================================================================
set -euo pipefail

MODE="${1:-gitflow}"
DEMO_DIR="$(mktemp -d -t demo-${MODE}-XXXXXX)"

# --- Fonctions d'affichage ---------------------------------------------------
BLEU="\033[1;34m"; VERT="\033[1;32m"; JAUNE="\033[1;33m"; FIN="\033[0m"

etape() {                      # Titre d'une étape de la démo
  echo -e "\n${BLEU}══════ $* ══════${FIN}"
  if [[ "${PAUSE:-0}" == "1" ]]; then read -r -p "(Entrée pour continuer) " _; fi
}
run() {                        # Affiche la commande (avec guillemets) puis l'exécute
  local affiche="" a
  for a in "$@"; do
    if [[ "$a" == *" "* ]]; then affiche+=" \"$a\""; else affiche+=" $a"; fi
  done
  echo -e "${VERT}\$${affiche}${FIN}"
  "$@"
}
note() { echo -e "${JAUNE}→ $*${FIN}"; }

# Écrit un fichier (pratique pour simuler du travail de développeur)
ecrire() { printf '%b' "$2" > "$1"; }

# --- Préparation du dépôt ----------------------------------------------------
cd "$DEMO_DIR"
git init -q -b main
git config user.name  "Demo Etudiant"
git config user.email "demo@example.com"
git config core.editor true            # évite d'ouvrir un éditeur
export GIT_MERGE_AUTOEDIT=no

echo "Dépôt de démonstration : $DEMO_DIR"

# =============================================================================
if [[ "$MODE" == "gitflow" ]]; then
# =============================================================================

etape "1. Initialisation : les deux branches permanentes (main et develop)"
ecrire app.txt "titre: MonAppli\nmenu: accueil\n"
run git add app.txt
run git commit -q -m "Initialisation du projet"
run git checkout -q -b develop
note "main = code en production ; develop = branche d'intégration."
run git branch

etape "2. Deux fonctionnalités développées en parallèle (feature/*)"
run git checkout -q -b feature/login develop
ecrire login.txt "page de connexion\n"
ecrire app.txt  "titre: MonAppli\nmenu: accueil, connexion\n"
run git add .
run git commit -q -m "Ajout de la page de connexion"

run git checkout -q develop
run git checkout -q -b feature/profil develop
ecrire profil.txt "page de profil\n"
ecrire app.txt   "titre: MonAppli\nmenu: accueil, profil\n"
run git add .
run git commit -q -m "Ajout de la page de profil"
note "Les deux branches modifient LA MÊME ligne du fichier app.txt."

etape "3. Fusion de la première feature dans develop (aucun problème)"
run git checkout -q develop
run git merge --no-ff -q -m "Fusion de feature/login" feature/login
run git branch -d feature/login

etape "4. Fusion de la seconde feature : CONFLIT"
echo -e "${VERT}\$ git merge --no-ff feature/profil${FIN}"
git merge --no-ff -m "Fusion de feature/profil" feature/profil || true
note "Git signale le conflit et marque le fichier :"
run git status --short
run cat app.txt
note "On résout à la main : on garde les deux entrées du menu."
ecrire app.txt "titre: MonAppli\nmenu: accueil, connexion, profil\n"
run git add app.txt
run git commit -q -m "Fusion de feature/profil (conflit résolu)"
run git branch -d feature/profil

etape "5. Release : préparation de la version 1.0 (release/1.0)"
run git checkout -q -b release/1.0 develop
ecrire VERSION "1.0\n"
run git add VERSION
run git commit -q -m "Numéro de version 1.0 et derniers réglages"
note "On fusionne dans main (production), on pose le tag, puis dans develop."
run git checkout -q main
run git merge --no-ff -q -m "Livraison de la version 1.0" release/1.0
run git tag -a v1.0 -m "Version 1.0"
run git checkout -q develop
run git merge --no-ff -q -m "Réintégration de release/1.0" release/1.0
run git branch -d release/1.0

etape "6. Hotfix : bug critique découvert en production (hotfix/1.0.1)"
note "On part de main (la production), PAS de develop."
run git checkout -q -b hotfix/1.0.1 main
ecrire VERSION "1.0.1\n"
ecrire login.txt "page de connexion (bug corrigé)\n"
run git add .
run git commit -q -m "Correction du bug de connexion"
run git checkout -q main
run git merge --no-ff -q -m "Livraison du correctif 1.0.1" hotfix/1.0.1
run git tag -a v1.0.1 -m "Version 1.0.1"
note "On fusionne aussi dans develop pour ne pas perdre la correction."
run git checkout -q develop
run git merge --no-ff -q -m "Réintégration de hotfix/1.0.1" hotfix/1.0.1
run git branch -d hotfix/1.0.1

etape "7. Résultat : le graphe de l'historique"
run git log --graph --oneline --all --decorate
note "Tags posés sur main :"
run git tag
note "Dépôt conservé dans : $DEMO_DIR"

# =============================================================================
else   # MODE githubflow : même projet, uniquement main + branches courtes
# =============================================================================

etape "1. Initialisation : une seule branche permanente (main)"
ecrire app.txt "titre: MonAppli\nmenu: accueil\n"
run git add app.txt
run git commit -q -m "Initialisation du projet"

etape "2. Une branche courte par fonctionnalité, partant de main"
run git checkout -q -b feature-login main
ecrire login.txt "page de connexion\n"
ecrire app.txt  "titre: MonAppli\nmenu: accueil, connexion\n"
run git add .
run git commit -q -m "Ajout de la page de connexion"
run git checkout -q main
run git merge --no-ff -q -m "Pull request : feature-login" feature-login
run git tag -a v1.0 -m "Version 1.0 (déployée aussitôt)"
run git branch -d feature-login

etape "3. Un correctif suit exactement le même chemin"
run git checkout -q -b fix-login main
ecrire login.txt "page de connexion (bug corrigé)\n"
run git add .
run git commit -q -m "Correction du bug de connexion"
run git checkout -q main
run git merge --no-ff -q -m "Pull request : fix-login" fix-login
run git tag -a v1.0.1 -m "Version 1.0.1"
run git branch -d fix-login

etape "4. Résultat : un historique plus simple"
run git log --graph --oneline --all --decorate
note "Pas de develop, de release ni de hotfix : un seul chemin vers la production."
note "Dépôt conservé dans : $DEMO_DIR"
fi
