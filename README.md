# Veille CDI – Trésorerie & Finance d'entreprise

Site : https://footballdata77.github.io/Veille-CDI/

Offres CDI (trésorerie / cash management, finance d'entreprise, transformation finance, autres métiers de la finance) en Île-de-France et sur la Côte d'Azur.

- **Robot** (`scripts/robot.py`, workflow `.github/workflows/recherche.yml`) : lancé à la main depuis le bouton « Rechercher » du site, 20 min max ; écrit `data/pistes.json`.
- **Claude** (tâche planifiée chaque matin) : vérifie les pistes, complète la recherche et rédige les lettres dans `data/offres.json`.
Le prompt et les règles de mise à jour sont dans `PROMPT.md`, les offres dans `data/offres.json`.
