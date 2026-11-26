import sqlite3

from wabot.trazas import MARCADOR, MAX_ARGUMENTOS, MAX_RESULTADO, NoopTracer, PodaTrazas, SqliteTracer


def filas(path, tabla):
    with sqlite3.connect(path) as raw:
        return raw.execute(f"SELECT * FROM {tabla}").fetchall()


def test_run_with_two_tools_leaves_one_corrida_and_two_spans(tmp_path):
    path = str(tmp_path / "t.db")
    tracer = SqliteTracer(path)
    run = tracer.start("hmac123")
    run.tool("buscar_info", '{"q": "horario"}', "lunes a viernes", 0.25)
    run.tool("consultar_stock", '{"modelo": "x"}', "hay", 0.5)
    run.finish("respondido")
    corridas = filas(path, "corridas")
    spans = filas(path, "llamadas_tool")
    assert len(corridas) == 1
    assert corridas[0][1] == "hmac123"
    assert corridas[0][4] == "respondido"
    assert len(spans) == 2
    assert {s[2] for s in spans} == {"buscar_info", "consultar_stock"}
    assert all(s[1] == corridas[0][0] for s in spans)
    assert sorted(s[5] for s in spans) == [250, 500]


def test_arguments_and_results_are_truncated(tmp_path):
    path = str(tmp_path / "t.db")
    tracer = SqliteTracer(path)
    run = tracer.start("h")
    run.tool("t", "a" * 5000, "b" * 5000, 0.0)
    run.finish("respondido")
    _, _, _, argumentos, resultado, _, _ = filas(path, "llamadas_tool")[0]
    assert len(argumentos) == MAX_ARGUMENTOS == 1000
    assert len(resultado) == MAX_RESULTADO == 1500
    assert argumentos.endswith(MARCADOR)
    assert resultado.endswith(MARCADOR)
    assert MARCADOR == "[truncado]"


def test_short_values_are_not_marked(tmp_path):
    path = str(tmp_path / "t.db")
    tracer = SqliteTracer(path)
    run = tracer.start("h")
    run.tool("t", "corto", "tambien", 0.0)
    run.finish("respondido")
    _, _, _, argumentos, resultado, _, _ = filas(path, "llamadas_tool")[0]
    assert (argumentos, resultado) == ("corto", "tambien")


def test_wa_id_is_redacted_in_free_text(tmp_path):
    path = str(tmp_path / "t.db")
    tracer = SqliteTracer(path)
    wa_id = "5491122334455"
    run = tracer.start("h", secretos=(wa_id,))
    run.tool("t", f'{{"tel": "{wa_id}"}}', f"tel {wa_id} listo", 0.0)
    run.finish("respondido")
    celdas = [str(c) for tabla in ("corridas", "llamadas_tool") for fila in filas(path, tabla) for c in fila]
    assert not any(wa_id in c for c in celdas)


def test_tracer_failure_never_raises(tmp_path):
    tracer = SqliteTracer(str(tmp_path / "t.db"))
    tracer._conn.close()
    run = tracer.start("h")
    run.tool("t", "a", "b", 0.1)
    run.finish("respondido")
    assert tracer.prune(30) == 0


def test_tracer_with_unreachable_path_never_raises(tmp_path):
    tracer = SqliteTracer(str(tmp_path / "no" / "existe" / "t.db"))
    run = tracer.start("h")
    run.tool("t", "a", "b", 0.1)
    run.finish("respondido")


def test_prune_removes_old_rows_and_keeps_recent(tmp_path):
    path = str(tmp_path / "t.db")
    tracer = SqliteTracer(path)
    for _ in range(2):
        run = tracer.start("h")
        run.tool("t", "a", "b", 0.0)
        run.finish("respondido")
    with sqlite3.connect(path) as raw:
        viejo = raw.execute("SELECT id FROM corridas ORDER BY id LIMIT 1").fetchone()[0]
        raw.execute("UPDATE corridas SET created_at = datetime('now', '-31 days') WHERE id = ?", (viejo,))
        raw.execute("UPDATE llamadas_tool SET created_at = datetime('now', '-31 days') WHERE corrida_id = ?", (viejo,))
    tracer.prune(30)
    assert len(filas(path, "corridas")) == 1
    assert len(filas(path, "llamadas_tool")) == 1
    assert filas(path, "corridas")[0][0] != viejo


