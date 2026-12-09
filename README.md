# audit-tool — v1

Outil générique d'audit de projet Java Spring Boot. Combine métriques Sonar,
churn Git et revue par Claude. Produit un rapport HTML.

**Cette v1 n'implémente qu'une passe Claude : conception (SOLID + respect de
l'architecture déclarée).** Les passes modernisation, lisibilité, architecture
automatisée (ArchUnit) et frontières sont prévues. Elles réutiliseront le
même pipeline.

## Prérequis

- Python 3.10+
- Un projet Maven déjà analysé par SonarQube (clé du projet connue)
- Un token Sonar en lecture
- Une clé API Anthropic

## Installation

```bash
cd jareview
pip install -r requirements.txt
```

Télécharger Chart.js en local pour le rapport HTML (évite les appels réseau) :

```bash
curl -L -o report/assets/chart.min.js \
  https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js
```

## Utilisation

### 1. Variables d'environnement

```bash
export SONAR_TOKEN="votre_token_sonar"
export ANTHROPIC_API_KEY="votre_cle_anthropic"
```

### 2. Générer la configuration

```bash
python -m audit.cli init --path /chemin/vers/le/projet --out config.yaml
```

La commande affiche ce qu'elle a détecté (modules, versions, capacités,
packages) et écrit un `config.yaml` avec des valeurs de départ.

### 3. Relire et compléter `config.yaml`

**À faire impérativement** :

- `sonar.url` et `sonar.project_key` (seul `sonar.token_env` nomme la
  variable d'env ; le token n'est jamais dans le fichier).
- `architecture.layers` : les couches auto-devinées sont des pistes.
  Vérifier chaque mapping package → couche.
- `architecture.rules` : adapter aux dépendances réellement autorisées
  dans votre projet (supprimer les rules qui font références à des layers qui n'existent pas dans votre projet).
- `stack.java_target` et `stack.spring_boot_target` si vous auditez
  contre une autre version que celle en place.

### 4. Lancer l'audit

```bash
python -m audit.cli run --config config.yaml --out report
```

Étapes :

1. Vérifie le token Sonar et récupère métriques + issues.
2. Calcule le churn Git (git log --name-only sur 12 mois).
3. Sélectionne les fichiers les plus à risque (score = issues×3 + churn×1.5 + loc/100).
4. Envoie chaque fichier à Claude pour la revue conception.
5. **Vérifie que chaque preuve existe littéralement dans le fichier.** Les
   findings dont la preuve est introuvable sont rejetés.
6. Produit `audit-report/index.html` et `audit-report/findings.json`.

### 5. Ouvrir le rapport

```bash
open report/index.html   # macOS
xdg-open report/index.html   # Linux
```

## Ce que le rapport contient

- Métriques globales (NCLOC, couverture, bugs, vulnérabilités, hotspots).
- Nombre d'issues Sonar.
- Graphiques : répartition des findings Claude par sévérité, top règles, top fichiers.
- Liste des fichiers sélectionnés avec leur score de risque et sa décomposition.
- Tableau détaillé des findings : règle, sévérité, confiance, preuve, suggestion.

## Choix de conception à connaître

- **Déterministe vs LLM séparés** : Sonar fournit les métriques et les
  violations de règles. Claude n'évalue que ce que Sonar ne voit pas
  (conception). Les deux sources sont étiquetées différemment.
- **Preuve obligatoire** : un finding sans preuve retrouvée dans le fichier
  est rejeté. Cela élimine la plupart des hallucinations.
- **Champ `confiance`** affiché dans le rapport : utile pour filtrer.
- **Score de sélection transparent** : la formule et ses composantes
  apparaissent dans le tableau.

## Limites à connaître

- Le nom du modèle Claude est codé dans `audit/review.py` (`MODEL`). À ajuster
  selon la disponibilité ; consultez la documentation Anthropic.
- La pagination Sonar est plafonnée à 10 000 issues (limite de l'API).
- La détection automatique des packages se base sur des heuristiques de
  nommage courantes ; un projet aux conventions atypiques demandera une
  configuration manuelle.
- `preuve_verifiee` est basé sur une comparaison de chaînes après
  normalisation des espaces. Un faux négatif reste possible (le finding est
  alors rejeté à tort). Si le taux de rejet est élevé, inspecter `findings.json`.

## Ce qui viendra ensuite (dans l'ordre)

1. OpenRewrite en `dryRun` (modernisation déterministe).
2. ArchUnit généré depuis `architecture.rules` (dépendances de couches).
3. Passe Claude modernisation (checklist par version Java / Spring Boot).
4. Passe Claude lisibilité (sévérité plafonnée).
5. Passe frontières (clients HTTP, messages, contrats).
