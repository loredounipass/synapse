"""Health check route — /api/health

Provides a simple public endpoint for load balancers and orchestrators
(Render, Docker, etc.) to verify the service is alive and responsive.
"""

from flask import Blueprint, jsonify
from auth.guards import public

health_bp = Blueprint("health", __name__)


@health_bp.route("/api/health")
@public
def health_check():
    """Return 200 OK if the service is running.

    This endpoint is excluded from JWT authentication via the ``@public``
    decorator so that external health checkers can call it without a token.
    """
    return jsonify({"status": "ok"}), 200
