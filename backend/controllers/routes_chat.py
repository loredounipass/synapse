"""Blueprint de rutas de chat/AI: /api/chat y /api/models

Endpoint del agente de trading AI con contexto multi-temporalidad.
"""

import logging
import queue
import threading

import json
import logging
import os
import queue
import threading
from uuid import UUID
from flask import Blueprint, jsonify, request, Response, stream_with_context, g
from services.chat import nvidia_chat, nvidia_chat_stream, NvidiaChatError, AVAILABLE_MODELS, classify_intent
from services.chat.config import normalize_agent_models
from services.chat.intent import requires_swarm_confirmation
from services.chat.mtf_orchestrator import analyze_multi_timeframe_concurrently
from services.chat.swarm import run_asymmetric_swarm
from services.setups.parameters_service import build_active_setup_policy
from common.cache import rate_limited
from common.cache import get_stock_provider
from database import chat_store
from auth.guards import public

logger = logging.getLogger(__name__)

chat_bp = Blueprint('chat', __name__)

# Timeframes disponibles para el contexto multi-temporalidad del agente
MTF_TIMEFRAMES = ('1m', '5m', '15m', '1h', '4h', '6h', '1d')
_SSE_KEEPALIVE_SECONDS = 8.0
_SWARM_TIMEOUT_SECONDS = float(os.getenv("SWARM_TIMEOUT_SECONDS", "95.0"))

# Se inyecta desde app.py al registrar el blueprint
_get_cached_fn = None


def init_chat_routes(get_trading_cached_fn):
    """Inyecta la funcion de cache para evitar imports circulares."""
    global _get_cached_fn
    _get_cached_fn = get_trading_cached_fn


def _build_multi_timeframe_context(symbol, current_interval, market,
                                   provider='coinbase'):
    """Snapshots compactos del MISMO activo en TODAS las temporalidades para
    que el agente compare alineacion de tendencias entre marcos. Lee de la
    cache de get_trading_cached (throttle REFRESH_MIN_GAP): la primera llamada
    por timeframe puede hacer un fetch REST, las siguientes son instantaneas."""
    snapshots = []
    for tf in MTF_TIMEFRAMES:
        if tf == current_interval:
            continue
        try:
            d = _get_cached_fn(symbol, tf, market, provider=provider)
        except Exception as e:
            logger.warning(f"[Chat] MTF fallo {symbol} {tf} ({market}): {e}")
            continue
        if not d or not isinstance(d, dict) or d.get('precio') is None:
            continue
        hist = d.get('history') or {}
        times = hist.get('times') or []
        snapshots.append({
            'timeframe': tf,
            'precio': d.get('precio'),
            'rsi': d.get('rsi'),
            'stochK': d.get('stochK'),
            'stochD': d.get('stochD'),
            'macdHistogram': d.get('macdHistogram'),
            'adx': d.get('adx'),
            'squeezeState': d.get('squeezeState'),
            'squeezeMomentum': d.get('squeezeMomentum'),
            'cci': d.get('cci'),
            'mfi': d.get('mfi'),
            'ema50': d.get('ema50'),
            'bbUpper': d.get('bbUpper'),
            'bbLower': d.get('bbLower'),
            'buySignals': d.get('buySignals'),
            'sellSignals': d.get('sellSignals'),
            'neutralSignals': d.get('neutralSignals'),
            'ts': times[-1] if times else None,
        })
    return snapshots


