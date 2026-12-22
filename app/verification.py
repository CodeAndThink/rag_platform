"""Check that every statement in an answer is supported by the cited passages."""
import json
import logging

from app.groq import ModelUnavailable

VERDICTS = {"supported", "unsupported", "unclear"}


def parse_claims(raw: str, source_ids: set[str]) -> list[dict] | None:
    """Return the judged claims, or None when the output cannot be trusted."""
    try:
        claims = json.loads(raw)["claims"]
    except (ValueError, KeyError, TypeError):
        return None
    if not isinstance(claims, list) or not claims:
        return None
    for item in claims:
        if not isinstance(item, dict) or not isinstance(item.get("claim"), str) or item.get("verdict") not in VERDICTS:
            return None
        cited = item.get("source_ids")
        if not isinstance(cited, list) or not all(isinstance(value, str) and value in source_ids for value in cited):
            return None
        if item["verdict"] == "supported" and not cited:
            return None
    return claims


class EvidenceVerifier:
    def __init__(self, llm, prompt: str, attempts: int):
        self.llm = llm
        self.prompt = prompt
        self.attempts = max(1, attempts)

    async def unsupported(self, question: str, answer: str, passages: list[str]) -> list[str]:
        """Return statements without support. Fails closed when no valid judgement is available."""
        sources = {f"S{index}": text for index, text in enumerate(passages, 1)}
        messages = [
            {"role": "system", "content": self.prompt},
            {"role": "user", "content": json.dumps({
                "question": question, "answer": answer,
                "context": [{"source_id": key, "text": text} for key, text in sources.items()]}, ensure_ascii=False)},
        ]
        for _ in range(self.attempts):
            try:
                raw = await self.llm.complete("evidence_judge", messages)
            except ModelUnavailable as exc:
                if exc.code != "UPSTREAM_BAD_RESPONSE":
                    raise
                continue
            claims = parse_claims(raw, set(sources))
            if claims is not None:
                return [item["claim"] for item in claims if item["verdict"] != "supported"]
        logging.getLogger(__name__).error("Evidence judge returned no valid result")
        raise ModelUnavailable("Bộ kiểm tra căn cứ trả kết quả không hợp lệ", "UPSTREAM_BAD_RESPONSE")
