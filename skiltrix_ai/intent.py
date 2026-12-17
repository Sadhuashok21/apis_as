import re
from dataclasses import dataclass
from typing import Optional

from .code_engine import extract_code_and_prompt

# Intent categories required by SkilTrix AI
INTENT_GREETING = "GREETING"
INTENT_FAREWELL = "FAREWELL"
INTENT_GRATITUDE = "GRATITUDE"
INTENT_GENERAL_CONVERSATION = "GENERAL_CONVERSATION"
INTENT_EDUCATIONAL_QUESTION = "EDUCATIONAL_QUESTION"
INTENT_PROGRAMMING_QUESTION = "PROGRAMMING_QUESTION"
INTENT_COMPILER_QUESTION = "COMPILER_QUESTION"
INTENT_FAQ = "FAQ"
INTENT_FAQ_QUESTION = "FAQ_QUESTION"
INTENT_COURSE_RECOMMENDATION = "COURSE_RECOMMENDATION"
INTENT_DSA_ASSISTANCE = "DSA_ASSISTANCE"
INTENT_FOLLOW_UP_QUESTION = "FOLLOW_UP_QUESTION"
INTENT_UNKNOWN = "UNKNOWN"

# Code-submission intents (handled by Code Detection & Compiler Engine, NOT RAG)
INTENT_CODE_LANGUAGE_DETECTION = "CODE_LANGUAGE_DETECTION"
INTENT_CODE_EXECUTION = "CODE_EXECUTION"
INTENT_CODE_EXPLANATION = "CODE_EXPLANATION"
INTENT_CODE_DEBUGGING = "CODE_DEBUGGING"
INTENT_COMPILER_ERROR = "COMPILER_ERROR"
INTENT_COMPILER_ERROR_EXPLANATION = "COMPILER_ERROR_EXPLANATION"

CODE_INTENTS = {
    INTENT_CODE_LANGUAGE_DETECTION,
    INTENT_CODE_EXECUTION,
    INTENT_CODE_EXPLANATION,
    INTENT_CODE_DEBUGGING,
    INTENT_COMPILER_ERROR,
    INTENT_COMPILER_ERROR_EXPLANATION,
}

CONVERSATIONAL_INTENTS = {
    INTENT_GREETING,
    INTENT_FAREWELL,
    INTENT_GRATITUDE,
    INTENT_GENERAL_CONVERSATION,
}

KNOWLEDGE_INTENTS = {
    INTENT_EDUCATIONAL_QUESTION,
    INTENT_PROGRAMMING_QUESTION,
    INTENT_COMPILER_QUESTION,
    INTENT_FAQ_QUESTION,
    INTENT_COURSE_RECOMMENDATION,
    INTENT_DSA_ASSISTANCE,
}


@dataclass
class IntentResult:
    intent: str
    cleaned_query: str
    requires_retrieval: bool
    confidence: float


_GREETING_EXACT = {
    "hi", "hii", "hiii", "hello", "helo", "hey", "heyy", "yo", "sup",
    "hola", "namaste", "greetings", "hi there", "hello there", "hey there",
    "good morning", "good afternoon", "good evening", "good night",
    "gm", "good day", "morning", "evening",
}

_FAREWELL_EXACT = {
    "bye", "bye bye", "goodbye", "good bye", "see you", "see ya",
    "take care", "cya", "catch you later", "talk to you later", "later",
}

_GRATITUDE_EXACT = {
    "thank you", "thanks", "thanks a lot", "thank you so much",
    "thank u", "thx", "ty", "tysm", "appreciate it", "much appreciated",
    "thanks for the help", "thank you for your help",
}

_GENERAL_CONVO_PATTERNS = (
    r"^(how are you|how are u|how r u|how is it going|hows it going|how do you do)\b",
    r"^(who are you|what are you|what is your name|what can you do|help me)\b",
    r"^(nice to meet you|good to meet you)\b",
    r"^(ok|okay|k|cool|nice|great|awesome|got it|understood|sounds good|alright)$",
)

_COMPILER_KEYWORDS = {
    "compiler", "compile", "compilation", "syntax error", "runtime error",
    "segmentation fault", "segfault", "traceback", "stack trace", "gcc", "g++",
    "javac", "jdk", "stdin", "stdout", "stderr", "exit code", "linker",
    "debug", "debugger", "ide", "codelab",
}

