"""The built-in guide (config/guide.md): answers to questions about Vigil itself, how to use it, its
models and the website. Ask uses it as a tool (search_guide) and the fallback router answers from it
directly. Search is a small keyword ranking: title and keyword lines count more than the body, and a
keyword phrase found whole in the question counts most."""
from __future__ import annotations

import math
import re
from functools import lru_cache

from agent.config import CONFIG_DIR

STOP = set("""a an the and or of to in on at for is are was were be been do does did can could should would will
i me my we you your it its this that these those what which who whom how why when where there here with from by as
about into than then so if not no yes any anything some something please tell explain show me us use used using uses""".split())


def _stem(w: str) -> str:
    for suf in ("ing", "ies", "es", "ed", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def _tokens(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP and len(w) > 1]


@lru_cache(maxsize=1)
def sections() -> list[dict]:
    out = []
    for block in re.split(r"\n## ", (CONFIG_DIR / "guide.md").read_text())[1:]:
        lines = block.strip().split("\n")
        title, rest = lines[0].strip(), lines[1:]
        keywords = []
        if rest and rest[0].lower().startswith("keywords:"):
            keywords = [k.strip().lower() for k in rest[0].split(":", 1)[1].split(",") if k.strip()]
            rest = rest[1:]
        body = "\n".join(rest).strip()
        out.append({"title": title, "keywords": keywords, "text": body,
                    "t_title": set(_tokens(title)), "t_kw": set(_tokens(" ".join(keywords))), "t_body": set(_tokens(body))})
    return out


@lru_cache(maxsize=1)
def _idf() -> dict[str, float]:
    secs = sections()
    df: dict[str, int] = {}
    for s in secs:
        for t in s["t_title"] | s["t_kw"] | s["t_body"]:
            df[t] = df.get(t, 0) + 1
    n = len(secs)
    return {t: math.log(1 + n / d) for t, d in df.items()}


def search(question: str, k: int = 3) -> list[dict]:
    """The best sections for a question, with a score (about 0 to 20+)."""
    q = question.lower()
    qt = set(_tokens(q))
    idf = _idf()
    scored = []
    for s in sections():
        score = 0.0
        for t in qt:
            w = idf.get(t, 0.0)
            score += w * (3.0 * (t in s["t_title"]) + 2.0 * (t in s["t_kw"]) + 0.6 * (t in s["t_body"]))
        for kw in s["keywords"]:                       # a whole keyword phrase in the question
            if " " in kw and kw in q:
                score += 4.0
            elif re.search(rf"\b{re.escape(kw)}\b", q):
                score += 1.5
        if score > 0:
            scored.append((score, s))
    scored.sort(key=lambda x: -x[0])
    return [{"title": s["title"], "text": s["text"], "score": round(sc, 2)} for sc, s in scored[:k]]


# Questions about the app itself, not about what happened in a run
APP_PATTERNS = [
    r"\bhow (do|can|should) (i|we|you)\b", r"\bhow to\b", r"\bhow does (vigil|it|the|this)\b", r"\bhow is (vigil|it|the|this)\b",
    r"\bwhat (is|are) (vigil|the (app|website|site|watch list|vision model|detector|map|log|replay|evaluation)|a watch list)\b",
    r"\b(which|what) (model|models|detector|detectors|llm|ai)\b", r"\bwhat does (the|this) .* (do|mean)\b",
    r"\bcan (i|it|vigil|you)\b", r"\bwhere (do|can|is|are) (i|my)\b", r"\bis (it|my|vigil) (free|private|safe)\b",
    r"\b(yolo|yolo-world|gemini|groq|onnx|clip|visdrone|webassembly|render|api key|apikey|rtsp|rtmp)\b",
    r"\b(page|button|website|site|app|dashboard|console|settings|tour|guide|feature|features|privacy)\b",
    r"\bwhy (is|does|did|do|isn't|doesn't|don't|can't) (the )?(app|site|server|vision|model|detector|analysis|box|boxes|video|it)\b",
    r"\b(slow|waking|not working|error|bug|broken|offline|install|deploy|setup|configure)\b",
    r"\b(private|privacy|secure|safe|accurate|accuracy|limits?|limitations?|weakness|weaknesses)\b",
]
RUN_PATTERNS = [
    r"\bhow many\b", r"\bwhen did\b", r"\bwho (was|came|is)\b", r"\b(this|the) run\b", r"\bin (the|this) (video|clip|footage|run)\b",
    r"\bwas (there|seen)\b", r"\bwere (there|seen)\b", r"\bat \d{1,2}:\d{2}\b", r"\bsummar", r"\bwhat happened\b",
    r"\bwhy was (the|this|that) alert\b", r"\bany alerts?\b", r"\bunusual\b",
]


def is_app_question(question: str) -> bool:
    q = question.lower()
    app = sum(1 for p in APP_PATTERNS if re.search(p, q))
    run = sum(1 for p in RUN_PATTERNS if re.search(p, q))
    if run and app <= run:
        return False
    if app:
        return True
    best = search(q, 1)
    return bool(best) and best[0]["score"] >= 8           # no pattern, but it reads like a guide topic


def answer(question: str) -> dict | None:
    """An answer from the guide, or None if nothing fits."""
    hits = search(question, 3)
    if not hits or hits[0]["score"] < 3:
        return None
    top = hits[0]
    related = [h["title"] for h in hits[1:] if h["score"] >= 0.6 * top["score"]]
    return {"answer": top["text"], "citations": [], "tools": ["search_guide"],
            "guide": [{"title": top["title"], "text": top["text"]}] + [{"title": h["title"], "text": h["text"]} for h in hits[1:]
                                                                     if h["title"] in related]}