@chat_bp.route('/api/chat', methods=['POST'])
def chat_endpoint():
    """AI Trading Agent chat endpoint. Fetches latest indicator data for context."""
    ip = request.remote_addr or 'unknown'
    if rate_limited(ip):
        return jsonify({'error': 'Too many requests'}), 429
    data = request.get_json()
    if not isinstance(data, dict):
        return jsonify({'error': 'JSON object body required'}), 400

    prompt = data.get('prompt', '')
    if not isinstance(prompt, str) or not prompt.strip():
        return jsonify({'error': 'prompt is required'}), 400
    prompt = prompt.strip()
    user = getattr(g, "current_user", None)
    if not user or not user.get("id"):
        return jsonify({'error': 'Unauthorized'}), 401
    owner_id = user["id"]

    raw_session_id = data.get('session_id')
    try:
        current_session_id = str(UUID(str(raw_session_id)))
    except (ValueError, TypeError, AttributeError):
        return jsonify({'error': 'A valid session_id UUID is required.'}), 400

    state = chat_store.get_state(owner_id)
    current_session = next(
        (session for session in state['sessions'] if session['id'] == current_session_id),
        None,
    )
    if current_session is None:
        return jsonify({'error': 'Chat session not found.'}), 404

    selected_model = state.get('selected_model')
    default_model = selected_model if selected_model in AVAILABLE_MODELS else 'nvidia-nemotron'
    model_key = data.get('model', default_model)
    if not isinstance(model_key, str) or model_key not in AVAILABLE_MODELS:
        return jsonify({'error': 'Unknown chat model.'}), 400
    symbol = data.get('symbol', 'BTCUSDT')
    interval = data.get('interval', '15m')
    market = data.get('market', 'crypto')
    provider = data.get('provider', 'coinbase')
    if not isinstance(symbol, str) or not symbol or not isinstance(interval, str):
        return jsonify({'error': 'symbol and interval must be strings.'}), 400
    if market not in ('crypto', 'crypto_perp', 'stock'):
        market = 'crypto'
    if market == 'stock':
        provider = get_stock_provider(symbol.upper())
    elif market == 'crypto_perp':
        provider = 'kraken'
    elif provider not in ('binance', 'coinbase', 'kraken'):
        return jsonify({'error': 'Unsupported market data provider.'}), 400
    history = []
    for index, message in enumerate(current_session['messages']):
        if message.get('isError'):
            continue
        # El analisis de una respuesta previa pierde su sentido si se reenvia sin
        # decir de que exchange salio: se conservan los campos de procedencia que
        # el terminal guarda como metadata (provider/symbol/timeframe) para que
        # build_messages los etiquete.
        entry = {'role': message['role'], 'content': message['content']}
        for key in ('provider', 'symbol', 'timeframe'):
            if message.get(key) is not None:
                entry[key] = message[key]
        if index == 0 and entry['role'] == 'assistant':
            continue
        history.append(entry)
    if history and history[-1]['role'] == 'user' and history[-1]['content'] == prompt:
        history.pop()
    global_context = ' | '.join(
        f"{'Current session' if session['id'] == current_session_id else 'Session'} "
        f"[{session['symbol']}]: {session['title']}"
        for session in state['sessions']
    )
    temperature = data.get('temperature')  # None -> usa el default por modelo
    web_search_enabled = state['web_search_enabled']
    geo_context = data.get('geo_context') if isinstance(data.get('geo_context'), dict) else None
    sandbox_state = data.get('sandbox_state') if isinstance(data.get('sandbox_state'), dict) else None

    # ── Intent classification & Backend Authoritative Swarm Gate ──
    intent = classify_intent(prompt)
    raw_decision = str(data.get('swarm_decision') or '').strip().lower()
    raw_confirmed = bool(data.get('confirmed_swarm', False))
    raw_skip = bool(data.get('skip_swarm', False))
    raw_use_swarm = bool(data.get('use_swarm', False))

    is_declined = (raw_decision == 'declined') or (raw_skip and not raw_confirmed)
    is_confirmed_swarm = (
        not is_declined
        and (raw_decision == 'confirmed' or raw_confirmed or raw_use_swarm)
    )
    enforce_gate = bool(data.get('enforce_backend_swarm_gate', False)) or raw_decision == 'auto'
    if (
        enforce_gate
        and not is_declined
        and not is_confirmed_swarm
        and requires_swarm_confirmation(prompt, data.get('meta'))
    ):
        gate_payload = {
            'type': 'swarm_confirmation_required',
            'requires_swarm_confirmation': True,
            'symbol': symbol,
            'interval': interval,
            'market': market,
            'provider': provider,
        }
        if data.get('stream', False):
            def _gate_sse():
                yield f"data: {json.dumps(gate_payload, ensure_ascii=False)}\n\n"
            return Response(stream_with_context(_gate_sse()), mimetype='text/event-stream')
        return jsonify(gate_payload), 200

    user_agent_models = normalize_agent_models(
        data.get('agent_models'),
        base_models=state.get('agent_models'),
    )
    effective_model_key = (
        user_agent_models.get('prime') or model_key
        if is_confirmed_swarm
        else model_key
    )
    logger.info(
        f"[Chat] Intent: {intent} | swarm_confirmed={is_confirmed_swarm} | swarm_declined={is_declined} "
        f"| web_search={web_search_enabled} | model={effective_model_key} | Prompt: {prompt[:80]}"
    )

    # Snapshot del feed seleccionado: SIEMPRE se construye, sin depender de la
    # intencion. La tool MCP get_selected_market_data lo usa como fuente, y el
    # clasificador de intencion es un regex de palabras clave que clasifica como
    # 'casual' follow-ups legitimos ("y estos datos son reales?", "ETHUSDT 15m
    # — Lectura rapida"). Atar el snapshot a la intencion producia un falso
    # "sin datos" que hacia al agente retractarse de un analisis correcto.
    # El prompt sigue gateado por intencion (context.py resuelve effective_data),
    # asi que las charlas casuales no se inflan con indicadores.
    indicator_data = {}
    try:
        frontend_data = data.get('indicator_data')
        cached_data = (
            _get_cached_fn(symbol, interval, market, provider=provider)
            if _get_cached_fn else {}
        )

        # Only merge frontend values when they identify the same selected feed.
        if cached_data and isinstance(cached_data, dict):
            indicator_data = dict(cached_data)

        if (
            frontend_data
            and isinstance(frontend_data, dict)
            and frontend_data.get('provider') == provider
            and frontend_data.get('precio') is not None
        ):
            for k, v in frontend_data.items():
                if v is not None:
                    indicator_data[k] = v

        if market in ('crypto', 'crypto_perp'):
            order_flow = indicator_data.get('orderFlow')
            if (
                isinstance(order_flow, dict)
                and order_flow.get('provider') != provider
            ):
                logger.warning(
                    "[Chat] Omitiendo order flow de %s para solicitud del proveedor %s (%s)",
                    order_flow.get('provider', 'desconocido'),
                    provider,
                    symbol,
                )
                indicator_data['orderFlow'] = None

        # Multi-timeframe context & Enjambre Asimétrico:
        # SOLO se ejecutan cuando el usuario confirmó explícitamente el enjambre.
        # Si el usuario dijo "No" (is_declined o not is_confirmed_swarm), NO se lanzan
        # hilos MTF ni especialistas: se analiza únicamente el timeframe actual.
        setup_policy = build_active_setup_policy(owner_id) if intent in ('analysis', 'ambiguous') else None
        run_swarm_here = bool(intent in ('analysis', 'ambiguous') and is_confirmed_swarm and not is_declined)
        swarm_include_web = data.get('include_web')
        if swarm_include_web is None:
            swarm_include_web = bool(web_search_enabled or is_confirmed_swarm)

        if run_swarm_here and not data.get('stream', False):
            mtf_res = analyze_multi_timeframe_concurrently(
                _get_cached_fn, symbol, interval, market, provider=provider,
                setup_policy=setup_policy,
            )
            indicator_data['multi_timeframe'] = mtf_res.get('snapshots', [])
            indicator_data['mtf_analysis'] = mtf_res

            # En streaming SSE diferimos MTF + enjambre a generate_sse() para abrir
            # el stream al instante, emitir progreso en vivo y mantener keepalive.
            try:
                swarm_syn = run_asymmetric_swarm(
                    symbol=symbol,
                    current_interval=interval,
                    market=market,
                    provider=provider,
                    fetch_fn=_get_cached_fn,
                    include_web=bool(swarm_include_web),
                    orchestrator_model=effective_model_key,
                    agent_models=user_agent_models,
                    timeout_seconds=_SWARM_TIMEOUT_SECONDS,
                    setup_policy=setup_policy,
                )
                indicator_data['swarm_synthesis'] = swarm_syn.to_dict()
            except Exception as e_swarm:
                logger.warning(f"[Chat] Error en enjambre asimétrico: {e_swarm}")
                indicator_data['swarm_error'] = str(e_swarm)
    except Exception as e:
        logger.warning(f"[Chat] Error obteniendo indicator_data: {e}")
        if not isinstance(indicator_data, dict):
            indicator_data = {}
    finally:
        # La identidad del feed NUNCA se pierde, ni siquiera cuando el fetch
        # fallo: sin estos campos la tool reportaria 'sin datos' aunque Binance
        # estuviera respondiendo perfectamente.
        indicator_data['symbol'] = symbol
        indicator_data['timeframe'] = interval
        indicator_data['market'] = market
        indicator_data['provider'] = provider
        if geo_context:
            indicator_data['geo_context'] = geo_context

    # Si el cliente solicita streaming (SSE en tiempo real con pensamientos)
    if data.get('stream', False):
        use_swarm_stream = bool(
            intent in ('analysis', 'ambiguous')
            and is_confirmed_swarm
            and not is_declined
        )
        swarm_include_web_stream = data.get('include_web')
        if swarm_include_web_stream is None:
            swarm_include_web_stream = bool(web_search_enabled or is_confirmed_swarm)

        def generate_sse():
            try:
                if use_swarm_stream and 'swarm_synthesis' not in indicator_data:
                    evt_queue = queue.Queue()
                    swarm_box = {}

                    def _run_swarm():
                        try:
                            if 'mtf_analysis' not in indicator_data:
                                mtf_res = analyze_multi_timeframe_concurrently(
                                    _get_cached_fn, symbol, interval, market, provider=provider,
                                    setup_policy=setup_policy,
                                )
                                indicator_data['multi_timeframe'] = mtf_res.get('snapshots', [])
                                indicator_data['mtf_analysis'] = mtf_res
                            syn = run_asymmetric_swarm(
                                symbol=symbol,
                                current_interval=interval,
                                market=market,
                                provider=provider,
                                fetch_fn=_get_cached_fn,
                                include_web=bool(swarm_include_web_stream),
                                orchestrator_model=effective_model_key,
                                agent_models=user_agent_models,
                                timeout_seconds=_SWARM_TIMEOUT_SECONDS,
                                progress_cb=evt_queue.put,
                                setup_policy=setup_policy,
                            )
                            swarm_box['syn'] = syn
                        except Exception as e_sw:
                            swarm_box['err'] = e_sw
                        finally:
                            evt_queue.put(None)

                    t = threading.Thread(target=_run_swarm, daemon=True)
                    t.start()
                    # Última vista de cada agente: si el enjambre crashea, los agentes
                    # que no llegaron a un estado terminal (done/error) se marcan como
                    # FALLO para que la UI los muestre en rojo en vez de dejar puntos
                    # verdes colgados.
                    last_agent_status = {}
                    while True:
                        try:
                            ev = evt_queue.get(timeout=_SSE_KEEPALIVE_SECONDS)
                        except queue.Empty:
                            # Keepalive SSE estándar: evita timeout de proxy / watchdog cliente
                            # mientras especialistas lentos o búsqueda web siguen ejecutándose.
                            yield ": keepalive\n\n"
                            continue
                        if ev is None:
                            break
                        if ev.get('type') == 'agent_status' and ev.get('agent'):
                            last_agent_status[ev['agent']] = ev.get('status')
                        yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                    t.join(timeout=2.0)
                    if 'syn' in swarm_box:
                        indicator_data['swarm_synthesis'] = swarm_box['syn'].to_dict()
                    elif 'err' in swarm_box:
                        logger.warning(f"[Chat] Error en enjambre asimétrico SSE: {swarm_box['err']}")
                        indicator_data['swarm_error'] = str(swarm_box['err'])
                        for agent_key in ('1d', '4h', '1h', '15m', '1m', 'web'):
                            if last_agent_status.get(agent_key) not in ('done', 'error'):
                                yield f"data: {json.dumps({'type': 'agent_status', 'agent': agent_key, 'status': 'error', 'detail': str(swarm_box['err'])}, ensure_ascii=False)}\n\n"

                stream_queue = queue.Queue()
                stop_event = threading.Event()

                def _run_chat_stream():
                    try:
                        for event in nvidia_chat_stream(
                            prompt=prompt,
                            model_key=effective_model_key,
                            temperature=temperature,
                            history=history,
                            global_context=global_context,
                            indicator_data=indicator_data,
                            intent=intent,
                            owner_id=owner_id,
                            current_session_id=current_session_id,
                            web_search_enabled=web_search_enabled,
                            geo_context=geo_context,
                            sandbox_state=sandbox_state,
                        ):
                            if stop_event.is_set():
                                break
                            stream_queue.put(("event", event))
                    except Exception as e_stream:
                        stream_queue.put(("error", e_stream))
                    finally:
                        stream_queue.put(("done", None))

                t_stream = threading.Thread(target=_run_chat_stream, daemon=True)
                t_stream.start()
                try:
                    while True:
                        try:
                            kind, payload_ev = stream_queue.get(timeout=_SSE_KEEPALIVE_SECONDS)
                        except queue.Empty:
                            # Mantener vivo el stream SSE mientras Woody Prime razona o ejecuta backtesting
                            yield ": keepalive\n\n"
                            continue
                        if kind == "done":
                            break
                        if kind == "error":
                            raise payload_ev
                        yield f"data: {json.dumps(payload_ev, ensure_ascii=False)}\n\n"
                finally:
                    stop_event.set()
                    t_stream.join(timeout=1.0)
            except Exception as e:
                yield f"data: {json.dumps({'type': 'agent_status', 'agent': 'prime', 'status': 'error'})}\n\n"
                yield f"data: {json.dumps({'type': 'error', 'error': str(e)})}\n\n"

        return Response(
            stream_with_context(generate_sse()),
            mimetype='text/event-stream',
            headers={
                'Cache-Control': 'no-cache',
                'X-Accel-Buffering': 'no',
                'Connection': 'keep-alive',
            }
        )

    # Primer intento con historial completo y herramientas MCP de memoria
    try:
        response, memory_accessed = nvidia_chat(
            prompt=prompt,
            model_key=effective_model_key,
            temperature=temperature,
            history=history,
            global_context=global_context,
            indicator_data=indicator_data,
            intent=intent,
            owner_id=owner_id,
            current_session_id=current_session_id,
            web_search_enabled=web_search_enabled,
            geo_context=geo_context,
            sandbox_state=sandbox_state,
        )
        return jsonify({
            'response': response,
            'model': model_key,
            'intent': intent,
            'memory_accessed': memory_accessed,
        })
    except NvidiaChatError as e:
        # Si fallo con historial y HAY historial, reintentar SIN historial
        # (el cambio de modelo puede causar incompatibilidad con el contexto previo)
        if history:
            logger.warning(f"[Chat] Reintentando sin historial tras error: {e}")
            try:
                response, memory_accessed = nvidia_chat(
                    prompt=prompt,
                    model_key=effective_model_key,
                    temperature=temperature,
                    history=None,
                    global_context=global_context,
                    indicator_data=indicator_data,
                    intent=intent,
                    owner_id=owner_id,
                    current_session_id=current_session_id,
                    web_search_enabled=web_search_enabled,
                    geo_context=geo_context,
                    sandbox_state=sandbox_state,
                )
                return jsonify({
                    'response': response,
                    'model': model_key,
                    'context_reset': True,
                    'intent': intent,
                    'memory_accessed': memory_accessed,
                })
            except NvidiaChatError as retry_err:
                return jsonify({
                    'error': str(retry_err),
                    'error_code': retry_err.code,
                }), 503
        # Sin historial o segundo fallo: devolver el error específico
        return jsonify({
            'error': str(e),
            'error_code': e.code,
        }), 503
    except Exception as e:
        return jsonify({'error': f'Chat error: {str(e)}'}), 500


