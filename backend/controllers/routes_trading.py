"""Blueprint de rutas de trading: /api/trading/<symbol>

Endpoint principal para obtener datos de trading (precios, indicadores, historial)
con soporte para crypto y stocks, rate limiting y cache.
"""

import logging
from flask import Blueprint, jsonify, request, g
from common.cache import rate_limited
from common import market_store
from common.cache import get_stock_provider
from common.redis_client import is_feeder_role
from database import chat_store, market_preferences
from auth.guards import public

logger = logging.getLogger(__name__)

trading_bp = Blueprint('trading', __name__)

_get_cached_fn = None


def init_trading_routes(get_trading_cached_fn):
    """Inyecta la función de obtención de datos cacheados para evitar imports circulares."""
    global _get_cached_fn
    _get_cached_fn = get_trading_cached_fn


@trading_bp.get('/api/trading/provider-preference')
def get_provider_preference():
    try:
        user = getattr(g, "current_user", None)
        if not user or not user.get("id"):
            return jsonify({'error': 'Unauthorized'}), 401
        provider = market_preferences.get_crypto_provider(user["id"])
        return jsonify({'crypto_provider': provider})
    except ValueError as error:
        return jsonify({'error': str(error)}), 400
    except Exception:
        logger.exception("[TradingData] No se pudo cargar la preferencia del proveedor")
        return jsonify({'error': 'No se pudo cargar la preferencia del proveedor.'}), 500


@trading_bp.patch('/api/trading/provider-preference')
def update_provider_preference():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'JSON object body required.'}), 400
    provider = data.get('crypto_provider')
    if provider not in ('binance', 'coinbase', 'kraken'):
        return jsonify({'error': 'crypto_provider must be binance, coinbase, or kraken.'}), 400
    try:
        user = getattr(g, "current_user", None)
        if not user or not user.get("id"):
            return jsonify({'error': 'Unauthorized'}), 401
        saved_provider = market_preferences.update_crypto_provider(
            user["id"], provider
        )
        return jsonify({'crypto_provider': saved_provider})
    except ValueError as error:
        return jsonify({'error': str(error)}), 400
    except Exception:
        logger.exception("[TradingData] No se pudo guardar la preferencia del proveedor")
        return jsonify({'error': 'No se pudo guardar la preferencia del proveedor.'}), 500


@trading_bp.get('/api/trading/feed-health')
@public
def get_feed_health():
    """Diagnostico del feed: quien escribe, que salas hay y que tan fresco esta.

    Sirve para distinguir un simbolo malo de un feeder caido sin tener que leer
    logs: en modo Redis la API no consulta el exchange, asi que un snapshot
    ausente o viejo es un problema del worker, no del frontend.
    """
    ip = request.remote_addr or 'unknown'
    if rate_limited(ip):
        return jsonify({'error': 'Too many requests'}), 429

    health = market_store.feed_health()
    health['role'] = 'feeder' if is_feeder_role() else 'api'
    symbol = (request.args.get('symbol') or '').upper()
    interval = request.args.get('interval', '15m')
    market = request.args.get('market', 'crypto')
    provider = (
        get_stock_provider(symbol.upper())
        if market == 'stock'
        else request.args.get('provider', 'coinbase')
    )
    if symbol:
        health['requested'] = {
            'feed': f'{market}:{provider}:{symbol}:{interval}',
            'snapshot_age_seconds': market_store.snapshot_age(provider, symbol, interval),
            'tape_last_trade_ms': market_store.tape_last_time(provider, symbol),
        }
    return jsonify(health)


@trading_bp.route('/api/trading/<symbol>')
def get_trading_data(symbol):
    """ENDPOINT: OBTIENE DATOS DE TRADING PARA UN SIMBOLO, APLICANDO RATE LIMIT POR IP."""
    ip = request.remote_addr or 'unknown'
    if rate_limited(ip):
        return jsonify({'error': 'Too many requests'}), 429

    interval = request.args.get('interval', '15m')
    market = request.args.get('market', 'crypto')
    provider = request.args.get('provider', 'coinbase')
    force = request.args.get('force', '0') == '1'
    if market not in ('crypto', 'crypto_perp', 'stock'):
        market = 'crypto'
    if market == 'stock':
        provider = get_stock_provider(symbol.upper())
    elif market == 'crypto_perp':
        provider = 'kraken'
    elif provider not in ('binance', 'coinbase', 'kraken'):
        return jsonify({'error': 'Proveedor no soportado'}), 400
    try:
        data = _get_cached_fn(
            symbol, interval, market, force=force, provider=provider
        )
        return jsonify(data)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except RuntimeError as e:
        # El feeder no publico la clave: el servicio esta caido o desconectado.
        logger.warning(f"[TradingData] feed indisponible para {symbol} {interval}: {e}")
        return jsonify({'error': str(e)}), 503
    except Exception as e:
        if '429' in str(e):
            return jsonify({'error': 'TradingView Rate Limit Exceeded'}), 429
        return jsonify({'error': str(e)}), 500
