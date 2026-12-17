import re
from dataclasses import dataclass
from typing import Optional, Tuple

from rest_framework.test import APIRequestFactory

_FENCE_RE = re.compile(r"```([a-zA-Z0-9_+#-]*)\s*\n([\s\S]*?)```", re.MULTILINE)
_UI_NOISE_LINES = {"copy", "run code", "execution output", "copied"}

_CODE_START_PATTERNS = (
    re.compile(r"^\s*#include\s*<[^>]+>"),
    re.compile(r"^\s*using\s+namespace\s+\w+\s*;"),
    re.compile(r"^\s*(?:public|private|protected)\s+(?:final\s+)?(?:class|interface|enum|record)\s+\w+"),
    re.compile(r"^\s*import\s+java\."),
    re.compile(r"^\s*(?:int|void)\s+main\s*\("),
    re.compile(r"^\s*(?:def|class)\s+\w+.*:\s*$"),
    re.compile(r"^\s*(?:from\s+[\w.]+\s+import|import\s+[\w.]+)\s*$"),
    re.compile(r"^\s*(?:System\.out\.print|printf|scanf|std::cout|cout\s*<<|print\s*\()"),
)


@dataclass
class ExtractedCodeBlock:
    language: str
    code: str


@dataclass
class CompilerDiagnostic:
    file: str
    line: Optional[int]
    column: Optional[int]
    severity: str
    message: str
    category: str


def _strip_ui_noise(text: str) -> str:
    cleaned = re.sub(r"^\[Page context:[^\]]*\]\s*", "", (text or "").strip(), flags=re.IGNORECASE).strip()
    lines = [ln for ln in cleaned.splitlines() if ln.strip().lower() not in _UI_NOISE_LINES]
    return "\n".join(lines).strip()


def _count_braces_outside_literals(line: str, in_block_comment: bool) -> Tuple[int, bool]:
    """Count net { and } on a line while ignoring strings, char literals, and comments."""
    delta = 0
    i = 0
    n = len(line)
    in_str: Optional[str] = None

    while i < n:
        ch = line[i]
        nxt = line[i + 1] if i + 1 < n else ""

        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue

        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue

        if ch == "/" and nxt == "/":
            break
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if ch in ('"', "'"):
            in_str = ch
            i += 1
            continue
        if ch == "{":
            delta += 1
        elif ch == "}":
            delta -= 1
        i += 1

    return delta, in_block_comment


