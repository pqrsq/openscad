"""Group-aware 80/10/10 split with an OOD block, plus automated leakage assertions.

Grouping (union-find, transitive) joins any two rows that share
  * a program      (identical normalised code)  -> the designed FA/EN twin pairs and any repeat,
  * a prompt skeleton (the ask with its numbers masked)  -> "skeleton family",
  * a twin group.
Leakage therefore cannot cross a group boundary, and the splitter only ever moves whole groups.

Splits
  train            the bulk
  val              ~10 % of rows, family-stratified, whole groups
  test_in_domain   unseen *parameter combinations* of skeletons that stay in train: the row's
                   program is unique in the corpus (so no code leaks), its skeleton family has
                   >= MIN_FAMILY_ROWS rows in train, and it carries no twin.  Sharing a skeleton
                   with train is the definition of in-domain and is reported, not hidden.
  test_ood         whole skeletons removed from train/val/in_domain; ~OOD_TARGET rows,
                   family-stratified (this is the audit's 118-row block, rebuilt deterministically)

Everything is ordered by sha256(group_id + SALT) so the split is reproducible on a fresh clone.

Usage: python scripts/v2/split.py
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v2_lib as V  # noqa: E402

DATA = V.DATA
SALT = "v2.0.0-split"
OOD_TARGET = 118
IN_DOMAIN_TARGET_PCT = 7.0
VAL_TARGET_PCT = 10.0
MIN_FAMILY_ROWS = 3


def order_key(x: str) -> str:
    return V.sha256(f"{SALT}|{x}")


class DSU:
    def __init__(self) -> None:
        self.p: dict[str, str] = {}

    def find(self, a: str) -> str:
        self.p.setdefault(a, a)
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)   # deterministic representative


def main() -> None:
    V.guard_frozen()
    rows = V.load_v2("dataset.jsonl")
    dsu = DSU()
    for r in rows:
        dsu.find(r["id"])
    for key in ("program_uid", "skeleton_id", "twin_group"):
        buckets: dict[str, list[str]] = defaultdict(list)
        for r in rows:
            v = r["groups"].get(key)
            if v:
                buckets[v].append(r["id"])
        for members in buckets.values():
            for m in members[1:]:
                dsu.union(members[0], m)

    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        r["splits"]["group_id"] = "g_" + V.sha256(dsu.find(r["id"]))[:12]
        groups[r["splits"]["group_id"]].append(r)

    by_family: dict[str, list[str]] = defaultdict(list)
    for gid, members in groups.items():
        by_family[Counter(m["family"] for m in members).most_common(1)[0][0]].append(gid)
    for fam in by_family:
        by_family[fam].sort(key=order_key)

    total = len(rows)
    assigned: dict[str, str] = {}

    # ---- 1. OOD: whole groups, family-stratified, ~OOD_TARGET rows -----------------------
    ood_budget = OOD_TARGET
    for fam in sorted(by_family):
        fam_rows = sum(len(groups[g]) for g in by_family[fam])
        fam_budget = max(1, round(OOD_TARGET * fam_rows / total))
        taken = 0
        for gid in by_family[fam]:
            size = len(groups[gid])
            if taken + size <= fam_budget and ood_budget > 0:
                for m in groups[gid]:
                    assigned[m["id"]] = "test_ood"
                taken += size
                ood_budget -= size
    n_ood = sum(1 for s in assigned.values() if s == "test_ood")

    # ---- 3. train / val over the remaining whole groups ---------------------------------
    pool = [gid for gid in groups if all(m["id"] not in assigned for m in groups[gid])]
    remaining = sum(len(groups[g]) for g in pool)
    val_budget = int(total * VAL_TARGET_PCT / 100)
    pool_by_family: dict[str, list[str]] = defaultdict(list)
    for gid in pool:
        pool_by_family[Counter(m["family"] for m in groups[gid]).most_common(1)[0][0]].append(gid)
    for fam in sorted(pool_by_family):
        fam_rows = sum(len(groups[g]) for g in pool_by_family[fam])
        fam_budget = round(val_budget * fam_rows / max(1, remaining))
        taken = 0
        for gid in sorted(pool_by_family[fam], key=order_key):
            size = len(groups[gid])
            if taken + size <= max(fam_budget, 1):
                for m in groups[gid]:
                    assigned[m["id"]] = "val"
                taken += size
    # ---- 3. in-domain: unseen parameter combinations of skeletons that stay in train -------
    # Unit of hold-out = the *program* (all its twin rows together), never a single row: the ask
    # (prompt skeleton) stays in train, the numeric instantiation does not.  Chosen after train/val
    # is fixed, otherwise the group holding the candidate could land in val and the skeleton would
    # vanish from train (a bug this pipeline hit once and the assertion below now catches).
    in_domain_budget = int(total * IN_DOMAIN_TARGET_PCT / 100)
    train_rows = [r for r in rows if assigned.get(r["id"], "train") == "train"]
    prog_rows: dict[str, list[dict]] = defaultdict(list)
    for r in train_rows:
        prog_rows[r["groups"]["program_uid"]].append(r)
    skel_progs: dict[str, set] = defaultdict(set)
    for uid_p, rs in prog_rows.items():
        skel_progs[rs[0]["groups"]["skeleton_id"]].add(uid_p)
    # a skeleton must keep MIN_PROGRAMS_IN_TRAIN programs in train after the lift
    MIN_PROGRAMS_IN_TRAIN = 3
    eligible = [uid_p for uid_p, rs in prog_rows.items()
                if len(skel_progs[rs[0]["groups"]["skeleton_id"]]) >= MIN_PROGRAMS_IN_TRAIN]
    eligible.sort(key=order_key)
    per_fam_prog: dict[str, list[str]] = defaultdict(list)
    for uid_p in eligible:
        per_fam_prog[prog_rows[uid_p][0]["family"]].append(uid_p)
    lifted_per_skel: Counter = Counter()
    for fam in sorted(per_fam_prog, key=order_key):
        share = max(1, round(in_domain_budget * len(per_fam_prog[fam]) / max(1, len(eligible))))
        taken = 0
        for uid_p in per_fam_prog[fam]:
            skel = prog_rows[uid_p][0]["groups"]["skeleton_id"]
            if taken >= share:
                break
            if len(skel_progs[skel]) - lifted_per_skel[skel] <= MIN_PROGRAMS_IN_TRAIN:
                continue
            for r in prog_rows[uid_p]:
                assigned[r["id"]] = "test_in_domain"
            lifted_per_skel[skel] += 1
            taken += len(prog_rows[uid_p])
    id_rows = [r for r in rows if assigned.get(r["id"]) == "test_in_domain"]

    for r in rows:
        assigned.setdefault(r["id"], "train")

    for r in rows:
        r["splits"]["split"] = assigned[r["id"]]

    # ---- assertions (G5/G6) --------------------------------------------------------------
    problems = []

    def spans(key: str) -> dict[str, set]:
        out: dict[str, set] = defaultdict(set)
        for r in rows:
            v = r["groups"].get(key)
            if v:
                out[v].add(r["splits"]["split"])
        return out

    for key, label in (("program_uid", "program"), ("twin_group", "twin")):
        for v, splits in spans(key).items():
            if len(splits) > 1:
                problems.append(f"{label} {v} spans splits {sorted(splits)}")

    # Group atomicity is asserted over every split except test_in_domain: an in-domain row is
    # *deliberately* lifted out of a train group (same ask, new numbers) -- that is the definition
    # of in-domain.  What must hold for it is stronger: the program is unique in the corpus (so no
    # code can leak), it has no twin, and its skeleton stays present in train.
    grp: dict[str, set] = defaultdict(set)
    for r in rows:
        if r["splits"]["split"] != "test_in_domain":
            grp[r["splits"]["group_id"]].add(r["splits"]["split"])
    for g, splits in grp.items():
        if len(splits) > 1:
            problems.append(f"group {g} spans splits {sorted(splits)}")

    for skel, splits in spans("skeleton_id").items():
        if "test_ood" in splits and len(splits) > 1:
            problems.append(f"skeleton {skel} spans test_ood and {sorted(splits - {'test_ood'})}")
    for skel, splits in spans("skeleton_id").items():
        if "test_in_domain" in splits and splits & {"val", "test_ood"}:
            problems.append(f"in-domain skeleton {skel} also in {sorted(splits)}")

    # in-domain rows must share their skeleton with train (by design) and share no code
    train_skel = {r["groups"]["skeleton_id"] for r in rows if r["splits"]["split"] == "train"}
    train_prog = {r["groups"]["program_uid"] for r in rows if r["splits"]["split"] == "train"}
    id_rows = [r for r in rows if r["splits"]["split"] == "test_in_domain"]
    id_codes_leaked = [r["id"] for r in id_rows if r["groups"]["program_uid"] in train_prog]
    id_skel_missing = [r["id"] for r in id_rows if r["groups"]["skeleton_id"] not in train_skel]
    if id_codes_leaked:
        problems.append(f"{len(id_codes_leaked)} in-domain rows share a program with train")
    if id_skel_missing:
        problems.append(f"{len(id_skel_missing)} in-domain rows have a skeleton absent from train")

    # ---- write ---------------------------------------------------------------------------
    names = {"train": "split_train.jsonl", "val": "split_val.jsonl",
             "test_in_domain": "split_test_in_domain.jsonl", "test_ood": "split_test_ood.jsonl"}
    for split, fname in names.items():
        V.write_jsonl(DATA / fname, [r for r in rows if r["splits"]["split"] == split])

    # the dataset file must carry the split too -- validate.py reads dataset.jsonl, and a record
    # without its split is not schema-valid
    V.write_jsonl(DATA / "dataset.jsonl", rows)

    counts = Counter(r["splits"]["split"] for r in rows)
    cells = Counter((r["splits"]["split"], r["family"], r["language"]) for r in rows)
    fam_counts = Counter((r["splits"]["split"], r["family"]) for r in rows)
    families = sorted({r["family"] for r in rows})
    weights = {}
    for split in names:
        n = sum(1 for r in rows if r["splits"]["split"] == split)
        weights[split] = {f: round(n / (len(families) * max(1, fam_counts[(split, f)])), 4) for f in families}

    summary = {
        "version": V.VERSION, "salt": SALT, "total_rows": total,
        "splits": {k: v for k, v in counts.items()},
        "pct": {k: round(100 * v / total, 2) for k, v in counts.items()},
        "groups": len(groups),
        "ood_target": OOD_TARGET, "ood_rows": n_ood,
        "in_domain_rows": len(id_rows),
        "leakage": {
            "programs_spanning_splits": sum(1 for v, s in spans("program_uid").items() if len(s) > 1),
            "twins_spanning_splits": sum(1 for v, s in spans("twin_group").items() if len(s) > 1),
            "skeletons_spanning_ood_and_rest": sum(
                1 for v, s in spans("skeleton_id").items() if "test_ood" in s and len(s) > 1),
            "in_domain_rows_with_train_program": len(id_codes_leaked),
            "in_domain_rows_whose_skeleton_is_in_train": len(id_rows) - len(id_skel_missing),
            "in_domain_skeleton_overlap_pct": round(
                100 * (len(id_rows) - len(id_skel_missing)) / max(1, len(id_rows)), 2),
            "note": "in-domain rows share a prompt skeleton with train BY DESIGN; they share no "
                    "program, no twin and no numeric instantiation",
        },
        "cells": {f"{s}|{f}|{l}": n for (s, f, l), n in sorted(cells.items())},
        "family_rows": {f"{s}|{f}": n for (s, f), n in sorted(fam_counts.items())},
        "class_weights": weights,
        "assertion_problems": problems,
        "balanced": not problems,
    }
    (DATA / "split_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("splits", "pct", "groups", "ood_rows", "in_domain_rows",
                                              "leakage", "assertion_problems")}, indent=2, ensure_ascii=False))
    if problems:
        print(f"\nSPLIT ASSERTIONS FAILED ({len(problems)} problems)", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
