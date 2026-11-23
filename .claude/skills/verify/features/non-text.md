# Non-text messages

## Sub-features
- Voice notes are downloaded, transcribed (faster-whisper) and answered like text; the read receipt and typing indicator go out first.
- If the download or transcription fails, and for image, video and document messages, the bot sends a code-built notice: only text is read, plus a `wa.me` link to the owner.
- Reactions, stickers and other types are ignored on purpose.
- The notice is deduplicated by message id and is never stored in `turns`.

## How to get to it (user POV)
- Send a voice note, photo, video or file to the bot number on WhatsApp.

## Driving it with drive.py
- The scenario `audio_gets_text_only_notice` posts a signed `type: audio` payload.
- Media id `MEDIA1` is not fetchable, so it gets the notice. Proof: one new outbox row containing "solo", "texto" and `wa.me/<OWNER>`, and the `turns` count unchanged.
- The scenario `voice_note_is_transcribed` posts audio with media id `MEDIA_STT`; the stub fetcher returns text bytes and the stub transcriber decodes them to "3 polleras negras talle 3". Proof: the stored user turn equals that text and the reply is not the notice.

## Gotchas
- Offline, the fetcher and transcriber are stubs in `offline_app.py`; real faster-whisper decoding is covered only by unit tests.
- The bot rate-limits one sender to 5 messages per 10 s; drive.py sleeps and uses separate senders for this reason.
