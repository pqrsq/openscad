# audit/positioning.md — where this project sits, with links checked on 2026-12-12

*One page. Every link was opened or queried today; the GitHub metadata below comes from
`https://api.github.com/repos/<owner>/<repo>`. Where a claim is the authors' own reported number,
it is marked as such and not re-used as evidence about this project.*

## 1. The neighbours

| work | what it is | verified link | how it differs from us |
|---|---|---|---|
| **Query2CAD** (2024) | LLM writes FreeCAD macros; BLIP2 render feedback, human-in-the-loop; 53.6 % first-attempt success, +23.1 pts from self-refinement (authors' numbers) | arXiv [2406.00144](https://arxiv.org/abs/2406.00144); repo [akshay140601/Query2CAD](https://github.com/akshay140601/Query2CAD) — 55★, **no licence file**, last push 2024-06-05 | FreeCAD/macros, English only, single-part, no bilingual twin structure; no geometric validity metric beyond success rate |
| **CAD-Coder** (2025) | VLM (image → CadQuery) fine-tuned on GenCAD-Code, ~163k image/code pairs; reports 100 % valid syntax | arXiv [2505.14646](https://arxiv.org/abs/2505.14646) (link confirmed in the repo README); repo [anniedoris/CAD-Coder](https://github.com/anniedoris/CAD-Coder) — 221★, Apache-2.0, pushed 2025-07-17 | CadQuery, image-conditioned, no Persian, no standard-parts semantics (a "nut" is geometry, not an ISO spec) |
| **CADCodeVerify** (2024/25) | VLM asks and answers validation questions about a render, then repairs; introduces CADPrompt (200 prompts); +7.30 % point-cloud distance, +5.0 % success (authors' numbers) | arXiv [2410.05340](https://arxiv.org/abs/2410.05340) — **no public repo found** under that name via GitHub search on 2026-12-12 | verification by a *VLM judging a picture*; we argue for executable checks (compile → mesh → measure) |
| **MUSE** (2026) | Text-to-CAD benchmark for **multi-component B-Rep assemblies**; 106 design instances; structure & interface evaluation (SIE) from assembly graphs + B-Rep; strongest model 57.55 % joint success (authors' numbers) | arXiv [2605.28579](https://arxiv.org/abs/2605.28579); repo [dong7313/muse](https://github.com/dong7313/muse) — 10★, MIT, pushed 2026-10-11; project page `dong7313.github.io/muse-benchmark` | MUSE owns assemblies and fit/interfaces; we own **bilingual (FA/EN) + BOSL2/OpenSCAD + ISO standard parts**. Complementary, not competing — our missing assembly layer is exactly MUSE's strength |
| **CADTestBench** (2026) | Test-based text-to-CAD evaluation: executable CADTests over CadQuery B-Reps, 5,937 tests, mutation-refined | arXiv [2605.07807](https://arxiv.org/abs/2605.07807) (verified via search result page, 2026-05-08) | same philosophy as our geometric gates; CadQuery-centric, English, no bilingual twins |
| **awesome-ai4cad** | curated list, "700+ papers" | [gudo7208/awesome-ai4cad](https://github.com/gudo7208/awesome-ai4cad) — 69★, MIT, pushed 2026-12-02 | context only |

## 2. The gap this project can actually own

Three claims survive contact with the list above:

1. **Bilingual supervision with a controlled twin structure.** 1,188 FA/EN twin groups sharing
   one program, 918 prompt skeletons, measured leakage (`audit/leakage_analysis.json`). No work
   in the table treats Persian as a first-class input, and none publishes a twin-leakage audit.
2. **BOSL2 as the target language, not CadQuery.** Everyone above generates CadQuery (Python);
   BOSL2/OpenSCAD is a different ecosystem (GPL-compatible, openscad-native, huge hobby/printed
   parts community). Being the only measured bilingual→BOSL2 dataset is a defensible niche.
3. **Standards-aware mechanical semantics + physical validation.** The corpus already carries
   ISO/DIN metadata in prompts (`spec="M8"`, `tolerance="6H"`, `thread="fine"`, `thickness="din"`).
   Turning that into machine-checkable claims — thread pitch, nut width, gear root diameter,
   screw/nut fit with print clearance — is where "mechanically correct" stops being an adjective.

What we should **not** claim: assembly-level correctness (MUSE owns it and we have 2 rows of
`Screw+Nut`), or state-of-the-art generation quality (we have no baseline run at all).

## 3. Honest position statement

> A bilingual Persian/English dataset of BOSL2-OpenSCAD mechanical parts, audited end-to-end
> (compile → mesh → geometry → standards), with a leakage-controlled split, aimed at
> *verifiable* standard-part generation rather than at benchmark-chasing.

That sentence is supportable today with `audit/`; anything stronger is not.

## 4. Citation hygiene note

`CURE_REPORT.md` and both READMEs contain **zero external citations**, and `evaluate.py` compares
against nothing. The project currently has no literature anchor at all — adding the five rows
above (with the licences noted) is the cheapest credibility upgrade available. Note that
Query2CAD has **no licence file**, so its *code* is not reusable; CAD-Coder (Apache-2.0), MUSE and
awesome-ai4cad (MIT) are.
