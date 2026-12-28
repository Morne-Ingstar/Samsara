"""Direct voice feedback questions must have a route for the answer."""
import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FEEDBACK_HELPERS = {"speak", "speak_as", "say", "chip", "notice",
                    "show_chip", "show_notice", "show_outcome_chip",
                    "speak_session_notice"}

# Keyed by the call site and its exact question so new copy gets reviewed.
QUESTIONS_WITH_LISTENERS = {
    ("plugins/commands/ask_ollama.py", "handle_response", "speak_as",
     "To Luna, Sol, Astra or Claude Code?"):
        "Private dispatch uses session_modes' awaiting_follow_up route.",
}


def test_literal_feedback_questions_have_a_listener():
    unexpected = []
    used_exceptions = set()

    for directory in ("plugins", "samsara"):
        for path in sorted((ROOT / directory).rglob("*.py")):
            relative = path.relative_to(ROOT).as_posix()
            tree = ast.parse(path.read_bytes(), filename=relative)
            functions = {
                node: function.name
                for function in ast.walk(tree)
                if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
                for node in ast.walk(function)
                if isinstance(node, ast.Call)
            }
            for call in (node for node in ast.walk(tree) if isinstance(node, ast.Call)):
                helper = getattr(call.func, "id", getattr(call.func, "attr", "")).lstrip("_")
                if helper not in FEEDBACK_HELPERS:
                    continue
                for argument in [*call.args, *(kw.value for kw in call.keywords)]:
                    tail = argument.values[-1] if isinstance(argument, ast.JoinedStr) else argument
                    if not isinstance(tail, ast.Constant) or not isinstance(tail.value, str):
                        continue
                    if not tail.value.rstrip().endswith("?"):
                        continue
                    text = argument.value if isinstance(argument, ast.Constant) else ast.unparse(argument)
                    key = relative, functions.get(call), helper, text
                    if key in QUESTIONS_WITH_LISTENERS:
                        used_exceptions.add(key)
                    else:
                        unexpected.append(f"{relative}:{call.lineno}: {helper}: {text}")

    assert not unexpected, "\n".join(unexpected)
    assert used_exceptions == QUESTIONS_WITH_LISTENERS.keys()
