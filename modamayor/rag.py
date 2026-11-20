from typing import Callable

from modamayor.llm import Embedder, build_generator
from modamayor.loader import Chunk
from modamayor.scoring import HANDOFF_MARKER


class Retriever:
    def __init__(self, client, embed: Embedder, name: str, chunks: list[Chunk]):
        self._embed = embed
        self._by_id = {c.id: c for c in chunks}
        try:
            client.delete_collection(name)
        except Exception:
            pass
        self._collection = client.create_collection(name, metadata={"hnsw:space": "cosine"})
        if chunks:
            self._collection.add(
                ids=[c.id for c in chunks],
                documents=[c.text for c in chunks],
                embeddings=embed([c.text for c in chunks]),
                metadatas=[{"source": c.source, "date": c.date or ""} for c in chunks],
            )

    def retrieve(self, question: str, k: int = 4) -> list[Chunk]:
        if not self._by_id:
            return []
        result = self._collection.query(
            query_embeddings=self._embed([question]),
            n_results=min(k, len(self._by_id)),
        )
        return [self._by_id[i] for i in result["ids"][0]]


def build_prompt(
    question: str,
    chunks: list[Chunk],
    today: str | None = None,
    history: list[tuple[str, str]] | None = None,
) -> str:
    context = "\n\n".join(
        f"[fuente: {c.source}{f', fecha: {c.date}' if c.date else ''}]\n{c.text}" for c in chunks
    )
    date_line = f"Fecha de hoy: {today}\n" if today else ""
    history_block = (
        "Conversación previa:\n"
        + "\n".join(f"{'Cliente' if r == 'user' else 'Asistente'}: {t}" for r, t in history)
        + "\n\n"
        if history
        else ""
    )
    return (
        "Sos el asistente de WhatsApp de un negocio mayorista de ropa. "
        "Respondé en español rioplatense, breve y claro, usando solo la información del contexto.\n"
        f"Si el contexto no alcanza para responder, respondé exactamente que no tenés ese dato y que "
        f"{HANDOFF_MARKER}.\n"
        f"Si el contexto alcanza para responder completo, respondé y no derives a una persona.\n"
        "Si el cliente solo saluda, saludá brevemente y contale que podés ayudar con prendas, precios y pedidos, sin derivar.\n"
        f"{date_line}\n"
        f"Contexto:\n{context}\n\n"
        f"{history_block}"
        f"Pregunta del cliente: {question}"
    )


def answer(
    question: str,
    retriever: Retriever,
    k: int = 4,
    today: str | None = None,
    generate: Callable[[str], str] | None = None,
    history: list[tuple[str, str]] | None = None,
) -> str:
    generate = generate or build_generator()
    chunks = retriever.retrieve(question, k=k)
    return generate(build_prompt(question, chunks, today=today, history=history))
