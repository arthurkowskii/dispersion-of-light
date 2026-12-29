# Third-party notices

## Stem Fission (Meta)

- Upstream: https://github.com/facebookresearch/stem-fission (commit `68b464ecb92f6d6b60747e52a46279b77e401db5`)
- Weights: https://huggingface.co/facebook/stem-fission
- License: MIT (see `LICENSE`), with the audio encoders derived from PupuM2D under its MIT license (see `LICENSE_PupuM2D`).
- Vendored unmodified under `src/stem_fission/` so the app is reproducible without a git dependency.

## FFmpeg (development only, not committed)

The local development copy in `tools/ffmpeg/` is the Gyan "essentials" build of FFmpeg. It is used only as a local tool for decoding, probing and exporting audio; it is excluded from version control. Any public distribution must ship a reviewed build (LGPL configuration recommended) together with its license notices and source offer, and must also account for Qt/PySide6 (LGPL), PyTorch/CUDA and the other dependencies.
