# Strix — Gestion de bibliothèque universitaire

Application en français développée avec Flask et SQLite. Le personnel gère le catalogue, les exemplaires, les adhérents, les prêts et les réservations. Les étudiants peuvent consulter leurs emprunts, prolonger un prêt et enregistrer des favoris.

## Démarrage local

Avec Python 3.12, depuis la racine du dépôt, exécuter ces commandes dans un terminal Bash.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

Ouvrir [Strix](http://127.0.0.1:5000/). Utiliser l’identifiant `admin` et le mot de passe temporaire affiché dans le terminal. Pour créer un accès étudiant, ouvrir **Adhérents → Modifier → Accès étudiant** puis définir un mot de passe. L’identifiant étudiant est son numéro de carte.

Au premier lancement, l’application crée `bibliotheque.db` à partir du jeu de démonstration de `schema.sql`. Garder cette base locale et ne jamais publier les secrets `STRIX_ADMIN_PASSWORD` ou `STRIX_SECRET`.

## Données de démonstration

Une nouvelle base contient 48 adhérents, 39 ouvrages, 77 exemplaires, 50 prêts et 8 réservations. Les adhérents ont des coordonnées fictives. Leurs fiches ne créent aucun accès au portail.

La troisième série ajoute 20 adhérents et 21 titres, dont *L’Alchimiste* de Paulo Coelho et *Alchemy* de Rory Sutherland. Chaque titre dispose de deux exemplaires neufs. Les ISBN et les éditions Strix de 2026 sont fictifs.

Les dates de la deuxième série de prêts et de réservations sont calculées lors de la création de la base. Elles restent fixes ensuite. Pour observer la file d’attente, rechercher *Python par la pratique*. Après le retour de la copie EX-0026, Anas a la priorité et Nour attend son tour.

## Couvertures

Dans **Catalogue → Nouvel ouvrage**, le champ **Couverture** accepte une image JPEG, PNG ou WebP de 5 Mo et 20 mégapixels maximum. L’aperçu apparaît avant l’enregistrement. Sans image, le catalogue affiche le titre sur une couverture générée.

Dans **Modifier la fiche**, choisir une nouvelle image pour remplacer la couverture ou cocher **Retirer la couverture**. Laisser le champ vide conserve l’image actuelle.

Les couvertures sont enregistrées en JPEG dans `ouvrage.couverture` et partagées par tous les exemplaires de la même édition. À la création de la base, Strix importe les 39 illustrations originales du dossier `covers/` en associant chaque nom de fichier à l’ISBN de démonstration correspondant.

## Documentation

- [Guide MERISE et mode d’emploi de Strix](Strix_MERISE_guide.pdf) — modèles et dictionnaire des données (p. 2 à 12), catalogue et couvertures (p. 13), réservations et retours (p. 14), dépannage SQLite (p. 15).
- [Démarche Merise, version initiale](Strix_Merise.pdf)
- [Schéma, déclencheurs et jeu de démonstration](schema.sql)
- [Aperçu statique antérieur](preview.html) — lancer Flask pour utiliser la version interactive.
