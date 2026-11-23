import io
import math
import struct
import wave

from faster_whisper.audio import decode_audio


def _wav(seconds: float = 0.5, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = (int(8000 * math.sin(2 * math.pi * 440 * i / rate)) for i in range(int(seconds * rate)))
        w.writeframes(b"".join(struct.pack("<h", f) for f in frames))
    return buf.getvalue()


def test_faster_whisper_decodes_audio_with_installed_av():
    samples = decode_audio(io.BytesIO(_wav()), sampling_rate=16000)
    assert len(samples) == 8000
