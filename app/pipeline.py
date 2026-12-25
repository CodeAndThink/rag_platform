import asyncio
import json
import logging
import re

from app.config import ROOT, Settings, load_config
from app.groq import GroqClient, ModelUnavailable
from app.answer_stream import AnswerStreamDecoder
from app.language import detect
from app.retrieval import LocalModels, source_excerpt
from app.schemas import Citation, QueryResponse
from app.storage import Repository
from app.verification import EvidenceVerifier


def insufficient_message(language: str | None, structured: bool = False) -> str:
    if language in (None, "vi"):
        return f"Xin lỗi, {'dữ liệu' if structured else 'tài liệu'} hiện có chưa đủ căn cứ để trả lời."
    return f"Sorry, the available {'data does' if structured else 'documents do'} not contain enough evidence to answer."


def without_ids(answer: str, ids) -> str:
    """Remove source IDs that the model copied into the text. Readers get the sources as citations."""
    if not ids:
        return answer
    known = "(?:" + "|".join(map(re.escape, ids)) + ")"
    listed = rf"(?:source_ids?\s*[:=]?\s*)?{known}(?:\s*[,;]\s*{known})*"
    return re.sub(rf"[ \t]*(?:\[{listed}\]|\({listed}\)|{listed})", "", answer)


def real_line_breaks(answer: str) -> str:
    """Repair an answer whose line breaks the model escaped twice, so that readers do not see \\n as text."""
    if "\n" in answer:
        return answer

    def repair(match):
        following = answer[match.end():match.end() + 1]
        # A single one before a small letter, a quote or a backtick can be LaTeX, a path or code.
        single = match[0] == "\\n"
        return match[0] if single and (following.islower() or following in tuple("`'\"")) else match[0].replace("\\n", "\n")

    return re.sub(r"(?:\\n)+", repair, answer)


