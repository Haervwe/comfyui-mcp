"""FastMCP server with custom HTTP routes for tool management and web UI."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response

from .comfyui_client import ComfyUIClient
from .models import ServerConfig, ToolDefinition
from .tool_manager import ToolManager

logger = logging.getLogger(__name__)

# ── Configuration from environment ───────────────────────────────────────

_config = ServerConfig(
    comfyui_url=os.environ.get("COMFYUI_URL", "http://localhost:8188"),
    comfyui_path=os.environ.get("COMFYUI_PATH"),
    comfyui_output_dir=os.environ.get("COMFYUI_OUTPUT_DIR"),
    comfyui_temp_dir=os.environ.get("COMFYUI_TEMP_DIR"),
    comfyui_api_key=os.environ.get("COMFYUI_API_KEY", ""),
    admin_api_key=os.environ.get("ADMIN_API_KEY", ""),
    data_dir=os.environ.get("DATA_DIR", "./data"),
    host=os.environ.get("HOST", "0.0.0.0"),
    port=int(os.environ.get("PORT", "4206")),
    max_wait_time=int(os.environ.get("MAX_WAIT_TIME", "600")),
)

# Apply defaults based on comfyui_path if specific dirs aren't set
if _config.comfyui_path:
    c_path = Path(_config.comfyui_path)
    if not _config.comfyui_output_dir:
        _config.comfyui_output_dir = str(c_path / "output")
    if not _config.comfyui_temp_dir:
        _config.comfyui_temp_dir = str(c_path / "temp")

# ── Core instances ───────────────────────────────────────────────────────

mcp = FastMCP(name="ComfyUI MCP Server")

_client = ComfyUIClient(
    base_url=_config.comfyui_url,
    api_key=_config.comfyui_api_key,
    max_wait_time=_config.max_wait_time,
)

_tool_manager = ToolManager(
    mcp=mcp,
    client=_client,
    data_dir=_config.data_dir,
    comfyui_output_dir=_config.comfyui_output_dir,
    comfyui_temp_dir=_config.comfyui_temp_dir,
)

# ── UI file paths ────────────────────────────────────────────────────────

_UI_DIR = Path(__file__).parent / "ui"

# ── Auth helper ──────────────────────────────────────────────────────────


def _check_auth(request: Request) -> bool:
    """Check admin API key if one is configured. Returns True if authorized."""
    if not _config.admin_api_key:
        return True
    key = request.headers.get("x-api-key", "")
    return key == _config.admin_api_key


def _unauthorized() -> JSONResponse:
    return JSONResponse(
        {"detail": "Invalid or missing API key"}, status_code=401
    )


# ── UI routes ────────────────────────────────────────────────────────────


@mcp.custom_route("/ui", methods=["GET"])
async def ui_index(request: Request) -> Response:
    """Serve the main admin UI."""
    index_path = _UI_DIR / "index.html"
    if not index_path.exists():
        return JSONResponse({"detail": "UI not found"}, status_code=404)
    return Response(
        content=index_path.read_text(encoding="utf-8"),
        media_type="text/html",
    )


@mcp.custom_route("/ui/style.css", methods=["GET"])
async def ui_css(request: Request) -> Response:
    return FileResponse(_UI_DIR / "style.css", media_type="text/css")


@mcp.custom_route("/ui/app.js", methods=["GET"])
async def ui_js(request: Request) -> Response:
    return FileResponse(
        _UI_DIR / "app.js", media_type="application/javascript"
    )


# ── REST API: Tool Management ────────────────────────────────────────────


@mcp.custom_route("/api/tools", methods=["GET"])
async def list_tools(request: Request) -> Response:
    """List all tool definitions."""
    if not _check_auth(request):
        return _unauthorized()
    tools = _tool_manager.list_tools()
    return JSONResponse([json.loads(t.model_dump_json()) for t in tools])


@mcp.custom_route("/api/tools/create", methods=["POST"])
async def create_tool(request: Request) -> Response:
    """Create a new tool from a JSON body."""
    if not _check_auth(request):
        return _unauthorized()
    try:
        body = await request.json()
        defn = ToolDefinition(**body)
        created = _tool_manager.create_tool(defn)
        return JSONResponse(
            json.loads(created.model_dump_json()), status_code=201
        )
    except Exception as e:
        return JSONResponse({"detail": str(e)}, status_code=422)


@mcp.custom_route("/api/tools/get", methods=["POST"])
async def get_tool(request: Request) -> Response:
    """Get a specific tool definition. Body: {"id": "..."}"""
    if not _check_auth(request):
        return _unauthorized()
    body = await request.json()
    tool_id = body.get("id", "")
    defn = _tool_manager.get_tool(tool_id)
    if defn is None:
        return JSONResponse({"detail": "Tool not found"}, status_code=404)
    return JSONResponse(json.loads(defn.model_dump_json()))


@mcp.custom_route("/api/tools/update", methods=["POST"])
async def update_tool(request: Request) -> Response:
    """Update an existing tool. Body must include 'id' field."""
    if not _check_auth(request):
        return _unauthorized()
    try:
        body = await request.json()
        tool_id = body.pop("id", None)
        if not tool_id:
            return JSONResponse(
                {"detail": "Missing 'id' field"}, status_code=400
            )
        defn = ToolDefinition(**body)
        updated = _tool_manager.update_tool(tool_id, defn)
        return JSONResponse(json.loads(updated.model_dump_json()))
    except KeyError:
        return JSONResponse({"detail": "Tool not found"}, status_code=404)
    except Exception as e:
        return JSONResponse({"detail": str(e)}, status_code=422)


@mcp.custom_route("/api/tools/delete", methods=["POST"])
async def delete_tool(request: Request) -> Response:
    """Delete a tool. Body: {"id": "..."}"""
    if not _check_auth(request):
        return _unauthorized()
    try:
        body = await request.json()
        tool_id = body.get("id", "")
        _tool_manager.delete_tool(tool_id)
        return JSONResponse({"status": "deleted"})
    except KeyError:
        return JSONResponse({"detail": "Tool not found"}, status_code=404)


@mcp.custom_route("/api/tools/toggle", methods=["POST"])
async def toggle_tool(request: Request) -> Response:
    """Toggle a tool's enabled state. Body: {"id": "..."}"""
    if not _check_auth(request):
        return _unauthorized()
    try:
        body = await request.json()
        tool_id = body.get("id", "")
        defn = _tool_manager.toggle_tool(tool_id)
        return JSONResponse(json.loads(defn.model_dump_json()))
    except KeyError:
        return JSONResponse({"detail": "Tool not found"}, status_code=404)


