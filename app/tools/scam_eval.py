"""Scam text evaluation (Phase 7, tuning the scam rules).

Reads tests/eval/scam_text_eval.json (fictional sentences labelled "scam" or "harmless", split into "dev" and "test"),
loads the scam patterns from MongoDB (read-only, one find), runs the REAL rule engine (app/services/scam_rules.py) on every
sentence and prints:
  * the MISSES (scam sentences that were not flagged) and the FALSE ALARMS (harmless sentences that were flagged);
  * for dev and test separately: scams caught, harmless left alone, precision and recall.

A sentence counts as FLAGGED when the engine says possible_scam or likely_scam. Definitions (per split):
  scams caught   = scam sentences that were flagged            (true positives, TP)
  missed         = scam sentences that were not flagged        (false negatives, FN)
  false alarms   = harmless sentences that were flagged        (false positives, FP)
  harmless left alone = harmless sentences not flagged         (true negatives, TN)
  recall    = TP / (TP + FN)       how many of the scams were found
  precision = TP / (TP + FP)       how many of the flagged sentences really were scams

Use the DEV split to tune patterns and rules. The TEST split is only for checking afterwards: do not tune on it.

Run from the repository root:
    .venv\\Scripts\\python.exe -m app.tools.scam_eval
    .venv\\Scripts\\python.exe -m app.tools.scam_eval --quiet          (only the numbers)

It never writes anything: not to MongoDB, not to a file.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from app.config import REPO_ROOT
from app.services.scam_rules import analyze_scam_content

DEFAULT_FILE = REPO_ROOT / "tests" / "eval" / "scam_text_eval.json"
LABELS = ("scam", "harmless")
SPLITS = ("dev", "test")
FLAGGED = ("possible_scam", "likely_scam")


@dataclass
class Result:
    item: Mapping[str, Any]
    label: str                                   # what the engine said
    matches: list[str] = field(default_factory=list)

    @property
    def flagged(self) -> bool:
        return self.label in FLAGGED


def load_items(path: Path) -> list[dict[str, Any]]:
    """The sentences of the evaluation file, checked for mistakes (unknown labels or splits, empty text, duplicate ids)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    items = data["items"]
    seen: set[str] = set()
    for item in items:
        if item["label"] not in LABELS or item["split"] not in SPLITS:
            raise ValueError(f"{item.get('id')}: unknown label or split")
        if not isinstance(item["text"], str) or not item["text"].strip() or item["id"] in seen:
            raise ValueError(f"{item.get('id')}: empty text or duplicate id")
        seen.add(item["id"])
    return items


def evaluate(items: Iterable[Mapping[str, Any]], patterns: list[Mapping[str, Any]]) -> list[Result]:
    """Run the real scam rule engine on every sentence."""
    results = []
    for item in items:
        analysis = analyze_scam_content(item["text"], patterns)
        results.append(Result(item, analysis["label"], [m["matched_text"] for m in analysis["matched_patterns"]]))
    return results


def load_extra_patterns(path: Path) -> list[dict[str, Any]]:
    """The extra pattern documents of db/seed/03_extra_patterns.js, read from the file WITHOUT running it or touching MongoDB.

    The list is strict JSON between the markers /* BEGIN_PATTERNS */ and /* END_PATTERNS */. Each entry gets the same fixed _id
    the script would give it (prefix a5), so tools see exactly the documents the script would insert.
    """
    from bson import ObjectId

    source = Path(path).read_text(encoding="utf-8")
    block = source.split("/* BEGIN_PATTERNS */")[1].split("/* END_PATTERNS */")[0]
    entries = json.loads(block[block.index("["): block.rindex("]") + 1])
    return [{"_id": ObjectId("a5" + format(e["n"], "x").rjust(22, "0")), "name": e["name"], "category": e["category"],
             "keywords": e["keywords"], "severity": e["severity"], "language": e["language"]} for e in entries]


def metrics(results: Iterable[Result], split: str | None = None) -> dict[str, Any]:
    """Counts, precision and recall for one split (or all). precision / recall are None when undefined (no denominator)."""
    chosen = [r for r in results if split is None or r.item["split"] == split]
    tp = sum(1 for r in chosen if r.item["label"] == "scam" and r.flagged)
    fn = sum(1 for r in chosen if r.item["label"] == "scam" and not r.flagged)
    fp = sum(1 for r in chosen if r.item["label"] == "harmless" and r.flagged)
    tn = sum(1 for r in chosen if r.item["label"] == "harmless" and not r.flagged)
    return {
        "scams": tp + fn, "caught": tp, "missed": fn,
        "harmless": fp + tn, "left_alone": tn, "false_alarms": fp,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
    }


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:5.1f}%"


