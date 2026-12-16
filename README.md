# CleanCSV

Outil web en Python (FastAPI) pour nettoyer, dédoublonner et vérifier des fichiers CSV de contacts avant un import dans Excel ou un CRM.

## Ce que fait l'outil
- **Détection d'encodage et de séparateur** : lit automatiquement les fichiers en `UTF-8`, `UTF-8-BOM`, `Windows-1252` ou `Latin-1`, avec séparateur `;`, `,`, `Tab` ou `|`.
- **Séparation Prénom / NOM** : découpe les colonnes de nom complet en gérant les prénoms composés et les particules françaises (`de`, `du`, `van`, etc.).
- **Contrôle des adresses e-mail** : vérifie la syntaxe, propose une correction sur les fautes de domaine courantes (`gmial.com` -> `gmail.com`, `hotnail.com` -> `hotmail.com`), rejette les domaines jetables (`yopmail.com`) et interroge les enregistrements DNS/MX du domaine.
- **Mise en forme des numéros de téléphone** : normalise au format national (`06 12 34 56 78`) ou international E.164 (`+33612345678`), y compris lorsque le `0` initial a été supprimé par Excel.
- **Repérage des doublons et export** : signale ou retire les adresses en double, affiche la part de lignes exploitables et exporte en CSV (UTF-8 avec BOM) ou JSON.
- **Limite gratuite configurable** : plafond par défaut à 50 lignes (`FREE_ROW_LIMIT=50`), levé par clé de licence dans `.env`.

## Lancement en local

1. Installer les dépendances :
```bash
pip install -r requirements.txt
```

2. Créer le fichier `.env` à partir de l'exemple (optionnel) :
```bash
cp .env.example .env
```

3. Démarrer le serveur :
```bash
uvicorn app.main:app --reload
```
Ouvrir ensuite **http://127.0.0.1:8000** dans le navigateur.

## Mise en ligne (Render, Railway ou VPS)
- **Commande d'installation :** `pip install -r requirements.txt`
- **Commande de démarrage :** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- **Variables d'environnement :** `FREE_ROW_LIMIT`, `PRO_LICENSE_KEYS`, `LEMONSQUEEZY_CHECKOUT_URL`, `LEMONSQUEEZY_VALIDATE=true`.