_PROGRAMMING_KEYWORDS = {
    "python", "java", "c", "cpp", "c++", "javascript", "typescript", "sql",
    "html", "css", "php", "go", "rust", "kotlin", "swift", "ruby", "csharp",
    "code", "program", "programming", "algorithm", "algorithms", "dsa",
    "data structure", "binary search", "linear search", "sorting", "recursion",
    "inheritance", "polymorphism", "encapsulation", "abstraction", "class",
    "object", "function", "method", "variable", "loop", "array", "list",
    "dictionary", "hashmap", "linked list", "tree", "graph", "stack", "queue",
    "time complexity", "space complexity", "big o", "exception", "thread",
    "recyclerview", "android", "django", "react", "api", "database", "join",
}

_DSA_KEYWORDS = {
    "dsa", "data structure", "data structures", "algorithm", "algorithms",
    "binary search", "linear search", "sorting", "quicksort", "mergesort",
    "linked list", "tree", "binary tree", "bst", "graph", "bfs", "dfs",
    "stack", "queue", "hashmap", "heap", "dynamic programming", "recursion",
    "time complexity", "space complexity", "big o",
}

_COURSE_REC_PATTERNS = (
    r"\brecommend\b.*\bcourse",
    r"\bwhich\s+course\b",
    r"\bbest\s+course\b",
    r"\bcourse\s+(for|to|on|about)\b",
    r"\blearning\s+path\b",
)

_FAQ_KEYWORDS = {
    "faq", "frequently asked", "certificate", "enroll", "enrollment",
    "subscription", "pricing", "account", "password", "sign up", "login",
    "internship", "internships", "skiltrix",
}

_QUESTION_STARTERS = (
    "what ", "whats ", "what's ", "explain ", "define ", "describe ",
    "how ", "why ", "when ", "where ", "which ", "who ", "tell me ",
    "give me ", "show me ", "compare ", "difference ", "list ", "write ",
    "can you ", "could you ", "please explain", "examples of", "example of",
)

_FOLLOW_UP_PRONOUNS_OR_PHRASES = (
    r"\b(it|its|it's|they|their|them)\b",
    r"^(give|show)\s+(me\s+)?(an?\s+)?(example|code|syntax|use case)\.?$",
    r"^(explain|what is|what's)\s+(the\s+)?(time complexity|space complexity|complexity|syntax|advantage|advantages|disadvantage|disadvantages|working|steps)\.?$",
    r"^(more details|tell me more|elaborate|continue|why|how)\??$",
)


def strip_page_context(text: str) -> str:
    return re.sub(r"^\[Page context:[^\]]*\]\s*", "", (text or "").strip(), flags=re.IGNORECASE).strip()


