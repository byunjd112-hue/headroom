"""학습형 기억 저장소.

AURA는 대화에서 사용자에 대한 사실·선호·절차를 스스로 저장하고, 다음 대화마다
관련 기억을 시스템 프롬프트에 주입한다. 👍/👎 피드백도 선호 기억으로 축적된다.
외부 임베딩 서비스 없이 로컬에서 동작하도록 문자 bigram 기반 검색을 쓴다
(한국어·영어 모두 동작).
"""

from __future__ import annotations

import re
import time

from .db import DB, new_id

KINDS = ("fact", "preference", "procedure", "goal", "feedback")


def _grams(text: str) -> set[str]:
    text = re.sub(r"\s+", " ", text.lower()).strip()
    words = set(re.findall(r"[a-z0-9]{2,}", text))
    compact = re.sub(r"[^0-9a-z가-힣]", "", text)
    bigrams = {compact[i : i + 2] for i in range(len(compact) - 1)}
    return words | bigrams


class Memory:
    def __init__(self, db: DB):
        self.db = db

    def add(self, content: str, kind: str = "fact", importance: int = 3) -> str:
        kind = kind if kind in KINDS else "fact"
        importance = max(1, min(5, int(importance)))
        # 거의 같은 내용이 이미 있으면 중요도만 갱신 (중복 학습 방지)
        for m in self.search(content, limit=3):
            if m["score"] > 0.85:
                self.db.execute(
                    "UPDATE memories SET importance=MAX(importance, ?), content=? WHERE id=?",
                    (importance, content, m["id"]),
                )
                return m["id"]
        mid = new_id()
        self.db.execute(
            "INSERT INTO memories (id, kind, content, importance, created) VALUES (?,?,?,?,?)",
            (mid, kind, content, importance, time.time()),
        )
        self.db.audit("aura", "memory.add", {"id": mid, "kind": kind})
        return mid

    def delete(self, mid: str) -> bool:
        cur = self.db.execute("DELETE FROM memories WHERE id=?", (mid,))
        self.db.audit("user", "memory.delete", {"id": mid})
        return cur.rowcount > 0

    def all(self) -> list[dict]:
        return self.db.query("SELECT * FROM memories ORDER BY importance DESC, created DESC")

    def search(self, query: str, limit: int = 8) -> list[dict]:
        q = _grams(query)
        if not q:
            return []
        scored = []
        for m in self.db.query("SELECT * FROM memories"):
            g = _grams(m["content"])
            if not g:
                continue
            overlap = len(q & g) / max(1, min(len(q), len(g)))
            if overlap <= 0.15:
                continue
            score = overlap + 0.05 * m["importance"]
            scored.append({**m, "score": round(overlap, 3), "_rank": score})
        scored.sort(key=lambda x: x["_rank"], reverse=True)
        return scored[:limit]

    def context_for(self, query: str) -> str:
        """시스템 프롬프트에 넣을 기억 블록: 핵심(중요도 5)+선호 항상 포함, 나머지는 관련도순."""
        core = self.db.query(
            "SELECT * FROM memories WHERE importance>=5 OR kind IN ('preference','feedback') "
            "ORDER BY importance DESC, created DESC LIMIT 25"
        )
        related = self.search(query, limit=10)
        seen, lines = set(), []
        for m in core + related:
            if m["id"] in seen:
                continue
            seen.add(m["id"])
            lines.append(f"- [{m['kind']}|{m['id']}] {m['content']}")
            self.db.execute("UPDATE memories SET hits=hits+1 WHERE id=?", (m["id"],))
        return "\n".join(lines)

    def record_feedback(self, conversation_id: str, rating: int, note: str = "") -> None:
        self.db.execute(
            "INSERT INTO feedback (id, conversation_id, rating, note, created) VALUES (?,?,?,?,?)",
            (new_id(), conversation_id, 1 if rating > 0 else -1, note, time.time()),
        )
        if note.strip():
            tone = "좋아함" if rating > 0 else "싫어함"
            self.add(f"사용자가 이런 응답을 {tone}: {note.strip()}", kind="feedback", importance=4)
