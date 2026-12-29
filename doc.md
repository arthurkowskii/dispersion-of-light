# Dispersion of Light — spécifications et guide de développement

Ce document est la référence pour comprendre, maintenir et faire évoluer l'application. Le [`README.md`](README.md) est volontairement minimal.

- Dépôt : https://github.com/arthurkowskii/dispersion-of-light
- Version : `0.1.0` — MVP fonctionnel
- Plateforme cible : Windows 10/11 x64 + GPU NVIDIA CUDA (développé et testé sur Ryzen 7 7800X3D, 32 Go RAM, RTX 5070 12 Go)
- Licence : MIT (application) ; Stem Fission MIT (Meta) ; voir `third_party/stem-fission/`

---

## 1. En bref

Dispersion of Light sépare un morceau en stems (`vocals`, `drums`, `bass`, `other`) ou déréverbère des voix isolées (`vocals`, `reverb`), localement, via les modèles **Stem Fission** de Meta.

Choix structurants :

- **Python 3.12 + PySide6 (Qt 6, `PySide6-Essentials`)** pour l'hôte (UI et CLI).
- **Worker processus séparé** pour toute l'inférence : l'hôte n'importe jamais PyTorch. Communication JSON Lines sur stdin/stdout (chemins de fichiers uniquement).
- **PyTorch `2.11.0+cu130`** (roues PyTorch index cu130), dtype `bfloat16` sur CUDA, `float32` sur CPU.
- **FFmpeg/ffprobe en sous-processus** pour sonder, décoder et exporter tous les formats ; WAV compatible = fast path sans transcodage.
- **Code Stem Fission vendorisé** dans `src/stem_fission/` (commit amont `68b464ecb92f6d6b60747e52a46279b77e401db5`) pour la reproductibilité ; l'adaptateur instrumenté est dans `src/dispersion/engines/stem_fission_runner.py`.
- **Blood et une réécriture C++ du moteur ont été écartés** pour la v1 (pré-alpha sans runtime ML / coût sans gain de performance tant que le goulot reste le modèle et le GPU). Blood n'est pas une dépendance du projet.

---

## 2. État actuel (v0.1.0)

### Fonctionnalités livrées

- 3 modèles du catalogue : `v1-Small`, `v1-Large`, `dereverb-v1-Large`.
- Import : WAV, AIFF, FLAC, MP3, OGG Vorbis, OGG Opus (`.ogg` et `.opus`), M4A/AAC, WMA, pistes audio de MP4/MOV/MKV (première piste audio, mono ou stéréo).
- Export : WAV 32 bits float (défaut), WAV 24 bits, FLAC.
- UI : glisser-déposer, file d'attente, choix modèle/stems/qualité, dossier de sortie, téléchargement automatique des poids avec reprise et SHA-256, progression par chunk, annulation, ouverture du dossier, double-clic sur un résultat.
- CLI : `gui`, `run`, `models`, `download`, `doctor [--verify]`.
- Sorties sûres : validation frames/sample rate/NaN, publication atomique dans un nouveau dossier, jamais d'écrasement, temporaires nettoyés en cas d'échec/annulation.
- Worker isolé, protocole versionné, catalogue de modèles et manifeste moteur séparés.
- Version portable Windows dans `dist/DispersionOfLight/` (générée par `scripts/build_portable.py`, ignorée par git).

### Preuves de fonctionnement (dernier passage)

