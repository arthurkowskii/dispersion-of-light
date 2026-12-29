# Mesures — Jalon 0

Machine : Windows 11, AMD Ryzen 7 7800X3D, 32 Go de RAM, NVIDIA GeForce RTX 5070 12 Go (pilote 617.14, compute capability 12.0), SSD, PyTorch `2.11.0+cu130`, Python 3.12.12, Stem Fission vendorisé au commit `68b464e`. Mesures du 29 décembre 2026.

> But : vérifier la faisabilité et dimensionner la v1. Ce n'est pas un benchmark de qualité de séparation : les entrées sont des mixes synthétiques déterministes (voix synthétique, basse, batterie, pad), générées par `scripts/benchmark.py`. Un seul run par configuration, sans contrôle de la température GPU ni du cache disque.

## Méthode

- `scripts/benchmark.py` lance les jobs via le vrai worker et le vrai pipeline hôte (FFmpeg, validation, publication), puis supprime les sorties.
- **Temps total** : décodage/probe, chargement éventuel du modèle, inférence, écriture, publication. **Inférence** : boucle de chunks + résidu + rééchantillonnage de sortie dans `StemSeparator.separate()`.
- **VRAM** : `torch.cuda.max_memory_allocated()` / `max_memory_reserved()` lus par le worker après le job (le pic est remis à zéro au début de chaque job).
- **RAM worker** : pic du RSS de l'arbre de processus worker (échantillonné à 20 Hz), soit Python + PyTorch/CUDA + poids + buffers du morceau entier.
- **RAM hôte** : pic du RSS du processus hôte CLI (sans Qt). L'UI graphique ajoute l'empreinte de PySide6, non mesurée ici.
- Le worker garde le modèle chaud entre deux jobs de même configuration ; changer de modèle le décharge puis recharge le suivant.

## Résultats — suite standard

| Cas | Durée audio | Modèle / qualité | Total | Inférence | Chargement | Temps réel | RAM worker | RAM hôte | VRAM allouée | VRAM réservée |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 44,1 kHz stéréo | 3 min | v1-Small / medium | 13,6 s | 12,0 s | 0,75 s | **13,3×** | 3 672 Mo | 41 Mo | 2 978 Mo | 3 606 Mo |
| 48 kHz stéréo | 5 min | v1-Small / medium | 19,5 s | 18,0 s | 0 (chaud) | **15,4×** | 3 743 Mo | 42 Mo | 2 978 Mo | 3 606 Mo |
| 96 kHz stéréo | 5 min | v1-Small / medium | 21,1 s | 18,1 s | 0 (chaud) | **14,2×** | 4 731 Mo | 42 Mo | 2 978 Mo | 3 606 Mo |
| 44,1 kHz stéréo | 3 min | v1-Large / medium | 129,3 s | 126,4 s | 1,89 s | **1,39×** | 6 886 Mo | 42 Mo | 5 297 Mo | 7 834 Mo |

## Résultats — suite extra

| Cas | Durée audio | Modèle / qualité | Total | Inférence | RAM worker | VRAM réservée | Temps réel |
|---|---:|---|---:|---:|---:|---:|---:|
| 44,1 kHz stéréo | 1 min | v1-Small / medium | 5,5 s | 4,6 s | 3 417 Mo | 3 606 Mo | 10,9× |
| 44,1 kHz stéréo | 2 min | v1-Small / medium | 7,9 s | 7,3 s | 3 497 Mo | 3 606 Mo | 15,2× |
| 44,1 kHz stéréo | 3 min | v1-Small / highest | 22,8 s | 21,9 s | 3 413 Mo | 3 606 Mo | 7,9× |
| 44,1 kHz stéréo | 30 s | v1-Large / highest | 146,5 s | 144,9 s | 5 705 Mo | 7 834 Mo | 0,20× |

## Ce que ça dit

- **v1-Small est très rapide sur cette config** : 13–15× le temps réel en `medium`, ce qui traite une chanson de 3 minutes en ~14 s (modèle déjà chargé : ~12 s d'inférence). `highest` coûte environ 1,8–2× le temps d'inférence du `medium` pour Small, conformément au facteur 2× annoncé par Meta.
- **v1-Large en `medium` est ~10× plus lent que Small en inférence** (126 s contre 12 s sur 3 min), et son réglage par défaut `highest` est bien plus lourd : 146 s pour seulement 30 s d'audio en `highest`, soit environ **13–15 minutes estimées pour une chanson de 3 minutes** (extrapolation, non mesurée sur 3 min). Le facteur « ~40× plus rapide » de Meta pour Small est donc du bon ordre de grandeur, mais dépend du réglage et de la machine.
- **La VRAM tient sur 12 Go** : ~3,6 Go réservés pour Small, ~7,8 Go pour Large, proche des 4 et 7 Go annoncés. Il reste peu de marge avec Large si le bureau/des applications utilisent déjà le GPU.
- **Le chargement à chaud est rapide** (0,6–1,9 s poids en cache disque), mais le démarrage du worker (import PyTorch/CUDA) ajoute quelques secondes au premier lancement ; le handshake `hello` prend ~2–3 s sur cette machine.
- **La RAM est le point faible** : ~3,4 Go de RSS worker même pour 1 minute avec Small, ~6,9 Go avec Large sur 3 minutes. Le RSS croît avec la durée (≈ +130 Mo/min en 44,1 kHz pour Small) et avec la fréquence d'échantillonnage (5 min 96 kHz : 4,73 Go contre 3,74 Go en 48 kHz). Cela confirme l'analyse de la revue : le pipeline officiel accumule le morceau et tous les stems en mémoire. L'hôte CLI reste léger (~42 Mo) ; l'isolation worker/hôte fonctionne.
- **Limite WAV** : chaque piste de sortie doit rester sous ~4 Go (RIFF). Un fichier de 96 kHz stéréo devient refusé par le garde-fou bien avant 2 h ; les fichiers longs à faible mémoire nécessitent le pipeline progressif du jalon 2.

## Tests d'intégration associés

- Parité numérique : sur 8,01 s (4 chunks), l'adaptateur instrumenté produit les mêmes stems que `StemSeparator` de référence (tolérance du test : 2e-3 ; écart max mesuré sur ce run en bf16 : **0,0**, sorties identiques bit à bit) avec la même progression par chunk.
- E2E worker réel : 4 WAV publiés, frames et sample rate conservés, aucun temporaire restant.
- Déréverbération : `dereverb-v1-Large` validé de bout en bout sur un WAV de 2 s (2 stems, frames et sample rate conservés).
- `v1-Large` avec `--stems other` : `other.wav` est identique au bit près (écart max 0,0) à celui d'un run complet et vérifie `other = mix − vocals − drums − bass`.

## Commandes

```powershell
uv run python scripts/benchmark.py --suite standard
uv run python scripts/benchmark.py --suite extra --json benchmarks/out/benchmark_extra.json
```

Les JSON bruts sont dans `benchmarks/out/` (ignoré par git) ; les nombres ci-dessus proviennent de `benchmark.json` et `benchmark_extra.json`.
