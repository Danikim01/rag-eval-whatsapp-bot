import re

EMOJI_PATTERN = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐⬆]️?")
MAX_EMOJIS = 2
DEFAULT_EMOJI = "😊"

_TOKEN = re.compile(r"[a-záéíóúñü]+")
_CORE = {"hola", "holis", "holaa", "buenas", "buenos", "buen", "buena", "hey", "ey", "saludos", "ola"}
_FILLER = {"dia", "dias", "día", "días", "tarde", "tardes", "noche", "noches", "que", "qué", "tal", "como", "cómo", "andas", "estas", "estás", "todo", "bien", "a", "todos"}

INTRO = (
    "¡Hola! 👋 Bienvenido/a, soy el asistente virtual de ventas 😊\n"
    "Te puedo ayudar con fotos y precios de prendas, consulta de stock, {pedidos}compras mínimas, medios de pago, envíos y horarios.\n"
    "¿En qué te puedo ayudar hoy?"
)
SALUDO_CORTO = "¡Hola de nuevo! 😊 ¿En qué te ayudo?"


def es_saludo(texto: str) -> bool:
    tokens = _TOKEN.findall(texto.lower())
    if not tokens:
        return False
    if not any(re.fullmatch(r"hol+a+|holis|ola", t) or t in _CORE for t in tokens):
        return False
    return all(t in _CORE or t in _FILLER or re.fullmatch(r"hol+a+", t) for t in tokens)


def intro_message(con_pedidos: bool = False) -> str:
    return INTRO.format(pedidos="pedidos, " if con_pedidos else "")


def con_emoji(texto: str) -> str:
    if not texto:
        return texto
    encontrados = list(EMOJI_PATTERN.finditer(texto))
    if not encontrados:
        return f"{texto.rstrip()} {DEFAULT_EMOJI}"
    if len(encontrados) <= MAX_EMOJIS:
        return texto
    sobrantes = encontrados[MAX_EMOJIS:]
    out = texto
    for m in reversed(sobrantes):
        out = out[: m.start()] + out[m.end():]
    return re.sub(r"[ \t]{2,}", " ", out).rstrip()
