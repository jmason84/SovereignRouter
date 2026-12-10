"""Quality battery: every task must be solvable and its answer key correct."""
import json
import sys
from itertools import permutations
from math import factorial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import quality_battery as qb  # noqa: E402

SOLUTIONS = {
    "merge_intervals": '''
def merge_intervals(v):
    out = []
    for s, e in sorted(v):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out''',
    "parse_duration": r'''
import re
def parse_duration(t):
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", t)
    if not m or not any(m.groups()):
        raise ValueError(t)
    h, mi, s = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s''',
    "lru_cache": '''
class LRUCache:
    def __init__(self, c):
        self.c, self.d = c, {}
    def get(self, k):
        if k not in self.d:
            return -1
        self.d[k] = v = self.d.pop(k)
        return v
    def put(self, k, v):
        self.d.pop(k, None)
        self.d[k] = v
        while len(self.d) > self.c:
            del self.d[next(iter(self.d))]''',
    "top_words": '''
import re, collections
def top_words(t, n):
    c = collections.Counter(re.findall(r"[a-z']+", t.lower()))
    return sorted(c.items(), key=lambda p: (-p[1], p[0]))[:n]''',
    "calculator": r'''
import re
def calculate(s):
    if not re.fullmatch(r"(?:\s*(?:\d+(?:\.\d+)?|[-+*/()]))*\s*", s):
        raise ValueError(s)
    t = re.findall(r"\d+(?:\.\d+)?|[-+*/()]", s)
    def take():
        if not t:
            raise ValueError(s)
        return t.pop(0)
    def atom():
        x = take()
        if x == "-":
            return -atom()
        if x == "(":
            v = expr()
            if take() != ")":
                raise ValueError(s)
            return v
        return float(x)
    def term():
        v = atom()
        while t and t[0] in "*/":
            op = take()
            r = atom()
            v = v * r if op == "*" else v / r
        return v
    def expr():
        v = term()
        while t and t[0] in "+-":
            op = take()
            r = term()
            v = v + r if op == "+" else v - r
        return v
    v = expr()
    if t:
        raise ValueError(s)
    return v''',
    "topo_order": '''
def topo_order(d):
    left = {k: set(v) for k, v in d.items()}
    for v in d.values():
        for x in v:
            left.setdefault(x, set())
    out = []
    while left:
        ready = sorted(k for k, v in left.items() if not v - set(out))
        if not ready:
            raise ValueError("cycle")
        out.append(ready[0])
        del left[ready[0]]
    return out''',
    "fix_search": '''
def first_at_least(a, x):
    lo, hi = 0, len(a)
    while lo < hi:
        mid = (lo + hi) // 2
        if a[mid] < x:
            lo = mid + 1
        else:
            hi = mid
    return lo''',
    "roman": '''
import re
def roman_to_int(s):
    if not s or not re.fullmatch(r"M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})", s):
        raise ValueError(s)
    v = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
    return sum(-v[a] if v[a] < v.get(b, 0) else v[a] for a, b in zip(s, s[1:] + " "))''',
}

CHAT_GOOD = {
    "extract_json": '```json\n{"name": "The Harbor Lantern", "year": 1987, "tags": ["copper", "oak", "glass"]}\n```',
    "bullets": "- Avoid heat\n- Keep charge between 20 and 80\n- Update the system",
    "not_stated": "NOT STATED",
    "reverse_order": "quince, pear, mango, fig, apple",
    "recall": "HERON",
    "one_sentence": "The budget draft is nearly done, with two departments owing figures by Friday.",
    "system_rule": "Please contact sales.",
    "emails": '["kim@example.org", "ops+logs@test.example.com", "lee@example.net"]',
}


def test_every_code_task_is_solvable():
    assert set(SOLUTIONS) == {task for task, _, _ in qb.CODE_TASKS}
    for task, code in SOLUTIONS.items():
        assert qb.passed("code", task, f"```python\n{code}\n```"), task
        assert not qb.passed("code", task, "```python\npass\n```"), task


def test_early_exit_is_not_a_pass():
    assert not qb.passed("code", "roman", "```python\nimport sys\nsys.exit(0)\n```")


def test_reasoning_answer_key():
    key = {task: answers[0] for task, _, answers in qb.REASONING_TASKS}
    assert key["divisible"] == str(sum((n % 3 == 0 or n % 5 == 0) and n % 15 != 0 for n in range(1, 1001)))
    assert 80 * 3 + 120 * 1.5 == 420 and key["trains"] == "12:00"
    seconds = set()
    for p in permutations(["ana", "ben", "cal", "dee", "eli"]):
        at = {name: i for i, name in enumerate(p)}
        if (at["ana"] < at["ben"] and at["cal"] == at["ana"] + 1 and at["dee"] == 4
                and at["eli"] < at["ana"] and at["ben"] != 2):
            seconds.add(p[1])
    assert seconds == {key["order"]}
    assert key["zeros"] == str(len(str(factorial(250))) - len(str(factorial(250)).rstrip("0")))
    sixes = [a + b for a in range(1, 7) for b in range(1, 7) if 6 in (a, b)]
    assert key["dice"] == f"{sum(s >= 10 for s in sixes)}/{len(sixes)}"
    assert key["pipes"] == str(round(1 / (1 / 6 + 1 / 4 - 1 / 12)))
    assert key["power"] == str(pow(7, 2026, 100))
    cs = {c for a in (True, False) for b in (True, False) for c in (True, False)
          if a == (not b) and b == (a == c)}
    assert cs == {False} and key["knaves"] == "knave"


def test_chat_checks_accept_good_and_reject_chatter():
    assert set(CHAT_GOOD) == {task for task, _, _ in qb.CHAT_TASKS}
    for task, text in CHAT_GOOD.items():
        assert qb.passed("chat", task, text), task
        assert not qb.passed("chat", task, "Sure! Here you go:\n" + text), task


def test_scoring_and_proposal():
    assert qb.score([True] * 5) is None
    assert qb.score([True] * 8) == 5
    assert qb.score([True] * 7 + [False]) == 4
    assert qb.score([False] * 8) == 1
    answers = {f"chat:{task}": {"outcome": "answered", "text": text} for task, text in CHAT_GOOD.items()}
    answers["code:roman"] = {"outcome": "no_evidence"}
    graded = qb.grade_report({"answers": {"x/y": answers}}, [{"id": "x/y", "quality": {"chat": 2}}])
    assert graded["x/y"]["chat"] == {"current": 2, "measured": 5, "passed": 8, "answered": 8, "failed": []}
    assert graded["x/y"]["code"]["measured"] is None
    assert "5 (2) 8/8" in qb.render("t", graded)


def test_collect_marks_unserved_turns_as_no_evidence(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(qb, "ask", lambda base, key, entry, messages: seen.append(entry) or {"outcome": "no_evidence"})
    monkeypatch.setenv("SR_BATTERY_KEY", "test-client-key")
    registry = tmp_path / "r.json"
    registry.write_text(json.dumps({"models": [{"id": "a/b"}, {"id": "c/d", "enabled": False}]}))
    out = tmp_path / "out.json"
    assert qb.main(["collect", "--base-url", "http://x/v1", "--registry", str(registry),
                    "--entries", "a/b,c/d", "--out", str(out), "--pace", "0"]) == 0
    assert set(seen) == {"a/b"} and "test-client-key" not in out.read_text()
