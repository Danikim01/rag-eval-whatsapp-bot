import asyncio
import io
from collections.abc import Callable, Mapping
from typing import Any, Protocol

from wabot.vocabulario import Vocabulario


class Transcriber(Protocol):
    async def transcribir(self, audio: bytes, mime: str) -> str: ...


class FasterWhisperTranscriber:
    def __init__(
        self,
        model_size: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
        model_factory: Callable[[], Any] | None = None,
        vocabulario: Vocabulario | None = None,
    ) -> None:
        self._vocabulario = vocabulario
        self._model_size = model_size
        self._device = device
        self._compute_type = compute_type
        self._factory = model_factory
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is None:
            if self._factory is not None:
                self._model = self._factory()
            else:
                from faster_whisper import WhisperModel

                self._model = WhisperModel(self._model_size, device=self._device, compute_type=self._compute_type)
        return self._model

    def _run(self, audio: bytes) -> str:
        prompt = self._vocabulario.prompt() if self._vocabulario else ""
        segments, _ = self._load().transcribe(
            io.BytesIO(audio), language="es", vad_filter=True, beam_size=5, initial_prompt=prompt or None
        )
        text = " ".join(s.text.strip() for s in segments if s.text.strip()).strip()
        return self._vocabulario.corregir(text) if self._vocabulario else text

    async def transcribir(self, audio: bytes, mime: str) -> str:
        return await asyncio.to_thread(self._run, audio)


def build_transcriber(env: Mapping[str, str], vocabulario: Vocabulario | None = None) -> Transcriber | None:
    backend = (env.get("TRANSCRIBER") or "none").strip().lower()
    if backend == "none":
        return None
    if backend == "faster-whisper":
        return FasterWhisperTranscriber(
            env.get("WHISPER_MODEL", "small"),
            env.get("WHISPER_DEVICE", "cpu"),
            env.get("WHISPER_COMPUTE_TYPE", "int8"),
            vocabulario=vocabulario,
        )
    raise ValueError(f"TRANSCRIBER desconocido: {backend}")
