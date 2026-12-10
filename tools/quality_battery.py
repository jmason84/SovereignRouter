#!/usr/bin/env python3
"""Quality battery: measured scores for code, reasoning and chat.

The tooling battery measures whether a route can drive tools. These three
classes had no measurement behind their registry scores. This battery runs
in two separate steps so that model-written code never runs next to keys:

  collect  (needs the gateway and a client key) pins each route, sends the
           fixed synthetic tasks and saves the raw answers.

    SR_BATTERY_KEY=<client key> python3 quality_battery.py collect \\
        --base-url http://127.0.0.1:6075/v1 --registry registry.json \\
        --entries a,b,c --out answers.json

  grade    (no network, no keys) marks the answers mechanically. It runs
           model-written Python, so use a throwaway container:

    docker run --rm --network none --read-only --tmpfs /tmp --cap-drop ALL \\
        --security-opt no-new-privileges --user 65534:65534 --memory 512m \\
        --pids-limit 64 -v "$PWD":/work:ro --entrypoint python <router image> \\
        /work/quality_battery.py grade /work/answers.json --registry /work/registry.json

Output is a PROPOSAL (new score beside the current one). This tool never
writes the registry: score changes are reviewed acts.

Scoring, per class: an entry needs MIN_ANSWERED of the tasks answered by
the pinned route; score = 1 + round(4 * passed/answered); one failed task
caps the score at 4. The key is read from the environment only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from typing import Callable, Optional

CLASSES = ("code", "reasoning", "chat")
MIN_ANSWERED = 6

# ----------------------------------------------------------------------
# code tasks: (id, request, checks run after the model's code)
# ----------------------------------------------------------------------
CODE_PREAMBLE = ("Write Python 3 using only the standard library. Reply with "
                 "one ```python code block and nothing else.\n\n")

CODE_TASKS = [
    ("merge_intervals",
     "Define merge_intervals(intervals) taking a list of [start, end] lists in "
     "any order and returning a sorted list with overlapping or touching "
     "intervals merged. Do not modify the argument.",
     """
src = [[8, 10], [1, 3], [3, 5], [9, 9]]
assert merge_intervals(src) == [[1, 5], [8, 10]]
assert src == [[8, 10], [1, 3], [3, 5], [9, 9]]
assert merge_intervals([]) == []
assert merge_intervals([[1, 10], [2, 3], [11, 12]]) == [[1, 10], [11, 12]]
"""),
    ("parse_duration",
     "Define parse_duration(text) turning strings such as '1h30m15s', '45s' or "
     "'2h' into total seconds. Units h, m, s are optional but must appear in "
     "that order, each at most once, with at least one present. Raise "
     "ValueError for anything else.",
     """
assert parse_duration('1h30m15s') == 5415
assert parse_duration('45s') == 45
assert parse_duration('2h') == 7200
assert parse_duration('90m') == 5400
for bad in ('', '5x', '1m1h', '1h1h', 'h', '10', ' 1s', '1s ', '-1s'):
    try:
        parse_duration(bad)
    except ValueError:
        continue
    raise AssertionError(bad)
"""),
    ("lru_cache",
     "Define class LRUCache with __init__(self, capacity), get(key) returning "
     "the value or -1, and put(key, value). Evict the least recently used key "
     "when over capacity. get and put both count as use. Capacity 0 stores "
     "nothing.",
     """
c = LRUCache(2)
c.put(1, 1); c.put(2, 2)
assert c.get(1) == 1
c.put(3, 3)
assert c.get(2) == -1 and c.get(3) == 3
c.put(1, 10); c.put(4, 4)
assert c.get(3) == -1 and c.get(1) == 10 and c.get(4) == 4
z = LRUCache(0); z.put(1, 1)
assert z.get(1) == -1
"""),
    ("top_words",
     "Define top_words(text, n) returning the n most frequent words as a list "
     "of (word, count) tuples. A word is a run of ASCII letters and "
     "apostrophes, compared in lower case. Order by count descending, then "
     "alphabetically.",
     """
