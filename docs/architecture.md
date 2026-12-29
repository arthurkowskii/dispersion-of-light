# Architecture

## Vue d'ensemble

```text
Hôte PySide6 / CLI
  ├─ UI, file d'attente, session
  ├─ audio/ : ffprobe, ffmpeg, WAV compatible, export
  ├─ core/job.py : orchestration d'un job
  ├─ core/model_store.py : téléchargement, reprise, SHA-256
  └─ EngineClient (JSON Lines sur stdin/stdout)
          │
Worker moteur (processus séparé, runtime torch-cuda-2.11)
  └─ EngineRuntime → InstrumentedSeparator (Stem Fission, code vendorisé)
```

Principes :

1. **L'hôte ne charge jamais PyTorch.** Le worker peut être arrêté pour libérer la VRAM et un crash natif ne tue pas l'interface.
2. **Les données audio ne transitent pas par le protocole.** Seuls des chemins de fichiers et des événements JSON circulent.
3. **Un job ne publie que des sorties complètes.** Les fichiers sont écrits dans un dossier temporaire privé, validés, puis copiés/encodés dans un nouveau dossier de destination ; en cas d'échec ou d'annulation, rien de partiel ne reste côté destination.
4. **Le déterminisme avant l'optimisation.** L'adaptateur instrumenté reprend ligne pour ligne la boucle de chunks de la référence ; les tests d'intégration comparent ses sorties à `StemSeparator` (même device, même dtype).

## Flux d'un job

1. `probe_audio` (ffprobe) : première piste audio, canaux, fréquence, durée. Refus propre au-delà de 2 canaux (v1).
2. Vérification de capacité WAV (limite RIFF 4 Go par piste) et des paramètres (stems, qualité, format).
3. Poids : téléchargement avec reprise `.part`, progression et vérification SHA-256 si absents.
4. Préparation de l'entrée :
   - WAV PCM 16/24/32 ou float32, 1–2 canaux : **fast path**, le worker lit le fichier original ;
   - tout autre format (FLAC, MP3, OGG Vorbis/Opus, M4A/AAC, WMA, AIFF, conteneurs vidéo…) : FFmpeg décode vers un WAV float32 temporaire au sample rate et au layout décodés.
5. Worker : chargement du modèle (cache chaud par `(model_id, stems effectifs)`), resampling interne, chunks de 8 s, progression par chunk, annulation coopérative entre chunks, écriture des stems WAV float32 dans le dossier brut du job.
6. Validation : stems demandés présents, mêmes nombres de frames que l'audio décodé, sample rate identique, pas de NaN/Inf (côté worker avant écriture).
7. Publication : dossier `<sortie>/<nom_du_morceau>` ou numéroté `(2)`, `(3)`… jamais d'écrasement. Export éventuel en WAV 24 bits ou FLAC via FFmpeg, écriture `.part` + `os.replace`.
8. Nettoyage du dossier temporaire dans tous les cas.

### Sémantique des stems

- `v1-Small` prédit les quatre stems conjointement ; `other` est un stem prédit, pas un résidu garanti. Le séparateur reste chargé quand la sélection de stems change, et seuls les stems demandés sont publiés.
- `v1-Large` calcule `other = mix - vocals - drums - bass` après retour au sample rate source. Si `other` est demandé, tous les réseaux sont chargés et exécutés, puis seuls les stems demandés sont publiés — le résidu reste donc correct même avec une sélection partielle.
- `dereverb-v1-Large` attend des voix isolées et rend `vocals` (voix sèches) et `reverb` (résidu).
- Au-delà de 44,1 kHz, le modèle travaille en interne à 44,1 kHz : le contenu au-dessus de 22,05 kHz n'est pas séparable et se retrouve dans le résidu (`other`/`reverb`) avec les modèles à résidu.

## Protocole worker (v1)

Une ligne = un objet JSON UTF-8. `stdout` est réservé au protocole, `stderr` aux journaux. Chaque message de job porte un `id`.

| Hôte → worker | Rôle |
|---|---|
| `{"type":"hello","id":...}` | version du protocole, infos runtime (torch, CUDA, device, BF16), moteurs |
| `{"type":"run","id":...,"engine":"stem-fission","operation":"separate","model":"v1-Small","input":"...","output_dir":"...","params":{"stems":[...],"quality":"medium"}}` | lance un job |
| `{"type":"cancel","id":...}` | demande d'annulation coopérative |
| `{"type":"shutdown"}` | arrêt propre |

