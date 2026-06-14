import json
import logging
import os
import re
from typing import Any

logger = logging.getLogger(__name__)


def _load_env(path: str = ".env") -> None:
    """Carga variables del archivo .env al entorno (sin dependencias extra).

    No sobrescribe variables ya definidas en el entorno.
    """
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


# Cargar .env al importar el modulo, para que GROQ_API_KEY este disponible.
_load_env()

_PRICE_TABLE: dict[str, int] = {
    "hamburguesa": 15000,
    "coca-cola": 5000,
    "coca": 5000,
    "perro": 10000,
    "pizza": 20000,
    "papas": 6000,
    "jugo": 4000,
    "cerveza": 6000,
    "agua": 3000,
    "helado": 8000,
    "ensalada": 12000,
}


def _normalize_name(name: str) -> str:
    return name.strip().lower()


def build_prompt(text: str) -> str:
    """Construye un promp estructurado en español para el LLM.

    Args:
        text: Orden de restaurante en español.

    Returns:
        Un prompt estructurado en español listo para enviar al LLM.
    """
    return f"""Eres un sistema de extraccion de pedidos de restaurante.

Convierte el siguiente texto de pedido en un JSON estructurado con exactamente este formato:
{{
  "items": [
    {{
      "item": "nombre del producto (string)",
      "cantidad": numero entero,
      "observaciones": "modificaciones o notas (string, vacio si no hay)"
    }}
  ],
  "total": numero (precio total estimado en COP - pesos colombianos)
}}

Reglas importantes:
- Extrae CADA producto mencionado con su cantidad exacta
- Las observaciones como "sin cebolla", "sin queso", etc. deben asociarse al producto correcto
- Si no se menciona cantidad explicita, asume 1
- El total debe ser un precio razonable para un restaurante en pesos colombianos (ej: hamburguesa ~15,000 COP, bebida ~5,000 COP)
- Si hay ofertas tipo combo o menu, ajusta el total
- Devuelve UNICA y EXCLUSIVAMENTE el JSON, sin markdown, sin texto antes o despues, sin bloques de codigo

Texto del pedido: {text}"""


_llm_quota_exhausted: bool = False

# Modelo de Groq usado para la extracción. Groq ofrece un free tier amplio
# (≈30 req/min, ~14.400 req/día) y respuestas muy rápidas.
_GROQ_MODEL = "llama-3.3-70b-versatile"


def call_llm(prompt: str) -> str | None:
    """Llama la API de Groq y devuelve el texto de la respuesta.

    Usa el modo JSON de Groq para garantizar una respuesta JSON válida
    (sin bloques markdown ni texto extra).

    Args:
        prompt: el prompt para enviar a la API.

    Returns:
        Respuesta de la API o None en caso de error.
    """
    global _llm_quota_exhausted

    api_key = os.environ.get("GROQ_API_KEY", "")
    if not api_key:
        logger.warning("GROQ_API_KEY not set – falling back to rule-based parser")
        return None

    if _llm_quota_exhausted:
        return None

    try:
        from groq import Groq

        client = Groq(api_key=api_key)
        response = client.chat.completions.create(
            model=_GROQ_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Eres un extractor de pedidos de restaurante. "
                        "Tu unica tarea es devolver JSON estructurado. "
                        "No escribas texto adicional, solo el JSON."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.1,
            response_format={"type": "json_object"},
        )
        return response.choices[0].message.content

    except ImportError:
        logger.warning("groq no instalado – cayendo al parser basado en reglas")
        return None
    except Exception as exc:
        if "429" in str(exc):
            _llm_quota_exhausted = True
            logger.warning(
                "Groq API quota agotada – usando fallback para el resto de la sesión"
            )
        else:
            logger.warning("Llamada a Groq API fallo: %s", exc)
        return None


def parse_response(response_text: str) -> dict[str, Any] | None:
    """Extrae y analiza JSON de una cadena de respuesta de Gemini.

    Elimina los bordes de código markdown (```json ... ```) antes de analizar.

    Args:
        response_text: El texto sin procesar devuelto por el modelo.

    Returns:
        Dictionary con la orden extraída o None si no se pudo analizar.
    """
    if not response_text:
        return None

    cleaned = response_text.strip()
    for fence in ("```json", "```"):
        if cleaned.startswith(fence):
            cleaned = cleaned[len(fence):].strip()
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3].strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as exc:
        logger.warning("Error al analizar JSON: %s", exc)
        return None


def validate_order(order: dict[str, Any]) -> bool:
    """Valida la estructura de una orden extraída.

    Args:
        order: Dictionary con la orden extraída.

    Returns:
        Verdadero si la orden tiene una estructura válida, falso de lo contrario.
    """
    if not isinstance(order, dict):
        return False

    if "items" not in order or "total" not in order:
        return False

    items = order["items"]
    if not isinstance(items, list):
        return False

    if not isinstance(order["total"], (int, float)) or order["total"] < 0:
        return False

    for item in items:
        if not isinstance(item, dict):
            return False
        if "item" not in item or "cantidad" not in item or "observaciones" not in item:
            return False
        if not isinstance(item["item"], str) or not item["item"].strip():
            return False
        if not isinstance(item["cantidad"], int) or item["cantidad"] <= 0:
            return False
        if not isinstance(item["observaciones"], str):
            return False

    return True


