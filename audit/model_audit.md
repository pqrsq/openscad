# audit/model_audit.md — what the surviving files say about the model

*Scope: task 1/3, read-only. Every quotation below is verbatim from the repo; every
number is traceable to `audit/fact_check.json`.*

## 1. The base-model contradiction is real, and it cannot be closed here

Two artefacts disagree, and both are first-party:

| source | claim |
|---|---|
| `versions/last-versions/V.1.4.0/README.md:7` | «مدل: `v.1.4` (Qwen2.5-Coder + LoRA، Unsloth، GGUF q8_0)» |
| `versions/last-versions/V.1.4.0/last-modelfile/Modelfile:1` | `FROM Qwen2.5-7B-Instruct.Q8_0.gguf` |
| `notes/test-from-drive-in-colab.txt:15` | `model_path="/content/drive/MyDrive/OpenSCAD_Models/Qwen2.5-7B-Instruct.Q8_0.gguf"` |

**VERIFIED**: all three strings exist as quoted. **INFERRED**: the *runtime* artefact is a
Qwen2.5-7B-**Instruct** q8_0 GGUF — it is named in the Modelfile and again in the Colab
inference script, which is two independent first-party artefacts. The README's "Coder + LoRA"
describes the *training* lineage, and both could be true only if the LoRA were merged into a
Coder checkpoint and then exported under an Instruct filename — nothing in the repo shows that.

What would settle it does **not** exist in the repo: no adapter weights, no training config, no
trainer log, no merge script, no `.gguf`, no `ollama show` transcript. The README's own audit
table asserts "LoRA درست merge شده" (LoRA correctly merged) as a *checked* item, but the check
itself is not preserved.

**Verdict: UNKNOWN — DOCUMENTED both ways.** Do not claim "Qwen2.5-Coder-7B + LoRA" in any
public description until the adapter or a training log is produced (decision menu (d)).

## 2. The runtime-configuration lesson (the valuable part)

The saved Modelfile is the broken configuration, and it is the only one that survived:

```
PARAMETER temperature 1.5        # sampling from a distribution the model never trained on
PARAMETER min_p 0.1
SYSTEM """You are Qwen, created by Alibaba Cloud…"""   # a system turn the dataset never contains
TEMPLATE """…multi-turn tool template…"""              # full tool-call machinery
```

Note the nuance: that SYSTEM line is the model card's own recommended prompt
(`Qwen/Qwen2.5-7B-Instruct`, **Apache-2.0**, verified on Hugging Face 2026-12-12) and is what
Unsloth writes by default. It is not a mistake in isolation — it is a mistake *relative to this
dataset*, which never contains a system turn.

Three facts make this a *measured* failure rather than folklore:

1. The dataset contains **no system message at all** — 3,465/3,465 records are exactly
   `[user, assistant]` (`fact_check` 0.4). The served model therefore sees a prompt shape that
   never appeared in training.
2. The Modelfile template is multi-turn with tool-call scaffolding; the corpus is strictly
   single-turn. `V.1.4.0/README.md` says as much and prescribes `temperature 0` plus a
   single-turn stripped template, saved as `Modelfile.chat`.
3. **`Modelfile.chat` does not exist anywhere in the repository** (`fact_check` 0.8). The
   documented fix is unreproducible; the broken file is what a reader would deploy today.

The durable lesson — *check runtime parameters before re-auditing data* — is correctly written
down in `README.md` and `README2.md`. It just needs to ship with the fixed artefact, not only
with prose.

## 3. What is not reproducible from surviving files

| missing | consequence |
|---|---|
| base model + LoRA adapter + merge script | the model cannot be rebuilt or verified; §1 stays open |
| GGUF export recipe (quantisation, imatrix, chat template) | serving cannot be reproduced bit-for-bit |
| `Modelfile.chat` (the fixed single-turn file) | the documented fix cannot be applied as-is |
| shuffle script / `SHUFFLE_CHECK.md` (README cites seed 42) | the 3,465-row order cannot be regenerated (`fact_check` X.1) |
| cure scripts (`/home/user/cure/cure.py`, `verify.py`, `changelog.json`) | the cure is re-verifiable from data (`audit/cure_verification.json`) but not re-runnable |
| data-generation pipeline for gears/nuts/pulleys | only `v.1.1.0/python/expand_screws.py` survives (screw family) |
| training hyper-parameters, epochs, loss logs | "training settings healthy" is unverifiable |
| evaluation environment (Ollama, Windows OpenSCAD path) | the 14-case eval cannot be re-run here (see `eval_gaps.md`) |

## 4. One thing that *is* reproducible, and it is good news

The dataset's BOSL2 API is still valid against the **pinned 2026-12 BOSL2** (`BOSL_VERSION
2,0,791`): `screw()`, `nut()` and `spur_gear()` calls from the corpus compile unmodified, and
`spur_gear()` still accepts the legacy `mod=`/`teeth=` arguments through its
`GEAR_API_COMPAT` shim. There is **no API-drift failure** in the corpus (0 `UNKNOWN_BOSL2_ARG`
after the signature parser was corrected — `audit/records/*.jsonl`). If the model were retrained
today against the pinned BOSL2, its supervision would still be syntactically current.

The dataset also *depends* on nothing else except the missing `pulley-generator.scad`
(313 rows, 9.0 %), which is a hard reproducibility failure rather than a model problem.