class Pipeline:
    def __init__(self):
        settings = Settings()
        self.models_config = load_config("models.yaml")
        self.config = load_config("retrieval.yaml")
        self.llm = GroqClient(settings.groq_api_key, self.models_config)
        self.local = LocalModels(self.config)
        self.repo = Repository(settings.database_url)
        self.verification = load_config("verification.yaml")
        self.verifier = EvidenceVerifier(self.llm, self.prompt("evidence_judge"), self.verification["judge_attempts"])

    def prompt(self, alias: str) -> str:
        return (ROOT / self.models_config["models"][alias]["prompt"]).read_text(encoding="utf-8")

    @staticmethod
    def token_count(question: str) -> int:
        import tiktoken
        return len(tiktoken.get_encoding("o200k_harmony").encode(question, disallowed_special=()))

    async def query(self, question: str, trace_id: str, filters: dict | None = None,
                    on_delta=None, include_private: bool = False) -> QueryResponse:
        language = detect(question)

        def insufficient():
            return QueryResponse(status="insufficient_evidence",
                                 answer=insufficient_message(language),
                                 trace_id=trace_id)

        if self.config["allowed_domains"] and not await self.in_scope(question):
            return insufficient()

        rows = await self.search(question, language, filters, include_private)
        selected = await self.select_context(rows, include_private)
        if not selected:
            return insufficient()
        context = [{"source_id": row["id"], "text": row["content"]} for row in selected]
        messages = [
            {"role": "system", "content": self.prompt("rag_answer")},
            {"role": "user", "content": json.dumps({"question": question, "question_language": language, "context": context},
                                                    ensure_ascii=False)},
        ]
        by_id = {row["id"]: row for row in selected}
        if not self.verification["enabled"] and on_delta is not None:
            result = await self.stream_answer(question, language, context, messages, on_delta)
        else:
            result = self.parse_answer(await self.llm.complete("rag_answer", messages), by_id)
            if result and self.verification["enabled"]:
                result = await self.verified(question, result, messages, by_id)
            if result and on_delta is not None:
                await on_delta(result[0])
        if not result:
            return insufficient()
        answer, ids = result
        citations = [
            Citation(document_id=by_id[source]["document_id"],
                     document_name=by_id[source]["name"], page=by_id[source]["page"],
                     chunk_id=source, excerpt=source_excerpt(by_id[source]["content"], question, answer))
            for source in ids
        ]
        return QueryResponse(status="answered", answer=answer, citations=citations, trace_id=trace_id)

    async def search(self, question: str, language: str | None, filters: dict | None,
                     include_private: bool) -> list[dict]:
        """Return passages, best first. A question that is not in English is also searched for in English."""
        config, questions = self.config, [question]
        if config["rerank_enabled"] and config.get("translate_question") and language != "en":
            english = await self.in_english(question)
            if english:
                questions.append(english)
                # Separate places, because one language would otherwise push out the passages of the other.
                config = {**config, "rerank_top_k": config["translation_top_k"]}
        vectors = await asyncio.to_thread(self.local.embed, questions)
        found = [await asyncio.to_thread(self.repo.retrieve, text, vector, config, filters,
                                         include_private=include_private)
                 for text, vector in zip(questions, vectors, strict=True)]
        if not config["rerank_enabled"] or not any(found):
            return found[0]
        return await asyncio.to_thread(self.local.rerank_searches, [
            (text, rows[:config["rerank_top_k"]]) for text, rows in zip(questions, found)])

    async def in_english(self, question: str) -> str | None:
        """Translate for the search only. A failure must not stop the answer, so it returns None."""
        try:
            output = await asyncio.wait_for(self.llm.complete("query_translation", [
                {"role": "system", "content": self.prompt("query_translation")},
                {"role": "user", "content": question}], json_mode=False), self.config["translation_timeout_seconds"])
        except (ModelUnavailable, TimeoutError) as exc:
            logging.getLogger(__name__).warning("question not translated code=%s",
                                                getattr(exc, "code", "TRANSLATION_TIMEOUT"))
            return None
        english = " ".join((output or "").split())
        return english if english and english != question else None

    async def in_scope(self, question: str) -> bool:
        """Ask the classifier. Only needed when the system is limited to some domains."""
        output = await self.llm.complete("router_fast", [
            {"role": "system", "content": self.prompt("router_fast")},
            {"role": "user", "content": json.dumps(
                {"question": question, "allowed_domains": self.config["allowed_domains"]}, ensure_ascii=False)}])
        try:
            return json.loads(output)["intent"] == "in_scope"
        except (ValueError, KeyError, TypeError):
            return False

    async def select_context(self, rows: list[dict], include_private: bool = False) -> list[dict]:
        """Expand the best rows with their surrounding passage, within the context size limit."""
        seeds = rows[:self.config["context_top_k"]]
        candidates = []
        seen_ids = set()
        seen_pages = set()
        for row in seeds:
            page_key = (row["document_id"], row.get("parent_id") or row["page"])
            page_rows = [row]
            if self.config.get("expand_page_context") and page_key not in seen_pages:
                page_rows += await asyncio.to_thread(
                    self.repo.page_chunks, row, self.config["embedding_model"],
                    include_private=include_private)
            seen_pages.add(page_key)
            for candidate in page_rows:
                if candidate["id"] not in seen_ids:
                    candidates.append(candidate)
                    seen_ids.add(candidate["id"])
        # The best rows get room first. Otherwise a long page around the first one can push the others out.
        best = {row["id"] for row in seeds}
        kept = set()
        remaining = self.config["context_max_chars"]
        for row in sorted(candidates, key=lambda row: row["id"] not in best):
            if len(row["content"]) <= remaining:
                kept.add(row["id"])
                remaining -= len(row["content"])
        return [row for row in candidates if row["id"] in kept]

    @staticmethod
    def parse_answer(output: str, by_id: dict, clean: bool = True) -> tuple[str, list[str]] | None:
        """Return the answer and its source IDs, or None when it is unusable or has no known source."""
        try:
            result = json.loads(output)
            status, answer, ids = result["status"], result["answer"], result["source_ids"]
        except (ValueError, KeyError, TypeError):
            return None
        if (status != "answered" or not isinstance(answer, str) or not answer.strip()
                or not isinstance(ids, list) or not ids
                or not all(isinstance(source, str) and source in by_id for source in ids)):
            return None
        if clean:
            answer = without_ids(real_line_breaks(answer), by_id)
        return (answer, list(dict.fromkeys(ids))) if answer.strip() else None

    async def verified(self, question: str, result: tuple[str, list[str]], messages: list[dict],
                       by_id: dict) -> tuple[str, list[str]] | None:
        """Return an answer whose every statement is supported, rewriting it a limited number of times."""
        for attempt in range(self.verification["max_regenerations"] + 1):
            answer, ids = result
            unsupported = await self.verifier.unsupported(question, answer, [by_id[item]["content"] for item in ids])
            logging.getLogger(__name__).info("verification attempt=%d unsupported=%d", attempt, len(unsupported))
            if not unsupported:
                return result
            if attempt == self.verification["max_regenerations"]:
                return None
            feedback = {"instruction": "Các phát biểu trong unsupported_claims không được nguồn đã trích dẫn chứng minh. "
                                       "Viết lại câu trả lời chỉ gồm nội dung có căn cứ và trích đúng nguồn. "
                                       "Nếu không còn đủ căn cứ, trả insufficient_evidence.",
                        "unsupported_claims": unsupported}
            result = self.parse_answer(await self.llm.complete("rag_answer", [
                *messages, {"role": "assistant", "content": json.dumps(
                    {"status": "answered", "source_ids": ids, "answer": answer}, ensure_ascii=False)},
                {"role": "user", "content": json.dumps(feedback, ensure_ascii=False)}]), by_id)
            if not result:
                return None

    async def stream_answer(self, question: str, language: str | None, context: list[dict], messages: list[dict],
                            on_delta) -> tuple[str, list[str]] | None:
        """Send text as the model writes it. Only used when verification is off."""
        source_text = "\n\n".join(f"Source ID: {item['source_id']}\n{item['text']}" for item in context)
        messages = [messages[0], {"role": "user", "content": (
            f"Question language: {language or 'same as the question'}\nQuestion: {question}\n\nSources:\n{source_text}")}]
        known = {item["source_id"] for item in context}
        decoder = AnswerStreamDecoder(known)
        async for fragment in self.llm.stream_complete("rag_answer", messages):
            delta = decoder.feed(fragment)
            if delta:
                await on_delta(delta)
        result = self.parse_answer(decoder.buffer, dict.fromkeys(known), clean=False)
        if decoder.emitted and (not result or not result[0].startswith(decoder.emitted)):
            raise ModelUnavailable("Câu trả lời trong luồng không hoàn chỉnh", "UPSTREAM_BAD_RESPONSE")
        return result
