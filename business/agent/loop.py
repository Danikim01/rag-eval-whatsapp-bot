import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from business.agent.provider import AssistantMessage, ToolCall, ToolProvider
from business.agent.tools import Tool

MAX_CALLS = 6
LIMIT_NOTICE = (
    "Llegaste al límite de llamadas a herramientas de este turno. "
    "Respondé ahora con lo que tenés, sin llamar más herramientas."
)
SKIPPED_RESULT = "Error: se alcanzó el límite de llamadas del turno, esta llamada no se ejecutó."
FALLBACK_TEXT = "No pude completar la consulta. Te derivo con una persona del equipo."
MAX_TOOL_RESULT_CHARS = 4000
TRUNCATION_MARKER = "\n[resultado truncado]"


_XML_CALL = re.compile(r"^\s*<\s*([A-Za-z_][\w]*)((?:\s+[\w]+\s*=\s*(?:\"[^\"]*\"|'[^']*'))*)\s*/?\s*>\s*(?:</\s*\1\s*>)?\s*$")
_XML_ATTR = re.compile(r"([\w]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")
_BARE_CALL = re.compile(r"^\s*`?\s*([A-Za-z_]\w*)\s*(?:\(\s*\))?\s*`?\s*$")
_JSON_CALL = re.compile(r"^\s*<tool_call>\s*(\{.*\})\s*</tool_call>\s*$", re.DOTALL)


def _coerce(value: str) -> Any:
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    return value


def _leaked_call(text: str, names: dict[str, str]) -> tuple[str, dict[str, Any]] | None:
    json_match = _JSON_CALL.match(text)
    if json_match:
        try:
            payload = json.loads(json_match.group(1))
        except ValueError:
            return None
        name = names.get(str(payload.get("name", "")).lower())
        arguments = payload.get("arguments")
        if name is None or not isinstance(arguments, dict):
            return None
        return name, arguments
    bare_match = _BARE_CALL.match(text)
    if bare_match:
        name = names.get(bare_match.group(1).lower())
        return (name, {}) if name is not None else None
    xml_match = _XML_CALL.match(text)
    if not xml_match:
        return None
    name = names.get(xml_match.group(1).lower())
    if name is None:
        return None
    arguments = {m.group(1): _coerce(m.group(2) if m.group(2) is not None else m.group(3)) for m in _XML_ATTR.finditer(xml_match.group(2))}
    return name, arguments


@dataclass(frozen=True)
class TurnResult:
    text: str
    tool_calls_made: int
    capped: bool
    messages: list[dict[str, Any]] = field(default_factory=list)


def _execute(tools_by_name: dict[str, Tool], name: str, arguments: dict[str, Any]) -> str:
    tool = tools_by_name.get(name)
    if tool is None:
        available = ", ".join(sorted(tools_by_name)) or "ninguna"
        return f"Error: la herramienta {name} no existe. Herramientas disponibles: {available}."
    try:
        output = tool.run(arguments)
    except Exception as exc:
        return f"Error al ejecutar {name}: {exc}"
    if len(output) > MAX_TOOL_RESULT_CHARS:
        return output[:MAX_TOOL_RESULT_CHARS] + TRUNCATION_MARKER
    return output


def run_turn(
    messages: list[dict[str, Any]],
    tools: list[Tool],
    provider: ToolProvider,
    max_calls: int = MAX_CALLS,
    on_tool: Callable[[str, str, str, float], None] | None = None,
) -> TurnResult:
    history = [dict(m) for m in messages]
    tools_by_name = {t.name: t for t in tools}
    specs = [t.spec() for t in tools]
    names = {t.name.lower(): t.name for t in tools}
    made = 0

    while True:
        reply = provider.chat(history, specs)
        if not reply.tool_calls:
            leaked = _leaked_call(reply.text, names)
            if leaked is not None:
                reply = AssistantMessage("", [ToolCall(id=f"leaked_{made}", name=leaked[0], arguments=leaked[1])])
        if not reply.tool_calls:
            return TurnResult(reply.text, made, False, history)

        history.append({"role": "assistant", "content": reply.text, "tool_calls": reply.tool_calls})
        for tc in reply.tool_calls:
            if made >= max_calls:
                content = SKIPPED_RESULT
            else:
                started = time.perf_counter()
                content = _execute(tools_by_name, tc.name, tc.arguments)
                made += 1
                if on_tool is not None:
                    try:
                        on_tool(tc.name, json.dumps(tc.arguments, ensure_ascii=False, default=str), content, time.perf_counter() - started)
                    except Exception:
                        pass
            history.append(
                {"role": "tool", "tool_call_id": tc.id, "name": tc.name, "content": content}
            )

        if made >= max_calls:
            history.append({"role": "user", "content": LIMIT_NOTICE})
            closing = provider.chat(history, [])
            return TurnResult(closing.text or FALLBACK_TEXT, made, True, history)
