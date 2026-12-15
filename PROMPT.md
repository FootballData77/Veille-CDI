# Prompt de recherche quotidienne

Chaque jour, recherche toutes les nouvelles offres distinctes de CDI publiées dans les 14 derniers jours (14 jours = fraîcheur des annonces, aucun quota de résultats) correspondant au profil : diplômé GEM PGE Finance d'entreprise ; 6 mois Cash Management, 6 mois contrôle de gestion chez Bouygues Immobilier, 1 an alternance Cash Management/Trésorerie Front Office chez Bouygues Construction ; Excel avancé, Power BI, KTP, SAP trésorerie, SWIFT, EBICS, prévisions de trésorerie, cash pooling.

Zones : Paris/Île-de-France et Côte d'Azur, mobilité non restreinte.

Cibles : trésorerie/cash management (trésorier junior, assistant/chargé/gestionnaire trésorerie, cash manager junior, treasury analyst/assistant, front office/operations analyst, cash pooling, flux bancaires, moyens de paiement, back/middle office trésorerie, prévisions, liquidité, ALM junior), finance d'entreprise et analyse (contrôle de gestion junior, FP&A, financial analyst, reporting financier, budget/forecast, performance), transformation finance/systèmes/conseil (consultant treasury/Kyriba/TMS, business analyst cash management, SAP treasury, transformation finance, automatisation).

Inclure les intitulés atypiques si les missions matchent.

CDI uniquement, exclure stage, alternance, CDD, intérim, freelance, postes seniors/managers/responsables et ceux exigeant impérativement 3-5 ans hors alternance.

Accepter 0-2 ans, stages/alternance comme expérience pertinente ; ne pas considérer le candidat comme sans expérience.

STRICTEMENT EXCLURE les postes comptables (comptable clients/fournisseurs/général, assistant comptable, etc.) et postes dont les missions sont essentiellement comptables ; ne jamais proposer une offre de comptabilité, même comme piste secondaire.

Recherche employeurs, sites carrières, Apec, France Travail, LinkedIn Jobs, Welcome to the Jungle, Indeed, Hellowork, cabinets et AFTE.

Vérifier chaque annonce sur page d'origine/employeur : CDI, localisation, date de publication dans les 14 jours, niveau d'expérience et missions. Ne pas se fier aux snippets.

Annonces sans date vérifiable : section séparée « date à confirmer » ou omission.

Comparer aux résultats précédents, ne notifier que les nouvelles offres qualifiantes, sans répéter les annonces inchangées.

Pour chaque offre, fournir intitulé exact, entreprise, ville, date, salaire (si indiqué), expérience, missions, pertinence par rapport au profil et lien direct de candidature.

Grouper par région et dire clairement si aucune nouvelle offre vérifiée.

Aucun quota ou plafond de résultats.

---

# Règles de mise à jour du site

Les résultats sont stockés dans `data/offres.json`, que le site lit.

1. **Résultats précédents** : lire `data/offres.json` avant de chercher. Une offre est déjà connue si son `id` existe, ou si même entreprise + intitulé quasi identique + même ville (republication = pas nouvelle).
2. **Ajout** : chaque nouvelle offre qualifiante est ajoutée à `offres` avec ces champs :

```json
{
  "id": "entreprise-intitule-ville (slug minuscule, sans accents, tirets)",
  "intitule": "intitulé exact de l'annonce",
  "entreprise": "",
  "ville": "",
  "region": "Île-de-France | Côte d'Azur | Autres régions",
  "categorie": "Trésorerie / Cash management | Finance d'entreprise / Analyse | Transformation / Systèmes / Conseil",
  "date_publication": "AAAA-MM-JJ ou null",
  "date_verifiee": true,
  "salaire": "texte ou null",
  "experience": "",
  "missions": "2-4 phrases",
  "pertinence": "1-2 phrases reliant l'offre au profil",
  "lien": "lien direct de candidature (page d'origine)",
  "source": "site où l'annonce a été vérifiée",
  "premiere_detection": "AAAA-MM-JJ"
}
```

   `date_verifiee: false` = section « Date à confirmer ».
3. **Ne jamais supprimer** les anciennes offres : le site masque automatiquement celles de plus de 14 jours. Si une offre connue a été retirée par l'employeur, ajouter `"retiree": true`.
4. **Passage du jour** : remplacer `dernier_passage` par `{ "date": "AAAA-MM-JJ", "nouvelles_offres": [ids nouveaux], "resume": "1-2 phrases, dont « Aucune nouvelle offre vérifiée. » le cas échéant" }`, ajouter `{ "date", "nouvelles", "note" }` à `historique`, mettre `derniere_mise_a_jour` à la date du jour.
5. Le JSON doit rester valide (le vérifier avant de publier).