def _normalize_phrase(text: str) -> str:
    lowered = strip_page_context(text).lower()
    lowered = re.sub(r"[^a-z0-9\s+#]", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def classify_intent(question: str) -> IntentResult:
    """
    Lightweight deterministic intent classifier executed BEFORE any vector/DB retrieval.
    Prevents greetings, farewells, gratitude, and chitchat from triggering KB search.
    """
    cleaned = strip_page_context(question)
    norm = _normalize_phrase(cleaned)

    if not norm:
        return IntentResult(INTENT_UNKNOWN, cleaned, False, 1.0)

    # 0. Source code detection BEFORE educational/RAG intent classification
    extracted_code, prompt_text = extract_code_and_prompt(cleaned)
    if extracted_code:
        p_norm = _normalize_phrase(prompt_text)
        wants_output = any(k in p_norm for k in ("output", "run", "execute", "compile and run", "result"))
        wants_debug = any(k in p_norm for k in ("error", "errors", "bug", "debug", "fix", "wrong", "issue", "fail"))
        wants_explain = any(k in p_norm for k in ("explain", "what does", "how does", "describe", "walk through", "meaning"))
        wants_detect_only = any(k in p_norm for k in ("detect language", "which language", "what language")) and not wants_output

        if wants_debug:
            code_intent = INTENT_CODE_DEBUGGING
        elif wants_explain and not wants_output:
            code_intent = INTENT_CODE_EXPLANATION
        elif wants_detect_only:
            code_intent = INTENT_CODE_LANGUAGE_DETECTION
        else:
            code_intent = INTENT_CODE_EXECUTION
        return IntentResult(code_intent, cleaned, False, 0.98)

    # 0b. Standalone compiler diagnostic / error explanation (no full source block needed)
    if (
        re.search(r":[0-9]+:\s*(?:error|warning|fatal error):", cleaned, re.IGNORECASE)
        or any(
            phrase in norm
            for phrase in (
                "class expected",
                "class interface enum or record expected",
                "cannot find symbol",
                "why am i getting",
                "fix this error",
                "compilation error",
                "compiler error",
                "syntaxerror",
                "indentationerror",
            )
        )
    ):
        return IntentResult(INTENT_COMPILER_ERROR_EXPLANATION, cleaned, False, 0.94)

    # Check if there is an explicit educational/question/programming signal first
    has_question_starter = any(norm.startswith(p) for p in _QUESTION_STARTERS)
    tokens = set(norm.split())
    has_prog_kw = bool(tokens & _PROGRAMMING_KEYWORDS) or any(
        kw in norm for kw in ("binary search", "time complexity", "space complexity", "data structure")
    )
    has_compiler_kw = any(kw in norm for kw in _COMPILER_KEYWORDS)
    has_faq_kw = any(kw in norm for kw in _FAQ_KEYWORDS)

    # Pure conversational matches (only when NOT an educational/programming question)
    if not (has_question_starter or has_prog_kw or has_compiler_kw):
        if norm in _GREETING_EXACT or re.match(r"^(hi|hello|hey)\s+(skiltrix|ai|bot|assistant|friend)$", norm):
            return IntentResult(INTENT_GREETING, cleaned, False, 0.99)
        if norm in _FAREWELL_EXACT:
            return IntentResult(INTENT_FAREWELL, cleaned, False, 0.99)
        if norm in _GRATITUDE_EXACT:
            return IntentResult(INTENT_GRATITUDE, cleaned, False, 0.99)
        if any(re.match(pat, norm) for pat in _GENERAL_CONVO_PATTERNS):
            return IntentResult(INTENT_GENERAL_CONVERSATION, cleaned, False, 0.95)

    # Special case: "how are you?" starts with "how ", so handle explicitly
    if any(re.match(pat, norm) for pat in _GENERAL_CONVO_PATTERNS):
        return IntentResult(INTENT_GENERAL_CONVERSATION, cleaned, False, 0.95)

    # Knowledge / technical intents
    if any(re.search(pat, norm) for pat in _COURSE_REC_PATTERNS):
        return IntentResult(INTENT_COURSE_RECOMMENDATION, cleaned, True, 0.92)
    if any(kw in norm for kw in _DSA_KEYWORDS):
        return IntentResult(INTENT_DSA_ASSISTANCE, cleaned, True, 0.92)
    if has_compiler_kw:
        return IntentResult(INTENT_COMPILER_QUESTION, cleaned, True, 0.92)
    if has_prog_kw:
        return IntentResult(INTENT_PROGRAMMING_QUESTION, cleaned, True, 0.92)
    if has_faq_kw and ("?" in cleaned or has_question_starter):
        return IntentResult(INTENT_FAQ_QUESTION, cleaned, True, 0.88)

    if has_question_starter or "?" in cleaned or len(tokens) >= 2:
        return IntentResult(INTENT_EDUCATIONAL_QUESTION, cleaned, True, 0.85)

    # Single-word topic like "phishing" or "recursion" -> treat as educational query
    if len(norm) >= 3:
        return IntentResult(INTENT_EDUCATIONAL_QUESTION, cleaned, True, 0.70)

    return IntentResult(INTENT_UNKNOWN, cleaned, False, 0.50)


def generate_conversational_response(intent: str, cleaned_query: str) -> str:
    """Fast, zero-retrieval conversational responses for non-knowledge intents."""
    norm = _normalize_phrase(cleaned_query)

    if intent == INTENT_GREETING:
        if "morning" in norm:
            return "Good morning! What would you like to learn today?"
        if "afternoon" in norm:
            return "Good afternoon! What would you like to learn today?"
        if "evening" in norm:
            return "Good evening! What would you like to learn today?"
        return "Hello! Welcome to SkilTrix AI. How can I help you learn today?"

    if intent == INTENT_GRATITUDE:
        return "You're welcome! Happy learning. Feel free to ask whenever you have another question."

    if intent == INTENT_FAREWELL:
        return "Goodbye! Happy learning on SkilTrix."

    if intent == INTENT_GENERAL_CONVERSATION:
        if any(k in norm for k in ("who are you", "what are you", "what can you do")):
            return (
                "I'm **SkilTrix AI**, your personal learning assistant. "
                "Ask me about SkilTrix tutorials, courses, programming concepts (Python, Java, C++, SQL, DSA), "
                "cybersecurity topics, or compiler errors!"
            )
        if any(k in norm for k in ("how are you", "how are u", "how r u", "how is it going")):
            return "I'm doing great, thanks for asking! What topic would you like to learn about today?"
        if norm in {"ok", "okay", "k", "cool", "nice", "great", "awesome", "got it", "understood", "sounds good", "alright"}:
            return "Glad that helped! Let me know if you'd like to explore another topic."
        return "I'm here to help you learn from SkilTrix tutorials and courses. What would you like to explore?"

    return (
        "Could you share a bit more detail about what you'd like to learn? "
        "You can ask about programming, DSA, cybersecurity, compilers, or any SkilTrix course."
    )


def _extract_topic_from_history(conversation) -> str:
    """Extract the most recent grounded topic/title from conversation history."""
    if conversation is None:
        return ""

    # Prefer the most recent grounded assistant message's top source title/heading
    last_grounded = (
        conversation.messages.filter(role="assistant", is_grounded=True)
        .prefetch_related("sources")
        .order_by("-created_at", "-id")
        .first()
    )
    if last_grounded:
        top_src = last_grounded.sources.order_by("rank").first()
        if top_src:
            raw_title = (top_src.page_title or top_src.heading or "").strip()
            return re.sub(r"^introduction\s+to\s+", "", raw_title, flags=re.IGNORECASE).strip() or raw_title

    # Fallback: most recent substantive user message (excluding the current one)
    recent_users = list(
        conversation.messages.filter(role="user")
        .order_by("-created_at", "-id")[:5]
    )
    for msg in recent_users[1:]:
        cleaned = strip_page_context(msg.content)
        res = classify_intent(cleaned)
        if res.requires_retrieval and len(cleaned.split()) >= 2:
            return cleaned
    return ""


def detect_retrieval_mode(query: str) -> str:
    """Select specialized retrieval configuration based on educational query shape."""
    norm = _normalize_phrase(query)
    if norm.startswith(("what is ", "whats ", "what's ", "define ", "meaning of ")):
        return "definition"
    if any(k in norm for k in ("how do i", "how to ", "install ", "installation", "setup ", "create a ", "build a ", "steps to ")):
        return "tutorial"
    if any(k in norm for k in ("faq", "frequently asked", "certificate", "pricing", "enroll")):
        return "faq"
    if any(k in norm for k in ("example", "code", "syntax", "snippet", "program")):
        return "code_example"
    if any(k in norm for k in ("compiler", "javac", "gcc", "g++")):
        return "compiler_doc"
    return "programming_concept"


def resolve_follow_up_query(cleaned_query: str, conversation) -> tuple[str, str]:
    """
    Resolve conversational follow-up queries (e.g., 'Explain its time complexity')
    against the previous topic in the conversation.
    Returns (retrieval_query, resolved_topic).
    """
    if conversation is None:
        return cleaned_query, ""

    norm = _normalize_phrase(cleaned_query)
    is_follow_up = any(re.search(pat, norm) for pat in _FOLLOW_UP_PRONOUNS_OR_PHRASES)
    if not is_follow_up:
        return cleaned_query, ""

    topic = _extract_topic_from_history(conversation)
    if not topic:
        return cleaned_query, ""

    # Avoid duplicating topic if it's already in the query
    topic_norm = _normalize_phrase(topic)
    if topic_norm and topic_norm in norm:
        return cleaned_query, topic

    # Strip trailing generic pronouns so BM25/keyword search focuses on topic + aspect
    expanded = f"{topic} {cleaned_query}".strip()
    return expanded, topic
