from types import SimpleNamespace

from wabot import rag_responder


def test_business_knowledge_is_indexed_alongside_the_catalog(tmp_path, monkeypatch):
    negocio = tmp_path / "negocio.md"
    negocio.write_text("Horarios: lunes a viernes de 9 a 18.", encoding="utf-8")
    captured = {}

    def fake_retriever(client, embedder, tenant_id, chunks):
        captured["chunks"] = chunks
        return object()

    monkeypatch.delenv("WABOT_AGENT", raising=False)
    monkeypatch.setattr(rag_responder, "build_generator", lambda: (lambda prompt: ""))
    monkeypatch.setattr(rag_responder, "build_embedder", lambda: None)
    monkeypatch.setattr(rag_responder, "Retriever", fake_retriever)
    monkeypatch.setattr(rag_responder.chromadb, "EphemeralClient", lambda: None)
    monkeypatch.setattr(rag_responder, "load_tenant", lambda: SimpleNamespace(id="t", negocio_md=negocio))
    monkeypatch.setattr(rag_responder, "cargar_fotos", lambda: None)
    monkeypatch.setattr(rag_responder, "cargar_medidas", lambda: None)
    monkeypatch.delenv(rag_responder.ENV_URL, raising=False)
    rag_responder.build_responder("5491100000000")
    assert [c.source for c in captured["chunks"]] == ["negocio"]
    assert "9 a 18" in captured["chunks"][0].text
