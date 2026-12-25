"""Configuración compartida de los gateways de streaming WebSocket.

Fuente única del gap de recálculo por sala: antes cada gateway tenía la
constante duplicada (1.5 s) y cualquier ajuste exigía tocar los 6 archivos.
"""

import os

# Gap mínimo (en segundos) entre recálculos de payload por sala.
#
# Los ticks del WebSocket del exchange llegan continuo, pero cada recálculo
# reconstruye los 19 indicadores y escribe ~94 KB gzip en Redis (incluido el
# histórico). Este throttle limita esa frecuencia por sala. El cierre de vela
# SIEMPRE lo salta (los streams publican el cierre al instante) y la
# deduplicación por firma evita emits cuando el payload no cambió.
#
# Default 1.0 s = 1 actualización por segundo por sala (sensación "en vivo").
# Configurable vía STREAM_MIN_RECOMPUTE_GAP en .env. No bajar de 0.5 s: el
# frontend re-renderiza los charts con cada tick y la carga de Redis/CPU se
# multiplica. Subirlo (ej. 3.0) alivia el sistema con muchas salas activas.
MIN_RECOMPUTE_GAP = float(os.getenv('STREAM_MIN_RECOMPUTE_GAP', '1.0'))