def rule_based_fallback(text: str) -> dict[str, Any]:
    """Parser de respaldo basado en reglas.

    Gestiona patrones comunes en pedidos de restaurante en español, como:
        - "1 hamburguesa"
        - "un/una pizza"
        - "sin cebolla" / "con queso"
        - "La hamburguesa sin cebolla" (contextual observation)

    Args:
        text: Orden en español.

    Returns:
        Dictionary con la orden extraída.
    """
    items: dict[str, dict[str, Any]] = {}  # keyed by normalized name
    item_order: list[str] = []  # preserve insertion order

    qt_pattern = re.compile(
        r"(\d+)\s+([a-zA-ZáéíóúüñÁÉÍÓÚÜÑ][\wáéíóúüñÁÉÍÓÚÜÑ\-]*)",
        re.IGNORECASE,
    )
    for match in qt_pattern.finditer(text):
        qty = int(match.group(1))
        name = match.group(2)
        norm = _normalize_name(name)
        if norm not in items:
            items[norm] = {
                "item": name,
                "cantidad": qty,
                "observaciones": "",
            }
            item_order.append(norm)
        else:
            items[norm]["cantidad"] += qty

    uno_pattern = re.compile(
        r"\b(un|una)\s+([a-zA-ZáéíóúüñÁÉÍÓÚÜÑ][\wáéíóúüñÁÉÍÓÚÜÑ\-]*)",
        re.IGNORECASE,
    )
    for match in uno_pattern.finditer(text):
        name = match.group(2)
        norm = _normalize_name(name)
        if norm not in items:
            items[norm] = {
                "item": name,
                "cantidad": 1,
                "observaciones": "",
            }
            item_order.append(norm)

    subj_obs_pattern = re.compile(
        r"(?:La|El)\s+"
        r"([a-zA-ZáéíóúüñÁÉÍÓÚÜÑ][\wáéíóúüñÁÉÍÓÚÜÑ\-]*)"
        r"\s+"
        r"(sin|con)\s+"
        r"([a-zA-ZáéíóúüñÁÉÍÓÚÜÑ][\wáéíóúüñÁÉÍÓÚÜÑ\-]*)",
        re.IGNORECASE,
    )
    for match in subj_obs_pattern.finditer(text):
        subject = match.group(1)
        modifier = match.group(2)  # "sin" or "con"
        ingredient = match.group(3)
        obs_text = f"{modifier} {ingredient}"
        norm_subject = _normalize_name(subject)

        if norm_subject in items:
            items[norm_subject]["observaciones"] = obs_text

    standalone_obs = re.compile(
        r"\b(sin|con)\s+"
        r"([a-zA-ZáéíóúüñÁÉÍÓÚÜÑ][\wáéíóúüñÁÉÍÓÚÜÑ\-]*)",
        re.IGNORECASE,
    )

    subj_obs_spans = {(m.start(), m.end()) for m in subj_obs_pattern.finditer(text)}

    for match in standalone_obs.finditer(text):
        start, end = match.start(), match.end()
        if any(s <= start and end <= e for s, e in subj_obs_spans):
            continue

        modifier = match.group(1)  # "sin" or "con"
        ingredient = match.group(2)
        obs_text = f"{modifier} {ingredient}"

        if item_order:
            last = item_order[-1]
            if not items[last]["observaciones"]:
                items[last]["observaciones"] = obs_text

    total = 0
    for norm in item_order:
        item = items[norm]
        qty = item["cantidad"]
        price = _PRICE_TABLE.get(norm, 8000)  # default 8000 COP for unknown
        total += qty * price

    if not item_order:
        return {
            "items": [],
            "total": 0,
        }

    return {
        "items": [items[norm] for norm in item_order],
        "total": total,
    }

def extract_order(text: str) -> dict[str, Any]:
    """Extrae la orden de un texto en español.

    Intenta usar el LLM de Gemini primero; si el API no está disponible o devuelve datos inválidos, 
    cae hacia un analizador basado en reglas.

    Args:
        text: Orden en español (e.g.,
              "Quiero 1 hamburguesa y 1 Coca-cola. La hamburguesa sin cebolla").

    Returns:
        Un diccionario con "items" (lista de diccionarios de artículos) y "total" (entero).

    Raises:
        ValueError: Si el texto de entrada no es una cadena.
    """
    if not isinstance(text, str):
        raise ValueError(f"Se esperaba una cadena de texto, se recibió {type(text).__name__}")

    # 1. Try LLM (Groq)
    prompt = build_prompt(text)
    response = call_llm(prompt)

    if response is not None:
        order = parse_response(response)
        if order is not None and validate_order(order):
            logger.info("Orden extraída exitosamente mediante el LLM de Groq")
            # Ensure total is an int
            order["total"] = int(order["total"])
            return order
        logger.info("Respuesta del LLM inválida o no parseable – intentando fallback")

    # 2. Rule-based fallback
    logger.info("Using rule-based fallback parser")
    order = rule_based_fallback(text)

    if validate_order(order):
        logger.info("Orden extraída exitosamente mediante el analizador de respaldo")
    else:
        logger.warning("El analizador de respaldo produjo una orden inválida – devolviendo orden vacía")
        order = {"items": [], "total": 0}

    return order


if __name__ == "__main__":
    import sys

    # Ejecucion directa: python order_extractor.py "tu pedido aqui"
    logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")

    texto = " ".join(sys.argv[1:]) or "Quiero 1 hamburguesa y 1 Coca-cola. La hamburguesa sin cebolla"
    print(f">>> Pedido: {texto}")
    print(json.dumps(extract_order(texto), ensure_ascii=False, indent=2))
