"""Persistencia en PostgreSQL para el Workspace IDE y archivos del Quant Sandbox."""

import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID

from database.chat_store import get_connection, normalize_owner_id

logger = logging.getLogger(__name__)

_tables_checked = False

MAX_SANDBOX_PATH_LEN = 240
MAX_SANDBOX_FILE_BYTES = 512 * 1024
MAX_OUTPUT_LOG_CHARS = 64000
VALID_SANDBOX_TABS = {"terminal", "editor", "metrics"}
RESERVED_SANDBOX_FILES = {"synapse_ctx.py", "__init__.py"}  # __init__.py allowed only in subdirs

DEFAULT_SANDBOX_MAIN_CODE = '''# Woody Agent - Algoritmo Cuantitativo de Backtesting
import json
import numpy as np
import pandas as pd


def run_simulation(df):
    """Evalúa cruces de medias y conserva las series reales del backtest."""
    print("[Sandbox] Inicializando motor de cálculo cuantitativo...")
    if df is None or df.empty or "close" not in df.columns:
        n = 500
        np.random.seed(42)
        returns = np.random.normal(0.0006, 0.012, n)
        prices = 100 * np.cumprod(1 + returns)
        df = pd.DataFrame({"close": prices, "volume": np.random.uniform(500, 2000, n)})

    closes = df["close"].astype(float).values
    n_candles = len(closes)
    print(f"[Sandbox] Historial analizado: {n_candles} velas")

    fast_ma = pd.Series(closes).rolling(window=10).mean().values
    slow_ma = pd.Series(closes).rolling(window=30).mean().values

    initial_capital = 10000.0
    period_returns = np.zeros(n_candles)
    trade_returns = []
    trades_log = []

    for i in range(30, n_candles - 1):
        if fast_ma[i] > slow_ma[i] and fast_ma[i - 1] <= slow_ma[i - 1]:
            entry_price = float(closes[i])
            exit_price = float(closes[i + 1])
            ret = (exit_price - entry_price) / entry_price
            period_returns[i + 1] += ret
            trade_returns.append(ret)
            trades_log.append({
                "entry_index": i,
                "exit_index": i + 1,
                "entry_price": entry_price,
                "exit_price": exit_price,
                "return_pct": float(ret * 100),
                "direction": "LONG",
            })

    equity = initial_capital * np.cumprod(1 + period_returns)
    benchmark = initial_capital * (closes / closes[0]) if n_candles and closes[0] else np.zeros(n_candles)
    wins = sum(1 for ret in trade_returns if ret > 0)
    total_trades = len(trade_returns)
    win_rate = wins / total_trades if total_trades else 0.0
    gross_win = sum(ret for ret in trade_returns if ret > 0)
    gross_loss = abs(sum(ret for ret in trade_returns if ret < 0))
    profit_factor = gross_win / gross_loss if gross_loss > 0 else 0.0
    total_return_pct = (equity[-1] / initial_capital - 1) * 100 if len(equity) else 0.0

    print(f"[RESULT] Total Trades: {total_trades}")
    print(f"[RESULT] Win Rate: {win_rate * 100:.2f}%")
    print(f"[RESULT] Profit Factor: {profit_factor:.2f}")
    print(f"[RESULT] Retorno Compuesto: {total_return_pct:.2f}%")

    timestamps = df["timestamp"].tolist() if "timestamp" in df.columns else list(range(n_candles))
    chart_payload = {
        "timestamps": timestamps,
        "equity": equity.tolist(),
        "benchmark": benchmark.tolist(),
        "initial_capital": initial_capital,
        "trades": trades_log,
    }
    ohlcv_columns = ["open", "high", "low", "close", "volume"]
    if all(column in df.columns for column in ohlcv_columns):
        chart_payload["candles"] = {
            "timestamp": timestamps,
            **{column: df[column].tolist() for column in ohlcv_columns},
        }
    print("[CHART] " + json.dumps(compact_chart_payload(chart_payload), allow_nan=False))

    return {
        "trades": total_trades,
        "win_rate": round(win_rate * 100, 1),
        "profit_factor": round(profit_factor, 2),
        "total_return_pct": round(total_return_pct, 2),
    }


if "df" in globals() and df is not None:
    results = run_simulation(df)
else:
    results = run_simulation(None)
'''