@chat_bp.route('/api/models')
@public
def get_models():
    """Returns available AI models."""
    models = []
    for key, config in AVAILABLE_MODELS.items():
        models.append({
            'key': key,
            'name': config['name'],
            'provider': config['provider'],
            'free': config.get('free', False),
            'reasoning': config.get('reasoning', False),
        })
    return jsonify(models)


@chat_bp.route('/api/search/health')
def search_health():
    """Diagnóstico de búsqueda web protegido (requiere autenticación).

    Uso: GET /api/search/health?q=Binance+hack&source=all&time_range=week
    """
    ip = request.remote_addr or 'unknown'
    if rate_limited(ip):
        return jsonify({'error': 'Too many requests'}), 429

    import time as _t
    from urllib.parse import unquote
    import services.chat.web_search as ws

    q = unquote(request.args.get('q', 'Binance hack'))
    src = (request.args.get('source') or 'all').lower()
    tr = request.args.get('time_range') or None

    t0 = _t.monotonic()
    r = ws.web_search(q, max_results=5, source=src, time_range=tr)
    secs = round(_t.monotonic() - t0, 2)

    return jsonify({
        'config': {
            'WEB_SEARCH_PROVIDER': ws._PROVIDER_ORDER,
            'SERPAPI_KEY_LOADED': bool(ws._HAS_SERPAPI),
        },
        'query': q, 'source': src, 'time_range': tr,
        'seconds': secs,
        'count': r.get('count'), 'provider': r.get('provider'),
        'error': r.get('error'), 'widened': r.get('widened'),
        'debug': r.get('debug'),
        'sample_urls': [x.get('url') for x in (r.get('results') or [])[:5]],
    })


@chat_bp.route('/api/chat/swarm', methods=['POST'])
def chat_swarm_endpoint():
    """Ejecuta directamente el enjambre multiagente asimétrico y retorna su síntesis completa."""
    ip = request.remote_addr or 'unknown'
    if rate_limited(ip):
        return jsonify({'error': 'Too many requests'}), 429
    data = request.get_json() or {}
    symbol = data.get('symbol', 'ETH/USDT')
    interval = data.get('interval', '15m')
    market = data.get('market', 'crypto')
    provider = data.get('provider', 'coinbase')
    include_web = bool(data.get('include_web', True))
    agent_models = normalize_agent_models(data.get('agent_models'))

    synthesis = run_asymmetric_swarm(
        symbol=symbol,
        current_interval=interval,
        market=market,
        provider=provider,
        fetch_fn=_get_cached_fn,
        include_web=include_web,
        agent_models=agent_models,
    )
    return jsonify(synthesis.to_dict()), 200

