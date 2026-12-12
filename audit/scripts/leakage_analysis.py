"""audit/leakage_analysis.json -- recompute twins/skeletons, MEASURE split leakage,
and build a group-aware split that provably leaks nothing.

What is measured
  1. corpus structure: unique normalised codes, FA/EN twin groups, prompt skeletons
  2. the naive reference split (shuffle indices with seed 42, 80/10/10) and the
     cross-split leakage it produces:
        exact-code leakage   test row's normalised code also occurs in train
        twin leakage         test row's FA/EN twin sits in train
        skeleton leakage     test row's digit-masked prompt also occurs in train
        prompt leakage       identical prompt string in train
  3. a proposed group-aware split: twins are atomic, whole skeletons are held out
     for OOD, strata are (family, language); the same leakage metrics are
     re-measured on it.

Usage: python audit/scripts/leakage_analysis.py
"""

from __future__ import annotations

import json
import random
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lib_data as L  # noqa: E402

REPO = L.REPO
OUT = REPO / "audit/leakage_analysis.json"
SEED = 42


def structure(recs) -> dict:
    codes = {L.sha256(L.normalize_code(r.code)) for r in recs}
    by_code: dict[str, set] = defaultdict(set)
    for r in recs:
        by_code[L.sha256(L.normalize_code(r.code))].add(r.language)
    twins = [h for h, v in by_code.items() if v == {"FA", "EN"}]
    sk = Counter(L.skeleton_id(r.prompt) for r in recs)
    sk_groups = defaultdict(list)
    for r in recs:
        sk_groups[L.skeleton_id(r.prompt)].append(r.record_id)
    dup_code_groups = {h: n for h, n in Counter(L.sha256(L.normalize_code(r.code)) for r in recs).items() if n > 1}
    return {
        "rows": len(recs),
        "unique_normalized_codes": len(codes),
        "duplicate_code_groups": len(dup_code_groups),
        "rows_in_duplicate_code_groups": sum(dup_code_groups.values()),
        "twin_groups_FA_EN": len(twins),
        "rows_in_twin_groups": sum(1 for r in recs if len(by_code[L.sha256(L.normalize_code(r.code))]) == 2),
        "skeletons": len(sk),
        "largest_skeletons": [{"size": n, "example": sk_groups[k][0]} for k, n in sk.most_common(5)],
        "language": dict(Counter(r.language for r in recs)),
        "family": dict(Counter(r.family for r in recs).most_common()),
    }


def measure_split(recs, assign: dict[int, str], name: str) -> dict:
    """assign: index in recs -> 'train'|'val'|'test'."""
    train = [r for i, r in enumerate(recs) if assign[i] == "train"]
    test = [r for i, r in enumerate(recs) if assign[i] == "test"]
    val = [r for i, r in enumerate(recs) if assign[i] == "val"]
    tr_codes = {L.sha256(L.normalize_code(r.code)) for r in train}
    tr_prompts = {L.sha256(r.prompt) for r in train}
    tr_sk = {L.skeleton_id(r.prompt) for r in train}
    code_lang = defaultdict(set)
    for r in train:
        code_lang[L.sha256(L.normalize_code(r.code))].add(r.language)
    test_code_lang = defaultdict(set)
    for r in test:
        test_code_lang[L.sha256(L.normalize_code(r.code))].add(r.language)

    exact = sum(1 for r in test if L.sha256(L.normalize_code(r.code)) in tr_codes)
    prompt_dup = sum(1 for r in test if L.sha256(r.prompt) in tr_prompts)
    sk_leak = sum(1 for r in test if L.skeleton_id(r.prompt) in tr_sk)
    # a twin is "leaked" when the test row's own code is in train AND train holds the
    # other language for that code (i.e. the pair was split across the boundary)
    twin_leak = 0
    for r in test:
        h = L.sha256(L.normalize_code(r.code))
        other = "EN" if r.language == "FA" else "FA"
        if other in code_lang.get(h, set()):
            twin_leak += 1
    n = len(test) or 1
    return {
        "split": name,
        "sizes": {"train": len(train), "val": len(val), "test": len(test)},
        "leakage": {
            "exact_duplicate_code_in_train": exact,
            "exact_duplicate_code_in_train_pct": round(100 * exact / n, 2),
            "identical_prompt_in_train": prompt_dup,
            "identical_prompt_in_train_pct": round(100 * prompt_dup / n, 2),
            "same_skeleton_in_train": sk_leak,
            "same_skeleton_in_train_pct": round(100 * sk_leak / n, 2),
            "twin_partner_in_train": twin_leak,
            "twin_partner_in_train_pct": round(100 * twin_leak / n, 2),
        },
        "by_family_test": dict(Counter(r.family for r in test).most_common()),
        "by_language_test": dict(Counter(r.language for r in test)),
    }


def naive_split(recs) -> dict[int, str]:
    idx = list(range(len(recs)))
    rng = random.Random(SEED)
    rng.shuffle(idx)
    n = len(idx)
    a, b = int(0.8 * n), int(0.9 * n)
    return {i: ("train" if k < a else "val" if k < b else "test") for k, i in enumerate(idx)}


