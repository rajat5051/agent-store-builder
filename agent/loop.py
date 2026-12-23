"""Two agents build a store: the Coder (model) writes it, the Verifier (code) decides."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from .gate import audit, check
from .llm import LLM, LimitReached, LLMError

SAMPLE = Path(__file__).resolve().parent.parent / "store.sample.json"

MAX_BRIEF = 1_000

CODER = """You are the Coder agent. You design an online store from a brief by writing one JSON object.
A separate Verifier tests your work; you cannot approve it yourself.

Return only JSON with exactly these keys:
{
 "name": "up to 24 characters", "tagline": "up to 60", "description": "up to 200",
 "freeShippingOver": 999,
 "theme": {"accent": "#rrggbb", "accentDark": "#rrggbb"},
 "hero": {"eyebrow": "up to 50", "titleLines": ["up to 24", "up to 24"], "text": "up to 220"},
 "highlights": ["3 short lines, up to 50 each"],
 "collection": {"title": "up to 60", "text": "up to 220"},
 "story": {"title": "up to 60", "text": "up to 400", "values": ["3 lines, up to 90 each"],
           "facts": [{"label": "up to 30", "value": "up to 12"}]},
 "products": [{"id": "lowercase-slug", "name": "up to 40", "category": "up to 24", "price": 499, "compareAt": null,
   "badge": "up to 16", "stock": 25, "lowStock": 5, "sizes": ["250 g"],
   "colors": [{"name": "Amber", "hex": "#c98a2b"}], "description": "up to 240", "svg": "<svg ...>"}]
}
Rules:
- 8 products in 2 to 5 categories. Prices are whole Indian rupees, at least 100. compareAt is null or higher than price.
- Exactly 4 facts. stock 5 to 500, lowStock 1 to 10. sizes are the options a buyer picks (weights, volumes, sizes).
- The page background is warm cream (#f5eee2). accent needs 3:1 contrast against it, accentDark needs 4.5:1.
- svg: a simple flat drawing of that product with xmlns="http://www.w3.org/2000/svg" and viewBox="0 0 600 750".
  Begin with a full-size background rect in a soft colour, then 4 to 12 shapes. Use only g, path, rect, circle,
  ellipse, line, polyline, polygon.
- colors: give 2 to 4 when buyers would choose a colour (clothes, mugs, bags), otherwise 1. The product's main shape
  in the svg must use exactly the first colour's hex, because code repaints it to draw the other colours.
- No text, style, class, id, gradients or links. Use single quotes inside the svg.
- Plain text only: no HTML, no double quotes inside text.
- Never invent awards, certifications, reviews, customer numbers or health claims. Do not copy a real brand.
"""
REVIEWER = (
    "You are the Verifier's reviewer. For each failed check, tell the Coder in one short line how to fix it. "
    "The verdict is already decided by code and you cannot change it."
)


def parse_store(reply: str) -> object:
    match = re.search(r"\{.*\}", reply, re.S)
    try:
        store = json.loads(match.group(0)) if match else None
    except json.JSONDecodeError:
        return None
    if isinstance(store, dict):
        digest = hashlib.sha256(json.dumps(store, sort_keys=True).encode()).hexdigest()[:6]
        slug = re.sub(r"[^a-z0-9]+", "-", str(store.get("name", "")).lower()).strip("-")[:30] or "store"
        store["id"] = f"{slug}-{digest}"  # set by code: names the store's own database file
    return store


def _signature(gaps: list[dict]) -> str:
    return json.dumps(sorted((gap["check"], gap["issue"]) for gap in gaps))


def run(brief: str, llm: LLM, out_dir: Path | str, say=print, audit=audit) -> dict:
    """Return the report. An approved store is saved as out_dir/store.json.

    The loop always ends: it stops on approval, the round limit, the token or time limit, a model error,
    a repeated draft, or the same gaps three rounds in a row.
    """
    brief = " ".join(brief.split())[:MAX_BRIEF]
    if not brief:
        raise ValueError("the brief is empty")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    limits = llm.settings
    llm.say = say
    report: dict = {"brief": brief, "model": limits.model, "verdict": "blocked", "conversation": [], "rounds": [],
                    "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}

    def save() -> None:
        report["tokens"] = {"input": llm.tokens_in, "output": llm.tokens_out}
        report["cost_estimate"] = round((llm.tokens_in * limits.price_in_per_million
                                         + llm.tokens_out * limits.price_out_per_million) / 1_000_000, 6)
        (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    def note(sender: str, message: str) -> None:
        report["conversation"].append({"from": sender, "message": message})
        say(f"{sender}: {message}")

    say(f"Limits: {limits.max_rounds} rounds, {limits.max_total_tokens:,} tokens, {limits.max_minutes:g} minutes. "
        "Press Ctrl+C to stop.")
    previous, gaps, advice = "", [], ""
    seen: set[str] = set()
    history: list[str] = []
    try:
        for number in range(1, limits.max_rounds + 1):
            prompt = f"Brief:\n{brief}"
            if previous:
                prompt += (f"\n\nYour previous answer:\n{previous}\n\nThe Verifier blocked it:\n{json.dumps(gaps[:30])}"
                           f"\n\nReviewer's advice:\n{advice}\n\nReturn the full corrected JSON.")
            say(f"\nRound {number} of {limits.max_rounds}: the Coder is writing the store "
                f"({llm.tokens:,} of {limits.max_total_tokens:,} tokens used)...")
            previous = llm.chat(CODER, prompt)
            store = parse_store(previous)
            draft = json.dumps(store, sort_keys=True) if store else previous
            if draft in seen:
                raise LLMError("the Coder returned a draft that was already blocked, so more rounds would not help")
            seen.add(draft)
            gaps = check(store)
            if llm.cut_off:
                gaps = [{"check": "length", "severity": "blocker",
                         "issue": "The answer was cut off. Use shorter text and simpler drawings."}]
            candidate = out / f"round-{number}.json"
            candidate.write_text(json.dumps(store, ensure_ascii=False, indent=2) + "\n" if store else previous, encoding="utf-8")
            title = store.get("name", "?") if isinstance(store, dict) else "an unreadable answer"
            note("Coder", f"Here is {title}. Please check it.")
            if not gaps:
                note("Verifier", "Content passed. Building the shop and placing test orders (up to a minute)...")
                passed, details = audit(candidate)
                say(details)
                if not passed and not audit(SAMPLE)[0]:
                    # The known-good sample fails too, so the draft is not the problem.
                    report["stopped"] = f"the Verifier cannot run on this computer: {details[-1500:]}"
                    say("Stopped: the known-good sample store fails the same test, so the problem is not the AI's work.")
                    break
                if not passed:
                    gaps = [{"check": "live-audit", "severity": "blocker", "issue": details[-1500:]}]
            report["rounds"].append({"round": number, "gaps": gaps, "tokens_so_far": llm.tokens})
            save()
            if not gaps:
                final = out / "store.json"
                final.write_bytes(candidate.read_bytes())
                report["verdict"] = "approved"
                report["certificate"] = {"signed_by": "Verifier (code)", "sha256": hashlib.sha256(final.read_bytes()).hexdigest()}
                note("Verifier", f"APPROVED in round {number}.")
                break
            note("Verifier", f"BLOCKED. {len(gaps)} gap(s) to fix.")
            for gap in gaps[:10]:
                say(f"   [{gap['severity']}] {gap['check']}: {gap['issue']}")
            history.append(_signature(gaps))
            if len(history) >= 3 and len(set(history[-3:])) == 1:
                raise LLMError("the same gaps came back three rounds in a row, so more rounds would not help")
            if number == limits.max_rounds:
                report["stopped"] = f"round limit reached ({limits.max_rounds})"
                break
            try:
                advice = llm.chat(REVIEWER, json.dumps(gaps[:30]), max_output=4_000)
                note("Reviewer", advice)
            except LimitReached:
                raise
            except LLMError as error:  # advice is optional; the gaps alone are enough to continue
                advice = "(none)"
                say(f"Reviewer unavailable, continuing without advice: {error}")
    except LLMError as error:
        report["stopped"] = str(error)
        say(f"Stopped: {error}")
    except KeyboardInterrupt:
        report["stopped"] = "cancelled with Ctrl+C"
        say("Stopped: cancelled.")
    finally:
        save()
    return report