def _derivada(tracer, cliente):
    run = tracer.start(cliente)
    run.finish("derivado")


def test_derivo_reciente_within_window(tmp_path):
    tracer = SqliteTracer(str(tmp_path / "t.db"))
    _derivada(tracer, "a")
    assert tracer.derivo_reciente("a", 3600) is True


def test_derivo_reciente_outside_window(tmp_path):
    path = str(tmp_path / "t.db")
    tracer = SqliteTracer(path)
    _derivada(tracer, "a")
    with sqlite3.connect(path) as raw:
        raw.execute("UPDATE corridas SET created_at = datetime('now', '-2 hours')")
    assert tracer.derivo_reciente("a", 3600) is False


def test_derivo_reciente_ignores_other_client_and_other_outcomes(tmp_path):
    tracer = SqliteTracer(str(tmp_path / "t.db"))
    _derivada(tracer, "a")
    tracer.start("b").finish("respondido")
    assert tracer.derivo_reciente("b", 3600) is False
    assert tracer.derivo_reciente("c", 3600) is False


def test_derivo_reciente_survives_restart(tmp_path):
    path = str(tmp_path / "t.db")
    _derivada(SqliteTracer(path), "a")
    assert SqliteTracer(path).derivo_reciente("a", 3600) is True


def test_derivo_reciente_false_on_broken_db(tmp_path):
    tracer = SqliteTracer(str(tmp_path / "t.db"))
    _derivada(tracer, "a")
    tracer._conn.close()
    assert tracer.derivo_reciente("a", 3600) is False


def test_poda_trazas_delegates_to_tracer(tmp_path):
    path = str(tmp_path / "t.db")
    tracer = SqliteTracer(path)
    tracer.start("a").finish("respondido")
    with sqlite3.connect(path) as raw:
        raw.execute("UPDATE corridas SET created_at = datetime('now', '-31 days')")
    assert PodaTrazas(tracer).prune(30, 10) == 1


def test_noop_tracer_accepts_everything():
    run = NoopTracer().start("h", secretos=("1",))
    run.tool("t", "a", "b", 0.0)
    run.finish("x")
    assert NoopTracer().prune(30) == 0


from business.agent.provider import AssistantMessage, ToolCall
from business.bot import reply

WA_ID = "5491122334455"
OWNER = "5491100000000"


class FakeRetriever:
    def retrieve(self, question, k=4):
        return []


def generate(prompt):
    if "Clasificá el último mensaje" in prompt:
        return "answer"
    return "respuesta"


class Scripted:
    def __init__(self):
        self.script = [
            AssistantMessage("", [ToolCall(id="1", name="buscar_info", arguments={"consulta": f"horarios de {WA_ID}"})]),
            AssistantMessage(f"Abrimos de 9 a 18, {WA_ID}"),
        ]

    def chat(self, messages, tools):
        return self.script.pop(0)


def correr(tracer):
    run = tracer.start("hmac-opaco", secretos=(WA_ID,))
    out = reply(f"hola soy {WA_ID}", [], OWNER, FakeRetriever(), generate, provider=Scripted(), conversation_id=WA_ID, trace=run.tool)
    run.finish("respondido")
    return out


def test_wa_id_appears_in_no_trace_cell(tmp_path):
    path = str(tmp_path / "t.db")
    correr(SqliteTracer(path))
    spans = filas(path, "llamadas_tool")
    assert len(spans) == 1
    celdas = [str(c) for tabla in ("corridas", "llamadas_tool") for fila in filas(path, tabla) for c in fila]
    assert not any(WA_ID in c for c in celdas)
    assert "[redactado]" in spans[0][3]


def test_failing_tracer_yields_identical_response(tmp_path):
    sano = correr(NoopTracer())
    roto = SqliteTracer(str(tmp_path / "t.db"))
    roto._conn.close()
    assert correr(roto) == sano