def extract_code_blocks(raw_text: str) -> Tuple[list[ExtractedCodeBlock], str]:
    """
    Extract one or more code blocks separately from natural language instructions.
    Never appends RAG content, UI labels, or trailing unrelated tutorials.
    """
    cleaned = _strip_ui_noise(raw_text)
    if not cleaned:
        return [], ""

    # 1. Explicit fenced blocks
    fenced_matches = list(_FENCE_RE.finditer(cleaned))
    if fenced_matches:
        blocks: list[ExtractedCodeBlock] = []
        for m in fenced_matches:
            hint = (m.group(1) or "").strip()
            body = m.group(2).strip("\n")
            if body.strip():
                lang = hint.capitalize() if hint else detect_code_language(body)
                if lang.lower() == "cpp":
                    lang = "C++"
                blocks.append(ExtractedCodeBlock(language=lang, code=body))
        prompt = _FENCE_RE.sub("", cleaned).strip()
        return blocks, prompt

    # 2. Unfenced bare or mixed code
    lines = cleaned.splitlines()
    start_idx: Optional[int] = None
    for idx, ln in enumerate(lines):
        if any(pat.search(ln) for pat in _CODE_START_PATTERNS):
            start_idx = idx
            break

    if start_idx is None:
        return [], cleaned

    # Check if brace-delimited (Java, C, C++) vs indentation-delimited (Python)
    tail_text = "\n".join(lines[start_idx:])
    is_brace_lang = "{" in tail_text and ("public class" in tail_text or "#include" in tail_text or "int main" in tail_text or ";" in tail_text)

    end_idx = len(lines) - 1
    if is_brace_lang:
        depth = 0
        saw_open = False
        in_blk_comment = False
        for idx in range(start_idx, len(lines)):
            delta, in_blk_comment = _count_braces_outside_literals(lines[idx], in_blk_comment)
            if "{" in lines[idx] and not saw_open:
                saw_open = True
            depth += delta
            if saw_open and depth <= 0:
                end_idx = idx
                break
    else:
        # Python / script: stop at blank line followed by non-indented prose without code syntax
        for idx in range(start_idx + 1, len(lines)):
            ln = lines[idx]
            s = ln.strip()
            if not s:
                # Look ahead to next non-empty line
                nxt = next((lines[j] for j in range(idx + 1, len(lines)) if lines[j].strip()), "")
                if nxt and not nxt.startswith((" ", "\t", "#", "def ", "class ", "elif ", "else:", "except", "finally:", "import ", "from ", "print(", "return ", "for ", "while ", "if ")):
                    if not re.search(r"[=()\[\]{}:]", nxt):
                        end_idx = idx - 1
                        break

    extracted = "\n".join(lines[start_idx : end_idx + 1]).strip()
    if not extracted:
        return [], cleaned

    # Only keep natural-language instruction lines BEFORE the code block (or short explicit prompt lines),
    # ignoring long trailing documentation blocks.
    before_lines = [ln.strip() for ln in lines[:start_idx] if ln.strip()]
    after_lines = [ln.strip() for ln in lines[end_idx + 1 :] if ln.strip()]
    prompt_parts = list(before_lines)
    if not prompt_parts and len(after_lines) == 1 and len(after_lines[0]) <= 80:
        prompt_parts.append(after_lines[0])

    lang = detect_code_language(extracted)
    return [ExtractedCodeBlock(language=lang, code=extracted)], " ".join(prompt_parts).strip()


def extract_code_and_prompt(raw_text: str) -> Tuple[str, str]:
    """Return the primary extracted code block and surrounding prompt."""
    blocks, prompt = extract_code_blocks(raw_text)
    if not blocks:
        return "", prompt
    return blocks[0].code, prompt


def detect_code_language(code: str) -> str:
    """
    Detect programming language strictly from source code syntax.
    Supports Java, Python, C++, C.
    """
    src = (code or "").strip()
    if not src:
        return "Unknown"

    scores = {"Java": 0, "C++": 0, "C": 0, "Python": 0}

    if re.search(r"\bpublic\s+class\b", src):
        scores["Java"] += 5
    if re.search(r"\bpublic\s+static\s+void\s+main\s*\(", src):
        scores["Java"] += 6
    if re.search(r"\bSystem\.out\.print(?:ln|f)?\s*\(", src):
        scores["Java"] += 5
    if re.search(r"\bimport\s+java\.", src):
        scores["Java"] += 5
    if re.search(r"\bScanner\s+\w+\s*=\s*new\s+Scanner\b", src):
        scores["Java"] += 4

    if re.search(r"#include\s*<(?:iostream|vector|string|algorithm|map|set|bits/stdc\+\+\.h)>", src):
        scores["C++"] += 6
    if re.search(r"\bstd\s*::\s*(?:cout|cin|endl|string|vector)\b", src):
        scores["C++"] += 5
    if re.search(r"\busing\s+namespace\s+std\s*;", src):
        scores["C++"] += 5
    if re.search(r"\b(?:cout|cerr)\s*<<|\bcin\s*>>", src):
        scores["C++"] += 4

    if re.search(r"#include\s*<(?:stdio\.h|stdlib\.h|string\.h|math\.h)>", src):
        scores["C"] += 6
    if re.search(r"\b(?:printf|scanf|fprintf|malloc|free)\s*\(", src):
        scores["C"] += 4
    if re.search(r"\bint\s+main\s*\(\s*(?:void)?\s*\)", src):
        scores["C"] += 2
        scores["C++"] += 1

    if re.search(r"^\s*def\s+\w+\s*\([^)]*\)\s*:", src, re.MULTILINE):
        scores["Python"] += 5
    if re.search(r"^\s*elif\b.*:", src, re.MULTILINE):
        scores["Python"] += 5
    if re.search(r"if\s+__name__\s*==\s*['\"]__main__['\"]\s*:", src):
        scores["Python"] += 6
    if re.search(r"^\s*(?:from\s+[\w.]+\s+import|import\s+[\w.]+)\s*$", src, re.MULTILINE) and ";" not in src:
        scores["Python"] += 4
    if re.search(r"\bprint\s*\(", src) and ";" not in src and "{" not in src:
        scores["Python"] += 4
    if re.search(r"^\s*(?:for|while|if)\s+[^()\n]+:\s*$", src, re.MULTILINE) and "{" not in src:
        scores["Python"] += 3

    best_lang, best_score = max(scores.items(), key=lambda kv: kv[1])
    return best_lang if best_score > 0 else "Unknown"


