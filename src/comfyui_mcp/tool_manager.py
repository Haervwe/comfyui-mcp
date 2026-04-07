"""Dynamic tool registration and lifecycle management."""

from __future__ import annotations

import inspect
import json
import logging
import os
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastmcp import FastMCP
from fastmcp.tools import Tool

from .comfyui_client import ComfyUIClient
from .models import (
    OutputDelivery,
    OutputType,
    ParameterMapping,
    ParameterType,
    ToolDefinition,
)

logger = logging.getLogger(__name__)


class ToolManager:
    """Manages dynamic MCP tool registration from persisted ToolDefinitions."""

    def __init__(
        self,
        mcp: FastMCP,
        client: ComfyUIClient,
        data_dir: str = "./data",
    ):
        self.mcp = mcp
        self.client = client
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)

        # Track registered tools: tool_id -> ToolDefinition
        self._definitions: dict[str, ToolDefinition] = {}
        # Track which tool names are currently registered with FastMCP
        self._registered_names: set[str] = set()

    # ── Persistence ──────────────────────────────────────────────────────

    def _tool_path(self, tool_id: str) -> Path:
        return self.data_dir / f"{tool_id}.json"

    def _save_definition(self, defn: ToolDefinition) -> None:
        """Save a tool definition to disk."""
        self._tool_path(defn.id).write_text(
            defn.model_dump_json(indent=2), encoding="utf-8"
        )

    def _delete_definition_file(self, tool_id: str) -> None:
        """Remove a tool definition file from disk."""
        path = self._tool_path(tool_id)
        if path.exists():
            path.unlink()

    def load_all(self) -> list[ToolDefinition]:
        """Load all tool definitions from disk and register enabled ones."""
        definitions: list[ToolDefinition] = []
        for path in sorted(self.data_dir.glob("*.json")):
            try:
                raw = path.read_text(encoding="utf-8")
                defn = ToolDefinition.model_validate_json(raw)
                self._definitions[defn.id] = defn
                definitions.append(defn)

                if defn.enabled:
                    self._register_tool(defn)
                    logger.info("Loaded and registered tool: %s", defn.name)
                else:
                    logger.info("Loaded tool (disabled): %s", defn.name)

            except Exception:
                logger.exception("Failed to load tool from %s", path)

        return definitions

    # ── CRUD operations ──────────────────────────────────────────────────

    def list_tools(self) -> list[ToolDefinition]:
        """Return all known tool definitions."""
        return list(self._definitions.values())

    def get_tool(self, tool_id: str) -> ToolDefinition | None:
        return self._definitions.get(tool_id)

    def create_tool(self, defn: ToolDefinition) -> ToolDefinition:
        """Create and persist a new tool definition, registering it if enabled."""
        defn.created_at = datetime.now(timezone.utc)
        defn.updated_at = datetime.now(timezone.utc)

        self._definitions[defn.id] = defn
        self._save_definition(defn)

        if defn.enabled:
            self._register_tool(defn)

        logger.info("Created tool: %s (id=%s, enabled=%s)", defn.name, defn.id, defn.enabled)
        return defn

    def update_tool(self, tool_id: str, defn: ToolDefinition) -> ToolDefinition:
        """Update an existing tool definition."""
        old = self._definitions.get(tool_id)
        if old is None:
            raise KeyError(f"Tool {tool_id} not found")

        # Unregister old version if it was registered
        if old.name in self._registered_names:
            self._unregister_tool(old.name)

        defn.id = tool_id
        defn.created_at = old.created_at
        defn.updated_at = datetime.now(timezone.utc)

        self._definitions[tool_id] = defn
        self._save_definition(defn)

        if defn.enabled:
            self._register_tool(defn)

        logger.info("Updated tool: %s (id=%s)", defn.name, defn.id)
        return defn

    def delete_tool(self, tool_id: str) -> None:
        """Delete a tool definition and unregister it."""
        defn = self._definitions.pop(tool_id, None)
        if defn is None:
            raise KeyError(f"Tool {tool_id} not found")

        if defn.name in self._registered_names:
            self._unregister_tool(defn.name)

        self._delete_definition_file(tool_id)
        logger.info("Deleted tool: %s (id=%s)", defn.name, defn.id)

    def toggle_tool(self, tool_id: str) -> ToolDefinition:
        """Toggle a tool's enabled state."""
        defn = self._definitions.get(tool_id)
        if defn is None:
            raise KeyError(f"Tool {tool_id} not found")

        defn.enabled = not defn.enabled
        defn.updated_at = datetime.now(timezone.utc)

        if defn.enabled:
            self._register_tool(defn)
        else:
            if defn.name in self._registered_names:
                self._unregister_tool(defn.name)

        self._save_definition(defn)
        logger.info(
            "Toggled tool %s: enabled=%s", defn.name, defn.enabled
        )
        return defn

    # ── Dynamic tool registration ────────────────────────────────────────

    def _register_tool(self, defn: ToolDefinition) -> None:
        """
        Dynamically create a Python function from a ToolDefinition
        and register it with FastMCP.
        """
        # Build the dynamic function
        fn = self._build_tool_function(defn)

        # Create a Tool from the function and register it
        tool = Tool.from_function(
            fn,
            name=defn.name,
            description=defn.description,
        )
        self.mcp.add_tool(tool)
        self._registered_names.add(defn.name)
        logger.debug("Registered MCP tool: %s", defn.name)

    def _unregister_tool(self, name: str) -> None:
        """Remove a tool from FastMCP's registry."""
        try:
            self.mcp.local_provider.remove_tool(name)
            self._registered_names.discard(name)
            logger.debug("Unregistered MCP tool: %s", name)
        except Exception:
            logger.exception("Failed to unregister tool: %s", name)

    def _build_tool_function(self, defn: ToolDefinition):
        """
        Build a dynamic async function whose signature matches the
        ToolDefinition's parameters and whose body executes the ComfyUI workflow.
        """
        # Capture references in closure
        client = self.client
        tool_def = defn

        # Build parameter list for the function signature
        params = []
        for p in tool_def.parameters:
            py_type = _param_type_to_python(p.type)
            if p.required:
                param = inspect.Parameter(
                    p.name,
                    inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    annotation=py_type,
                )
            else:
                param = inspect.Parameter(
                    p.name,
                    inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    default=p.default,
                    annotation=py_type,
                )
            params.append(param)

        # The actual execution logic
        async def _execute(**kwargs: Any) -> Any:
            return await _run_comfyui_workflow(client, tool_def, kwargs)

        # Create a properly-signatured wrapper
        sig = inspect.Signature(params)
        _execute.__signature__ = sig  # type: ignore[attr-defined]
        _execute.__name__ = defn.name
        _execute.__qualname__ = defn.name
        _execute.__doc__ = defn.description

        # Add parameter descriptions as annotations for FastMCP
        annotations: dict[str, Any] = {}
        for p in tool_def.parameters:
            annotations[p.name] = _param_type_to_python(p.type)
        annotations["return"] = Any
        _execute.__annotations__ = annotations

        return _execute


