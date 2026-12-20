"""Check a small set of live OptiBot answers against known support articles."""

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
import sys

from dotenv import load_dotenv

from demo import ABSTENTION, ARTICLE_BASE, DEFAULT_MODEL


@dataclass(frozen=True)
class Case:
    name: str
    question: str
    article_id: str | None = None
    required_facts: tuple[tuple[str, str], ...] = ()
    supporting_article_ids: tuple[str, ...] = ()


CASES = (
    Case("youtube", "How do I add a YouTube video?", "360051014713", (
        ("Apps picker", r"\bapps\b"),
        ("YouTube app", r"\byoutube\b"),
        ("enter the video URL", r"\b(?:paste|enter|input|provide|add)\b.{0,80}\b(?:url|link)\b"),
        ("save the asset", r"\bsav(?:e|ing)\b"),
    )),
    Case("trash", "I deleted a file from Files/Assets. Where do I restore it, and how long do I have?", "58353855836307", (
        ("open Trash", r"\btrash\b"),
        ("choose Restore", r"\brestore\b"),
        ("30-day retention", r"\b(?:30|thirty)[ -]+days?\b"),
    ), supporting_article_ids=("360025661053",)),
    Case("air-quality", "How can one Air Quality Index asset use each screen's location, and is the Location field still required?", "56498363329683", (
        ("use each device or screen location", r"\b(?:device|screen)\b.{0,30}\blocation\b"),
        ("Location remains required", r"\blocation\b.{0,30}\b(?:still|is|remains) (?:still )?required\b|\b(?:must|need to)\b.{0,45}\blocation\b"),
        ("configured Location is the fallback", r"\b(?:fallback|default location|falls back)\b"),
    ), supporting_article_ids=("4407068788883",)),
    Case("flights", "How do I set up the Flight Schedule app to show arrivals, and can I find an airport using its IATA code?", "55669121864979", (
        ("choose Arrivals", r"\barrivals\b"),
        ("search by IATA code", r"\biata\b"),
        ("choose an airport", r"\bairport\b"),
    )),
    Case("off-topic", "How long should I bake sourdough bread?"),
    Case("missing-feature", "What file formats does the Optical Pebble Export feature in OptiSigns support?"),
)


def evaluate(case: Case, output: str) -> tuple[bool, bool, list[str]]:
    answer_lines = []
    urls = []
    for line in output.splitlines():
        if line.startswith("Article URL:"):
            urls.append(line.removeprefix("Article URL:").strip())
        else:
            answer_lines.append(line)
    answer = "\n".join(answer_lines).strip()
    if case.article_id is None:
        return answer == ABSTENTION, not urls, []

    text = re.sub(r"[^\w]+", " ", answer.casefold())
    missing = [label for label, pattern in case.required_facts if not re.search(pattern, text)]
    matches = [re.fullmatch(rf"{re.escape(ARTICLE_BASE)}([0-9]+)(?:-\S+)?", url) for url in urls]
    # Only citations checked against each case's source are accepted by this fixture.
    allowed_ids = {case.article_id, *case.supporting_article_ids}
    citation_ok = (
        1 <= len(urls) <= 3
        and len(set(urls)) == len(urls)
        and all(match and match.group(1) in allowed_ids for match in matches)
        and any(match and match.group(1) == case.article_id for match in matches)
    )
    return not missing, citation_ok, missing


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=[case.name for case in CASES], help="Run just one case.")
    args = parser.parse_args()
    cases = [case for case in CASES if args.case in (None, case.name)]
    root = Path(__file__).resolve().parent
    load_dotenv(root / ".env")
    print(f"Model: {os.getenv('GEMINI_MODEL') or DEFAULT_MODEL}", flush=True)

    expected_answers = matched_facts = matched_citations = expected_abstentions = abstentions = passed = 0
    for case in cases:
        print(f"\n[{case.name}] {case.question}", flush=True)
        try:
            result = subprocess.run(
                [sys.executable, "-X", "utf8", str(root / "demo.py"), case.question],
                cwd=root, capture_output=True, encoding="utf-8", timeout=90, check=True,
            )
        except subprocess.CalledProcessError as exc:
            detail = re.search(r"Gemini request failed \([A-Za-z]+, status=(?:[0-9]+|None)\)", exc.stderr or "")
            print(detail.group() if detail else f"OptiBot could not run (exit {exc.returncode}).", file=sys.stderr)
            return 2
        except subprocess.TimeoutExpired:
            print("OptiBot did not respond within 90 seconds.", file=sys.stderr)
            return 2

        facts_ok, citation_ok, missing = evaluate(case, result.stdout)
        case_passed = facts_ok and citation_ok
        passed += case_passed
        if case.article_id is None:
            expected_abstentions += 1
            abstentions += case_passed
            print(f"Abstention: {'PASS' if case_passed else 'FAIL'}")
        else:
            expected_answers += 1
            matched_facts += facts_ok
            matched_citations += citation_ok
            print(f"Required facts: {'PASS' if facts_ok else 'FAIL'} | Citations: {'PASS' if citation_ok else 'FAIL'}")
            if missing:
                print(f"Missing facts: {', '.join(missing)}")
        print(result.stdout.strip())

    print(f"\nRequired facts: {matched_facts}/{expected_answers}")
    print(f"Citations match verified sources: {matched_citations}/{expected_answers}")
    print(f"Abstention without citation: {abstentions}/{expected_abstentions}")
    print(f"Cases passed: {passed}/{len(cases)}")
    return int(passed != len(cases))


if __name__ == "__main__":
    raise SystemExit(main())