def execute_via_skiltrix_compiler(language: str, code: str, stdin: str = "") -> dict:
    """
    Route code execution directly to SkilTrix's existing compiler endpoint.
    Never fabricates output.
    """
    from skiltrix.views import execute_compiler_code

    factory = APIRequestFactory()
    req = factory.post(
        "/apps/skiltrix/api/actions/execute-code/",
        {"language": language, "code": code, "stdin": stdin},
        format="json",
    )
    resp = execute_compiler_code(req)
    data = resp.data if isinstance(resp.data, dict) else {}

    if resp.status_code >= 400:
        detail = str(data.get("detail") or data.get("error") or "Compiler service error.")
        timed_out = resp.status_code == 503 or "timeout" in detail.lower() or "timed out" in detail.lower()
        return {
            "success": False,
            "output": detail,
            "exit_code": 1,
            "timed_out": timed_out,
            "runtime": language,
        }

    success = bool(data.get("success"))
    output = str(data.get("output") or "")
    timed_out = "timed out" in output.lower() or "time limit exceeded" in output.lower()
    return {
        "success": success,
        "output": output,
        "exit_code": 0 if success else 1,
        "timed_out": timed_out,
        "runtime": str(data.get("runtime") or language),
    }


def format_execution_response(language: str, exec_res: dict) -> str:
    if exec_res.get("timed_out"):
        status_label = "Timed Out"
    elif exec_res.get("success"):
        status_label = "Successful"
    else:
        status_label = "Failed"

    output = exec_res.get("output", "").rstrip() or "(no output)"
    exit_code = exec_res.get("exit_code", 0 if exec_res.get("success") else 1)

    return (
        f"Detected Language: {language}\n\n"
        f"Execution Status: {status_label}\n\n"
        f"Output:\n```text\n{output}\n```\n\n"
        f"Exit Code: {exit_code}"
    )


def _categorize_error(msg: str) -> str:
    m = msg.lower()
    if "class, interface, enum, or record expected" in m or "class, interface, or enum expected" in m:
        return "Class / Top-Level Structure Error"
    if "';' expected" in m or "expected ';'" in m:
        return "Missing Semicolon"
    if "cannot find symbol" in m or "was not declared" in m or "undeclared" in m or "nameerror" in m:
        return "Undeclared Symbol / Identifier"
    if "incompatible types" in m or "typeerror" in m or "invalid conversion" in m:
        return "Type Mismatch"
    if "indentationerror" in m or "unexpected indent" in m:
        return "Indentation Error"
    if "syntaxerror" in m or "reached end of file while parsing" in m or "expected" in m:
        return "Syntax Error"
    return "Compiler / Runtime Error"