def is_valid_uuid(value: Any) -> bool:
    """Devuelve True si `value` es un UUID válido."""
    try:
        UUID(str(value))
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def normalize_sandbox_path(raw_path: Any) -> str:
    """Normaliza y valida rutas relativas dentro del workspace IDE."""
    if not isinstance(raw_path, str):
        raise ValueError("La ruta del archivo debe ser un texto válido.")
    cleaned = raw_path.strip().replace("\\", "/")
    cleaned = re.sub(r"/+", "/", cleaned).strip("/")
    if not cleaned:
        raise ValueError("La ruta del archivo no puede estar vacía.")
    if len(cleaned) > MAX_SANDBOX_PATH_LEN:
        raise ValueError(f"La ruta excede el máximo de {MAX_SANDBOX_PATH_LEN} caracteres.")
    if "\x00" in cleaned or ":" in cleaned.split("/")[0]:
        raise ValueError("Ruta inválida para el Sandbox.")

    parts = cleaned.split("/")
    for seg in parts:
        if not seg or seg in (".", ".."):
            raise ValueError(f"Segmento de ruta no permitido: '{seg}'.")
        if seg == "__pycache__" or seg.endswith(".pyc"):
            raise ValueError("No se permite escribir archivos internos de caché Python.")
        if any(ord(ch) < 32 for ch in seg):
            raise ValueError("La ruta contiene caracteres de control inválidos.")

    if cleaned == "synapse_ctx.py":
        raise ValueError("'synapse_ctx.py' está reservado para el puente de datos del Sandbox.")
    return "/".join(parts)


def infer_language(path: str) -> str:
    low = (path or "").lower()
    if low.endswith(".py"):
        return "python"
    if low.endswith(".json"):
        return "json"
    if low.endswith(".md"):
        return "markdown"
    if low.endswith(".csv"):
        return "csv"
    if low.endswith((".yaml", ".yml")):
        return "yaml"
    if low.endswith(".txt"):
        return "text"
    return "text"