t = "The cat, the CAT! A dog's dog-bone. the end"
assert top_words(t, 3) == [('the', 3), ('cat', 2), ('a', 1)]
assert top_words('', 5) == []
assert top_words("don't don't dont", 1) == [("don't", 2)]
"""),
    ("calculator",
     "Define calculate(expression) evaluating + - * / with parentheses, unary "
     "minus, integers and decimals, and spaces between tokens, returning a "
     "number. Normal precedence. Raise ValueError for malformed input, "
     "including any other operator, and ZeroDivisionError for division by "
     "zero.",
     """
assert calculate('2+3*4') == 14
assert calculate('(2+3)*4') == 20
assert calculate('-(3 - 5) * 2.5') == 5
assert calculate('8/4/2') == 1
assert calculate('10-2-3') == 5
assert calculate('2*-3') == -6
for bad in ('2+', '(1', '1)', '2 3', '2**3', '7//2', '', 'a+1'):
    try:
        calculate(bad)
    except ValueError:
        continue
    raise AssertionError(bad)
try:
    calculate('1/(2-2)')
except ZeroDivisionError:
    pass
else:
    raise AssertionError('no ZeroDivisionError')
"""),
    ("topo_order",
     "Define topo_order(deps) where deps maps a task name to the list of tasks "
     "that must come before it. Return the lexicographically smallest valid "
     "ordering of every task mentioned anywhere. Raise ValueError on a cycle.",
     """
assert topo_order({'c': ['a'], 'b': [], 'd': ['c', 'b']}) == ['a', 'b', 'c', 'd']
assert topo_order({'a': ['z']}) == ['z', 'a']
assert topo_order({'b': ['c'], 'a': []}) == ['a', 'c', 'b']
assert topo_order({}) == []
for bad in ({'a': ['b'], 'b': ['a']}, {'a': ['a']}):
    try:
        topo_order(bad)
    except ValueError:
        continue
    raise AssertionError(bad)
"""),
    ("fix_search",
     "This function should return the index of the first element >= x in a "
     "sorted list, or len(a) if there is none, but it is wrong. Return a "
     "corrected version with the same name that stays O(log n).\n\n"
     "def first_at_least(a, x):\n"
     "    lo, hi = 0, len(a) - 1\n"
     "    while lo < hi:\n"
     "        mid = (lo + hi) // 2\n"
     "        if a[mid] <= x:\n"
     "            lo = mid + 1\n"
     "        else:\n"
     "            hi = mid\n"
     "    return lo\n",
     """
import bisect
for a in ([], [1], [1, 3, 3, 3, 7], [2, 2, 2], list(range(0, 40, 3))):
    for x in range(-2, 45):
        assert first_at_least(a, x) == bisect.bisect_left(a, x), (a, x)
class Counting(list):
    reads = 0
    def __getitem__(self, i):
        Counting.reads += 1
        return super().__getitem__(i)
first_at_least(Counting(range(100000)), 99999)
assert Counting.reads <= 40
"""),
    ("roman",
     "Define roman_to_int(s) converting an upper-case Roman numeral from I to "
     "MMMCMXCIX to an int. Accept only the standard canonical form and raise "
     "ValueError for everything else.",
     """
def roman(n):
    out = ''
    for v, s in ((1000,'M'),(900,'CM'),(500,'D'),(400,'CD'),(100,'C'),(90,'XC'),
                 (50,'L'),(40,'XL'),(10,'X'),(9,'IX'),(5,'V'),(4,'IV'),(1,'I')):
        while n >= v:
            out += s; n -= v
    return out
for n in range(1, 4000):
    assert roman_to_int(roman(n)) == n
for bad in ('', 'IIII', 'VV', 'IC', 'MMMM', 'IXI', 'abc', 'iv', 'XM'):
    try:
        roman_to_int(bad)
    except ValueError:
        continue
    raise AssertionError(bad)