def parse_compiler_diagnostics(compiler_output: str, language: str = "") -> list[CompilerDiagnostic]:
    """Parse javac, gcc/g++, and Python compiler/runtime diagnostics."""
    diagnostics: list[CompilerDiagnostic] = []
    text = compiler_output or ""

    # Java / C / C++ style: File.ext:line(:col)?: error: message
    for m in re.finditer(
        r"([A-Za-z0-9_.-]+\.(?:java|c|cpp|cc|h|hpp)):(\d+)(?::(\d+))?:\s*(error|warning|fatal error):\s*([^\r\n]+)",
        text,
        re.IGNORECASE,
    ):
        msg = m.group(5).strip()
        diagnostics.append(
            CompilerDiagnostic(
                file=m.group(1),
                line=int(m.group(2)),
                column=int(m.group(3)) if m.group(3) else None,
                severity=m.group(4).lower(),
                message=msg,
                category=_categorize_error(msg),
            )
        )

    # Python traceback style: File "...", line N ... ErrorType: message
    if not diagnostics:
        py_line = re.search(r'File\s+"([^"]+)",\s*line\s+(\d+)', text)
        py_err = re.search(r"([A-Za-z]+Error|Exception):\s*([^\r\n]+)", text)
        if py_err:
            msg = f"{py_err.group(1)}: {py_err.group(2).strip()}"
            diagnostics.append(
                CompilerDiagnostic(
                    file=py_line.group(1) if py_line else "main.py",
                    line=int(py_line.group(2)) if py_line else None,
                    column=None,
                    severity="error",
                    message=msg,
                    category=_categorize_error(msg),
                )
            )

    # Standalone error text (e.g. user pasted just "error: class, interface, enum, or record expected")
    if not diagnostics and text.strip():
        first_line = text.strip().splitlines()[0].strip()
        diagnostics.append(
            CompilerDiagnostic(
                file="",
                line=None,
                column=None,
                severity="error",
                message=first_line,
                category=_categorize_error(first_line),
            )
        )

    return diagnostics


def explain_compiler_error(
    language: str,
    compiler_output: str,
    source_code: str = "",
    exit_code: int = 1,
) -> str:
    """
    Dedicated Compiler Error Explanation Engine.
    Combines confirmed compiler diagnostics, source-code line context, and language-specific fix guidance.
    """
    diags = parse_compiler_diagnostics(compiler_output, language)
    primary = diags[0] if diags else None
    category = primary.category if primary else "Compiler Error"
    err_msg = primary.message if primary else compiler_output.strip()
    lower_msg = err_msg.lower()

    # Extract relevant source line if available
    source_context_block = ""
    if source_code and primary and primary.line:
        src_lines = source_code.splitlines()
        if 1 <= primary.line <= len(src_lines):
            bad_line = src_lines[primary.line - 1]
            source_context_block = f"\n\n**Relevant Source Line (Line {primary.line}):**\n```{language.lower()}\n{bad_line}\n```"

    explanation = ""
    possible_cause = ""
    correction = ""

    if "class, interface, enum, or record expected" in lower_msg or "class, interface, or enum expected" in lower_msg or "class expected" in lower_msg:
        explanation = "The Java compiler encountered code or text outside of a valid `class`, `interface`, `enum`, or `record` declaration."
        possible_cause = "Natural-language text, stray statements, or an extra closing brace `}` appeared at the top level outside `public class Main { ... }`."
        correction = "Ensure all executable statements and methods are placed inside a valid class block, e.g.:\n```java\npublic class Main {\n    public static void main(String[] args) {\n        // statements here\n    }\n}\n```"
    elif "';' expected" in lower_msg or "expected ';'" in lower_msg:
        explanation = "A statement is missing its terminating semicolon `;`."
        possible_cause = "In Java, C, and C++, every expression/declaration statement must end with `;`."
        correction = "Add `;` at the end of the flagged statement."
    elif "cannot find symbol" in lower_msg or "was not declared" in lower_msg or "undeclared" in lower_msg:
        explanation = "The compiler could not resolve an identifier (variable, method, or class name)."
        possible_cause = "The symbol may be misspelled, declared in another scope, or missing a required `import` / `#include`."
        correction = "Check the spelling and casing of the identifier and verify it is declared in scope."
    elif "indentationerror" in lower_msg or "unexpected indent" in lower_msg:
        explanation = "Python detected inconsistent indentation."
        possible_cause = "Mixing spaces and tabs, or indenting a line that does not belong to a `def`, `if`, `for`, or `class` block."
        correction = "Use consistent 4-space indentation for all blocks."
    elif "syntaxerror" in lower_msg:
        explanation = "The parser encountered invalid syntax that violates the language grammar."
        possible_cause = "A missing colon `:`, unclosed parenthesis/quote, or invalid keyword placement."
        correction = "Inspect the flagged line and the line immediately above it for unclosed delimiters or missing `:`."
    else:
        explanation = f"The {language if language != 'Unknown' else 'language'} compiler reported a `{category}`."
        possible_cause = "The code violates a language syntax, type, or symbol rule at the reported location."
        correction = "Review the confirmed compiler error message and the flagged line, then re-run after fixing."

    loc_str = ""
    if primary and primary.line:
        loc_str = f" (Line {primary.line}" + (f", Column {primary.column}" if primary.column else "") + ")"

    return (
        f"Detected Language: {language}\n\n"
        f"Execution Status: Failed (Exit Code: {exit_code})\n\n"
        f"**Confirmed Compiler Diagnostic ({category}{loc_str}):**\n"
        f"```text\n{compiler_output.strip()}\n```"
        f"{source_context_block}\n\n"
        f"**Explanation:**\n{explanation}\n\n"
        f"**Possible Cause:**\n{possible_cause}\n\n"
        f"**Suggested Correction:**\n{correction}"
    )