# ── Workflow execution ───────────────────────────────────────────────────


async def _run_comfyui_workflow(
    client: ComfyUIClient,
    tool_def: ToolDefinition,
    params: dict[str, Any],
) -> Any:
    """
    Execute a ComfyUI workflow with the given parameters.

    1. Deep-copy the workflow template
    2. Inject parameter values into mapped nodes
    3. Randomize any seed fields
    4. Submit, wait, extract & return outputs
    """
    from fastmcp.utilities.types import Audio, File, Image

    # Deep copy the workflow
    workflow = json.loads(json.dumps(tool_def.workflow))

    # Inject parameters into node inputs
    for mapping in tool_def.parameters:
        value = params.get(mapping.name)
        if value is None:
            if mapping.required:
                raise ValueError(f"Missing required parameter: {mapping.name}")
            value = mapping.default
            if value is None:
                continue

        # Type coercion
        value = _coerce_value(value, mapping.type)

        # Set the value in the workflow
        node = workflow.get(mapping.node_id)
        if node is None:
            raise ValueError(
                f"Node '{mapping.node_id}' not found in workflow "
                f"(parameter: {mapping.name})"
            )
        node.setdefault("inputs", {})[mapping.input_name] = value

    # Randomize explicitly marked fields (e.g. seeds)
    _apply_randomized_fields(workflow, tool_def.randomized_fields)

    # Submit the workflow
    prompt_id, client_id = await client.submit_workflow(workflow)

    # Wait for completion
    job_data = await client.wait_for_completion(prompt_id, client_id)

    # Extract outputs
    output_type = tool_def.output.type.value
    target_node = tool_def.output.node_id
    output_files = client.extract_outputs(job_data, output_type, target_node)

    if not output_files:
        outputs_json = json.dumps(job_data.get("outputs", {}), indent=2)
        return f"Workflow completed but no {output_type} files found. Raw outputs:\n{outputs_json}"

    # Deliver outputs based on configuration
    results: list[Any] = []

    for file_info in output_files:
        filename = file_info["filename"]
        subfolder = file_info.get("subfolder", "")

        if tool_def.output.delivery == OutputDelivery.URL:
            url = client.get_output_url(filename, subfolder)
            results.append(f"[{filename}]({url})")
        else:
            # Binary delivery
            data = await client.download_output(filename, subfolder)
            content = _make_content_object(
                data, filename, tool_def.output.type
            )
            results.append(content)

    # Return single item or list
    if len(results) == 1:
        return results[0]
    return results


