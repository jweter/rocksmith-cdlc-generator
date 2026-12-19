# HT-Demucs ONNX model: licensing record (#796 slice 14)

Written 2026-12-19, before the model is ever executed. It records what is and is not known
about the right to use the owner-approved Bass separator model. It is not legal advice and
it does not authorize anything by itself: running the separator still needs the owner's
explicit run request and the `--confirm-model-rights` flag.

## The artifact

| Item | Value |
|---|---|
| File | `htdemucs_fp16weights.onnx` (4 stems: drums, bass, other, vocals) |
| Size | 165,612,636 bytes |
| SHA-256 | `d05c269d0178d2a72ad484b10b11dd370193fc923201c3b27a99f848745db70a` (matches the Hugging Face LFS listing) |
| Source | `StemSplitio/htdemucs-onnx` on Hugging Face, a third-party ONNX export of Meta's HT-Demucs |
| Approved | Owner, in chat on 2026-12-18, after seeing the filename, source and size |

## What the sources say

| Claim | Where it comes from | Standing |
|---|---|---|
| The ONNX files are MIT-licensed, matching the original HT-Demucs | The publisher's model card and models page | The publisher's own statement; **not independently verified** |
| The Demucs **code** is MIT | The Demucs repository (relicensed to MIT in 2020, per mirrored README text) | Covers code, not necessarily trained weights |
| The Demucs **weights** may not be covered by that MIT grant, and were described by the maintainer as "for research purpose" because of MUSDB dataset terms | A user's account of maintainer comments on the Meta `adefossez/HTDemucs` Hugging Face discussion; a separate third-party review also found no explicit grant for the weights | **Contested and unconfirmed**; the maintainer's current position was not found |

Searches on 2026-12-19 found no primary statement settling the weights' licence. The MIT
label on a re-export cannot grant more than the original weights' terms allow.

## Decision recorded

1. **Allowed now (with the owner's run request):** private, local, non-commercial
   benchmarking of the Bass separator on the project's own synthetic known-truth audio and
   on the owner's own legally held recordings, on the owner's machine.
2. **Not allowed until the licence is settled from a primary source:** redistributing the
   weights, bundling them in a release or installer, running them as a service for others,
   or making any shipped product depend on them.
3. The model stays outside the repository and outside the game directory. The repository
   keeps only the hash, this record and the admission gates (pinned SHA-256, manifest,
   rights confirmation, CPU only, offline).
4. The product claim never depends on this model: the separator is an optional front end,
   and a stem is accepted only if the stem grader passes it (SI-SDR, rest leakage,
   non-bass interference) on known-truth audio.

## To close this slice fully

Ask or read the primary source for the pretrained HT-Demucs weights (the `facebookresearch/demucs`
repository and the `adefossez/HTDemucs` page) and record the answer here with its date. If
the weights turn out to be research-only, keep use (1). None of the other reviewed candidates
in `bass-separator-model-card-comparison.md` has a verified permissive weight licence either (the
fine-tuned and six-stem Demucs exports share the same question; the two MLX models are unknown
or not Bass models), so a shippable feature would need a new search for a Bass model whose
weights carry an explicit permissive licence.