# ── REST API: ComfyUI Proxy ─────────────────────────────────────────────


@mcp.custom_route("/api/comfyui/health", methods=["GET"])
async def comfyui_health(request: Request) -> Response:
    """Check if ComfyUI is reachable."""
    if not _check_auth(request):
        return _unauthorized()
    reachable = await _client.health_check()
    return JSONResponse(
        {"status": "ok" if reachable else "unreachable", "url": _config.comfyui_url}
    )


@mcp.custom_route("/api/comfyui/object_info", methods=["GET"])
async def comfyui_object_info(request: Request) -> Response:
    """Proxy ComfyUI's /object_info for node type information."""
    if not _check_auth(request):
        return _unauthorized()
    try:
        info = await _client.get_object_info()
        return JSONResponse(info)
    except Exception as e:
        return JSONResponse({"detail": str(e)}, status_code=502)


@mcp.custom_route("/api/config", methods=["GET"])
async def get_config(request: Request) -> Response:
    """Get current server configuration (non-sensitive)."""
    if not _check_auth(request):
        return _unauthorized()
    return JSONResponse(
        {
            "comfyui_url": _config.comfyui_url,
            "comfyui_path": _config.comfyui_path,
            "comfyui_output_dir": _config.comfyui_output_dir,
            "comfyui_temp_dir": _config.comfyui_temp_dir,
            "data_dir": _config.data_dir,
            "max_wait_time": _config.max_wait_time,
            "auth_required": bool(_config.admin_api_key),
        }
    )


# ── Entry point ──────────────────────────────────────────────────────────


def main():
    """Run the MCP server with HTTP transport."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    logger.info("Starting ComfyUI MCP Server")
    logger.info("  ComfyUI URL: %s", _config.comfyui_url)
    logger.info("  Data dir: %s", _config.data_dir)
    logger.info("  Admin auth: %s", "enabled" if _config.admin_api_key else "disabled")
    logger.info("  Listening on: %s:%d", _config.host, _config.port)

    # Load tools before starting
    loaded = _tool_manager.load_all()
    logger.info("Loaded %d tool definitions", len(loaded))

    mcp.run(
        transport="streamable-http",
        host=_config.host,
        port=_config.port,
    )


if __name__ == "__main__":
    main()