def _apply_randomized_fields(
    workflow: dict[str, Any],
    randomized_fields: list,
) -> None:
    """Set a random int value for each explicitly marked randomized field."""
    for field in randomized_fields:
        node = workflow.get(field.node_id)
        if node is not None:
            node.setdefault("inputs", {})[field.input_name] = random.randint(0, 2**32 - 1)


def _param_type_to_python(ptype: ParameterType) -> type:
    """Map ParameterType enum to Python type for function signatures."""
    return {
        ParameterType.STRING: str,
        ParameterType.INTEGER: int,
        ParameterType.FLOAT: float,
        ParameterType.BOOLEAN: bool,
        ParameterType.IMAGE: str,  # base64 string
    }[ptype]


def _coerce_value(value: Any, ptype: ParameterType) -> Any:
    """Coerce a parameter value to the expected type."""
    if ptype == ParameterType.INTEGER:
        return int(value)
    elif ptype == ParameterType.FLOAT:
        return float(value)
    elif ptype == ParameterType.BOOLEAN:
        if isinstance(value, str):
            return value.lower() in ("true", "1", "yes")
        return bool(value)
    return str(value)


def _make_content_object(
    data: bytes, filename: str, output_type: OutputType
) -> Any:
    """Create the appropriate FastMCP content object for binary data."""
    from fastmcp.utilities.types import Audio, File, Image

    lower = filename.lower()

    if output_type == OutputType.IMAGE or any(
        lower.endswith(ext) for ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp")
    ):
        # Determine format from extension
        fmt = "png"
        for ext in ("jpg", "jpeg", "webp", "bmp", "png"):
            if lower.endswith(f".{ext}"):
                fmt = ext
                break
        return Image(data=data, format=fmt)

    elif output_type == OutputType.AUDIO or any(
        lower.endswith(ext) for ext in (".wav", ".mp3", ".flac", ".ogg")
    ):
        mime_map = {
            ".mp3": "audio/mpeg",
            ".wav": "audio/wav",
            ".flac": "audio/flac",
            ".ogg": "audio/ogg",
        }
        mime = "audio/mpeg"
        for ext, m in mime_map.items():
            if lower.endswith(ext):
                mime = m
                break
        return Audio(data=data, format=mime)

    elif output_type == OutputType.VIDEO or any(
        lower.endswith(ext) for ext in (".mp4", ".webm", ".avi", ".mov")
    ):
        mime_map = {
            ".mp4": "video/mp4",
            ".webm": "video/webm",
            ".avi": "video/x-msvideo",
            ".mov": "video/quicktime",
        }
        mime = "video/mp4"
        for ext, m in mime_map.items():
            if lower.endswith(ext):
                mime = m
                break
        return File(data=data, mime_type=mime)

    else:
        return File(data=data)
