import unittest

import httpx

from bot.api.core_switch import CoreSwitchClient
from bot.formatters import (
    format_contactors,
    format_system_events,
    format_temperature,
)
from bot.notifications import FarmStateNotifier


class TemperatureFormattingTests(unittest.TestCase):
    def test_temperature_payload_includes_transformer_and_ambient_values(self):
        payload = {
            "success": True,
            "data": {
                "temperature_c": 52.1,
                "ambient_temperature_c": 25.3,
            },
        }

        text = format_temperature(payload)
        self.assertIn("Temperatura", text)
        self.assertIn("Trafo: <b>52.1</b> °C", text)
        self.assertIn("Ambiente: <b>25.3</b> °C", text)

    def test_contactors_normalize_boolean_and_unknown_states(self):
        status = {
            "C1": {"name": "C1", "state": True},
            "C2": {"name": "C2", "state": False},
            "C3": {"name": "C3", "state": "desconocido"},
        }

        text = format_contactors(status)
        self.assertIn("🟢 C1", text)
        self.assertIn("<b>ON</b>", text)
        self.assertIn("🔴 C2", text)
        self.assertIn("<b>OFF</b>", text)
        self.assertIn("⚪ C3", text)
        self.assertIn("<b>UNKNOWN</b>", text)

    def test_contactors_handles_api_nested_contactors_key(self):
        """La API real devuelve {contactors: {C1, C2, C3}}."""
        status = {
            "contactors": {
                "C1": {"name": "Contactor 1", "state": "ON"},
                "C2": {"name": "Contactor 2", "state": "OFF"},
                "C3": {"name": "Contactor 3", "state": "UNKNOWN", "error": "Offline"},
            }
        }

        text = format_contactors(status)
        self.assertIn("🟢 C1 (Contactor 1): <b>ON</b>", text)
        self.assertIn("🔴 C2 (Contactor 2): <b>OFF</b>", text)
        self.assertIn("⚪ C3 (Contactor 3): <b>FUERA DE LÍNEA</b>", text)
        self.assertIn("⚠ Offline", text)

    def test_contactors_offline_boolean_and_specific_error(self):
        status = {
            "contactors": {
                "C1": {"name": "Contactor 1", "state": "UNKNOWN", "online": False},
                "C2": {"name": "Contactor 2", "state": "OFF", "error": "Sobrecarga"},
                "C3": {"name": "Contactor 3", "state": "UNKNOWN", "error": "Timeout RS485"},
            }
        }

        text = format_contactors(status)
        self.assertIn("⚪ C1 (Contactor 1): <b>FUERA DE LÍNEA</b>", text)
        self.assertIn("🔴 C2 (Contactor 2): <b>OFF</b>", text)
        self.assertIn("⚠ Sobrecarga", text)
        self.assertIn("⚪ C3 (Contactor 3): <b>ERROR</b>", text)
        self.assertIn("⚠ Timeout RS485", text)

    def test_system_event_format_includes_reason_time_and_recorded_voltage(self):
        text = format_system_events(
            {
                "events": [
                    {
                        "timestamp": "2026-09-28 09:29:19 -0600",
                        "action": "OFF",
                        "reason": "LOW_VOLTAGE",
                        "details": {"L1": 210.0, "L2": 219.0, "L3": 218.0},
                    },
                    {
                        "timestamp": "2026-09-28 09:30:19 -0600",
                        "action": "OFF",
                        "reason": "Manual <shutdown>",
                        "details": {},
                    },
                ]
            }
        )

        self.assertIn("2026-09-28 09:29:19 -0600", text)
        self.assertIn("LOW_VOLTAGE", text)
        self.assertIn("L1: 210.0 V", text)
        self.assertIn("Manual &lt;shutdown&gt;", text)
        self.assertIn("no registrado en este evento", text)

class FarmStateNotifierTests(unittest.TestCase):
    def test_all_contactors_off_is_farm_off(self):
        status = {
            "contactors": {
                "C1": {"state": False},
                "C2": {"state": "OFF"},
                "C3": {"state": 0},
            }
        }
        self.assertEqual(FarmStateNotifier.state_from_status(status), "OFF")

    def test_all_contactors_on_is_farm_on(self):
        status = {
            "contactors": {
                "C1": {"state": True},
                "C2": {"state": "ON"},
                "C3": {"state": 1},
            }
        }
        self.assertEqual(FarmStateNotifier.state_from_status(status), "ON")


class CoreSwitchClientSwitchCompatibilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_system_events_uses_logs_endpoint_and_limit(self):
        client = CoreSwitchClient("http://example.test")
        seen = []

        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {"events": [], "count": 0}

        class FakeTransport:
            async def get(self, path, params=None):
                seen.append((path, params))
                return FakeResponse()

        client._client = FakeTransport()

        result = await client.system_events(limit=5)

        self.assertEqual(result, {"events": [], "count": 0})
        self.assertEqual(seen, [("/logs/events", {"limit": 5})])

    async def test_switch_contactor_retries_lowercase_endpoint(self):
        client = CoreSwitchClient("http://example.test")
        seen = []

        class FakeResponse:
            def __init__(self, payload):
                self._payload = payload

            def raise_for_status(self):
                return None

            def json(self):
                return self._payload

        class FakeTransport:
            async def post(self, path, json=None):
                seen.append((path, json))
                if path == "/switch/c1":
                    return FakeResponse({"success": True, "message": "ok"})
                raise httpx.HTTPStatusError("not found", request=httpx.Request("POST", "http://example.test" + path), response=httpx.Response(404, request=httpx.Request("POST", "http://example.test" + path)))

        client._client = FakeTransport()

        result = await client.switch_contactor("C1", True)

        self.assertTrue(result["success"])
        self.assertTrue(any(path == "/switch/c1" for path, _ in seen))

    async def test_switch_general_retries_compatibility_payload(self):
        client = CoreSwitchClient("http://example.test")
        seen = []

        class FakeResponse:
            def __init__(self, payload):
                self._payload = payload

            def raise_for_status(self):
                return None

            def json(self):
                return self._payload

        class FakeTransport:
            async def post(self, path, json=None):
                seen.append((path, json))
                if path == "/switch/general" and json == {"estado": True}:
                    return FakeResponse({"success": True, "message": "ok"})
                raise httpx.HTTPStatusError("not found", request=httpx.Request("POST", "http://example.test" + path), response=httpx.Response(404, request=httpx.Request("POST", "http://example.test" + path)))

        client._client = FakeTransport()

        result = await client.switch_general(True)

        self.assertTrue(result["success"])
        self.assertTrue(any(path == "/switch/general" and payload == {"estado": True} for path, payload in seen))


if __name__ == "__main__":
    unittest.main()
