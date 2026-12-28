"""Score luwak on the question set.  python -m luwak.evaluate eval/questions.yaml [--answers]

Search is scored by itself first: a wrong answer is usually a search miss. With --answers it also
asks the model, checks the cited file, and prints each answer for a person to mark right or wrong.
"""
from __future__ import annotations

import argparse
import re

import yaml

from .brain import NOT_FOUND, Brain
from .config import from_env


def found(hits, wanted: list[str], k: int) -> bool:
    return any(f"{h.passage.source}/{h.passage.path}" in wanted for h in hits[:k])


def score_search(brain: Brain, tier: str, qs: list[dict], mode: str) -> tuple[int, int, float, list[str]]:
    top1 = top5 = 0
    rr, missed = 0.0, []
    for q in qs:
        hits = brain.stores[tier].search(q["q"], k=8, mode=mode)
        top1 += found(hits, q["files"], 1)
        if found(hits, q["files"], 5):
            top5 += 1
        else:
            missed.append(q["id"])
        rr += next((1 / i for i, h in enumerate(hits, 1) if f"{h.passage.source}/{h.passage.path}" in q["files"]), 0)
    return top1, top5, rr / max(len(qs), 1), missed


def main():
    a = argparse.ArgumentParser()
    a.add_argument("questions")
    a.add_argument("--answers", action="store_true")
    a.add_argument("--no-index", action="store_true")
    args = a.parse_args()
    data = yaml.safe_load(open(args.questions, encoding="utf-8"))
    tier, qs = data["tier"], data["questions"]
    brain = Brain(from_env())
    brain.web = None        # the score is about the notes
    if not args.no_index:
        print(brain.reindex())
    print(brain.stores[tier].counts())
    real = [q for q in qs if q.get("files")]
    modes = ("keyword", "meaning", "hybrid") if brain.stores[tier].counts()["with_meaning"] else ("keyword",)
    if len(modes) == 1:
        print("search by meaning is off, so only words are scored")
    if not data.get("approved"):
        print("these questions are a draft the owner hasn't approved")
    for mode in modes:
        t1, t5, mrr, missed = score_search(brain, tier, real, mode)
        print(f"{mode:8} right file first {t1}/{len(real)} · in top 5 {t5}/{len(real)} · MRR {mrr:.2f} · missed {missed}")
    if args.answers:
        cited = refused = 0
        for q in qs:
            ans = brain.ask(q["q"], tier)
            files = re.findall(r"^\[\d+\] `([^`]+)`", ans, re.M)
            if q.get("files"):
                ok = any(f in q["files"] for f in files)
                cited += ok
            else:
                ok = ans.startswith(NOT_FOUND)
                refused += ok
            print(f"\n--- {q['id']} {'ok' if ok else 'CHECK'}\nQ: {q['q']}\nExpected: {q.get('expect', '(not in the notes)')}\n{ans}")
        print(f"\nright file cited {cited}/{len(real)} · refused when it should {refused}/{len(qs) - len(real)}")
        print("Now read the answers: only a person can mark them correct.")


if __name__ == "__main__":
    main()
