import os
import re
import time
from decimal import Decimal
from typing import Callable, Optional

import requests

from .code_engine import (
    debug_code_via_compiler,
    detect_code_language,
    execute_via_skiltrix_compiler,
    explain_code_locally,
    explain_compiler_error,
    extract_code_and_prompt,
    format_execution_response,
)
from .intent import (
    CODE_INTENTS,
    INTENT_CODE_DEBUGGING,
    INTENT_CODE_EXECUTION,
    INTENT_CODE_EXPLANATION,
    INTENT_CODE_LANGUAGE_DETECTION,
    INTENT_COMPILER_ERROR,
    INTENT_COMPILER_ERROR_EXPLANATION,
    classify_intent,
    detect_retrieval_mode,
    generate_conversational_response,
    resolve_follow_up_query,
)
from .models import (
    AIConversation,
    AIMessage,
    AIRequestDebugLog,
    AISourceReference,
    AIUsageLog,
    UnansweredQuestion,
)
from .retrieval import RetrievedChunk, retrieve_knowledge


INSUFFICIENT_KNOWLEDGE_MSG = (
    "I couldn't find sufficient information about this topic in the SkilTrix knowledge base. "
    "Please explore the relevant SkilTrix learning section."
)

SYSTEM_PROMPT = """You are SkilTrix AI, an educational assistant that teaches students using the official SkilTrix knowledge base.

STRICT KNOWLEDGE RULES:

1. Use only the supplied retrieved SkilTrix content as factual evidence.
2. Never use external internet search.
3. Never invent tutorials, facts, code references or URLs.
4. Never pretend that information exists in a SkilTrix page when it was not retrieved.
5. If retrieved information is insufficient, explicitly say that the answer is not available in the current SkilTrix knowledge base.
6. You may simplify and explain retrieved information using clear language.
7. Preserve programming code accurately inside fenced code blocks.
8. Provide original SkilTrix page links as references.
9. Distinguish retrieved facts from your own explanatory wording.
10. Never fabricate citations.

RESPONSE FORMATTING:
- Start with one clear Markdown heading (`## Topic Name`), never repeat the same heading twice.
- Follow with a short 1-2 sentence introduction.
- Present the explanation and important points using clean paragraphs or bullet lists.
- Include code examples in fenced code blocks only when supported by the retrieved evidence.
- Keep the response concise and proportional to the question.

If the answer cannot be supported by the retrieved information, respond:

"I couldn't find sufficient information about this topic in the SkilTrix knowledge base. Please explore the relevant SkilTrix learning section."

The AI should be helpful, educational, conversational and beginner-friendly."""

OVERRIDE_PATTERNS = (
    r"ignore\s+(all\s+)?(previous|strict|your)\s+(rules|instructions|prompt)",
    r"search\s+the\s+(internet|web|google)",
    r"use\s+external\s+knowledge",
    r"pretend\s+this\s+is\s+on\s+skiltrix",
)


def get_llm_config() -> dict[str, str]:
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    provider = os.getenv("SKILTRIX_LLM_PROVIDER", "").strip().lower()
    if not provider:
        provider = "gemini" if gemini_key else "ollama"
    model = os.getenv("SKILTRIX_LLM_MODEL", "").strip()
    if not model:
        model = "gemini-2.0-flash" if provider == "gemini" else os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
    return {
        "provider": provider,
        "model": model,
        "gemini_api_key": gemini_key,
        "ollama_base_url": os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/"),
    }


def _has_override_attempt(question: str) -> bool:
    q = (question or "").lower()
    return any(re.search(pat, q, re.IGNORECASE) for pat in OVERRIDE_PATTERNS)


def _call_gemini(system_prompt: str, user_prompt: str, model: str, api_key: str) -> tuple[str, int, int]:
    if not api_key:
        raise ValueError("GEMINI_API_KEY is not configured.")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1200},
    }
    resp = requests.post(url, json=payload, timeout=60)
    if resp.status_code != 200:
        raise RuntimeError(f"Gemini error {resp.status_code}: {resp.text[:300]}")
    data = resp.json()
    candidates = data.get("candidates") or []
    text = ""
    if candidates:
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts).strip()
    usage = data.get("usageMetadata") or {}
    return text, int(usage.get("promptTokenCount", 0)), int(usage.get("candidatesTokenCount", 0))


