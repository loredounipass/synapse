"""Blueprint REST para parámetros de Trading Setup configurables por usuario: /api/setups/parameters."""

import logging
from flask import Blueprint, jsonify, request, g

from services.setups.parameters_service import (
    get_user_parameters_profile,
    update_user_parameters_profile,
    reset_user_parameters_profile,
)

logger = logging.getLogger(__name__)

setup_parameters_bp = Blueprint(
    "setup_parameters", __name__, url_prefix="/api/setups/parameters"
)


def _current_owner_id():
    user = getattr(g, "current_user", None)
    if user and user.get("id"):
        return user["id"]
    return None


@setup_parameters_bp.route("", methods=["GET"])
def get_setup_parameters_route():
    """Obtiene los parámetros de setup del usuario autenticado + esquema de los 19 indicadores."""
    owner_id = _current_owner_id()
    if not owner_id:
        return jsonify({"error": "Unauthorized"}), 401
    try:
        profile = get_user_parameters_profile(owner_id)
        return jsonify(profile), 200
    except Exception as exc:
        logger.exception("[SetupParametersRoutes] Error obteniendo parámetros: %s", exc)
        return jsonify({"error": "No se pudieron obtener los parámetros de setup."}), 500


@setup_parameters_bp.route("", methods=["PATCH", "PUT"])
def update_setup_parameters_route():
    """Actualiza y persiste la configuración de reglas globales e indicadores del usuario."""
    owner_id = _current_owner_id()
    if not owner_id:
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Se requiere un cuerpo JSON válido."}), 400

    try:
        updated = update_user_parameters_profile(owner_id, data)
        return jsonify(updated), 200
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 400
    except Exception as exc:
        logger.exception("[SetupParametersRoutes] Error guardando parámetros: %s", exc)
        return jsonify({"error": "No se pudieron guardar los parámetros de setup."}), 500


@setup_parameters_bp.route("/reset", methods=["POST"])
def reset_setup_parameters_route():
    """Restaura los parámetros de setup del usuario a valores predeterminados."""
    owner_id = _current_owner_id()
    if not owner_id:
        return jsonify({"error": "Unauthorized"}), 401
    try:
        reset_profile = reset_user_parameters_profile(owner_id)
        return jsonify(reset_profile), 200
    except Exception as exc:
        logger.exception("[SetupParametersRoutes] Error restaurando parámetros: %s", exc)
        return jsonify({"error": "No se pudieron restaurar los parámetros de setup."}), 500