def explain_code_locally(language: str, code: str) -> str:
    """
    Analyze and explain the submitted code structure without retrieving unrelated RAG tutorials.
    """
    lines = [ln for ln in code.splitlines() if ln.strip()]
    bullets: list[str] = []

    classes = re.findall(r"\bclass\s+([A-Za-z_]\w*)", code)
    if classes:
        bullets.append(f"- **Classes:** Defines `{', '.join(classes)}`.")

    if language == "Java" and re.search(r"\bpublic\s+static\s+void\s+main\s*\(", code):
        bullets.append("- **Entry Point:** Uses `public static void main(String[] args)` as the program entry point.")
    elif language in ("C", "C++") and re.search(r"\bint\s+main\s*\(", code):
        bullets.append("- **Entry Point:** Uses `int main(...)` as the program entry point.")
    elif language == "Python":
        defs = re.findall(r"^\s*def\s+([A-Za-z_]\w*)\s*\(", code, re.MULTILINE)
        if defs:
            bullets.append(f"- **Functions:** Defines `{', '.join(defs)}`.")

    prints = re.findall(r'(?:System\.out\.println|System\.out\.print|printf|print)\s*\(([^)\n]+)\)', code)
    couts = re.findall(r'(?:std::)?cout\s*<<\s*([^;\n]+)', code)
    outputs = prints + couts
    if outputs:
        preview = "; ".join(o.strip()[:60] for o in outputs[:3])
        bullets.append(f"- **Output Statements:** Prints `{preview}` to standard output.")

    if re.search(r"\b(for|while)\b", code):
        bullets.append("- **Iteration:** Contains loop control flow (`for`/`while`).")
    if re.search(r"\b(if|else|switch)\b", code):
        bullets.append("- **Conditionals:** Uses conditional branching.")

    if not bullets:
        bullets.append(f"- Contains {len(lines)} non-empty lines of {language} code.")

    return (
        f"### Code Explanation ({language})\n\n"
        f"Detected Language: {language}\n\n"
        + "\n".join(bullets)
    )


def debug_code_via_compiler(language: str, code: str) -> str:
    """
    Run the code through the real SkilTrix compiler and explain any confirmed errors.
    """
    exec_res = execute_via_skiltrix_compiler(language, code)
    if exec_res["success"]:
        return (
            f"Detected Language: {language}\n\n"
            f"Execution Status: Successful (no compilation or runtime errors found)\n\n"
            f"Output:\n```text\n{exec_res['output']}\n```\n\n"
            f"Exit Code: 0"
        )

    return explain_compiler_error(
        language=language,
        compiler_output=exec_res["output"],
        source_code=code,
        exit_code=exec_res.get("exit_code", 1),
    )