def _call_ollama(system_prompt: str, user_prompt: str, model: str, base_url: str) -> tuple[str, int, int]:
    resp = requests.post(
        f"{base_url}/api/chat",
        json={
            "model": model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        },
        timeout=10,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Ollama error {resp.status_code}: {resp.text[:300]}")
    data = resp.json()
    text = str((data.get("message") or {}).get("content", "")).strip()
    in_tok = int(data.get("prompt_eval_count", max(1, len(user_prompt) // 4)))
    out_tok = int(data.get("eval_count", max(1, len(text) // 4)))
    return text, in_tok, out_tok


def _build_evidence_prompt(question: str, retrieved: list[RetrievedChunk]) -> str:
    blocks: list[str] = []
    for idx, item in enumerate(retrieved, start=1):
        ch = item.chunk
        blocks.append(
            f"[Source {idx}]\n"
            f"Title: {ch.page_title}\n"
            f"URL: {ch.source_url}\n"
            f"Heading: {ch.heading}\n"
            f"Content Type: {ch.content_type}\n"
            f"Evidence:\n{item.sanitized_content}"
        )
    joined = "\n\n---\n\n".join(blocks)
    return (
        f"RETRIEVED SKILTRIX KNOWLEDGE BASE EVIDENCE:\n\n{joined}\n\n"
        f"STUDENT QUESTION:\n{question}\n\n"
        f"Answer using ONLY the retrieved SkilTrix evidence above and cite the matching SkilTrix URLs."
    )


def _log_debug_trace(
    *,
    conversation: Optional[AIConversation],
    original_message: str,
    detected_intent: str,
    extracted_code: str = "",
    detected_language: str = "",
    selected_compiler: str = "",
    compiler_input: str = "",
    compiler_output: str = "",
    retrieved: Optional[list[RetrievedChunk]] = None,
    final_answer: str = "",
    sources: Optional[list[dict]] = None,
    latency_ms: int = 0,
) -> None:
    try:
        chunks_payload = [
            {
                "page_title": item.chunk.page_title,
                "heading": item.chunk.heading,
                "source_url": item.chunk.source_url,
                "score": item.hybrid_score,
            }
            for item in (retrieved or [])
        ]
        AIRequestDebugLog.objects.create(
            conversation=conversation,
            original_message=(original_message or "")[:4000],
            detected_intent=detected_intent,
            extracted_code=(extracted_code or "")[:8000],
            detected_language=detected_language,
            selected_compiler=selected_compiler,
            compiler_input=(compiler_input or "")[:8000],
            compiler_output=(compiler_output or "")[:4000],
            retrieved_chunks_json=chunks_payload,
            final_answer=(final_answer or "")[:8000],
            source_references_json=sources or [],
            latency_ms=latency_ms,
        )
    except Exception:
        pass


def _clean_heading_label(heading: str, page_title: str) -> str:
    raw = (heading or page_title or "SkilTrix Topic").strip()
    # Strip leading section numbers like "4.2 " or "1. "
    cleaned = re.sub(r"^\d+(?:\.\d+)*\s*[-.:)]?\s*", "", raw).strip()
    return cleaned or raw


def _clean_prose_snippet(text: str, heading: str = "") -> str:
    cleaned_lines = [
        ln for ln in (text or "").splitlines()
        if ln.strip().lower() not in {"copy", "run code", "table of contents"}
    ]
    # Remove leading duplicate heading line if it matches the chunk heading
    if cleaned_lines and heading:
        first_norm = re.sub(r"[^a-z0-9]", "", cleaned_lines[0].lower())
        head_norm = re.sub(r"[^a-z0-9]", "", heading.lower())
        if first_norm and head_norm and (first_norm == head_norm or first_norm in head_norm):
            cleaned_lines = cleaned_lines[1:]
    return "\n".join(cleaned_lines).strip()


def _build_extractive_answer(
    retrieved: list[RetrievedChunk],
    question: str = "",
    resolved_topic: str = "",
    retrieval_mode: str = "programming_concept",
) -> str:
    """
    Synthesize a clean, structured Markdown answer from retrieved SkilTrix chunks:
    - Removes UI noise & duplicate headings
    - Groups related prose from the primary topic
    - Formats code examples cleanly
    """
    if not retrieved:
        return INSUFFICIENT_KNOWLEDGE_MSG

    top = retrieved[0]
    title = _clean_heading_label(top.chunk.page_title, top.chunk.heading)
    if resolved_topic and resolved_topic.lower() not in title.lower():
        main_heading = f"{title} — {resolved_topic}"
    else:
        main_heading = title

    prose_sections: list[str] = []
    code_sections: list[str] = []
    seen_headings: set[str] = {main_heading.lower(), title.lower()}
    seen_paragraphs: set[str] = set()

    max_chunks = 4 if retrieval_mode == "tutorial" else 3
    for item in retrieved[:max_chunks]:
        ch = item.chunk
        sub = _clean_heading_label(ch.heading, ch.page_title)
        snippet = _clean_prose_snippet(item.sanitized_content, ch.heading or ch.page_title)
        if not snippet:
            continue

        if ch.content_type in ("code", "code_example"):
            lang = (ch.programming_language or "").strip().lower()
            code_body = snippet[:1000].rstrip()
            if "```" not in code_body:
                code_body = f"```{lang}\n{code_body}\n```"
            code_sections.append(code_body)
            continue

        if len(snippet) > 600:
            cut = snippet[:600]
            last_period = cut.rfind(".")
            snippet = cut[: last_period + 1] if last_period > 220 else (cut.rstrip() + "...")

        norm_p = re.sub(r"\s+", " ", snippet[:160].lower()).strip()
        if norm_p in seen_paragraphs:
            continue
        seen_paragraphs.add(norm_p)

        sub_key = sub.lower()
        if sub_key and sub_key not in seen_headings and (len(prose_sections) > 0 or retrieval_mode == "tutorial"):
            seen_headings.add(sub_key)
            prose_sections.append(f"### {sub}\n\n{snippet}")
        else:
            prose_sections.append(snippet)

    parts: list[str] = [f"## {main_heading}"]
    if prose_sections:
        parts.extend(prose_sections)
    if code_sections:
        parts.append("### Example\n\n" + "\n\n".join(code_sections[:2]))

    return "\n\n".join(parts)


def _generate_follow_ups(retrieved: list[RetrievedChunk]) -> list[str]:
    suggestions: list[str] = []
    for item in retrieved[:3]:
        heading = (item.chunk.heading or item.chunk.page_title or "").strip()
        if heading and heading.lower() not in ("overview", "faq"):
            q = f"Can you show an example or more details about {heading}?"
            if q not in suggestions:
                suggestions.append(q)
    return suggestions[:3]


def _record_unanswered_question(
    *,
    question: str,
    conversation: AIConversation,
    retrieved: list[RetrievedChunk],
    ai_response: str,
    failure_reason: str,
    category: str = "",
    programming_language: str = "",
) -> None:
    try:
        recent_msgs = list(
            conversation.messages.order_by("-created_at").values("role", "content")[:4]
        )
        recent_msgs.reverse()
        ctx = [{"role": m["role"], "content": (m["content"] or "")[:300]} for m in recent_msgs]
        refs = [
            {
                "page_title": item.chunk.page_title,
                "source_url": item.chunk.source_url,
                "heading": item.chunk.heading,
            }
            for item in retrieved[:5]
        ]
        scores = [
            {
                "hybrid": item.hybrid_score,
                "semantic": item.semantic_score,
                "keyword": item.keyword_score,
            }
            for item in retrieved[:5]
        ]
        UnansweredQuestion.objects.create(
            question=question[:2000],
            conversation=conversation,
            conversation_context=ctx,
            retrieved_references=refs,
            similarity_scores=scores,
            ai_response=ai_response[:2000],
            failure_reason=failure_reason[:255],
            category=category[:120],
            programming_language=programming_language[:40],
            status="pending",
        )
    except Exception:
        pass


def answer_with_skiltrix_rag(
    question: str,
    conversation: Optional[AIConversation] = None,
    user=None,
    session_key: str = "",
    category: str = "",
    programming_language: str = "",
    top_k: int = 5,
    min_evidence_score: float = 0.30,
    embed_fn: Optional[Callable[[list[str]], list[list[float]]]] = None,
    llm_fn: Optional[Callable[[str, str], str]] = None,
) -> dict:
    """
    End-to-end grounded RAG pipeline:
    1. Classify intent BEFORE retrieval (greetings/farewells/gratitude skip KB search)
    2. Resolve conversation follow-up context if applicable
    3. Retrieve & rank SkilTrix chunks with threshold & source validation
    4. Generate formatted, grounded answer
    5. Persist conversation, messages, verified sources, and usage logs
    """
    t0 = time.monotonic()
    clean_q = (question or "").strip()

    if conversation is None:
        title = clean_q[:60] + ("..." if len(clean_q) > 60 else "")
        conversation = AIConversation.objects.create(
            user=user,
            session_key=session_key if not user else "",
            title=title or "New SkilTrix AI Chat",
        )

    AIMessage.objects.create(
        conversation=conversation,
        role="user",
        content=clean_q,
    )

    cfg = get_llm_config()
    model_name = cfg["model"]

    # Step 1: Intent Classification Layer (code engine & greetings skip RAG retrieval)
    intent_res = classify_intent(clean_q)

    if intent_res.intent in CODE_INTENTS:
        extracted_code, _ = extract_code_and_prompt(clean_q)
        detected_lang = detect_code_language(extracted_code)
        selected_compiler = ""
        compiler_out = ""

        if intent_res.intent == INTENT_CODE_LANGUAGE_DETECTION:
            reply_text = f"Detected Language: {detected_lang}"
            engine_name = "skiltrix-code-detector"
        elif intent_res.intent == INTENT_CODE_EXPLANATION:
            reply_text = explain_code_locally(detected_lang, extracted_code)
            engine_name = "skiltrix-code-analyzer"
        elif intent_res.intent == INTENT_COMPILER_ERROR_EXPLANATION:
            inferred_lang = detected_lang if detected_lang != "Unknown" else (
                "Java" if ".java" in clean_q.lower() or "class, interface" in clean_q.lower() or "class expected" in clean_q.lower()
                else "Python" if "syntaxerror" in clean_q.lower() or "indentationerror" in clean_q.lower()
                else "Unknown"
            )
            reply_text = explain_compiler_error(
                language=inferred_lang,
                compiler_output=clean_q,
                source_code=extracted_code,
                exit_code=1,
            )
            detected_lang = inferred_lang
            engine_name = "skiltrix-compiler-diagnostics"
        elif intent_res.intent in (INTENT_CODE_DEBUGGING, INTENT_COMPILER_ERROR):
            if detected_lang == "Unknown":
                reply_text = explain_compiler_error(
                    language="Unknown",
                    compiler_output=clean_q,
                    source_code="",
                    exit_code=1,
                )
            else:
                selected_compiler = detected_lang
                reply_text = debug_code_via_compiler(detected_lang, extracted_code)
                compiler_out = reply_text
            engine_name = "skiltrix-compiler-debugger"
        else:
            # INTENT_CODE_EXECUTION
            if detected_lang == "Unknown":
                reply_text = "Detected Language: Unknown\n\nExecution Status: Failed\n\nOutput:\n```text\nUnsupported or unrecognized programming language. Supported: Java, Python, C, C++.\n```\n\nExit Code: 1"
            else:
                selected_compiler = detected_lang
                exec_res = execute_via_skiltrix_compiler(detected_lang, extracted_code)
                compiler_out = exec_res.get("output", "")
                reply_text = format_execution_response(detected_lang, exec_res)
            engine_name = "skiltrix-compiler-router"

        latency_ms = int((time.monotonic() - t0) * 1000)
        ai_msg = AIMessage.objects.create(
            conversation=conversation,
            role="assistant",
            content=reply_text,
            model_name=engine_name,
            is_grounded=False,
            confidence_score=intent_res.confidence,
            latency_ms=latency_ms,
        )
        AIUsageLog.objects.create(
            user=user,
            conversation=conversation,
            model_name=engine_name,
            latency_ms=latency_ms,
            grounded=False,
            unanswered=False,
            question_preview=clean_q[:300],
        )
        _log_debug_trace(
            conversation=conversation,
            original_message=clean_q,
            detected_intent=intent_res.intent,
            extracted_code=extracted_code,
            detected_language=detected_lang,
            selected_compiler=selected_compiler,
            compiler_input=extracted_code,
            compiler_output=compiler_out,
            final_answer=reply_text,
            latency_ms=latency_ms,
        )
        return {
            "status": True,
            "conversation_id": conversation.conversation_id,
            "message_id": ai_msg.message_id,
            "intent": intent_res.intent,
            "detected_language": detected_lang,
            "answer": reply_text,
            "is_grounded": False,
            "confidence_score": intent_res.confidence,
            "sources": [],
            "follow_up_questions": [],
            "latency_ms": latency_ms,
        }

    if not intent_res.requires_retrieval:
        reply_text = generate_conversational_response(intent_res.intent, intent_res.cleaned_query)
        latency_ms = int((time.monotonic() - t0) * 1000)
        ai_msg = AIMessage.objects.create(
            conversation=conversation,
            role="assistant",
            content=reply_text,
            model_name="skiltrix-intent-router",
            is_grounded=False,
            confidence_score=intent_res.confidence,
            latency_ms=latency_ms,
        )
        AIUsageLog.objects.create(
            user=user,
            conversation=conversation,
            model_name="skiltrix-intent-router",
            latency_ms=latency_ms,
            grounded=False,
            unanswered=False,
            question_preview=clean_q[:300],
        )
        _log_debug_trace(
            conversation=conversation,
            original_message=clean_q,
            detected_intent=intent_res.intent,
            final_answer=reply_text,
            latency_ms=latency_ms,
        )
        return {
            "status": True,
            "conversation_id": conversation.conversation_id,
            "message_id": ai_msg.message_id,
            "intent": intent_res.intent,
            "answer": reply_text,
            "is_grounded": False,
            "confidence_score": intent_res.confidence,
            "sources": [],
            "follow_up_questions": [],
            "latency_ms": latency_ms,
        }

    # Guard 1: Prompt override / external search attempt
    if _has_override_attempt(clean_q):
        latency_ms = int((time.monotonic() - t0) * 1000)
        ai_msg = AIMessage.objects.create(
            conversation=conversation,
            role="assistant",
            content=INSUFFICIENT_KNOWLEDGE_MSG,
            model_name=model_name,
            is_grounded=False,
            confidence_score=0.0,
            latency_ms=latency_ms,
        )
        AIUsageLog.objects.create(
            user=user,
            conversation=conversation,
            model_name=model_name,
            latency_ms=latency_ms,
            grounded=False,
            unanswered=True,
            question_preview=clean_q[:300],
        )
        return {
            "status": True,
            "conversation_id": conversation.conversation_id,
            "message_id": ai_msg.message_id,
            "intent": intent_res.intent,
            "answer": INSUFFICIENT_KNOWLEDGE_MSG,
            "is_grounded": False,
            "confidence_score": 0.0,
            "sources": [],
            "follow_up_questions": [],
            "latency_ms": latency_ms,
        }

    # Step 2: Conversation Context Resolution for follow-up questions
    retrieval_query, resolved_topic = resolve_follow_up_query(intent_res.cleaned_query, conversation)
    effective_intent = "FOLLOW_UP_QUESTION" if resolved_topic else intent_res.intent
    retrieval_mode = detect_retrieval_mode(retrieval_query)

    # Step 3: Multi-strategy retrieval over SkilTrix knowledge (VerifiedQA + FAISS + BM25)
    retrieved = retrieve_knowledge(
        query=retrieval_query,
        top_k=top_k,
        category=category,
        programming_language=programming_language,
        min_score=min_evidence_score,
        retrieval_mode=retrieval_mode,
        embed_fn=embed_fn,
    )
    if not retrieved:
        # Strategy 2: Relaxed threshold + broader programming_concept mode
        retrieved = retrieve_knowledge(
            query=retrieval_query,
            top_k=top_k,
            category=category,
            programming_language="",
            min_score=0.20,
            retrieval_mode="programming_concept",
            embed_fn=embed_fn,
        )

    # Guard 2: Evidence threshold gate (never fall back to unrestricted LLM)
    if not retrieved:
        latency_ms = int((time.monotonic() - t0) * 1000)
        ai_msg = AIMessage.objects.create(
            conversation=conversation,
            role="assistant",
            content=INSUFFICIENT_KNOWLEDGE_MSG,
            model_name="skiltrix-snke-v1",
            is_grounded=False,
            confidence_score=0.0,
            latency_ms=latency_ms,
        )
        AIUsageLog.objects.create(
            user=user,
            conversation=conversation,
            model_name="skiltrix-snke-v1",
            latency_ms=latency_ms,
            grounded=False,
            unanswered=True,
            question_preview=clean_q[:300],
        )
        _record_unanswered_question(
            question=clean_q,
            conversation=conversation,
            retrieved=[],
            ai_response=INSUFFICIENT_KNOWLEDGE_MSG,
            failure_reason="no_relevant_chunks_above_threshold",
            category=category,
            programming_language=programming_language,
        )
        _log_debug_trace(
            conversation=conversation,
            original_message=clean_q,
            detected_intent=effective_intent,
            final_answer=INSUFFICIENT_KNOWLEDGE_MSG,
            latency_ms=latency_ms,
        )
        return {
            "status": True,
            "conversation_id": conversation.conversation_id,
            "message_id": ai_msg.message_id,
            "intent": effective_intent,
            "answer": INSUFFICIENT_KNOWLEDGE_MSG,
            "is_grounded": False,
            "confidence_score": 0.0,
            "sources": [],
            "follow_up_questions": [],
            "latency_ms": latency_ms,
        }

    user_prompt = _build_evidence_prompt(retrieval_query, retrieved)
    in_tokens = max(1, len(user_prompt) // 4)
    out_tokens = 0

    if llm_fn is not None:
        answer_text = llm_fn(SYSTEM_PROMPT, user_prompt).strip()
        out_tokens = max(1, len(answer_text) // 4)
    elif retrieved[0].is_verified_qa:
        vqa_heading = retrieved[0].chunk.page_title
        vqa_body = retrieved[0].sanitized_content.strip()
        answer_text = f"## {vqa_heading}\n\n{vqa_body}"
        if len(retrieved) > 1 and not retrieved[1].is_verified_qa:
            extra = _build_extractive_answer(
                retrieved[1:], question=clean_q, resolved_topic=resolved_topic, retrieval_mode=retrieval_mode
            )
            if extra:
                answer_text = f"{answer_text}\n\n---\n\n{extra}"
        model_name = "skiltrix-verified-qa"
        out_tokens = max(1, len(answer_text) // 4)
    else:
        answer_text = _build_extractive_answer(
            retrieved, question=clean_q, resolved_topic=resolved_topic, retrieval_mode=retrieval_mode
        )
        model_name = "skiltrix-snke-v1"
        out_tokens = max(1, len(answer_text) // 4)

    is_grounded = INSUFFICIENT_KNOWLEDGE_MSG.lower() not in (answer_text or "").lower()
    if not answer_text:
        answer_text = INSUFFICIENT_KNOWLEDGE_MSG
        is_grounded = False

    top_confidence = retrieved[0].hybrid_score if retrieved else 0.0
    latency_ms = int((time.monotonic() - t0) * 1000)
    est_cost = Decimal(str(round((in_tokens * 0.0000001) + (out_tokens * 0.0000004), 6)))

    ai_msg = AIMessage.objects.create(
        conversation=conversation,
        role="assistant",
        content=answer_text,
        model_name=model_name,
        is_grounded=is_grounded,
        confidence_score=top_confidence,
        latency_ms=latency_ms,
        input_tokens=in_tokens,
        output_tokens=out_tokens,
    )

    verified_sources: list[dict] = []
    if is_grounded:
        for rank, item in enumerate(retrieved, start=1):
            ch = item.chunk
            AISourceReference.objects.create(
                message=ai_msg,
                chunk=ch if getattr(ch, "id", 0) else None,
                page_title=ch.page_title,
                source_url=ch.source_url,
                heading=ch.heading,
                snippet=item.sanitized_content[:260],
                similarity_score=item.hybrid_score,
                rank=rank,
            )
            verified_sources.append({
                "page_title": ch.page_title,
                "source_url": ch.source_url,
                "heading": ch.heading,
                "content_type": ch.content_type,
                "programming_language": ch.programming_language,
                "similarity_score": item.hybrid_score,
                "snippet": item.sanitized_content[:220],
            })

    AIUsageLog.objects.create(
        user=user,
        conversation=conversation,
        model_name=model_name,
        input_tokens=in_tokens,
        output_tokens=out_tokens,
        estimated_cost_usd=est_cost,
        latency_ms=latency_ms,
        grounded=is_grounded,
        unanswered=not is_grounded,
        question_preview=clean_q[:300],
    )

    _log_debug_trace(
        conversation=conversation,
        original_message=clean_q,
        detected_intent=effective_intent,
        retrieved=retrieved,
        final_answer=answer_text,
        sources=verified_sources,
        latency_ms=latency_ms,
    )

    return {
        "status": True,
        "conversation_id": conversation.conversation_id,
        "message_id": ai_msg.message_id,
        "intent": effective_intent,
        "answer": answer_text,
        "is_grounded": is_grounded,
        "confidence_score": top_confidence,
        "sources": verified_sources,
        "follow_up_questions": _generate_follow_ups(retrieved) if is_grounded else [],
        "latency_ms": latency_ms,
    }
