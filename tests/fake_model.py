"""A model for tests: it fills in any schema with text that teaches (or, when asked to, with the faults real models make)."""
from __future__ import annotations

import threading
from typing import Any

WORDS = ("packet router address signal window buffer number switch cable server client channel frame antenna queue delay speed "
         "table layer bridge socket header record carrier packet tunnel filter method object thread kernel memory branch commit").split()


class FakeModel:
    def __init__(self, spoil: set[str] | None = None) -> None:
        self.n, self.calls, self.spoil, self._lock = 0, [], set(spoil or ()), threading.Lock()
        self.asked: list[str] = []  # what the text steps were told

    def _next(self) -> int:
        with self._lock:
            self.n += 1
            return self.n

    def _phrase(self, k: int) -> str:
        n = self._next()
        return " ".join(WORDS[(n * 7 + i * (3 + n % 5)) % len(WORDS)] for i in range(k)) + f" {n}"

    def said(self, k: int) -> str:
        """k words of plain teaching, with an example in it."""
        out, n = ["For example, a packet of 1500 bytes crosses a link of 12000 bits a second in 1 second."], 17
        while n < k:
            out.append(f"The {self._phrase(5)} carries the {self._phrase(4)} because each {self._phrase(3)} has to wait.")
            n += 20
        return " ".join(out)

    def text(self, system: str, user: str, purpose: str, max_tokens: int) -> str:
        with self._lock:
            self.calls.append(purpose)
            self.asked.append(user)
            if purpose in self.spoil:
                self.spoil.discard(purpose)
                return "In this lecture we will explain networks."
        return "### Some heading\n\n" + "\n\n".join(self.said(110) for _ in range(max(2, min(6, max_tokens // 500))))

    def json(self, system: str, user: str, schema: dict, purpose: str, max_tokens: int) -> dict:
        with self._lock:
            self.calls.append(purpose)
            if purpose in self.spoil:
                self.spoil.discard(purpose)
                raise ValueError("not JSON")
        if purpose == "check":
            return {"teaches": [f"A {self._phrase(4)} is sent before the {self._phrase(3)}." for _ in range(3)], "problems": []}
        if purpose == "terms":
            names = [ln[2:].split(":")[0].split(" (from")[0] for ln in user.splitlines() if ln.startswith("- ")]
            return {"terms": [{"term": t, "meaning": f"It names the {self._phrase(5)}.", "origin": "", "example": f"We saw the {t} drop at noon.", "confused_with": "", "group": "links"} for t in names]}
        return self.make(schema, "")

    def make(self, s: dict, name: str) -> Any:
        if s.get("enum"):
            return "points" if name == "layout" else s["enum"][self._next() % len(s["enum"])]
        t = s.get("type")
        if t == "object":
            props = s.get("properties") or {}
            if "q" in props:
                return self.question(props)
            return {k: self.make(v, k) for k, v in props.items() if k in (s.get("required") or []) or k in ("points", "starter")}
        if t == "array":
            return [self.make(s["items"], name) for _ in range(max(s.get("minItems") or 0, min(3, s.get("maxItems") or 3)))]
        if t in ("integer", "number"):
            return 30
        if name == "narration":
            return self.said(110)
        if name in ("task", "solution", "do"):
            return self.said(60)
        if name in ("objectives",):
            return f"Compute the {self._phrase(3)}"
        return self._phrase(4)

    def question(self, props: dict) -> dict:
        kinds = (props.get("type") or {}).get("enum") or ["choice"]
        kind = kinds[self._next() % len(kinds)]
        q = {"q": f"What happens to the {self._phrase(5)}?", "type": kind, "explain": self._phrase(8), "skill": "apply", "answer": self._phrase(4)}
        if kind == "choice":
            q["options"] = [self._phrase(3) for _ in range(4)]
            q["answer"] = f"A) {q['options'][0]}, because it waits"  # as models often do
        return q
