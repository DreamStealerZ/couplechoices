# Application d’activités

Cette application web vous permet de créer des listes d’activités (par exemple : des restaurants à tester) et de les partager avec d’autres utilisateurs. Les utilisateurs peuvent créer un compte, se connecter, créer et gérer des listes, cocher les activités réalisées et choisir une activité au hasard dans une liste.

## Fonctionnalités

* **Inscription et connexion** : chaque utilisateur dispose d’un nom d’utilisateur et d’un mot de passe. Les identifiants sont stockés de façon hachée.
* **Création de listes** : une fois connecté, un utilisateur peut créer une liste d’activités avec un titre libre.
* **Ajout d’activités** : le propriétaire d’une liste peut ajouter autant d’activités qu’il le souhaite.
* **Partage de listes** : le propriétaire peut partager la liste avec un autre utilisateur en saisissant son nom d’utilisateur. Les utilisateurs partagés voient la liste dans leur tableau de bord.
* **Marquage réalisé** : toute activité peut être cochée comme « réalisée » par n’importe quel utilisateur ayant accès à la liste. L’état est partagé entre tous.
* **Choix aléatoire** : un bouton permet de sélectionner au hasard une activité non encore réalisée.

## Structure du projet

Le projet est structuré ainsi :

```
activity_app/
├── app.py             # Ancien prototype Flask (non utilisé ici)
├── main.py            # Application FastAPI principale
├── activity_app.db    # Base de données SQLite (créée automatiquement)
├── templates/         # Fichiers HTML Jinja2
│   ├── layout.html
│   ├── index.html
│   ├── login.html
│   ├── register.html
│   ├── create_list.html
│   ├── view_list.html
│   ├── add_activity.html
│   └── share_list.html
├── README.md          # Ce fichier
```

Le fichier `app.py` contient une implémentation utilisant Flask, mais l’environnement fourni ne permet pas d’installer Flask. Par conséquent, l’application fonctionnelle utilise FastAPI dans `main.py` et la bibliothèque standard `sqlite3` pour la base de données. Les modèles de données sont créés automatiquement au démarrage.

## Lancer l’application

Pour exécuter l’application :

1. Assurez‑vous d’avoir **Python 3.9+** et d’installer **fastapi** et **uvicorn** (déjà disponibles dans cet environnement). Il n’est pas nécessaire d’installer d’autres dépendances.
2. Ouvrez un terminal dans le dossier `activity_app`.
3. Démarrez le serveur avec :

   ```bash
   uvicorn main:app --reload --port 8000
   ```

4. Ouvrez votre navigateur à l’adresse `http://localhost:8000`.

Les tables de la base de données sont créées automatiquement lors du premier démarrage. Si vous souhaitez réinitialiser la base, supprimez le fichier `activity_app.db` et redémarrez le serveur.

## Limites de sécurité

Cette implémentation se veut simple et facile à comprendre. Le stockage des mots de passe utilise un hachage SHA256 basique, ce qui n’est pas suffisant pour un usage en production. De plus, l’authentification est gérée par un cookie non signé (`user_id`), ce qui pourrait être facilement falsifié dans un contexte réel. Pour une application destinée à un public plus large, il est recommandé d’utiliser un framework complet avec gestion de session et un algorithme de hachage dédié (par exemple Argon2) ainsi qu’une signature ou un chiffrement des cookies.
