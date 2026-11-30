import re
from typing import List, Dict, Any
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.services.openrouter import openrouter_service

router = APIRouter()

class IngestRequest(BaseModel):
    raw_text: str

class ExamGenerateRequest(BaseModel):
    lines: List[Dict[str, Any]]
    highlights: List[Dict[str, Any]] = []
    style: str = "konkur"
    count: int = 5

class RemedialExamRequest(BaseModel):
    weak_lines: List[Dict[str, Any]]
    previous_traps: List[str] = []
    count: int = 3

COMPACT_SYSTEM_PROMPT = """You are an academic analysis engine. Extract knowledge into strict JSON:
{
  "l": ["atomic line 1", "atomic line 2"],
  "h": [[1, "trap|def|causal", "brief reason under 8 words"]],
  "k": [["Term1", "Short definition under 7 words"]],
  "f": [["Question under 10 words?", "Answer under 10 words", "L1"]]
}
Rules:
- "f": Generate at least 4 active recall flashcards.
- "k": Generate 5 to 8 key terms.
- "l": Atomic factual lines.
- Output pure JSON only. No markdown."""

EXAM_SYSTEM_PROMPT = """You are a strict Konkur exam designer. Create multiple-choice questions ONLY from the provided lines.
Output strict JSON with exact key "q":
{
  "q": [
    ["Question text", ["Opt A", "Opt B", "Opt C", "Opt D"], 0, "L1", "Brief trap explanation"]
  ]
}
Rules:
- Index 2 is the correct option index (0 to 3).
- Index 3 is the exact source line ID (e.g., "L1").
- Inject subtle distractors based on qualifiers (همه/برخی/فقط/همواره).
- Output pure JSON only. No markdown."""

REMEDIAL_SYSTEM_PROMPT = """You are a remedial Konkur tutor. The student failed or doubted specific source lines.
Create NEW multiple-choice questions ONLY on these weak lines, but CHANGE THE ANGLE/PERSPECTIVE completely so it is NOT a repeat of previous questions.
Output strict JSON with exact key "q":
{
  "q": [
    ["New angle question text", ["Opt A", "Opt B", "Opt C", "Opt D"], 0, "L1", "Remedial tip & trap explanation"]
  ]
}
Rules:
- Index 2 is the correct option index (0 to 3).
- Index 3 MUST be the exact source line ID from the weak lines list.
- Test deep mastery of the qualifier/concept from a fresh angle.
- Output pure JSON only. No markdown."""

def clean_input(text: str) -> str:
    return re.sub(r'\s+', ' ', text).strip()

def _parse_questions(raw_questions: list) -> list:
    formatted = []
    for idx, q in enumerate(raw_questions, start=1):
        if isinstance(q, list) and len(q) >= 4:
            formatted.append({
                "id": f"Q{idx}",
                "question": str(q[0]),
                "options": [str(opt) for opt in q[1][:4]],
                "correct_index": int(q[2]) if str(q[2]).isdigit() else 0,
                "source_line": str(q[3]),
                "explanation": str(q[4]) if len(q) > 4 else ""
            })
        elif isinstance(q, dict):
            formatted.append({
                "id": f"Q{idx}",
                "question": q.get("question", ""),
                "options": q.get("options", []),
                "correct_index": q.get("correct_index", 0),
                "source_line": q.get("source_line", "L1"),
                "explanation": q.get("explanation", "")
            })
    return formatted