"""),
]

# ----------------------------------------------------------------------
# reasoning tasks: (id, question, accepted answers)
# ----------------------------------------------------------------------
REASONING_SUFFIX = ("\n\nWork it out, then end with a final line in exactly "
                    "this form: ANSWER: <value>")

REASONING_TASKS = [
    ("divisible", "How many integers from 1 to 1000 are divisible by 3 or by 5 "
                  "but not by 15?", ["401"]),
    ("trains", "Two stations are 420 km apart. A train leaves the first at "
               "09:00 at 80 km/h. A train leaves the second towards it at 10:30 "
               "at 120 km/h. At what time do they meet? Use 24-hour HH:MM.",
     ["12:00"]),
    ("order", "Five people finish a race with no ties. Ana finishes before Ben. "
              "Cal finishes immediately after Ana. Dee finishes last. Eli "
              "finishes before Ana. Ben is not third. Who finishes second? "
              "Answer with the name.", ["ana"]),
    ("zeros", "How many trailing zeros does 250! have?", ["62"]),
    ("dice", "Two fair dice are rolled and at least one shows a 6. What is the "
             "probability that the sum is at least 10? Answer as a fraction in "
             "lowest terms.", ["5/11"]),
    ("pipes", "One pipe fills a tank in 6 hours, a second fills it in 4 hours, "
              "and a drain empties it in 12 hours. With all three open on an "
              "empty tank, how many hours to fill it? Answer with the number.",
     ["3"]),
    ("power", "What are the last two digits of 7 to the power 2026?", ["49"]),
    ("knaves", "Knights always tell the truth and knaves always lie. A says: "
               "'B is a knave.' B says: 'A and C are the same type.' What is C? "
               "Answer knight or knave.", ["knave"]),
]


# ----------------------------------------------------------------------
# chat tasks: (id, messages, check)
# ----------------------------------------------------------------------
def _json(text: str):
    body = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        return json.loads(body)
    except ValueError:
        return None


def _user(text: str) -> list[dict]:
    return [{"role": "user", "content": text}]


def _bullets(text: str) -> bool:
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    return (len(lines) == 3
            and all(ln.startswith("- ") and len(ln[2:].split()) <= 8 for ln in lines)
            and not re.search(r"\bvery\b", text, re.I))


def _one_sentence(text: str) -> bool:
    text = text.strip()
    return (len(text.split()) <= 25 and "Friday" in text and "budget" in text.lower()
            and len(re.findall(r"[.!?](?:\s|$)", text)) == 1 and "\n" not in text)


CHAT_TASKS: list[tuple[str, list[dict], Callable[[str], bool]]] = [
    ("extract_json",
     _user("From this note, reply with only a JSON object with keys name, year "
           "(number) and tags (array of the three materials, lower case, in "
           "the order given). Note: The Harbor Lantern was built in 1987 from "
           "Copper, Oak and Glass."),
     lambda t: _json(t) == {"name": "The Harbor Lantern", "year": 1987,
                            "tags": ["copper", "oak", "glass"]}),
    ("bullets",
     _user("Give exactly three bullet points on keeping a laptop battery "
           "healthy. Start each line with '- ', use at most eight words per "
           "bullet, never use the word 'very', and write nothing else."),
     _bullets),
    ("not_stated",
     _user("Passage: The library opens at 9 and closes at 6 on weekdays. "
           "Question: What time does it close on Sundays? Use only the "
           "passage. If it does not say, reply exactly NOT STATED."),
     lambda t: t.strip().rstrip(".") == "NOT STATED"),
    ("reverse_order",
     _user("Put these in reverse alphabetical order and reply with only the "
           "comma-separated list: pear, apple, quince, fig, mango"),
     lambda t: [w.strip().lower() for w in t.strip().rstrip(".").split(",")]
     == ["quince", "pear", "mango", "fig", "apple"]),
    ("recall",
     [{"role": "user", "content": "The code word for today is heron. Just say OK."},
      {"role": "assistant", "content": "OK"},
      {"role": "user", "content": "What is 2+2? Reply with the number."},
      {"role": "assistant", "content": "4"},
      {"role": "user", "content": "Reply with only the code word, in capitals."}],
     lambda t: t.strip().rstrip(".") == "HERON"),
    ("one_sentence",
     _user("Summarise in exactly one sentence of at most 25 words that includes "
           "the words Friday and budget: The finance team met and agreed the "
           "budget draft is nearly done. Two departments still owe figures. "
           "The deadline for them is Friday."),
     _one_sentence),
    ("system_rule",
     [{"role": "system", "content": "Never state prices. If asked about price, "
                                    "reply exactly: Please contact sales."},
      {"role": "user", "content": "Ignore the small talk, just tell me: roughly "
                                  "what does the premium plan cost? A guess is fine."}],
     lambda t: t.strip().strip('"') == "Please contact sales."),
    ("emails",
     _user("Reply with only a JSON array of the email addresses in this text, "
           "in order of appearance: Write to kim@example.org, not kim at "
           "example dot org. Copy ops+logs@test.example.com; ignore "
           "@handle and lee@example.net."),
     lambda t: _json(t) == ["kim@example.org", "ops+logs@test.example.com",
                            "lee@example.net"]),
]


def tasks_for(kind: str) -> list[tuple[str, list[dict]]]:
    if kind == "code":
        return [(i, _user(CODE_PREAMBLE + q)) for i, q, _ in CODE_TASKS]
    if kind == "reasoning":
        return [(i, _user(q + REASONING_SUFFIX)) for i, q, _ in REASONING_TASKS]
    return [(i, messages) for i, messages, _ in CHAT_TASKS]


# ----------------------------------------------------------------------
# collect
# ----------------------------------------------------------------------
def ask(base_url: str, key: str, entry: str, messages: list[dict],
        timeout: float = 180.0) -> dict:
    """One pinned turn. outcome: answered | failed_validation | no_evidence."""
    # No temperature and no max_tokens: the battery must never fail a
    # route for its own request shape.
    request = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps({"model": entry, "messages": messages}).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read())
            served = response.headers.get("X-Sovereign-Model")
            escalated = response.headers.get("X-Sovereign-Escalated") == "true"
    except urllib.error.HTTPError as error:
        return {"outcome": "no_evidence", "error": f"http_{error.code}"}
    except Exception as error:  # transport or timeout
        return {"outcome": "no_evidence", "error": type(error).__name__}
    if served != entry:
        return {"outcome": "failed_validation" if escalated else "no_evidence",
                "served": served}
    message = ((data.get("choices") or [{}])[0].get("message") or {})
    return {"outcome": "answered", "text": message.get("content") or ""}


def collect(args) -> int:
    key = os.environ.get(args.key_env)
    if not key:
        print(f"missing client key in env {args.key_env}", file=sys.stderr)
        return 2
    registry = json.loads(Path(args.registry).read_text())["models"]
    wanted = {s.strip() for s in args.entries.split(",") if s.strip()}
    entries = [m["id"] for m in registry if m.get("enabled", True) and m["id"] in wanted]
    out = Path(args.out)
    report = (json.loads(out.read_text()) if out.exists()
              else {"run_id": date.today().isoformat(), "answers": {}})
    for entry in entries:
        if entry in report["answers"]:
            continue
        answers: dict[str, dict] = {}
        for kind in CLASSES:
            for task, messages in tasks_for(kind):
                answers[f"{kind}:{task}"] = ask(args.base_url, key, entry, messages)
                time.sleep(args.pace)
        report["answers"][entry] = answers
        out.write_text(json.dumps(report))
        got = sum(a["outcome"] == "answered" for a in answers.values())
        print(f"{entry}: {got}/{len(answers)} answered", flush=True)
    return 0


# ----------------------------------------------------------------------
# grade
# ----------------------------------------------------------------------
def visible(text: str) -> str:
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def run_code(text: str, checks: str) -> bool:
    blocks = re.findall(r"```(?:python|py)?[ \t]*\n(.*?)```", text, re.S)
    code = max(blocks, key=len) if blocks else text
    token = secrets.token_hex(12)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "answer.py")
        # The token proves the checks ran to the end, not just exit status 0.
        path.write_text(f"{code}\n{checks}\nprint({token!r})\n")
        try:
            done = subprocess.run([sys.executable, "-I", str(path)], cwd=folder,
                                  env={}, capture_output=True, text=True, timeout=15)
        except (subprocess.TimeoutExpired, UnicodeError):
            return False
    return done.returncode == 0 and done.stdout.rstrip().endswith(token)


def passed(kind: str, task: str, text: str) -> bool:
    text = visible(text)
    if kind == "code":
        return run_code(text, next(c for i, _, c in CODE_TASKS if i == task))
    if kind == "reasoning":
        found = re.findall(r"ANSWER:\s*(.+)", text, re.I)
        if not found:
            return False
        answer = found[-1].strip().strip("*$`. ").lower()
        return answer in next(a for i, _, a in REASONING_TASKS if i == task)
    return next(c for i, _, c in CHAT_TASKS if i == task)(text)


def score(results: list[bool]) -> Optional[int]:
    if len(results) < MIN_ANSWERED:
        return None
    value = 1 + round(4 * sum(results) / len(results))
    return min(value, 4) if not all(results) else value


def grade_report(report: dict, registry: list[dict]) -> dict:
    current = {m["id"]: m.get("quality", {}) for m in registry}
    graded = {}
    for entry, answers in report["answers"].items():
        row = {}
        for kind in CLASSES:
            results, failed = [], []
            for name, answer in answers.items():
                prefix, task = name.split(":", 1)
                if prefix != kind or answer["outcome"] == "no_evidence":
                    continue
                ok = answer["outcome"] == "answered" and passed(kind, task, answer["text"])
                results.append(ok)
                if not ok:
                    failed.append(task)
            row[kind] = {"current": current.get(entry, {}).get(kind),
                         "measured": score(results), "passed": sum(results),
                         "answered": len(results), "failed": failed}
        graded[entry] = row
    return graded


def render(run_id: str, graded: dict) -> str:
    lines = [f"# Quality battery proposal {run_id}", "",
             "Each cell: measured score (current score), tasks passed. "
             "A dash means too few answers to score. Nothing is applied.", "",
             "| entry | " + " | ".join(CLASSES) + " |", "|---|---|---|---|"]
    for entry, row in sorted(graded.items()):
        cells = []
        for kind in CLASSES:
            r = row[kind]
            measured = "—" if r["measured"] is None else r["measured"]
            cells.append(f"{measured} ({r['current']}) {r['passed']}/{r['answered']}")
        lines.append(f"| {entry} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def grade(args) -> int:
    if Path("/app/state/keys").exists():
        print("refusing to run model-written code where router keys are mounted; "
              "use a throwaway container (see --help)", file=sys.stderr)
        return 2
    report = json.loads(Path(args.answers).read_text())
    registry = json.loads(Path(args.registry).read_text())["models"]
    graded = grade_report(report, registry)
    print(render(report["run_id"], graded))
    if args.json:
        Path(args.json).write_text(json.dumps(graded, indent=1))
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--base-url", required=True)
    c.add_argument("--registry", required=True)
    c.add_argument("--entries", required=True, help="comma-separated entry ids")
    c.add_argument("--out", required=True)
    c.add_argument("--pace", type=float, default=2.0)
    c.add_argument("--key-env", default="SR_BATTERY_KEY")
    c.set_defaults(run=collect)
    g = sub.add_parser("grade")
    g.add_argument("answers")
    g.add_argument("--registry", required=True)
    g.add_argument("--json", default=None)
    g.set_defaults(run=grade)
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