def _compact_output_for_db(output: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(output, dict):
        return None
    compact = dict(output)
    for key in ("stdout", "stderr"):
        val = compact.get(key)
        if isinstance(val, str) and len(val) > MAX_OUTPUT_LOG_CHARS:
            compact[key] = val[-MAX_OUTPUT_LOG_CHARS:]
    return compact


def _ensure_tables(connection) -> None:
    global _tables_checked
    if _tables_checked:
        return
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS sandbox_workspaces (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    owner_id UUID NOT NULL UNIQUE,
                    name TEXT NOT NULL DEFAULT 'Quant Workspace',
                    entrypoint_path TEXT NOT NULL DEFAULT 'main.py',
                    active_file_path TEXT NOT NULL DEFAULT 'main.py',
                    open_tabs JSONB NOT NULL DEFAULT '["main.py"]'::jsonb,
                    active_tab TEXT NOT NULL DEFAULT 'terminal'
                        CHECK (active_tab IN ('terminal', 'editor', 'metrics')),
                    is_open BOOLEAN NOT NULL DEFAULT FALSE,
                    backtest_dataset_id TEXT,
                    last_output JSONB,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS sandbox_files (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    workspace_id UUID NOT NULL REFERENCES sandbox_workspaces(id) ON DELETE CASCADE,
                    owner_id UUID NOT NULL,
                    path TEXT NOT NULL,
                    content TEXT NOT NULL DEFAULT '',
                    language TEXT NOT NULL DEFAULT 'python',
                    last_modified_by TEXT NOT NULL DEFAULT 'user',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE (workspace_id, path)
                )
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS sandbox_files_workspace_path_idx
                    ON sandbox_files (workspace_id, path)
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS sandbox_files_owner_idx
                    ON sandbox_files (owner_id)
                """
            )
        connection.commit()
        _tables_checked = True
    except Exception as exc:
        logger.debug("[SandboxStore] No se pudieron verificar tablas del sandbox: %s", exc)


def _serialize_file(row: Dict[str, Any]) -> Dict[str, Any]:
    created_at = row.get("created_at")
    updated_at = row.get("updated_at")
    return {
        "id": str(row["id"]) if row.get("id") else None,
        "path": row["path"],
        "content": row.get("content") or "",
        "language": row.get("language") or infer_language(row["path"]),
        "last_modified_by": row.get("last_modified_by") or "user",
        "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else created_at,
        "updated_at": updated_at.isoformat() if hasattr(updated_at, "isoformat") else updated_at,
    }


def _serialize_workspace(row: Dict[str, Any]) -> Dict[str, Any]:
    open_tabs = row.get("open_tabs")
    if isinstance(open_tabs, str):
        try:
            open_tabs = json.loads(open_tabs)
        except Exception:
            open_tabs = ["main.py"]
    if not isinstance(open_tabs, list):
        open_tabs = ["main.py"]

    last_output = row.get("last_output")
    if isinstance(last_output, str):
        try:
            last_output = json.loads(last_output)
        except Exception:
            last_output = None

    active_tab = row.get("active_tab") or "terminal"
    if active_tab not in VALID_SANDBOX_TABS:
        active_tab = "terminal"

    updated_at = row.get("updated_at")
    return {
        "id": str(row["id"]),
        "owner_id": str(row["owner_id"]),
        "name": row.get("name") or "Quant Workspace",
        "entrypoint_path": row.get("entrypoint_path") or "main.py",
        "active_file_path": row.get("active_file_path") or "main.py",
        "open_tabs": open_tabs,
        "active_tab": active_tab,
        "is_open": bool(row.get("is_open", False)),
        "backtest_dataset_id": row.get("backtest_dataset_id"),
        "last_output": last_output if isinstance(last_output, dict) else None,
        "updated_at": updated_at.isoformat() if hasattr(updated_at, "isoformat") else updated_at,
    }


def _ensure_workspace_row(cursor, norm_owner: UUID) -> Dict[str, Any]:
    cursor.execute(
        """
        INSERT INTO sandbox_workspaces (owner_id)
        VALUES (%s)
        ON CONFLICT (owner_id) DO NOTHING
        """,
        (norm_owner,),
    )
    cursor.execute(
        """
        SELECT id, owner_id, name, entrypoint_path, active_file_path,
               open_tabs, active_tab, is_open, backtest_dataset_id,
               last_output, created_at, updated_at
        FROM sandbox_workspaces
        WHERE owner_id = %s
        """,
        (norm_owner,),
    )
    ws = cursor.fetchone()
    cursor.execute(
        "SELECT COUNT(*) AS cnt FROM sandbox_files WHERE workspace_id = %s",
        (ws["id"],),
    )
    cnt_row = cursor.fetchone()
    if not cnt_row or cnt_row["cnt"] == 0:
        cursor.execute(
            """
            INSERT INTO sandbox_files (workspace_id, owner_id, path, content, language, last_modified_by)
            VALUES (%s, %s, 'main.py', %s, 'python', 'system')
            ON CONFLICT (workspace_id, path) DO NOTHING
            """,
            (ws["id"], norm_owner, DEFAULT_SANDBOX_MAIN_CODE),
        )
    return ws


def get_workspace(owner_id: Any) -> Dict[str, Any]:
    """Obtiene (o inicializa) el workspace completo y todos los archivos del usuario."""
    norm_owner = normalize_owner_id(owner_id)
    with get_connection() as connection:
        _ensure_tables(connection)
        with connection.cursor() as cursor:
            ws = _ensure_workspace_row(cursor, norm_owner)
            cursor.execute(
                """
                SELECT id, path, content, language, last_modified_by, created_at, updated_at
                FROM sandbox_files
                WHERE workspace_id = %s
                ORDER BY path ASC
                """,
                (ws["id"],),
            )
            file_rows = cursor.fetchall()
        connection.commit()

    workspace = _serialize_workspace(ws)
    files = [_serialize_file(r) for r in file_rows]
    existing_paths = {f["path"] for f in files}
    if files:
        if workspace["active_file_path"] not in existing_paths:
            workspace["active_file_path"] = files[0]["path"]
        if workspace["entrypoint_path"] not in existing_paths:
            workspace["entrypoint_path"] = "main.py" if "main.py" in existing_paths else files[0]["path"]
        workspace["open_tabs"] = [p for p in workspace["open_tabs"] if p in existing_paths]
        if not workspace["open_tabs"]:
            workspace["open_tabs"] = [workspace["active_file_path"]]

    return {"workspace": workspace, "files": files}


def get_workspace_files_map(owner_id: Any) -> Tuple[Dict[str, str], str]:
    """Devuelve ({path: content}, entrypoint_path) para ejecutar el proyecto completo."""
    data = get_workspace(owner_id)
    files_map = {f["path"]: f["content"] for f in data["files"]}
    entrypoint = data["workspace"]["entrypoint_path"]
    return files_map, entrypoint


def read_file(owner_id: Any, path: str) -> Optional[Dict[str, Any]]:
    norm_owner = normalize_owner_id(owner_id)
    clean_path = normalize_sandbox_path(path)
    with get_connection() as connection:
        _ensure_tables(connection)
        with connection.cursor() as cursor:
            ws = _ensure_workspace_row(cursor, norm_owner)
            cursor.execute(
                """
                SELECT id, path, content, language, last_modified_by, created_at, updated_at
                FROM sandbox_files
                WHERE workspace_id = %s AND path = %s
                """,
                (ws["id"], clean_path),
            )
            row = cursor.fetchone()
        connection.commit()
    return _serialize_file(row) if row else None


def upsert_file(
    owner_id: Any,
    path: str,
    content: str,
    *,
    last_modified_by: str = "user",
    open_in_editor: bool = True,
    set_entrypoint: bool = False,
) -> Dict[str, Any]:
    """Crea o actualiza un archivo en PostgreSQL y opcionalmente lo abre en pestañas."""
    norm_owner = normalize_owner_id(owner_id)
    clean_path = normalize_sandbox_path(path)
    if not isinstance(content, str):
        content = str(content or "")
    if len(content.encode("utf-8")) > MAX_SANDBOX_FILE_BYTES:
        raise ValueError(f"El archivo '{clean_path}' supera el límite de 512 KB.")

    lang = infer_language(clean_path)
    mod_by = "assistant" if last_modified_by == "assistant" else ("system" if last_modified_by == "system" else "user")

    with get_connection() as connection:
        _ensure_tables(connection)
        with connection.cursor() as cursor:
            ws = _ensure_workspace_row(cursor, norm_owner)
            cursor.execute(
                """
                INSERT INTO sandbox_files (workspace_id, owner_id, path, content, language, last_modified_by)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (workspace_id, path) DO UPDATE SET
                    content = EXCLUDED.content,
                    language = EXCLUDED.language,
                    last_modified_by = EXCLUDED.last_modified_by,
                    updated_at = NOW()
                RETURNING id, path, content, language, last_modified_by, created_at, updated_at
                """,
                (ws["id"], norm_owner, clean_path, content, lang, mod_by),
            )
            file_row = cursor.fetchone()

            open_tabs = ws.get("open_tabs") or []
            if isinstance(open_tabs, str):
                try:
                    open_tabs = json.loads(open_tabs)
                except Exception:
                    open_tabs = []
            if not isinstance(open_tabs, list):
                open_tabs = []

            if open_in_editor and clean_path not in open_tabs:
                open_tabs.append(clean_path)

            next_active = clean_path if open_in_editor else (ws.get("active_file_path") or clean_path)
            next_entry = clean_path if set_entrypoint else (ws.get("entrypoint_path") or clean_path)

            cursor.execute(
                """
                UPDATE sandbox_workspaces
                SET open_tabs = %s::jsonb,
                    active_file_path = %s,
                    entrypoint_path = %s,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (json.dumps(open_tabs), next_active, next_entry, ws["id"]),
            )
        connection.commit()

    return _serialize_file(file_row)


def patch_file(
    owner_id: Any,
    path: str,
    edits: List[Dict[str, str]],
    *,
    last_modified_by: str = "assistant",
) -> Tuple[bool, Dict[str, Any]]:
    """Aplica ediciones puntuales (old_text -> new_text) sobre un archivo existente."""
    norm_owner = normalize_owner_id(owner_id)
    clean_path = normalize_sandbox_path(path)
    existing = read_file(norm_owner, clean_path)
    if not existing:
        return False, {"error": f"El archivo '{clean_path}' no existe en el workspace."}

    updated = existing["content"]
    applied_count = 0
    for idx, edit in enumerate(edits or []):
        if not isinstance(edit, dict):
            return False, {"error": f"Edición #{idx + 1} inválida: debe ser un objeto con old_text y new_text."}
        old_text = edit.get("old_text")
        new_text = edit.get("new_text", "")
        if not isinstance(old_text, str) or not old_text:
            return False, {"error": f"Edición #{idx + 1}: 'old_text' no puede estar vacío."}
        if not isinstance(new_text, str):
            new_text = str(new_text)

        occurrences = updated.count(old_text)
        if occurrences == 0:
            return False, {
                "error": (
                    f"No se encontró el fragmento exacto en '{clean_path}' para la edición #{idx + 1}. "
                    "Llama a `sandbox_read_file` para verificar el contenido actual."
                )
            }
        if occurrences > 1 and not edit.get("replace_all"):
            return False, {
                "error": (
                    f"El fragmento aparece {occurrences} veces en '{clean_path}' (edición #{idx + 1}). "
                    "Incluye más líneas de contexto para hacerlo único o pasa replace_all=true."
                )
            }
        updated = updated.replace(old_text, new_text) if edit.get("replace_all") else updated.replace(old_text, new_text, 1)
        applied_count += 1

    saved = upsert_file(
        norm_owner,
        clean_path,
        updated,
        last_modified_by=last_modified_by,
        open_in_editor=True,
    )
    return True, {"file": saved, "applied_edits": applied_count}


def rename_file(owner_id: Any, old_path: str, new_path: str) -> Tuple[bool, Any]:
    norm_owner = normalize_owner_id(owner_id)
    src = normalize_sandbox_path(old_path)
    dst = normalize_sandbox_path(new_path)
    if src == dst:
        existing = read_file(norm_owner, src)
        return (True, existing) if existing else (False, f"El archivo '{src}' no existe.")

    with get_connection() as connection:
        _ensure_tables(connection)
        with connection.cursor() as cursor:
            ws = _ensure_workspace_row(cursor, norm_owner)
            cursor.execute(
                "SELECT id FROM sandbox_files WHERE workspace_id = %s AND path = %s",
                (ws["id"], dst),
            )
            if cursor.fetchone():
                return False, f"Ya existe un archivo en '{dst}'."

            lang = infer_language(dst)
            cursor.execute(
                """
                UPDATE sandbox_files
                SET path = %s, language = %s, updated_at = NOW()
                WHERE workspace_id = %s AND path = %s
                RETURNING id, path, content, language, last_modified_by, created_at, updated_at
                """,
                (dst, lang, ws["id"], src),
            )
            row = cursor.fetchone()
            if not row:
                return False, f"El archivo '{src}' no existe."

            open_tabs = ws.get("open_tabs") or []
            if isinstance(open_tabs, str):
                try:
                    open_tabs = json.loads(open_tabs)
                except Exception:
                    open_tabs = []
            open_tabs = [dst if p == src else p for p in open_tabs]
            next_active = dst if ws.get("active_file_path") == src else ws.get("active_file_path")
            next_entry = dst if ws.get("entrypoint_path") == src else ws.get("entrypoint_path")
            cursor.execute(
                """
                UPDATE sandbox_workspaces
                SET open_tabs = %s::jsonb,
                    active_file_path = %s,
                    entrypoint_path = %s,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (json.dumps(open_tabs), next_active, next_entry, ws["id"]),
            )
        connection.commit()

    return True, _serialize_file(row)


def delete_file(owner_id: Any, path: str) -> Tuple[bool, Optional[str]]:
    norm_owner = normalize_owner_id(owner_id)
    clean_path = normalize_sandbox_path(path)
    with get_connection() as connection:
        _ensure_tables(connection)
        with connection.cursor() as cursor:
            ws = _ensure_workspace_row(cursor, norm_owner)
            cursor.execute(
                "SELECT path FROM sandbox_files WHERE workspace_id = %s ORDER BY path ASC",
                (ws["id"],),
            )
            all_paths = [r["path"] for r in cursor.fetchall()]
            if clean_path not in all_paths:
                return False, f"El archivo '{clean_path}' no existe."
            if len(all_paths) <= 1:
                return False, "No puedes eliminar el único archivo del workspace."

            cursor.execute(
                "DELETE FROM sandbox_files WHERE workspace_id = %s AND path = %s",
                (ws["id"], clean_path),
            )
            remaining = [p for p in all_paths if p != clean_path]
            fallback = "main.py" if "main.py" in remaining else remaining[0]
            open_tabs = ws.get("open_tabs") or []
            if isinstance(open_tabs, str):
                try:
                    open_tabs = json.loads(open_tabs)
                except Exception:
                    open_tabs = []
            open_tabs = [p for p in open_tabs if p != clean_path and p in remaining]
            if not open_tabs:
                open_tabs = [fallback]

            next_active = ws.get("active_file_path")
            if next_active == clean_path or next_active not in remaining:
                next_active = open_tabs[0]

            next_entry = ws.get("entrypoint_path")
            if next_entry == clean_path or next_entry not in remaining:
                next_entry = fallback

            cursor.execute(
                """
                UPDATE sandbox_workspaces
                SET open_tabs = %s::jsonb,
                    active_file_path = %s,
                    entrypoint_path = %s,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (json.dumps(open_tabs), next_active, next_entry, ws["id"]),
            )
        connection.commit()

    return True, None


_UNSET = object()


def update_workspace_state(
    owner_id: Any,
    *,
    active_file_path: Any = _UNSET,
    entrypoint_path: Any = _UNSET,
    open_tabs: Any = _UNSET,
    active_tab: Any = _UNSET,
    is_open: Any = _UNSET,
    backtest_dataset_id: Any = _UNSET,
    last_output: Any = _UNSET,
) -> Dict[str, Any]:
    """Actualiza estado persistido del panel Sandbox (pestañas, archivo activo, salida)."""
    norm_owner = normalize_owner_id(owner_id)
    with get_connection() as connection:
        _ensure_tables(connection)
        with connection.cursor() as cursor:
            ws = _ensure_workspace_row(cursor, norm_owner)
            updates = []
            params: List[Any] = []

            if active_file_path is not _UNSET and isinstance(active_file_path, str):
                updates.append("active_file_path = %s")
                params.append(normalize_sandbox_path(active_file_path))
            if entrypoint_path is not _UNSET and isinstance(entrypoint_path, str):
                updates.append("entrypoint_path = %s")
                params.append(normalize_sandbox_path(entrypoint_path))
            if open_tabs is not _UNSET and isinstance(open_tabs, list):
                cleaned_tabs = []
                for p in open_tabs:
                    if isinstance(p, str) and p.strip():
                        try:
                            np = normalize_sandbox_path(p)
                            if np not in cleaned_tabs:
                                cleaned_tabs.append(np)
                        except ValueError:
                            continue
                updates.append("open_tabs = %s::jsonb")
                params.append(json.dumps(cleaned_tabs))
            if active_tab is not _UNSET and active_tab in VALID_SANDBOX_TABS:
                updates.append("active_tab = %s")
                params.append(active_tab)
            if is_open is not _UNSET and isinstance(is_open, bool):
                updates.append("is_open = %s")
                params.append(is_open)
            if backtest_dataset_id is not _UNSET:
                updates.append("backtest_dataset_id = %s")
                params.append(backtest_dataset_id if isinstance(backtest_dataset_id, str) and backtest_dataset_id.strip() else None)
            if last_output is not _UNSET:
                updates.append("last_output = %s::jsonb")
                compact_out = _compact_output_for_db(last_output)
                params.append(json.dumps(compact_out) if compact_out is not None else None)

            if updates:
                updates.append("updated_at = NOW()")
                params.append(ws["id"])
                cursor.execute(
                    f"""
                    UPDATE sandbox_workspaces
                    SET {', '.join(updates)}
                    WHERE id = %s
                    RETURNING id, owner_id, name, entrypoint_path, active_file_path,
                              open_tabs, active_tab, is_open, backtest_dataset_id,
                              last_output, created_at, updated_at
                    """,
                    tuple(params),
                )
                ws = cursor.fetchone()
        connection.commit()
    return _serialize_workspace(ws)
