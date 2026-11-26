from pydantic import BaseModel

from business.agent.loop import run_turn
from business.agent.provider import AssistantMessage, ToolCall
from business.agent.tools import Tool


class Args(BaseModel):
    q: str = ""


class Scripted:
    def __init__(self, replies):
        self.replies = list(replies)

    def chat(self, messages, tools):
        return self.replies.pop(0)


def eco():
    return Tool("eco", "eco", Args, lambda a: f"eco:{a.q}")


def calls(n):
    return AssistantMessage("", [ToolCall(id=f"c{i}", name="eco", arguments={"q": str(i)}) for i in range(n)])


def test_on_tool_receives_each_executed_call():
    visto = []
    provider = Scripted([calls(2), AssistantMessage("listo")])
    result = run_turn([{"role": "user", "content": "hola"}], [eco()], provider, on_tool=lambda n, a, r, s: visto.append((n, a, r, s)))
    assert result.text == "listo"
    assert [(n, r) for n, _, r, _ in visto] == [("eco", "eco:0"), ("eco", "eco:1")]
    assert visto[0][1] == '{"q": "0"}'
    assert all(isinstance(s, float) and s >= 0 for *_, s in visto)


def test_on_tool_does_not_receive_skipped_calls():
    visto = []
    provider = Scripted([calls(4), AssistantMessage("cierre")])
    result = run_turn([{"role": "user", "content": "x"}], [eco()], provider, max_calls=2, on_tool=lambda n, a, r, s: visto.append(r))
    assert result.capped
    assert visto == ["eco:0", "eco:1"]


def test_faulty_hook_does_not_affect_the_turn():
    def roto(*_):
        raise RuntimeError("boom")

    con = run_turn([{"role": "user", "content": "x"}], [eco()], Scripted([calls(2), AssistantMessage("ok")]), on_tool=roto)
    sin = run_turn([{"role": "user", "content": "x"}], [eco()], Scripted([calls(2), AssistantMessage("ok")]))
    assert (con.text, con.tool_calls_made, con.messages) == (sin.text, sin.tool_calls_made, sin.messages)
