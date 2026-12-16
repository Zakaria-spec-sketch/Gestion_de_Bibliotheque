# Rochd — Gestion de bibliothèque universitaire

Application en français développée avec Flask et SQLite. Le personnel gère le catalogue, les exemplaires, les adhérents, les prêts et les réservations. Les étudiants peuvent consulter leurs emprunts, prolonger un prêt et enregistrer des favoris.

## Démarrage local

Avec Python 3.12, depuis la racine du dépôt, exécuter ces commandes dans un terminal Bash.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

Ouvrir [Rochd](http://127.0.0.1:5000/). Utiliser l’identifiant `admin` et le mot de passe temporaire affiché dans le terminal. Pour créer un accès étudiant, ouvrir **Adhérents → Modifier → Accès étudiant** puis définir un mot de passe. L’identifiant étudiant est son numéro de carte.

Au premier lancement, l’application crée `bibliotheque.db` à partir du jeu de démonstration de `schema.sql`. Garder cette base locale et ne jamais publier les secrets `ROCHD_ADMIN_PASSWORD` ou `ROCHD_SECRET`.

## Documentation

- [Démarche Merise, du MCD au SQL](Rochd_Merise.pdf)
- [Schéma, déclencheurs et jeu de démonstration](schema.sql)
- [Aperçu statique antérieur](preview.html) — lancer Flask pour utiliser la version interactive.
