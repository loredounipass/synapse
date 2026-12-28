"""Smoke test EN VIVO de la WebSocket API de Kraken (SOLO LECTURA).

Verifica, contra la API real de Kraken, que:
  1. La API key tiene el permiso 'Access WebSocket API' y puede obtener un
     token vía REST GetWebSocketsToken.
  2. La conexión privada wss://ws-auth.kraken.com acepta la suscripción a
     `openOrders` (recibimos subscriptionStatus).
  3. El endpoint Balance responde (Query Funds).

NO coloca, modifica ni cancela órdenes: todas las llamadas son de lectura.

Uso:
    set KRAKEN_LIVE_TEST=1   (Windows)  /  export KRAKEN_LIVE_TEST=1  (Linux/Mac)
    python tests/live_kraken_ws_smoke.py

Se omite automáticamente si KRAKEN_LIVE_TEST != 1 o si faltan credenciales,
por lo que nunca interfiere con la suite unitaria (pytest/unittest no lo
descubre: el nombre no coincide con test_*.py).
"""

import json
import os
import sys
import time
from pathlib import Path

# Permite ejecutar el script desde cualquier carpeta.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

import websocket  # noqa: E402

from services.kraken_execution.kraken_config import (  # noqa: E402
    is_credentials_configured,
)
from services.kraken_execution.kraken_client import kraken_private_post  # noqa: E402
from services.kraken_execution.kraken_ws_client import WS_AUTH_URL  # noqa: E402

LIVE_FLAG = os.getenv("KRAKEN_LIVE_TEST", "").strip().lower() in ("1", "true", "yes", "on")
WS_WAIT_SECONDS = 8.0


def _ok(label, detail=""):
    print(f"  [OK]   {label}{(' — ' + detail) if detail else ''}")


def _fail(label, detail=""):
    print(f"  [FAIL] {label}{(' — ' + detail) if detail else ''}")


def step1_token():
    print("\n[1/3] Token WebSocket vía REST GetWebSocketsToken (permiso 'Access WebSocket API')")
    result = kraken_private_post("GetWebSocketsToken", {})
    token = result.get("token")
    if not token:
        _fail("GetWebSocketsToken", "no devolvió token")
        return None
    _ok("Token obtenido", f"{len(token)} chars, vence en ~{result.get('expires', 900)}s")
    return token


def step2_ws_subscribe(token):
    print(f"\n[2/3] Conexión privada {WS_AUTH_URL} + suscripción a 'openOrders'")
    ws = None
    got_status = False
    try:
        ws = websocket.WebSocket()
        ws.settimeout(WS_WAIT_SECONDS)
        ws.connect(WS_AUTH_URL, timeout=15)
        ws.send(json.dumps({
            "event": "subscribe",
            "subscription": {"name": "openOrders", "token": token},
        }))
        _ok("Conexión WS establecida y suscripción enviada")

        deadline = time.time() + WS_WAIT_SECONDS
        while time.time() < deadline:
            raw = ws.recv()
            if not raw:
                continue
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            if isinstance(msg, dict) and msg.get("event") == "subscriptionStatus":
                status = msg.get("status")
                if status == "subscribed":
                    _ok("subscriptionStatus", f"canal={msg.get('subscription', {}).get('name', 'openOrders')}")
                    got_status = True
                    break
                if status == "error":
                    _fail("subscriptionStatus", str(msg.get("errorMessage")))
                    break
            # Otros eventos (heartbeat, datos) se ignoran en el smoke test.
        if not got_status:
            _fail("subscriptionStatus", f"sin confirmación en {WS_WAIT_SECONDS}s")
        return got_status
    except Exception as exc:
        _fail("Conexión WS", str(exc))
        return False
    finally:
        try:
            if ws is not None:
                ws.close()
        except Exception:
            pass


def step3_balances():
    print("\n[3/3] Endpoint Balance (Query Funds)")
    balances = kraken_private_post("Balance", {})
    if not isinstance(balances, dict) or not balances:
        _fail("Balance", "respuesta vacía")
        return False
    _ok("Balance consultado", f"{len(balances)} activos")
    return True


def main():
    print("=" * 70)
    print("KRAKEN WebSocket SMOKE TEST (SOLO LECTURA — no envía órdenes)")
    print("=" * 70)

    if not LIVE_FLAG:
        print("\nOMITIDO: define KRAKEN_LIVE_TEST=1 para ejecutar el smoke test en vivo.")
        return 0
    if not is_credentials_configured():
        print("\nOMITIDO: faltan KRAKENAPI / KRAKENAPI_SECRET en backend/.env.")
        return 0

    results = []
    try:
        token = step1_token()
        results.append(bool(token))
        if token:
            results.append(step2_ws_subscribe(token))
        results.append(step3_balances())
    except Exception as exc:
        _fail("Error inesperado", str(exc))
        results.append(False)

    passed = sum(1 for r in results if r)
    total = len(results)
    print("\n" + "=" * 70)
    print(f"RESULTADO: {passed}/{total} verificaciones OK")
    print("=" * 70)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