| Worker → hôte | Rôle |
|---|---|
| `hello` | réponse au handshake |
| `progress` | `phase` (`model`, `load_audio`, `separating`, `writing`…), `current`, `total` |
| `result` | `outputs` (stem, chemin, frames, sample rate, peak), `audio`, `metrics` |
| `error` | `code`, `message` |
| `cancelled` | annulation confirmée |

Le worker exécute le job dans un thread dédié pour que le thread principal continue de lire `cancel` et `shutdown` pendant l'inférence. `EngineClient` fait de même côté hôte avec un thread lecteur et une file par job. Un job `cancel` qui n'aboutit pas peut être suivi d'un arrêt forcé du processus côté hôte.

## Catalogue et extensibilité

Trois ressources séparées :

- `src/dispersion/resources/engines/stem_fission.json` : manifeste du moteur (id, version, protocole, runtime, opérations, canaux max).
- `src/dispersion/resources/models.json` : catalogue des modèles (stems, libellés, résidu, qualité, VRAM, fichiers, tailles, SHA-256, URL de base). Ajouter un modèle Stem Fission = ajouter une entrée ici + ses poids sur Hugging Face.
- `src/dispersion/core/protocol.py` : protocole d'exécution, versionné.

Pour ajouter un moteur (étape ultérieure, non stabilisée en v0.1) :

1. créer un manifeste dans `resources/engines/` et ses entrées dans le catalogue ;
2. ajouter un runtime verrouillé (par exemple `runtimes/torch-cuda-A`, `runtimes/onnx-A`) partagé par les moteurs compatibles ;
3. implémenter un adaptateur dans `src/dispersion/engines/` derrière le même protocole ;
4. ajouter un formulaire de paramètres dédié dans l'UI (le formulaire générique n'est pas encore nécessaire) ;
5. valider avec un deuxième moteur réellement indépendant avant de figer un SDK public.

L'isolation par processus n'est pas une sandbox de sécurité : en v1, seuls les moteurs officiels du catalogue embarqué sont exécutés, les poids viennent d'une URL fixe et sont vérifiés par SHA-256 embarqué.

## Modèle de données et trajectoire « éditeur audio »

Les objets manipulés sont déjà séparés conceptuellement :

- `Asset` : média + caractéristiques (sample rate, canaux, frames) ;
- `Operation` : transformation (entrées, paramètres, moteur, modèle, version) ;
- `Job` : exécution (progression, état, erreurs) et `JobResult` (assets produits).

En v1, il n'y a pas de base de projets : les assets sont des fichiers sur disque et les jobs sont lancés à la demande. Cette séparation prépare les chaînes futures (`vocals → dereverb`), l'historique non destructif et l'éditeur.

Pour un futur éditeur façon iZotope RX, les frontières à conserver sont :

- **lecture audio** : composant dédié avec buffers préalloués (natif si nécessaire), jamais dans le worker IA ni dans le chemin d'inférence ;
- **waveform** : pyramides min/max multirésolution ;
- **spectrogramme** : tuiles FFT calculées à la demande selon le zoom, pas une FFT géante matérialisée ;
- **traitement d'une sélection** : le moteur reçoit une zone avec son contexte (par exemple 8 s de marge), puis l'hôte ne réinsère que la portion utile ;
- **traitements lourds** : workers IA offline ; les traitements DSP légers peuvent rester côté hôte ou être délégués à des bibliothèques natives.

## Mémoire et performances

Le pipeline officiel charge le morceau entier, rééchantillonne le signal complet et accumule tous les stems avant écriture : la mémoire croît linéairement avec la durée (environ 0,53 Go pour source + 4 stems d'un morceau de 5 min en 44,1 kHz float32 ; ~1,15 Go en 96 kHz ; ~6,9 Go pour 30 min en 96 kHz, hors poids et temporaires). Les chunks de 8 s bornent la mémoire des passes réseau, pas celle du morceau.

La v0.1 conserve ce pipeline pour garantir la parité numérique. Le garde-fou de capacité WAV refuse les fichiers qui dépasseraient 4 Go par piste. Un pipeline à mémoire bornée (décodage/rééchantillonnage progressifs avec état, overlap-add incrémental, écriture progressive) est prévu au jalon 2 ; il ne devra jamais découper en blocs indépendants arbitraires.

`scripts/benchmark.py` mesure temps, RAM worker/hôte, VRAM allouée/réservée sur cette machine ; les résultats sont dans `docs/benchmark.md`.
