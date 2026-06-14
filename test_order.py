"""Unit tests for order_extractor.py.

Los tests NO llaman a la API real: el LLM se simula con unittest.mock.
Asi las pruebas son rapidas, deterministas, no dependen de la red y no
consumen cuota de la API. Se cubren ambas ramas: la del LLM y la del
parser de respaldo basado en reglas.
"""

import json
import unittest
from unittest.mock import patch

import order_extractor
from order_extractor import extract_order


def _llm_json(items, total):
    """Construye una respuesta JSON como la devolveria el LLM."""
    return json.dumps({"items": items, "total": total})


class TestExtractOrderWithLLM(unittest.TestCase):
    """Rama del LLM: call_llm se simula para no tocar la API real."""

    def test_basic_order(self) -> None:
        """Orden simple parseada desde la respuesta (simulada) del LLM."""
        fake = _llm_json(
            [
                {"item": "hamburguesa", "cantidad": 1, "observaciones": "sin cebolla"},
                {"item": "Coca-cola", "cantidad": 1, "observaciones": ""},
            ],
            20000,
        )
        with patch.object(order_extractor, "call_llm", return_value=fake) as mock_llm:
            result = extract_order(
                "Quiero 1 hamburguesa y 1 Coca-cola. La hamburguesa sin cebolla"
            )

        mock_llm.assert_called_once()
        self.assertIn("items", result)
        self.assertIn("total", result)
        self.assertEqual(len(result["items"]), 2)
        self.assertGreater(result["total"], 0)

        hamburguesa = next(
            (i for i in result["items"] if "hamburguesa" in i["item"].lower()), None
        )
        self.assertIsNotNone(hamburguesa)
        self.assertIn("sin cebolla", hamburguesa["observaciones"].lower())

    def test_total_coerced_to_int(self) -> None:
        """Si el LLM devuelve el total como float, debe convertirse a int."""
        fake = _llm_json(
            [{"item": "pizza", "cantidad": 1, "observaciones": ""}], 20000.0
        )
        with patch.object(order_extractor, "call_llm", return_value=fake):
            result = extract_order("Quiero una pizza")

        self.assertIsInstance(result["total"], int)
        self.assertEqual(result["total"], 20000)

    def test_llm_response_with_markdown_fences(self) -> None:
        """Respuesta del LLM envuelta en ```json ... ``` debe parsearse igual."""
        inner = _llm_json(
            [{"item": "perro", "cantidad": 2, "observaciones": ""}], 20000
        )
        fake = f"```json\n{inner}\n```"
        with patch.object(order_extractor, "call_llm", return_value=fake):
            result = extract_order("2 perros")

        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["cantidad"], 2)

    def test_invalid_json_falls_back(self) -> None:
        """Si el LLM devuelve JSON invalido, se usa el parser de reglas."""
        with patch.object(order_extractor, "call_llm", return_value="no soy json {"):
            result = extract_order("2 hamburguesas")

        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["cantidad"], 2)
        self.assertGreater(result["total"], 0)

    def test_invalid_structure_falls_back(self) -> None:
        """JSON valido pero con estructura invalida -> fallback."""
        bad = json.dumps({"items": "no es una lista", "total": 100})
        with patch.object(order_extractor, "call_llm", return_value=bad):
            result = extract_order("1 pizza")

        self.assertGreaterEqual(len(result["items"]), 1)
        self.assertGreater(result["total"], 0)


class TestExtractOrderFallback(unittest.TestCase):
    """Rama de respaldo: call_llm devuelve None (sin API / sin cuota)."""

    def setUp(self) -> None:
        # Forzar la rama de reglas en todos los tests de esta clase.
        patcher = patch.object(order_extractor, "call_llm", return_value=None)
        self.mock_llm = patcher.start()
        self.addCleanup(patcher.stop)

    def test_basic_order(self) -> None:
        result = extract_order(
            "Quiero 1 hamburguesa y 1 Coca-cola. La hamburguesa sin cebolla"
        )
        self.assertEqual(len(result["items"]), 2)
        self.assertGreater(result["total"], 0)

        hamburguesa = next(
            (i for i in result["items"] if "hamburguesa" in i["item"].lower()), None
        )
        self.assertIsNotNone(hamburguesa)
        self.assertIn("sin cebolla", hamburguesa["observaciones"].lower())

    def test_simple_order(self) -> None:
        result = extract_order("Quiero una pizza")
        self.assertGreaterEqual(len(result["items"]), 1)
        self.assertGreater(result["total"], 0)

    def test_empty_input(self) -> None:
        result = extract_order("")
        self.assertIn("items", result)
        self.assertIn("total", result)
        self.assertEqual(result["items"], [])
        self.assertEqual(result["total"], 0)

    def test_order_structure(self) -> None:
        result = extract_order("2 hamburguesas y 3 cocas")
        self.assertGreaterEqual(len(result["items"]), 1)
        for item in result["items"]:
            self.assertIn("item", item)
            self.assertIn("cantidad", item)
            self.assertIn("observaciones", item)
            self.assertIsInstance(item["cantidad"], int)
            self.assertGreater(item["cantidad"], 0)


class TestExtractOrderValidation(unittest.TestCase):
    """Validacion de entrada (no depende del LLM)."""

    def test_non_string_input_raises(self) -> None:
        with self.assertRaises(ValueError):
            extract_order(123)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