class DSU:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def group_aware_split(recs) -> dict:
    """Twins atomic + whole skeletons held out for OOD + (family, language) strata."""
    dsu = DSU(len(recs))
    first_code, first_sk = {}, {}
    for i, r in enumerate(recs):
        h = L.sha256(L.normalize_code(r.code))
        s = L.skeleton_id(r.prompt)
        if h in first_code:
            dsu.union(first_code[h], i)
        else:
            first_code[h] = i
        if s in first_sk:
            dsu.union(first_sk[s], i)
        else:
            first_sk[s] = i
    groups = defaultdict(list)
    for i in range(len(recs)):
        groups[dsu.find(i)].append(i)

    rng = random.Random(SEED)
    # OOD holdout: whole skeletons, stratified by family of their first member
    sk_members = defaultdict(list)
    for i, r in enumerate(recs):
        sk_members[L.skeleton_id(r.prompt)].append(i)
    sk_by_family = defaultdict(list)
    for s, members in sk_members.items():
        sk_by_family[Counter(recs[i].family for i in members).most_common(1)[0][0]].append(s)
    ood_rows = set()
    for fam, sks in sk_by_family.items():
        sks = sorted(sks)
        rng.shuffle(sks)
        for s in sks[: max(1, int(round(0.15 * len(sks))))]:
            ood_rows.update(sk_members[s])

    # group-level stratified assignment for the remaining rows
    gids = list(groups)
    rng.shuffle(gids)
    buckets = defaultdict(list)
    for g in gids:
        members = groups[g]
        fam = Counter(recs[i].family for i in members).most_common(1)[0][0]
        lang = Counter(recs[i].language for i in members).most_common(1)[0][0]
        buckets[(fam, lang)].append(g)
    assign = {}
    stats = {}
    for key, gs in buckets.items():
        # OOD rows keep their whole group out of train/val/test-of-the-ID-split
        n_rows = sum(len(groups[g]) for g in gs)
        target_test = 0.1 * n_rows
        target_val = 0.1 * n_rows
        acc_test = acc_val = 0
        for g in gs:
            members = groups[g]
            if all(i in ood_rows for i in members):
                for i in members:
                    assign[i] = "ood_test"
                continue
            if acc_test < target_test:
                for i in members:
                    assign[i] = "test"
                acc_test += len(members)
            elif acc_val < target_val:
                for i in members:
                    assign[i] = "val"
                acc_val += len(members)
            else:
                for i in members:
                    assign[i] = "train"
        stats[key] = {"rows": n_rows, "groups": len(gs)}
    for i in range(len(recs)):
        assign.setdefault(i, "train")
    return assign


def main() -> None:
    out: dict = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "command": "python audit/scripts/leakage_analysis.py",
        "seed": SEED,
        "definitions": {
            "code_hash": "sha256 of comment-stripped, whitespace-collapsed code (lib_data.normalize_code)",
            "twin": "an FA row and an EN row sharing one normalised code",
            "skeleton": "prompt with numeric tokens (Latin/Persian/Arabic-Indic, decimals included) masked to '#'",
            "naive_split": "indices shuffled with random.Random(42), 80/10/10 by index",
        },
        "sources": {},
    }
    for src in L.AUDITED_SOURCES:
        recs = L.load_source(src)
        out["sources"][src] = structure(recs)

    recs = L.load_source(L.MAIN)
    naive = naive_split(recs)
    out["naive_seed42_split"] = measure_split(recs, naive, "seed42 random 80/10/10")

    # the same naive split, but reported for a 90/10 train/test view
    idx = list(range(len(recs)))
    rng = random.Random(SEED)
    rng.shuffle(idx)
    cut = int(0.9 * len(idx))
    assign90 = {i: ("train" if k < cut else "test") for k, i in enumerate(idx)}
    out["naive_seed42_split_90_10"] = measure_split(recs, assign90, "seed42 random 90/10")

    ga = group_aware_split(recs)
    out["proposed_group_aware_split"] = measure_split(recs, ga, "group-aware (twins atomic, skeletons held out)")
    out["proposed_group_aware_split"]["n_groups"] = len({v for v in ga.values()})
    out["proposed_group_aware_split"]["notes"] = [
        "groups = union of exact-code clusters and skeleton clusters (transitive)",
        "OOD test = 15% of skeletons per family, held out whole",
        "remaining groups assigned to test/val/train per (family, language) stratum",
    ]
    # leakage in the OOD block is structural: measure unseen-skeleton rate
    train_sk = {L.skeleton_id(recs[i].prompt) for i in range(len(recs)) if ga[i] == "train"}
    ood_idx = [i for i in range(len(recs)) if ga[i] == "ood_test"]
    unseen = sum(1 for i in ood_idx if L.skeleton_id(recs[i].prompt) not in train_sk)
    out["proposed_group_aware_split"]["ood_test"] = {
        "rows": len(ood_idx),
        "rows_with_skeleton_unseen_in_train": unseen,
        "unseen_pct": round(100 * unseen / max(1, len(ood_idx)), 2),
        "by_family": dict(Counter(recs[i].family for i in ood_idx).most_common()),
        "by_language": dict(Counter(recs[i].language for i in ood_idx)),
    }
    OUT.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"-> {OUT.relative_to(REPO)}")
    for k in ("naive_seed42_split", "naive_seed42_split_90_10", "proposed_group_aware_split"):
        print(k, json.dumps(out[k]["leakage"]))
    print("ood", json.dumps(out["proposed_group_aware_split"]["ood_test"]))


if __name__ == "__main__":
    main()