- `uv run pytest -q` : **72 passed, 3 skipped** (les 3 tests d'intégration nécessitent `DISPERSION_INTEGRATION=1`).
- `DISPERSION_INTEGRATION=1 uv run pytest tests/test_integration_stem_fission.py -q` : **3 passed** (E2E Small, parité référence, déréverbération).
- `uv run ruff check src tests scripts` : propre.
- Parité Small vs `StemSeparator` de référence (8,01 s, 4 chunks, bf16, RTX 5070) : écart max **0,0** (identique bit à bit).
- `v1-Large --stems other` : `other.wav` identique au bit près au `other` d'un run complet ; `other = mix − vocals − drums − bass` vérifié à 0,0 près.
- Bundle portable testé sur cette machine : `doctor`, séparation réelle, lancement `pythonw` → worker Python.

### Mesures clés (RTX 5070 12 Go, 29/12/2026)

Détails et méthode dans [`docs/benchmark.md`](docs/benchmark.md).

| Cas | Total | Inférence | RAM worker | VRAM réservée |
|---|---:|---:|---:|---:|
| Small medium, 3 min 44,1 kHz | 13,6 s | 12,0 s | 3 672 Mo | 3 606 Mo |
| Small medium, 5 min 48 kHz | 19,5 s | 18,0 s | 3 743 Mo | 3 606 Mo |
| Small medium, 5 min 96 kHz | 21,1 s | 18,1 s | 4 731 Mo | 3 606 Mo |
| Small highest, 3 min 44,1 kHz | 22,8 s | 21,9 s | 3 413 Mo | 3 606 Mo |
| Large medium, 3 min 44,1 kHz | 129,3 s | 126,4 s | 6 886 Mo | 7 834 Mo |
| Large highest, 30 s 44,1 kHz | 146,5 s | 144,9 s | 5 705 Mo | 7 834 Mo |

Lecture : Small est ~13–15× temps réel en `medium` ; Large `medium` ~1,4× temps réel ; Large `highest` ~146 s pour 30 s d'audio (≈ 13–15 min estimées pour 3 min, non mesuré sur 3 min). La RAM est le point faible : le pipeline de référence garde le morceau et tous les stems en mémoire.

---

## 3. Environnement de développement

### Prérequis

- Windows 10/11 x64, GPU NVIDIA CUDA (RTX 50 = Blackwell = compute capability 12.0 ; CUDA 13.0 fonctionne).
- [`uv`](https://docs.astral.sh/uv/) ; Python 3.12 est géré/téléchargé par `uv` (ne pas utiliser le Python 3.14 système).
- FFmpeg + ffprobe. Pour le développement : `powershell -ExecutionPolicy Bypass -File scripts/setup_ffmpeg.ps1` télécharge le build Gyan « essentials » 9.1 dans `tools/ffmpeg/bin` (ignoré par git). **Ce build est GPLv3, réservé au développement local** ; voir §8 pour la distribution.

### Installation et commandes

```powershell
uv sync
powershell -ExecutionPolicy Bypass -File scripts/setup_ffmpeg.ps1
uv run dispersion doctor
uv run dispersion                      # GUI
uv run dispersion run song.ogg --model v1-Small --output-dir separated
uv run pytest -q
$env:DISPERSION_INTEGRATION = "1"; uv run pytest tests/test_integration_stem_fission.py -q
uv run ruff check src tests scripts
uv run ruff format src tests scripts
uv run python scripts/benchmark.py --suite standard
uv run python scripts/build_portable.py
```

### Variables d'environnement

| Variable | Effet |
|---|---|
| `DISPERSION_DATA_DIR` | Racine des données (défaut : `%LOCALAPPDATA%\DispersionOfLight`). Les modèles vont dans `<data>/models/stem-fission/<model_id>/`. |
| `DISPERSION_TEMP_DIR` | Racine des dossiers de job temporaires (défaut : `%TEMP%\DispersionOfLight`). |
| `DISPERSION_FFMPEG_DIR` | Dossier contenant `ffmpeg.exe`/`ffprobe.exe` (ou `bin/`). |
| `DISPERSION_DEVICE` | Force le device PyTorch du worker (`cpu`, `cuda`…). Utile pour tester le fallback CPU. |
| `DISPERSION_INTEGRATION` | `1` pour exécuter les tests d'intégration réels (poids + GPU requis). |
| `QT_QPA_PLATFORM` | `offscreen` pour les tests UI. Déjà mis par `tests/conftest.py`. |

### Où sont les choses (non versionnées)

- `.venv/` : environnement uv (~3 Go).
- `tools/ffmpeg/` : binaires FFmpeg de dev + licences.
- `%LOCALAPPDATA%\DispersionOfLight\models\stem-fission\<modèle>\` : poids téléchargés (vérifiés SHA-256). Tailles : Small 1,77 Go, Large 4,14 Go, dereverb 3,63 Go.
- `dist/DispersionOfLight/` : bundle portable (~3,4 Go), généré localement. **Ignore git.** À reconstruire après tout changement de code.
- `benchmarks/input/` et `benchmarks/out/` : gros WAV/JSON/PNG de travail, ignorés par git.

---

## 4. Spécifications fonctionnelles

### Modèles et qualités

| Modèle | Kind | Stems | Résidu | VRAM ~ | Poids | Qualités (défaut) |
|---|---|---|---|---:|---:|---|
| `v1-Small` | `separate` | vocals, drums, bass, other | aucun (other prédit) | 4 Go | 1,77 Go | medium (défaut), highest |
| `v1-Large` | `separate` | vocals, drums, bass, other | `other` | 7 Go | 4,14 Go | medium, high, highest (défaut) |
| `dereverb-v1-Large` | `dereverb` | vocals, reverb | `reverb` | 7 Go | 3,63 Go | medium, high, highest (défaut) |

- Les menus qualité sont **adaptés au modèle** (pas de doublon inutile : `high` = `medium` en temps pour Small).
- `maximum` de qualité Stem Fission : `QUALITY = {medium: (1 passe, overlap 2), high: (3, 2), highest: (3, 4)}`.
- **Stems effectifs** (`effective_stems` dans `stem_fission_runner.py`) :
  - `v1-Small` (sans résidu) charge toujours les 4 stems pour rester chaud quand la sélection change, puis ne publie que les stems demandés.
  - `v1-Large` : si `other` est demandé, tous les réseaux sont chargés/exécutés pour calculer le vrai résidu ; sinon seuls les réseaux des stems demandés sont chargés.
  - `dereverb` : si `reverb` est demandé, tout est chargé ; `vocals` seul ne charge que le réseau nécessaire.
- Cache worker : clé `(model_id, stems_effectifs)`, un seul séparateur en mémoire ; changer de clé décharge (`gc.collect`, `torch.cuda.empty_cache`) puis recharge.
- **Spécificité 44,1 kHz** : Stem Fission travaille en interne à 44,1 kHz. Au-delà, le contenu > 22,05 kHz n'est pas séparable et atterrit dans le résidu (`other`/`reverb`) pour les modèles à résidu. Les sorties sont rééchantillonnées au sample rate source.
- `other` sur Large est calculé après retour au sample rate source : `other = mix − somme(autres stems)`.

### Audio : imports, exports, invariants

- **Import** : ffprobe sélectionne la première piste audio (`-select_streams a`). Mono/stéréo uniquement ; > 2 canaux refusé avec message clair. Les conteneurs vidéo sont acceptés s'ils ont une piste audio (l'image est ignorée). Pas encore de sélection de piste multipiste.
- **Décodage** : WAV PCM 16/24/32 ou float32 mono/stéréo → fast path (le worker lit l'original). Tout le reste → FFmpeg décode en WAV float32 temporaire au sample rate/canaux décodés (`-c:a pcm_f32le -f wav`). Pour Opus, la fréquence de référence est celle du PCM décodé (48 kHz en général).
- **Format de travail** : toujours PCM float32 ; aucun lossy en intermédiaire.
- **Exports** : `wav32f` (copie du WAV float32 du worker), `wav24` (`pcm_s24le`, `-rf64 auto`), `flac` (`flac -sample_fmt s32`). Écriture `.part` + `os.replace`.
- **Invariants** (vérifiés par `core/job.py` et le worker) :
  - nombre exact de frames PCM décodées conservé ;
  - sample rate de sortie = sample rate du flux décodé ;
  - tous les stems demandés ont le même nombre de frames ;
  - aucun NaN/Inf (vérifié avant écriture dans le worker) ;
  - aucune normalisation automatique, aucun écrêtage silencieux ;
  - `other`/`reverb` peuvent dépasser ponctuellement 0 dBFS en float32 (pas de clipping).
- **Limites** : WAV RIFF 4 Go par piste ; garde-fou `check_wav_capacity` (~3,9 Go, estimation via durée ffprobe, samples à 2 canaux float32). Un fichier trop long est refusé avant inférence. `save_wav` upstream écrit du RIFF classique, pas du RF64.
- **Nettoyage** : dossier temporaire `job-*` supprimé dans tous les cas ; si la publication échoue/est annulée, le dossier de destination créé pour le job est supprimé.

### Sorties et nommage

- Dossier : `<output_dir>/<stem_du_fichier_source>/` ; collision → ` (2)`, ` (3)`… (`_create_unique_directory`). Jamais d'écrasement.
- Fichiers : `<stem>.<ext>` (`vocals.wav`, `drums.wav`, `bass.wav`, `other.wav` ; `vocals`/`reverb` en déréverb).
- Le nom de dossier est nettoyé des espaces/points finaux ; fallback `audio`.

### Téléchargement des poids

- Catalogue `src/dispersion/resources/models.json` : URL de base HF (`https://huggingface.co/facebook/stem-fission/resolve/main/`), fichiers, tailles exactes, SHA-256 (fournis par l'API HF), qualités, VRAM.
- `ensure_model` : télécharge les fichiers manquants ou de mauvaise taille dans `<model_dir>`, via `.part`, avec reprise HTTP `Range` (si le serveur répond 200 au lieu de 206, redémarre proprement ; 416 → relance), vérification SHA-256, jusqu'à 2 tentatives ; échec → `checksum_mismatch` / `download_failed`, pas de fichier final corrompu.
- Annulation : le `.part` est conservé pour reprise.
- Empreintes et catalogue embarqués dans l'application (pas de catalogue distant non signé).
- `doctor --verify` recalcule les SHA-256.

### UI (PySide6)

- Fenêtre 1220×820 min 1060×720, interface **minimaliste anthracite** inspirée de Ceramic Follow : `Fusion` + QSS + palette sombre neutre (`ui/style.py`, `ui/app.py`).
  - Palette : fond/cartes `#1A1B1D`, puits/inputs `#121315`, contrôles `#292B2E`, bordures `#2D2F32`/`#4A4D51`, texte `#EDECE6`, texte secondaire `#A4A6A7`, accent ambre unique `#F2A361`. Aucun dégradé, coins à 4–6 px, titres de section en petites capitales grises, valeurs numériques en mono (`Cascadia Mono`/`Consolas`).
  - En-tête : logo prisme (voir ci-dessous), titre et sous-titre à gauche, état runtime en texte simple à droite (vert si CUDA, ambre si CPU, rouge en erreur).
  - Logo : prisme triangulaire traversé par un faisceau blanc cassé qui se disperse en six bandes plates (rouge, orange, jaune, vert, bleu, violet) — hommage original à *The Dark Side of the Moon*, dessiné en vectoriel dans `ui/widgets.py` (`_draw_prism_mark`, `_draw_icon`, `PrismMark`, `make_app_icon`). Rendu 100×100 normalisé, sans image externe pour l'icône d'application. Assets PNG générés : `assets/icon.png` (icône complète 512 px) et `assets/logo.png` (marque transparente 512 px).
  - Icônes SVG `resources/icons/` (chevron, check) référencées par URL `file://` dans le QSS.
- Gauche : carte fichiers (état vide avec hint, table 4 colonnes Fichier/Format/Durée/État, sélection multiple, retrait, vidage). Glisser-déposer accepté sur toute la fenêtre ; drop désactivé pendant un batch.
- Droite (scrollable, largeur 372) : modèle, description, méta VRAM/poids + badge poids installés/téléchargement auto, stems (checkboxes disposées en grille), qualité + hint contextuel, dossier de destination, format d'export + hint.
- Bas : label de statut, compteur `x / N`, barre de progression fine (5 px), boutons Ouvrir le dossier / Annuler / Lancer la séparation.
- États de ligne : En attente, Démarrage…, Téléchargement, Décodage, Chargement…, Lecture…, Séparation, Finalisation, Écriture, Terminé, Erreur, Interrompu, Annulé.
- `BatchThread` (QThread) crée un `EngineClient`, fait `hello`, puis exécute les jobs séquentiellement ; signaux Qt vers l'UI. Annulation : `cancel_event` + `EngineClient.cancel(job_id)` ; UI passe `_cancel_requested`.
- Un job en échec non fatal (fichier invalide, > 2 canaux, téléchargement…) n'arrête pas la file ; les codes `engine_*`, `protocol_*`, `ffmpeg_missing`, `cuda_unavailable`, `cuda_oom` sont fatals au batch (le reste est marqué Interrompu).
- Fermeture pendant un batch : demande d'annulation, attend 1,5 s, refuse la fermeture si le thread tourne encore (réessayer).
- L'hôte garde le worker vivant pendant un batch puis l'arrête ; un nouveau batch redémarre le worker (le modèle est rechargé).

### CLI (`dispersion`)

| Commande | Détails |
|---|---|
| `dispersion` / `dispersion gui` | lance l'UI |
| `dispersion run inputs...` | options `--model` (défaut `v1-Small`), `--stems ...`, `--quality`, `--output-dir` (défaut `separated`), `--format {wav32f,wav24,flac}`, `--device` |
| `dispersion models` | liste le catalogue et l'état installé |
| `dispersion download MODEL [--force]` | télécharge/vérifie les poids (progression sur stderr, chemin final sur stdout) |
| `dispersion doctor [--verify]` | vérifie Python, dossiers, FFmpeg/encodeurs, catalogue, worker/CUDA/BF16, modèles |

- `run` : progression lisible sur stderr, chemins des fichiers produits sur stdout. Ctrl+C → annulation coopérative ; second Ctrl+C force. Codes de sortie : `0` succès, `1` au moins un échec, `2` paramètres invalides, `130` annulé.
- `dispersion` sans argument = GUI. Les imports PySide6 sont paresseux (la CLI ne charge pas Qt).
- Dans l'UI, les chaînes sont en français ; le code et les identifiants sont en anglais.

---

## 5. Architecture et carte des fichiers

Vue détaillée : [`docs/architecture.md`](docs/architecture.md).

```text
Hôte PySide6 / CLI
  ui/ + core/job.py + audio/ + core/model_store.py + core/engine_client.py
        │ JSON Lines (stdin/stdout), chemins de fichiers
Worker (python -m dispersion.worker, processus séparé)
  engines/stem_fission_runner.py → src/stem_fission/ (vendorisé)
```

| Chemin | Rôle |
|---|---|
| `src/dispersion/__main__.py` | CLI argparse, progression terminal, `run/models/download/doctor/gui` |
| `src/dispersion/catalog.py` | dataclasses + chargement des manifestes/catalogue ; `CatalogError(DispersionError, code="catalog_error")` |
| `src/dispersion/paths.py` | dossiers data/modèles/temp, découverte FFmpeg (env → `sys.prefix/ffmpeg` → `tools/ffmpeg` → PATH) |
| `src/dispersion/audio/ffmpeg.py` | `probe_audio`, `decode_to_wav_float32`, `encode_audio`, `run_tool` (annulable), `check_wav_capacity` |
| `src/dispersion/audio/wav.py` | inspection en flux des WAV compatibles référence (PCM 16/24/32, float32, 1–2 canaux) |
| `src/dispersion/core/protocol.py` | `PROTOCOL_VERSION = 1`, encode/decode JSONL, limite 1 Mio |
| `src/dispersion/core/errors.py` | `CancelledError`, `DispersionError(code, message)` |
| `src/dispersion/core/model_store.py` | `ensure_model`, reprise `.part`, SHA-256, `verify_installed`, `missing_files` |
| `src/dispersion/core/engine_client.py` | lance le worker, handshake, requêtes, routage par id, cancel, shutdown, stderr → callback/logs |
| `src/dispersion/core/job.py` | pipeline hôte d'un job : poids → probe → WAV → worker → validation → publication |
| `src/dispersion/engines/stem_fission_runner.py` | `EngineRuntime`, `InstrumentedSeparator`, progression/cancel par chunk, écriture des stems |
| `src/dispersion/worker.py` | boucle protocole, thread de job, gestion cancel/shutdown/erreurs |
| `src/dispersion/ui/main_window.py` | `MainWindow`, logique de file, signaux, états |
| `src/dispersion/ui/batch_runner.py` | `BatchThread(QThread)`, orchestration d'un batch dans le worker |
| `src/dispersion/ui/style.py`, `widgets.py`, `app.py` | palette/QSS anthracite, logo prisme vectoriel (`_draw_prism_mark`, `_draw_icon`, `PrismMark`, `make_app_icon`), composants et formats, entrée GUI (`apply_theme` force `Fusion`) |
| `src/dispersion/resources/engines/stem_fission.json` | manifeste moteur |
| `src/dispersion/resources/models.json` | catalogue des modèles/poids |
| `src/dispersion/resources/icons/*.svg` | icônes check/chevron pour le QSS |
| `assets/icon.png`, `assets/logo.png` | exports PNG 512 px du logo (icône complète / marque transparente), à régénérer si le dessin change |
| `src/stem_fission/` | code amont vendorisé (ne pas modifier sans raison ; voir NOTICE) |
| `tests/` | 72 tests unitaires/UI + 3 tests d'intégration ; `fakes.py`/`fake_worker.py` sont des doublures |
| `scripts/benchmark.py` | benchmark temps/RAM/VRAM |
| `scripts/build_portable.py` | bundle portable Windows dans `dist/` |
| `scripts/export_logo.py` | régénère `assets/icon.png` et `assets/logo.png` depuis le dessin vectoriel |
| `scripts/setup_ffmpeg.ps1` | téléchargement FFmpeg de dev |
| `docs/` | architecture, benchmark, capture UI |
| `launch.cmd` | lanceur GUI depuis les sources (`.venv\Scripts\pythonw.exe -m dispersion gui`) |

### Protocole worker (v1)

- `stdout` = protocole uniquement (UTF-8, une ligne JSON par message) ; `stderr` = logs. Le worker reconfigure stdin/stdout/stderr en UTF-8.
- Messages hôte → worker :
  - `hello` → `hello` (protocol_version, runtime `{torch, python, cuda_available, device, device_name, bf16}`, engines `["stem-fission"]`) ;
  - `run` : `id`, `engine`, `operation` (`separate`|`dereverb`), `model`, `input`, `output_dir`, `params: {stems, quality}` ;
  - `cancel` (`id`) ; `shutdown` ; `ping` → `pong`.
- Messages worker → hôte : `progress` (`phase`, `current`, `total`), `result` (`outputs[] {stem, path, frames, sample_rate, peak}`, `audio {sample_rate, frames, channels, input_channels}`, `metrics`), `error {code, message}`, `cancelled`, `hello`.
- Le job tourne dans un thread ; le thread principal lit `cancel`/`shutdown`. Un seul job actif ; `run` concurrent → erreur `busy`. L'état actif est libéré avant l'émission du message terminal.
- Côté hôte, `EngineClient` a un thread lecteur stdout, un thread lecteur stderr, une file par `id`. Si le processus meurt/EOF → `EngineCrashed(code="engine_crashed")` avec les 40 dernières lignes stderr. Timeout `hello` 120 s.
- `default_worker_command()` utilise `python.exe` voisin même si l'hôte tourne sous `pythonw.exe` (les flux stdio du worker restent fiables ; `CREATE_NO_WINDOW` évite la console).
- Le worker est lancé avec `sys.executable -m dispersion.worker` (même venv en dev, runtime portable en dist).

### Codes d'erreur notables

`invalid_params`, `missing_weights`, `download_failed`, `download_incomplete`, `checksum_mismatch`, `audio_not_found`, `audio_probe_failed`, `audio_decode_failed`, `audio_export_failed`, `no_audio_stream`, `unsupported_channels`, `file_too_long`, `invalid_audio`, `cuda_unavailable`, `cuda_oom`, `memory_error`, `engine_protocol`, `engine_crashed`, `engine_not_running`, `engine_start_failed`, `engine_timeout`, `protocol_mismatch`, `busy`, `bad_message`, `output_error`, `internal`.

### Tests

| Fichier | Couverture |
|---|---|
| `tests/test_audio.py` | matrice d'import (WAV PCM/float, FLAC, MP3, OGG Vorbis/Opus `.ogg`/`.opus`, M4A, WMA, AIFF), frames exacts, détection WAV compatible, exports WAV24/FLAC, erreurs probe/décodage, garde-fou 4 Go, kill FFmpeg à l'annulation |
| `tests/test_model_store.py` | serveur HTTP local avec Range, reprise, SHA-256, mismatch + retry, cancel/reprise, vérification, 404 |
| `tests/test_engine_client.py` | fake worker sans torch (hello, progrès, cancel puis réutilisation, erreur, crash, mismatch protocole, stderr), commande pythonw, hello worker réel + erreur `missing_weights` |
| `tests/test_job.py` | pipeline hôte avec `FakeEngine` : fast path WAV, formats compressés, exports, collisions, >2 canaux, erreurs, cancel, poids manquants, frames invalides |
| `tests/test_catalog_runner.py` | cohérence catalogue/manifeste/upstream, ordre et validation des stems, stems effectifs |
| `tests/test_cli.py` | commandes de base, validation des arguments |
| `tests/test_ui.py` | `pytest-qt` offscreen : état initial, changement de modèle, ajout/rejet/doublons, retrait/vidage, batch fake réussi, erreur fatale, annulation |
| `tests/test_integration_stem_fission.py` | (marqué `integration`, skip sauf `DISPERSION_INTEGRATION=1`) E2E Small réel, parité référence, déréverbération réelle |

- Fixtures : `tests/conftest.py` isole `DISPERSION_DATA_DIR`/`DISPERSION_TEMP_DIR` dans `tmp_path` pour chaque test ; `tests/helpers.py` génère les fichiers via FFmpeg ; `tests/fakes.py` fournit `FakeEngine` + écriture WAV float32 sans torch.
- Les tests d'intégration suppriment `DISPERSION_DATA_DIR` pour utiliser les vrais poids dans `%LOCALAPPDATA%` ; ils skippent si les poids ou CUDA manquent.
- `uv run pytest -q` prend ~15 s (worker réel `hello` inclus). Les tests d'intégration ~20 s avec poids en cache.

---

## 6. Limites connues et dette technique

1. **Mémoire non bornée (priorité n°1)** : le pipeline officiel charge tout le morceau, rééchantillonne tout sur GPU/CPU et accumule tous les stems avant écriture. RSS worker mesuré : ~3,4–4,7 Go pour Small, ~6,9 Go pour Large 3 min ; +~130 Mo/min en 44,1 kHz. Voir §8 pour le chantier.
2. **WAV 4 Go / RF64** : garde-fou conservateur avant inférence ; pas de support RF64. Les fichiers longs (>~2 h en 96 kHz, ou durée moindre selon canaux) sont refusés.
3. **Large `highest` très lent** : 146 s pour 30 s d'audio ; l'UI ne donne pas d'estimation de durée, seulement la progression.
4. **Packaging inachevé** : `dist/` est un dossier portable non signé, construit localement et testé sur cette machine uniquement ; pas de VM propre, pas d'installateur, pas de mise à jour automatique. Le build FFmpeg embarqué est GPLv3 (dev) ; les notices PySide6/Qt/CUDA doivent être complétées avant diffusion publique.
5. **Sécurité** : les workers ne sont pas sandboxés ; seuls les moteurs officiels du catalogue embarqué sont exécutés (pas de plugin tiers en v0.1).
6. **Fonctions absentes** : lecteur de stems intégré, waveform/spectrogramme, sélection de piste multipiste, downmix surround, éditeur, chaînage graphique, historique de projet persistant, SDK de plugins public, e2e UI pilotée par souris/clavier (les tests UI sont offscreen et appellent les méthodes).
7. **TorchCodec** : déclaré par Stem Fission mais non utilisé ; tout le décodage passe par FFmpeg CLI et `_load_wav`. À exclure du packaging si l'on veut réduire les dépendances (actuellement `.venv` ne l'a pas car on n'installe pas le paquet `stem-fission` upstream, seulement son code vendorisé).
8. **Vendorisation** : `src/stem_fission/` utilise des imports absolus `stem_fission.*` et quelques API privées (`_load_wav`). Mettre à jour = recopier le package amont, mettre à jour le commit dans `NOTICE.md`, revérifier catalogue/poids/parité.
9. **UI** : la qualité visuelle a été vérifiée via capture native (`docs/ui-preview.png`) et scripts de prévisualisation temporaires ; pas de test de rendu automatisé. QSS + `Fusion` obligatoire (le style natif Windows ignore plusieurs règles). Les icônes QSS sont chargées par URL fichier absolue (`style.ICONS`), donc le bundle doit contenir `resources/icons/`. Le logo est dessiné à la main dans `widgets.py` : pas de fichier image requis au runtime, mais `assets/icon.png` et `assets/logo.png` doivent être régénérés après modification du dessin.
10. **Fallback CPU** : fonctionne (float32) mais très lent ; aucun message d'estimation ; `DISPERSION_DEVICE=cpu` non couvert par les tests d'intégration.
11. **Multi-modèles** : le silo de poids est `models/stem-fission/<model_id>` et l'URL de base est globale dans `models.json` ; un futur moteur avec un autre dépôt HF devra pouvoir surcharger `base_url` par modèle.

---

## 7. Guide pour les prochains agents

### Règles d'or

- **Lire ce document et `docs/architecture.md` avant de coder.** Vérifier `git status` et les tests avant de commencer.
- **Ne pas modifier `src/stem_fission/`** sauf pour une mise à jour upstream explicite et documentée. Toute logique d'instrumentation/progression va dans `engines/stem_fission_runner.py`.
- **L'hôte ne doit jamais importer `torch`** (sauf dans les tests d'intégration/benchmarks). Si vous ajoutez un import torch dans `dispersion/ui`, `dispersion/core`, `dispersion/audio` ou `dispersion/__main__`, l'isolation est cassée.
- **Les données audio ne passent pas par le protocole** : uniquement des chemins et des métadonnées.
- **Pas de publication directe dans le dossier final** : passer par le dossier brut du job, valider, puis `_copy_atomic`/`encode_audio` et un dossier cible neuf. Nettoyer le dossier cible si la publication échoue.
- **Préserver les invariants audio** : frames, sample rate, alignement, pas de normalisation, pas de NaN/Inf. Toute modification du runner doit passer le test de parité d'intégration avant d'être considérée acquise.
- **Toute nouvelle erreur utilisateur** doit être une `DispersionError` avec un code stable et un message en français ; côté UI, prévoir le code dans `FATAL_CODES`/préfixes si le batch ne peut pas continuer.
- **UI** : garder les contrôles désactivés pendant un batch via `_update_controls`, ne jamais bloquer le thread UI (le probe FFmpeg à l'ajout est le seul appel synchrone, acceptable pour quelques fichiers). Les chaînes affichées sont en français.
- **Tests** : ajouter/mettre à jour les tests unitaires ; pour les intégrations réelles, utiliser `FakeEngine`/`fake_worker.py` sauf besoin GPU explicite. Lancer `uv run ruff check src tests scripts` + `uv run ruff format src tests scripts` + `uv run pytest -q` avant commit. Les hooks ne tournent pas tout seuls.
- **Ne pas committer** `.venv`, `tools/ffmpeg`, `dist`, `benchmarks/input`, `benchmarks/out`, les poids ou tout binaire. `.gitignore` les couvre déjà.
- **Commits** : conventional commits (`feat:`, `fix:`, `docs:`, `test:`, `refactor:`), un changement logique par commit.
- **Après tout changement de code**, `dist/DispersionOfLight/` devient obsolète : relancer `uv run python scripts/build_portable.py` si vous voulez tester la version portable. Ce dossier reste ignoré par git.

### Où intervenir selon la tâche

| Tâche | Fichiers principaux |
|---|---|
| Ajouter/mettre à jour un modèle Stem Fission | `resources/models.json` (fichiers, tailles, SHA-256 depuis l'API HF), éventuellement `docs/benchmark.md` |
| Changer les réglages qualité/UI | `resources/models.json`, `ui/main_window.py` (`_on_model_changed`, `_populate_stems`), tests UI |
| Nouveau format d'export | `core/job.py` (`EXPORT_FORMATS`, extension), `audio/ffmpeg.py` (`encode_audio`), UI combo, tests |
| Nouveau protocole / messages | `core/protocol.py`, `worker.py`, `core/engine_client.py`, `engines/stem_fission_runner.py`, `tests/fake_worker.py`, `docs/architecture.md` |
| Téléchargement des poids | `core/model_store.py` + tests HTTP Range |
| Pipeline à mémoire bornée | `engines/stem_fission_runner.py` (+ éventuel module `engines/streaming.py`), `core/job.py` (limites/garde-fou), tests de parité, benchmarks |
| Packaging | `scripts/build_portable.py`, `scripts/setup_ffmpeg.ps1`, `third_party/stem-fission/NOTICE.md`, licences |
| Futur moteur IA | `resources/engines/<id>.json`, `resources/models.json`, adaptateur dans `engines/`, sélection dans le worker (`worker.py`/runtime), UI |

### Pièges connus

- **Qt sur Windows** : `QApplication.setStyle("Fusion")` est indispensable pour que le QSS s'applique (headers de table, combos). Les flèches de combo et coches sont des SVG référencés par `style.ICONS` ; ne pas laisser Qt dessiner les flèches avec un pseudo-triangle QSS (rendu cassé).
- **Thème minimaliste anthracite (référence Ceramic Follow)** : pas de dégradés, pas de bandeau coloré, un seul accent `#F2A361`. Toute nouvelle couleur doit passer par les tokens de `ui/style.py`. Le logo prisme est défini en coordonnées 0–100 dans `widgets.py` ; les couleurs des six bandes sont `style.BEAM_COLORS`. Après modification : `uv run python scripts/export_logo.py` puis régénérer `docs/ui-preview.png` (capture native, pas offscreen, pour les polices).
- **`pythonw.exe`** : le worker doit être lancé avec `python.exe` (géré par `default_worker_command`). Sans cela, les flux stdio du worker peuvent être invalides.
- **`QThread` / signaux** : `BatchThread` émet ses signaux avant de retourner ; `_on_batch_finished` remet `self._thread = None`. `qtbot.waitUntil(lambda: window._thread is None)` est le mécanisme utilisé dans les tests UI.
- **`CatalogError`** hérite de `DispersionError` (`code="catalog_error"`), sinon les CLI/UI ne l'attrapent pas.
- **`inspect_reference_wav`** lit les en-têtes en flux (pas le fichier entier) et accepte `WAVE_FORMAT_EXTENSIBLE` ; il ne gère pas RF64.
- **`_load_wav` upstream** est utilisé directement dans le runner (pas `load_audio`) pour éviter TorchCodec et accepter les WAV compatibles quel que soit le suffixe.
- **Le worker garde le modèle chaud** uniquement dans un même processus ; un nouveau `EngineClient` (nouveau batch GUI, nouvelle commande CLI) recharge le modèle. Pour un benchmark, enchaîner les jobs dans un même client.
- **FFmpeg** : `ffmpeg.exe` GPL de dev ; `-map 0:<index>` utilise l'index absolu du flux renvoyé par ffprobe. Ne pas déduire le nombre de frames d'une durée ffprobe pour les formats lossy.
- **Benchmark** : `psutil.Process(pid).memory_info()` sur le lanceur `.venv\Scripts\python.exe` ne mesure que ~10 Mo ; il faut sommer l'arbre de processus (`children(recursive=True)`) pour obtenir le vrai RSS worker. Le sampler de `scripts/benchmark.py` le fait désormais.
- **`scripts/build_portable.py`** copie `.venv/Lib/site-packages` en excluant les outils de dev (`ruff`, `pytest`, `psutil`, `pygments`, etc.) et les `.pth` ; il copie les paquets `src/dispersion` et `src/stem_fission` à la main. Si une nouvelle dépendance runtime est ajoutée à `pyproject.toml`, elle sera copiée automatiquement (sauf si son nom matche un préfixe exclu).
- **Variables d'environnement** : les tests isolent `DISPERSION_DATA_DIR`/`DISPERSION_TEMP_DIR` ; ne pas écrire dans le vrai `%LOCALAPPDATA%` depuis un test.

### Commandes utiles de diagnostic

```powershell
uv run dispersion doctor --verify          # FFmpeg, CUDA, worker, modèles + SHA-256
uv run dispersion models                   # catalogue + état installé
uv run dispersion run fichier --model v1-Small --stems vocals bass
uv run python scripts/benchmark.py --suite standard
# Tests d'intégration ciblés :
$env:DISPERSION_INTEGRATION = "1"; uv run pytest tests/test_integration_stem_fission.py -q
```

En cas de crash du worker, `EngineClient` remonte les 40 dernières lignes stderr dans `EngineCrashed.message` ; le worker loggue sur stderr (format `%(asctime)s %(levelname)s %(name)s: %(message)s`).

---

## 8. Roadmap priorisée

### Priorité 1 — Pipeline à mémoire bornée (J2)

Objectif : traiter des fichiers longs sans charger tout le morceau ni accumuler tous les stems en RAM, **sans dégrader la parité**.

Pistes :

- décodage/rééchantillonnage progressifs avec état de filtre (respecter le rééchantillonneur de référence ou documenter l'écart) ;
- overlap-add incrémental : ne conserver que la fenêtre active, écrire les portions finalisées sur disque ;
- écriture WAV au fil de l'eau, RF64/W64 si nécessaire (ou limite explicite) ;
- ne jamais découper en blocs indépendants arbitraires (raccords audibles) ; conserver positions de fenêtres, pondérations et traitement des bords de la référence ;
- tests : parité numérique avec la référence sur 44,1 kHz et 96 kHz, fichiers longs, annulation, crash ;
- mesurer avant/après avec `scripts/benchmark.py` et mettre à jour `docs/benchmark.md`.

### Priorité 2 — Packaging et distribution (J4)

- Test sur VM Windows propre sans Python ni FFmpeg ; vérifier le bundle portable.
- Installateur (Inno Setup déjà présent sur la machine d'Arthur) autour de `dist/DispersionOfLight/`.
- Remplacer le FFmpeg GPL de dev par un build revu (LGPL recommandé) avec encodeurs nécessaires (libvorbis, libopus, libmp3lame, flac, pcm_s24le) ; conserver licence + offre de source.
- Inventaire des licences : Qt/PySide6 (LGPL, fichiers de licence complets), Shiboken6, PyTorch (BSD), CUDA (NVIDIA), numpy, FFmpeg, Stem Fission/PupuM2D (MIT).
- Chemins Unicode/espaces/fichiers verrouillés, désinstallation avec choix de conserver les poids, mode hors ligne après téléchargement.
- Envisager la mise à jour du bundle des poids/catalogue sans casser les modèles installés.

### Priorité 3 — Extensibilité validée (J5)

- Déclencher le chaînage `vocals → dereverb` depuis l'UI (asset dérivé), avec provenance.
- Introduire un manifeste de runtime/worker et un deuxième moteur réellement indépendant (ONNX Runtime par exemple) avant de figer un SDK public.
- Installer des moteurs tiers comme bundles explicites (provenance, permissions, politique de confiance) ; ne pas présenter l'isolation de processus comme une sandbox.

### Priorité 4 — Éditeur audio façon iZotope RX (J6)

- Lecture/transport/A-B/mute/solo derrière une frontière de lecture native (pas dans le worker IA, pas de Python dans le callback temps réel).
- Waveform multirésolution (pyramides min/max), sélections temporelles.
- Historique non destructif basé sur `Asset`/`Operation`/`Job` ; traitement d'une sélection avec contexte (ex. marge de 8 s) et réinsertion de la portion utile uniquement.
- Spectrogramme par tuiles FFT à la demande ; sélections temps-fréquence.
- Chaîne de traitements et presets ; traitements DSP légers vs IA lourds.

### Petites améliorations utiles

- Estimation de durée avant lancement et avertissement sur `v1-Large highest`.
- Avertissement sur les fichiers > 48 kHz (contenu > 22,05 kHz non séparable).
- Sélection de piste audio pour les conteneurs multipistes.
- Support du downmix surround explicite (ou message plus détaillé).
- Compteur/progression agrégée sur les téléchargements multi-fichiers.
- Afficher les métriques (temps, device, pic VRAM) dans un panneau de résultat.
- Raccourcis clavier (Ctrl+O pour Ajouter) et menu contextuel.
- Vérification SHA-256 optionnelle des poids au démarrage (aujourd'hui `doctor --verify` seulement).
- Nettoyage des `.part` orphelins dans le dossier temp au démarrage.

---

## 9. Références

- Stem Fission (Meta) : https://github.com/facebookresearch/stem-fission — commit vendorisé `68b464ecb92f6d6b60747e52a46279b77e401db5`
- Poids : https://huggingface.co/facebook/stem-fission
- Papier : https://arxiv.org/abs/2612.27694
- FFmpeg (formats/codecs) : https://ffmpeg.org/general.html
- PySide6 / Qt : https://doc.qt.io/qtforpython-6/
- PyTorch (index cu130) : https://download.pytorch.org/whl/cu130
- Benchmarks et méthode : [`docs/benchmark.md`](docs/benchmark.md)
- Architecture détaillée : [`docs/architecture.md`](docs/architecture.md)

Licences : application MIT (`LICENSE`) ; Stem Fission MIT + encodage PupuM2D MIT (`third_party/stem-fission/`) ; FFmpeg, Qt/PySide6, PyTorch, CUDA : voir `third_party/stem-fission/NOTICE.md` et le dossier `licenses/` du bundle portable. Toute distribution publique doit être revue de ce côté-là.
