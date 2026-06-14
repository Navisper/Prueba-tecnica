# AI-Powered Order Extractor

Extrae pedidos de restaurante desde texto libre a JSON estructurado usando IA (Groq / Llama 3.3).

## Instalación

```bash
pip install -r requirements.txt
```

## Configurar API Key (Groq)

Se usa Groq por su free tier amplio (~30 req/min, ~14.400 req/dia) y respuestas muy rapidas, evitando agotar la cuota durante el desarrollo y los tests.

1. Ve a [Groq Console](https://console.groq.com/keys)
2. Crea una API key gratuita (no requiere tarjeta de credito)
3. Configurala como variable de entorno o en el archivo `.env`:

**Archivo `.env`:**
```
GROQ_API_KEY="tu-api-key"
```

**Windows (PowerShell):**
```powershell
$env:GROQ_API_KEY="tu-api-key"
```

**Linux/Mac:**
```bash
export GROQ_API_KEY="tu-api-key"
```

> El archivo `.env` se carga automaticamente al importar el modulo. Si no configuras una API key, la funcion usara un parser basado en reglas como fallback automatico.

## Uso

```python
from order_extractor import extract_order

pedido = "Quiero 1 hamburguesa y 1 Coca-cola. La hamburguesa sin cebolla"
resultado = extract_order(pedido)
print(resultado)
# {
#   "items": [
#     {"item": "hamburguesa", "cantidad": 1, "observaciones": "sin cebolla"},
#     {"item": "Coca-cola", "cantidad": 1, "observaciones": ""}
#   ],
#   "total": 20000
# }
```

## Ejecucion real (probar contra la API de Groq)

El modulo es ejecutable directamente y carga la `GROQ_API_KEY` desde `.env`:

```bash
# Con un pedido propio
python order_extractor.py "2 pizzas y una coca-cola sin hielo"

# Sin argumentos (usa un pedido de ejemplo)
python order_extractor.py
```

Los logs indican que rama se uso:

- `[INFO] Orden extraida exitosamente mediante el LLM de Groq` -> uso la API real
- `[INFO] Using rule-based fallback parser` -> uso el parser de reglas (sin key, sin red o cuota agotada)

## Tests

Los tests **simulan el LLM** (con `unittest.mock`), por lo que son rapidos, deterministas y no consumen cuota de la API:

```bash
python -m unittest test_order.py -v
```

## Como usa la IA?

1. **Prompt estructurado**: Se envia el texto del pedido a Groq (modelo `llama-3.3-70b-versatile`) con un prompt que especifica el formato JSON exacto.
2. **Modo JSON**: Se usa `response_format={"type": "json_object"}` para garantizar una respuesta JSON valida, sin bloques markdown ni texto extra.
3. **Temperatura baja (0.1)**: Para respuestas deterministicas y consistentes.
4. **Validacion post-procesamiento**: El JSON devuelto se valida estructuralmente.
5. **Fallback inteligente**: Si la API falla, se agota la cuota o no hay conexion, un parser basado en regex asegura que el sistema nunca falle.

## Lo que aprendi

- **Prompt engineering**: Un prompt bien estructurado en español produce mejores resultados que uno generico en ingles para este caso de uso.
- **Resiliencia**: Combinar IA con un fallback deterministico hace el sistema mas robusto que depender solo del LLM.
- **Validacion**: Los LLMs a veces devuelven JSON con formato incorrecto -- validar la respuesta es crucial.
- **Costo-beneficio**: Para casos simples, un parser basado en reglas funciona sorprendentemente bien; el LLM funciona mejor con frases ambiguas o creativas.

## Que mejoraria?

- **Modelo offline**: Empaquetar un modelo pequeño (ej: Gemma 2B, nemotron, qwen, etc) para uso sin internet.
- **Mas idiomas**: Soporte multilingue con deteccion automatica.
- **Menu personalizado**: Permitir definir precios y productos del restaurante.
- **Manejo de combos**: Detectar ofertas tipo "combo hamburguesa + bebida por $20,000".
- **Streaming**: Procesar pedidos por voz usando STT + LLM.
- **Api Rest**: Exponer endpoint para permitir la conexion con varios sistemas.

## Estructura del proyecto

```
Prueba-tecnica/
├── order_extractor.py   # Modulo principal con la logica de extraccion
├── test_order.py        # Tests unitarios
├── requirements.txt     # Dependencias Python
├── .env                 # API key (GROQ_API_KEY) - no versionar
└── README.md            # Este archivo
```