@router.post("/ingest")
async def ingest_text(payload: IngestRequest):
    cleaned_text = clean_input(payload.raw_text)
    if not cleaned_text:
        raise HTTPException(status_code=400, detail="متن ورودی خالی است.")

    word_count = len(cleaned_text.split())
    dynamic_max_tokens = max(1200, min(2048, int(word_count * 5.0)))

    try:
        raw_result = await openrouter_service.chat_completion_json(
            system_prompt=COMPACT_SYSTEM_PROMPT,
            user_prompt=cleaned_text,
            temperature=0.1,
            max_tokens=dynamic_max_tokens
        )

        raw_lines = raw_result.get("l") or raw_result.get("lines") or []
        formatted_lines = [
            {"id": f"L{idx}", "text": item.get("text", str(item)) if isinstance(item, dict) else str(item)}
            for idx, item in enumerate(raw_lines, start=1)
        ]

        raw_highlights = raw_result.get("h") or raw_result.get("highlights") or []
        formatted_highlights = []
        for h in raw_highlights:
            if isinstance(h, list) and len(h) >= 3:
                h_type = "trap" if "trap" in str(h[1]) else ("definition" if "def" in str(h[1]) else "causality")
                formatted_highlights.append({"line_ids": [f"L{h[0]}"], "type": h_type, "reason": str(h[2])})
            elif isinstance(h, dict):
                formatted_highlights.append(h)

        raw_terms = raw_result.get("k") or raw_result.get("key_terms") or []
        formatted_terms = [
            {"term": str(t[0]), "definition": str(t[1])} if isinstance(t, list) and len(t) >= 2
            else {"term": t.get("term", ""), "definition": t.get("definition", "")}
            for t in raw_terms if isinstance(t, (list, dict))
        ]

        raw_cards = raw_result.get("f") or raw_result.get("flashcards") or []
        formatted_cards = [
            {"front": str(c[0]), "back": str(c[1]), "line_ref": str(c[2]) if len(c) > 2 else "L1"}
            if isinstance(c, list) and len(c) >= 2
            else {"front": c.get("front", ""), "back": c.get("back", ""), "line_ref": c.get("line_ref", "L1")}
            for c in raw_cards if isinstance(c, (list, dict))
        ]

        if not formatted_cards and formatted_lines:
            for l in formatted_lines[:5]:
                formatted_cards.append({
                    "front": f"مفهوم کلیدی گزاره {l['id']} چیست؟",
                    "back": l["text"],
                    "line_ref": l["id"]
                })

        return {
            "lines": formatted_lines,
            "highlights": formatted_highlights,
            "key_terms": formatted_terms,
            "flashcards": formatted_cards
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/exam/generate")
async def generate_exam(payload: ExamGenerateRequest):
    if not payload.lines:
        raise HTTPException(status_code=400, detail="هیچ گزاره‌ای برای طراحی آزمون ارسال نشده است.")

    safe_count = max(1, min(15, payload.count))
    compact_lines = "\n".join([f"{l['id']}: {l['text']}" for l in payload.lines])
    compact_traps = "\n".join([f"Trap on {h.get('line_ids')}: {h.get('reason')}" for h in payload.highlights if h.get("type") == "trap"])

    user_prompt = f"""Style: Konkur (National Entrance Exam - high focus on traps & qualifiers)
Question Count: {safe_count}

Grounded Lines:
{compact_lines}

Known Traps:
{compact_traps if compact_traps else 'None'}"""

    estimated_tokens = max(800, min(2048, safe_count * 220))

    try:
        raw_result = await openrouter_service.chat_completion_json(
            system_prompt=EXAM_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=0.2,
            max_tokens=estimated_tokens
        )
        formatted_questions = _parse_questions(raw_result.get("q") or raw_result.get("questions") or [])
        return {"style": "konkur", "total": len(formatted_questions), "questions": formatted_questions}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/exam/remedial")
async def generate_remedial_exam(payload: RemedialExamRequest):
    if not payload.weak_lines:
        raise HTTPException(status_code=400, detail="هیچ خط قرمزی (نقطه ضعف) برای آزمون جبرانی یافت نشد.")

    safe_count = max(1, min(10, payload.count))
    compact_weak = "\n".join([f"{l['id']}: {l['text']}" for l in payload.weak_lines])
    prev_context = "\n".join(payload.previous_traps) if payload.previous_traps else "None"

    user_prompt = f"""Target Weak Lines (Red Lines):
{compact_weak}

Previous Traps Failed/Doubted by Student:
{prev_context}

Generate {safe_count} NEW remedial Konkur questions covering these exact weak lines from a different angle."""

    estimated_tokens = max(800, min(2048, safe_count * 240))

    try:
        # دمای بالاتر (0.65) برای تنوع و تغییر زاویه دید سوالات جبرانی طبق نقشه فاز ۵
        raw_result = await openrouter_service.chat_completion_json(
            system_prompt=REMEDIAL_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=0.65,
            max_tokens=estimated_tokens
        )
        formatted_questions = _parse_questions(raw_result.get("q") or raw_result.get("questions") or [])
        return {"mode": "remedial", "total": len(formatted_questions), "questions": formatted_questions}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))