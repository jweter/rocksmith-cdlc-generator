# Upstream auto-cdlc audit (EXT-01, #866)

Audited 2026-12-19 from the clean, hash-pinned local checkout of
[fesaje/auto-cdlc](https://github.com/fesaje/auto-cdlc) at commit
`cd7826f6a05a9acf8ff1825d52af9e2656d27d01` (version 0.4.1; `cdlc_bajo.py` SHA-256
`29c4905eb0eba3ac015b3979711b6e1161244bb772abb55c0a13937fa17cf313`). Nothing was
downloaded, installed, imported or run for this audit: the files were read, and the model
licence lookups were web searches. This repository still vendors no upstream file and
redistributes no upstream executable.

This is an inventory for deciding what may be admitted. It proves nothing about upstream
accuracy (that is EXT-04) and is not legal advice.

## Verdict

Admitted only as an **optional, separate-process, non-commercial, offline benchmark
reference**. It must not be imported into this package or shipped with it, and no part of
this project may depend on its output.

## Source and release

| Item | Finding |
|---|---|
| Code licence | MIT (`LICENSE`, 2026, fesaje) |
| Whole-program licence | Author's own note: because madmom's models are CC BY-NC-SA 4.0, the program as a whole may be used **non-commercially only** (`THIRD_PARTY.md`) |
| Runtime | Python `>=3.13,<3.14` only; `uv.lock` pins 97 packages |
| Release pin | Reviewed commit above; there is no signed release. Upstream's updater follows its latest GitHub release, so the pin must be enforced on our side |

## Direct dependencies (`pyproject.toml`)

| Package | Use | Licence (per upstream `THIRD_PARTY.md`) | Concern |
|---|---|---|---|
| madmom `0.17.dev0+puro` (vendored wheel, 23 MB) | Beat and time signature | Code BSD; **models and data CC BY-NC-SA 4.0** | Non-commercial and share-alike; blocks any commercial use |
| beat-this 1.1.0 | Downbeat and beat | Code MIT | Checkpoint downloaded at run time, see below |
| audio-separator[cpu] 0.48.0 | Bass separation | MIT | Downloads its model at run time |
| torchcrepe 0.0.24 | Note pitch | MIT | Pulls PyTorch |
| librosa, scipy, numpy, soundfile, audioread, mido, pretty_midi, pyloudnorm | Analysis and MIDI | ISC, BSD, MIT | None found |
| PyGuitarPro | `.gp5` output | **LGPL-3.0** | Copyleft; fine as a separate process, not as a linked dependency of this package |
| mutagen | ID3 tags | **GPL-2.0 or later** | Copyleft; same rule |
| imageio-ffmpeg | Ships ffmpeg | BSD-2 wrapper; ffmpeg is LGPL/GPL | Copyleft binary |
| pillow | Album art | MIT-CMU | None found |
| Rocksmith2014.NET (`herramientas/cdlc-pack`) | Builds the PSARC | MIT (licence file shipped) | Needs Wwise, which is proprietary and installed by the user |

## Model weights

| Model | Fetched from | Pinned in upstream | Licence status |
|---|---|---|---|
| Beat This `final0.ckpt` (~81 MB) | A JKU cloud share, then a third-party Hugging Face mirror (`rtikw/localmusic-assets`) | Yes, SHA-256 `8c328b45f59d8dd3dff219253ff6a8d6482be57d0133a29140e2febbf8eb8331` | Third-party pages say MIT for code and weights; the primary repository licence text was **not** confirmed. Upstream itself says "check its repository". Unverified |
| MDX-Net `kuielab_b_bass.onnx` | Downloaded by audio-separator into `modelos/` | **No** hash pin | The KUIELab code is MIT; the licence of these particular weights was **not** established. Unverified |
| madmom models | Inside the vendored wheel | Part of the wheel | CC BY-NC-SA 4.0, non-commercial |

## Network behaviour (`cdlc_bajo.py`)

| Behaviour | Default | How to turn it off |
|---|---|---|
| Voluntary result upload to a third-party Cloudflare Worker (`auto-cdlc-envios.auto-cdlc.workers.dev`): diagnostics, report and Bass chart XML, anonymised paths, an installation id; not audio or lyrics | Asks first; an unattended batch sends nothing | `--sin-internet`, or `enviar_resultados = no` |
| Update check against the GitHub releases API, which can offer to replace the program | On (`buscar_actualizaciones = si`) | `--sin-actualizar` |
| Beat This checkpoint download | When the file is absent | Pre-provision the cache |
| MDX bass model download (through audio-separator) | When the file is absent | Pre-provision the cache |
| Cover art (iTunes Search, Deezer), lyrics (LRCLIB), tone database (`iminashi/tones` on GitHub) | On | `--sin-internet` covers art; lyrics and tones need checking per call |

Our `cdlc-auto-cdlc-run` already refuses to start unless the reviewed checkout, the cached
models and a synthetic known-truth WAV are present, and its documentation records that the
offline flags are not operating-system network isolation.

## Consequences for this project

1. Keep upstream out of this package. Run it only as an external reference, never
   redistribute its models, and mark any result produced with it non-commercial.
2. Pass `--sin-internet --sin-actualizar --sin-preguntas` (or the equivalent configuration)
   on every run, and never set `enviar_resultados`. A run on private music must not reach
   the upload endpoint; a synthetic run still needs the egress blocked at the firewall
   before it is treated as offline.
3. Pre-provision both models by hand and record their SHA-256 in the local readiness
   record. The Bass model has no upstream pin, so our own hash is the only integrity check.
4. Before any decision beyond a private benchmark, confirm the Beat This and `kuielab_b_bass`
   weight licences from their primary repositories. Until then, treat both as unverified.
5. Nothing here changes IG-001 or IG-006, authorizes installing the upstream environment
   (EXT-02), or authorizes using private recordings.
