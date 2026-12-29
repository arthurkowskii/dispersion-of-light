# Dispersion of Light

Logiciel local de séparation de stems basé sur **Stem Fission** (Meta, décembre 2026) : voix, batterie, basse et autres instruments en un clic, sur GPU, avec une interface desktop et une CLI.

> **Statut : v0.1.0 — MVP fonctionnel.** Développé et testé sur Windows 11 + RTX 5070 12 Go. Un seul moteur officiel (Stem Fission) ; l'architecture est prévue pour ajouter d'autres moteurs IA et, à terme, des outils d'édition audio façon iZotope RX.

![Aperçu de l'interface](docs/ui-preview.png)

## Fonctionnalités

- **3 modèles** du catalogue Stem Fission : `v1-Small` (rapide, ~4 Go VRAM), `v1-Large` (qualité max, ~7 Go VRAM), `dereverb-v1-Large` (voix isolées → voix sèches + réverbération).
- **Import large** via FFmpeg : WAV, AIFF, FLAC, MP3, OGG Vorbis, OGG Opus (`.ogg` et `.opus`), M4A/AAC, WMA, et pistes audio de MP4/MOV/MKV (première piste audio, mono ou stéréo).
- **Export** : WAV 32 bits float (défaut, sans perte), WAV 24 bits, FLAC.
- **Interface PySide6** : glisser-déposer, file d'attente, choix du modèle/stems/qualité, progression par chunk, annulation, dossier de sortie, téléchargement automatique des poids avec reprise et vérification SHA-256.
- **CLI** : `dispersion run`, `models`, `download`, `doctor`, `gui`.
- **Worker isolé** : l'interface ne charge jamais PyTorch ; un crash du moteur ne tue pas l'application.
- **Sorties sûres** : validation des frames/du sample rate/NaN, publication dans un nouveau dossier, aucun écrasement, aucun fichier partiel en cas d'échec ou d'annulation.

## Démarrage rapide

Prérequis : Windows 10/11 x64, Python 3.12 (géré par [`uv`](https://docs.astral.sh/uv/)), GPU NVIDIA récent (CUDA), [FFmpeg](https://ffmpeg.org/) avec `ffprobe`.

```powershell
# 1. Dépendances Python (PyTorch CUDA 13.0, PySide6, numpy…)
uv sync

# 2. FFmpeg : soit dans tools/ffmpeg/bin, soit via DISPERSION_FFMPEG_DIR
powershell -ExecutionPolicy Bypass -File scripts/setup_ffmpeg.ps1

# 3. Vérifier l'installation (CUDA, worker, FFmpeg, modèles)
uv run dispersion doctor

# 4. Lancer l'interface
uv run dispersion            # ou double-clic sur launch.cmd
```

Les poids ne sont pas dans le dépôt : ils sont téléchargés à la demande dans `%LOCALAPPDATA%\DispersionOfLight\models\stem-fission\<modèle>\` depuis Hugging Face, avec vérification SHA-256.

### Version portable Windows

Pour lancer l'application sans `uv` ni Python système :

```powershell
uv run python scripts/build_portable.py
# puis double-clic sur dist\DispersionOfLight\Lancer Dispersion.cmd
# CLI : dist\DispersionOfLight\dispersion.cmd run ...
```

Le dossier portable (~3,4 Go) embarque un runtime CPython 3.12 autonome, PyTorch CUDA, PySide6, l'application et FFmpeg/ffprobe. Il réutilise les poids déjà présents dans `%LOCALAPPDATA%` (ou les télécharge). Validé sur cette machine (`doctor`, séparation réelle, lancement `pythonw` → worker) ; il n'a pas encore été testé sur une machine Windows vierge et ne constitue pas un installateur signé.

| Modèle | Taille | VRAM (bf16) | Qualités disponibles |
|---|---:|---:|---|
| `v1-Small` | 1,77 Go | ~4 Go | `medium` (1×), `highest` (2×) — défaut `medium` |
| `v1-Large` | 4,14 Go | ~7 Go | `medium` (1×), `high` (3×), `highest` (6×) — défaut `highest` |
| `dereverb-v1-Large` | 3,63 Go | ~7 Go | `medium`, `high`, `highest` — défaut `highest` |

## Utilisation

### Interface graphique

1. Glissez-déposez vos fichiers ou cliquez sur **Ajouter…**.
2. Choisissez le modèle, les stems et la qualité (les options s'adaptent au modèle).
3. Réglez le dossier de destination et le format des stems.
4. **Lancer la séparation**. Si les poids manquent, ils sont téléchargés avec progression ; la séparation démarre ensuite.
5. **Ouvrir le dossier** ou double-cliquez sur une ligne terminée pour accéder aux stems.

Les fichiers sont écrits dans `<destination>/<nom_du_morceau>/` : `vocals.wav`, `drums.wav`, `bass.wav`, `other.wav` (ou `vocals`/`reverb` pour la déréverbération). En cas de collision, un suffixe ` (2)` est ajouté.

### Ligne de commande

```powershell
# Séparation standard
uv run dispersion run "morceau.flac" --model v1-Small --output-dir separated

# Voix uniquement, en qualité maximale (plus lent)
uv run dispersion run "morceau.ogg" --model v1-Large --stems vocals --quality highest

# Export FLAC 24 bits
uv run dispersion run "morceau.wav" --format flac

# Déréverbération de voix isolées
uv run dispersion run "vocals.wav" --model dereverb-v1-Large

# Gestion des poids
uv run dispersion models
uv run dispersion download v1-Small
uv run dispersion doctor --verify
```

Options de `run` : `--model`, `--stems`, `--quality`, `--output-dir`, `--format {wav32f,wav24,flac}`, `--device` (ex. `cpu` pour forcer le CPU). Ctrl+C demande une annulation propre.

## Formats et invariants audio

- Le **format de travail interne** est toujours du PCM flottant 32 bits ; les formats lossy (MP3, OGG, AAC, WMA) ne servent qu'à l'import, jamais d'étage intermédiaire.
- Les WAV PCM 16/24/32 ou float32 mono/stéréo compatibles prennent un **fast path** sans transcodage.
- Le nombre exact de frames PCM décodées est conservé ; le sample rate de sortie est celui du flux décodé ; tous les stems ont la même longueur et sont alignés.
- Aucune normalisation automatique, aucun écrêtage silencieux, contrôle NaN/Inf avant publication.
- `v1-Small` prédit `other` conjointement avec les autres stems. `v1-Large` le calcule comme résidu `mix − voix − batterie − basse` (au sample rate source) ; demander `other` avec `v1-Large` exige donc tous les réseaux, mais reste correct même si vous ne publiez que `other`.
- Le modèle travaille en interne à 44,1 kHz : au-delà, le contenu au-dessus de 22,05 kHz n'est pas séparable et atterrit dans le résidu avec les modèles à résidu.
- Les sources > 2 canaux (5.1, 7.1) sont refusées proprement en v1 ; les conteneurs multipistes utilisent la première piste audio.

## Architecture et extensibilité

```text
Hôte PySide6 / CLI ── JSON Lines (stdin/stdout) ── Worker moteur (PyTorch CUDA)
  UI, file d'attente, FFmpeg, modèle de job        Stem Fission (code vendorisé)
```

- Manifeste de moteur : `src/dispersion/resources/engines/stem_fission.json`
- Catalogue de modèles (poids, tailles, SHA-256, qualités) : `src/dispersion/resources/models.json`
- Protocole : `src/dispersion/core/protocol.py`
- Adaptateur d'inférence : `src/dispersion/engines/stem_fission_runner.py`

Détails dans [`docs/architecture.md`](docs/architecture.md). Ajouter un modèle Stem Fission ne demande aucune modification du code ; ajouter un moteur indépendant suit un contrat clair (manifeste, runtime verrouillé, adaptateur, protocole), dont la stabilisation est prévue après un deuxième moteur réel.

## Tests et mesures

```powershell
uv run pytest -q                      # 72 tests unitaires/UI (modèles simulés pour la partie lourde)
$env:DISPERSION_INTEGRATION = "1"; uv run pytest -m integration -s   # 3 tests réels : parité référence, E2E Small, déréverbération
uv run python scripts/benchmark.py --suite standard
```

Les tests d'intégration vérifient notamment que l'adaptateur instrumenté produit les mêmes stems que `StemSeparator` de Stem Fission (même device, même dtype) et que le pipeline complet publie 4 WAV valides avec les bons frames/sample rate. Les mesures de temps, RAM et VRAM sur la RTX 5070 sont dans [`docs/benchmark.md`](docs/benchmark.md).

## Limites connues de la v0.1

- **Mémoire proportionnelle à la durée** : le pipeline de référence charge tout le morceau et accumule tous les stems en RAM. La v0.1 conserve ce comportement pour la parité numérique et refuse les fichiers qui dépasseraient la limite WAV RIFF (~4 Go par piste). Le pipeline à mémoire bornée est le prochain chantier moteur (voir roadmap).
- **Pas encore d'installateur signé ni de test sur machine vierge** : la version portable `dist/DispersionOfLight/` fonctionne sans `uv` sur cette machine, mais l'installateur Windows, les licences de distribution finales (FFmpeg LGPL, Qt) et le test sur VM propre restent à faire.
- **Un seul moteur** : pas encore d'installation de plugins tiers ni de SDK public.
- **Pas d'éditeur** : ni lecteur de stems intégré, ni waveform/spectrogramme, ni chaînage graphique. La déréverbération est disponible comme traitement séparé.
- **FFmpeg de développement** : le script télécharge un build GPLv3 pour le développement local. Une distribution publique devra embarquer un build revu (LGPL recommandé) et les notices de licences de tous les composants (Qt/PySide6 LGPL, PyTorch/CUDA, FFmpeg, poids Stem Fission MIT).

## Roadmap

1. **Mémoire bornée** : décodage/rééchantillonnage progressifs, overlap-add incrémental, écriture au fil de l'eau, parité avec la référence.
2. **Packaging Windows** : dossier applicatif autonome (runtime Python + dépendances + FFmpeg/ffprobe épinglés), installateur, test sur machine propre, poids séparés.
3. **Extensibilité validée** : chaînage `vocals → dereverb`, provenance, deuxième moteur indépendant sur un autre runtime avant de figer le SDK.
4. **Éditeur audio** : lecture/transport et A/B, waveform multirésolution, sélections, historique non destructif, traitement de sélection avec contexte, spectrogramme par tuiles.

## Licences

Code de l'application : MIT (`LICENSE`). Stem Fission : code et poids MIT (Meta) — voir `third_party/stem-fission/` pour les licences et la notice. Les autres dépendances (PySide6/Qt, PyTorch, CUDA, FFmpeg) ont leurs propres licences, à respecter lors d'une distribution.