def print_report(results: list[Result], patterns: list[Mapping[str, Any]], quiet: bool = False, splits: tuple[str, ...] = SPLITS) -> None:
    results = [r for r in results if r.item["split"] in splits]   # a split that is not shown is not listed or counted
    misses = [r for r in results if r.item["label"] == "scam" and not r.flagged]
    false_alarms = [r for r in results if r.item["label"] == "harmless" and r.flagged]
    print(f"patterns used: {len(patterns)} | keywords: {sum(len(p['keywords']) for p in patterns)} | sentences: {len(results)} "
          f"({sum(r.item['label'] == 'scam' for r in results)} scam, {sum(r.item['label'] == 'harmless' for r in results)} harmless)")
    print("flagged = possible_scam or likely_scam\n")

    if not quiet:
        print(f"=== MISSES: scam sentences NOT caught ({len(misses)}) ===")
        for r in misses:
            print(f"[{r.item['id']} {r.item['split']:4}] {r.item['text']}\n         note: {r.item['note']} | engine said: {r.label}")
        print(f"\n=== FALSE ALARMS: harmless sentences flagged ({len(false_alarms)}) ===")
        for r in false_alarms:
            print(f"[{r.item['id']} {r.item['split']:4}] {r.item['text']}\n         note: {r.item['note']} | engine said: {r.label} | matched: {', '.join(r.matches)}")
        print()

    print("=== SCORES ===")
    print(f"{'split':<8}{'scams caught':>16}{'harmless left alone':>22}{'false alarms':>14}{'precision':>11}{'recall':>9}")
    rows = [(s, s) for s in SPLITS if s in splits] + ([("all", None)] if len(splits) > 1 else [])
    for name, split in rows:
        m = metrics(results, split)
        print(f"{name:<8}{m['caught']:>10} / {m['scams']:<4}{m['left_alone']:>14} / {m['harmless']:<4}{m['false_alarms']:>14}"
              f"{_percent(m['precision']):>11}{_percent(m['recall']):>9}")
    print("\nprecision = caught / (caught + false alarms); recall = caught / all scam sentences. The TEST split is for checking only: do not tune on it.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate the scam rule engine on a labelled sentence file (read-only).")
    parser.add_argument("--file", default=str(DEFAULT_FILE), help="the evaluation JSON file (default tests/eval/scam_text_eval.json)")
    parser.add_argument("--language", default=None, help="only use patterns written in this language, e.g. en (default: all)")
    parser.add_argument("--quiet", action="store_true", help="print only the numbers, not the lists of misses and false alarms")
    parser.add_argument("--split", choices=("dev", "test", "all"), default="all",
                        help="which sentences to list and count; use dev while tuning and test only once at the end (default: all)")
    parser.add_argument("--extra-patterns", default=None, metavar="FILE",
                        help="also use the patterns of this script (e.g. db/seed/03_extra_patterns.js), read from the file IN MEMORY; "
                             "nothing is inserted anywhere")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    items = load_items(Path(args.file))
    from app.services.scam_pattern_loader import load_scam_patterns  # imported here: the loader's tests need no database
    from app.utils.db import get_database

    patterns = load_scam_patterns(get_database(), language=args.language)   # read-only find
    if args.extra_patterns:
        existing = {p["name"] for p in patterns}
        extra = [p for p in load_extra_patterns(Path(args.extra_patterns)) if p["name"] not in existing
                 and (args.language is None or p["language"] == args.language)]
        patterns = patterns + extra                                          # in memory only
        print(f"(+ {len(extra)} extra patterns read from {args.extra_patterns} in memory; nothing was inserted)")
    if not patterns:
        print("No usable scam patterns were found in the scam_patterns collection, so nothing can be evaluated.")
        return 2
    print_report(evaluate(items, patterns), patterns, quiet=args.quiet, splits=SPLITS if args.split == "all" else (args.split,))
    return 0


if __name__ == "__main__":
    sys.exit(main())
