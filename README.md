# Image to Chart

Prototype Python pour transformer une image contenant un ou plusieurs graphiques en une présentation PowerPoint éditable.

## Ce que fait maintenant la V1

- Pipeline hybride :
  - détection de layout et de zones candidates avec OpenCV ;
  - extraction sémantique par backend vision modulaire ;
  - rendu `.pptx` natif via `python-pptx`.
- Sortie officielle en bundle `.zip` contenant :
  - `presentation.pptx`
  - `spec.json`
  - `warnings.json`
  - `metrics.json`
- Une slide par graphique détecté.
- Fallback image localisé quand un graphique est classé `unsupported`.
- Footer de revue visible quand la confiance est basse.
- Web app FastAPI minimale pour upload et téléchargement du bundle.

## Types de graphiques visés en V1

- `column`
- `bar`
- `line`
- `pie`
- `doughnut`

Les cas plus exotiques restent rendus via fallback image avec warning.

## Pré-requis

- Python 3.11+
- `OPENAI_API_KEY` pour la conversion hybride et l’extraction vision

Ou, pour Azure OpenAI avec Microsoft Entra ID et certificat :

- `AZURE_OPENAI_BASE_URL` ou `AZURE_OPENAI_ENDPOINT`
- `AZURE_TENANT_ID`
- `AZURE_CLIENT_ID`
- `AZURE_CLIENT_CERTIFICATE_PATH`
- optionnel : `AZURE_CLIENT_CERTIFICATE_PASSWORD`
- optionnel : `AZURE_CLIENT_SEND_CERTIFICATE_CHAIN=true`
- optionnel : `AZURE_OPENAI_DEPLOYMENT`

## Installation

```bash
python3 -m pip install -e .
```

## CLI

Extraction directe d’une spec mono-slide avec le modèle :

```bash
image-to-chart extract /chemin/vers/graphique.png /tmp/spec.json --model gpt-4.1
```

Rendu d’un `.pptx` à partir d’une spec JSON mono-slide ou multi-slide :

```bash
image-to-chart render /tmp/spec.json /tmp/graphique_editable.pptx
```

Conversion hybride vers `.pptx` :

```bash
image-to-chart convert /chemin/vers/graphique.png /tmp/graphique_editable.pptx --json /tmp/spec.json --warnings /tmp/warnings.json
```

Bundle officiel `.zip` :

```bash
image-to-chart bundle /chemin/vers/graphique.png /tmp/graphique_bundle.zip
```

Lancer la web app :

```bash
image-to-chart serve --host 127.0.0.1 --port 8000
```

## Azure OpenAI avec certificat

Le projet supporte maintenant Azure OpenAI via Microsoft Entra ID avec certificat X.509.

Variables d’environnement minimales :

```bash
export IMAGE_TO_CHART_PROVIDER=azure
export AZURE_OPENAI_ENDPOINT="https://<resource>.openai.azure.com"
export AZURE_OPENAI_DEPLOYMENT="<deployment-name>"
export AZURE_TENANT_ID="<tenant-id>"
export AZURE_CLIENT_ID="<app-registration-client-id>"
export AZURE_CLIENT_CERTIFICATE_PATH="/absolute/path/to/certificate.pem"
```

Si le certificat est protégé :

```bash
export AZURE_CLIENT_CERTIFICATE_PASSWORD="<password>"
```

Si ton tenant exige l’envoi de la chaîne `x5c` :

```bash
export AZURE_CLIENT_SEND_CERTIFICATE_CHAIN=true
```

Exemple de bundle avec Azure :

```bash
image-to-chart bundle /chemin/vers/graphique.png /tmp/graphique_bundle.zip --provider azure
```

Exemple avec options CLI explicites :

```bash
image-to-chart bundle /chemin/vers/graphique.png /tmp/graphique_bundle.zip \
  --provider azure \
  --azure-endpoint "https://<resource>.openai.azure.com" \
  --model "<deployment-name>" \
  --tenant-id "<tenant-id>" \
  --client-id "<client-id>" \
  --certificate-path "/absolute/path/to/certificate.pem" \
  --certificate-password "<password>" \
  --send-certificate-chain
```

Notes importantes :

- En mode Azure, `--model` correspond au nom du déploiement Azure OpenAI.
- Si `AZURE_OPENAI_API_KEY` est défini, il est utilisé en priorité pour Azure.
- Si `AZURE_OPENAI_ENDPOINT` est fourni, le code ajoute automatiquement `/openai/v1/`.

## Exemple local sans appel modèle

Le repo contient une spec d’exemple déjà éditable :

```bash
PYTHONPATH=src python3 -m image_to_chart render examples/revenue_spec.json /tmp/revenue_demo.pptx
```

## Limites actuelles

- La classification OpenCV reste heuristique.
- La qualité attendue est meilleure sur des screenshots propres que sur des photos ou scans.
- Les graphiques combinés, dual-axis, waterfall, radar, 3D et autres cas non business-basic ne sont pas reconstruits nativement en V1.
