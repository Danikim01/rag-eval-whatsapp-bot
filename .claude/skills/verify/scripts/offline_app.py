import json
import os

from wabot.app import create_app
from wabot.config import Settings
from wabot.media_fetch import Descargada
from wabot.store import MessageStore

OUTBOX = os.environ["VERIFY_OUTBOX"]
DB = os.environ["VERIFY_DB"]

settings = Settings(
    verify_token="verify-offline",
    app_secret="secret-offline",
    access_token="unused-offline",
    phone_number_id="unused-offline",
    graph_api_version="v23.0",
    db_path=DB,
    owner_phone_number="5491166260601",
)


async def capture_sender(to: str, text: str) -> None:
    with open(OUTBOX, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"to": to, "text": text}, ensure_ascii=False) + "\n")


async def capture_image_sender(to: str, imagen) -> bool:
    with open(OUTBOX, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"to": to, "image": imagen.url, "caption": imagen.caption}, ensure_ascii=False) + "\n")
    return True


VOICE_TEXT = "3 polleras negras talle 3"


async def stub_audio_fetcher(media_id: str):
    if media_id == "MEDIA_STT":
        return Descargada(VOICE_TEXT.encode(), "audio/ogg")
    return None


class StubTranscriber:
    async def transcribir(self, audio: bytes, mime: str) -> str:
        return audio.decode()


app = create_app(
    settings,
    sender=capture_sender,
    store=MessageStore(DB),
    image_sender=capture_image_sender,
    transcriber=StubTranscriber(),
    audio_fetcher=stub_audio_fetcher,
)
