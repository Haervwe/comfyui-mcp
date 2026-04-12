"""Pydantic models for tool definitions and configuration."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class ParameterType(str, Enum):
    STRING = "string"
    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    IMAGE = "image"  # base64 image data


class OutputType(str, Enum):
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"
    FILE = "file"


class OutputDelivery(str, Enum):
    BINARY = "binary"  # Return base64 inline via FastMCP content types
    URL = "url"  # Return a download URL
    PATH = "path"  # Return absolute local file path


class ParameterMapping(BaseModel):
    """Maps an MCP tool parameter to a ComfyUI workflow node input."""

    name: str = Field(..., description="MCP tool parameter name (e.g., 'prompt')")
    description: str = Field(
        default="", description="Description shown to the LLM caller"
    )
    node_id: str = Field(..., description="ComfyUI node ID (e.g., '6')")
    input_name: str = Field(..., description="Node input key (e.g., 'text')")
    type: ParameterType = Field(
        default=ParameterType.STRING, description="Parameter data type"
    )
    required: bool = Field(default=True, description="Whether the parameter is mandatory")
    default: Any = Field(default=None, description="Default value for optional params")


class OutputConfig(BaseModel):
    """Configures how tool outputs are extracted and delivered."""

    type: OutputType = Field(
        default=OutputType.IMAGE, description="Output content type"
    )
    delivery: OutputDelivery = Field(
        default=OutputDelivery.BINARY,
        description="How to deliver the output: inline binary or URL",
    )
    node_id: Optional[str] = Field(
        default=None,
        description="Specific output node ID, or None for auto-detect",
    )


class RandomizedField(BaseModel):
    """A workflow input that receives a random value on each execution (e.g. seeds)."""

    node_id: str = Field(..., description="ComfyUI node ID")
    input_name: str = Field(..., description="Node input key (e.g., 'seed')")


class ToolDefinition(BaseModel):
    """Complete definition of a dynamically registered MCP tool."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str = Field(..., description="MCP tool name (e.g., 'generate_portrait')")
    description: str = Field(
        ..., description="Tool description displayed to the LLM"
    )
    workflow: dict[str, Any] = Field(
        ..., description="Full ComfyUI API-format workflow JSON"
    )
    parameters: list[ParameterMapping] = Field(
        default_factory=list, description="Parameter-to-node mappings"
    )
    randomized_fields: list[RandomizedField] = Field(
        default_factory=list,
        description="Inputs that get a random int value each run (e.g. seeds)",
    )
    output: OutputConfig = Field(
        default_factory=OutputConfig, description="Output configuration"
    )
    enabled: bool = Field(default=True, description="Whether the tool is active")
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


class ServerConfig(BaseModel):
    """Server-level configuration."""

    comfyui_url: str = Field(
        default="http://localhost:8188",
        description="ComfyUI HTTP API base URL",
    )
    comfyui_path: Optional[str] = Field(
        default=None,
        description="Local filesystem path to the ComfyUI root directory",
    )
    comfyui_output_dir: Optional[str] = Field(
        default=None,
        description="Local filesystem path to ComfyUI's output directory",
    )
    comfyui_temp_dir: Optional[str] = Field(
        default=None,
        description="Local filesystem path to ComfyUI's temp directory",
    )
    comfyui_api_key: str = Field(
        default="",
        description="Bearer token for ComfyUI authentication",
    )
    admin_api_key: str = Field(
        default="",
        description="Optional API key for the admin UI",
    )
    data_dir: str = Field(
        default="./data",
        description="Directory for persisted tool definitions",
    )
    host: str = Field(default="0.0.0.0")
    port: int = Field(default=4206)
    max_wait_time: int = Field(
        default=600,
        description="Default max wait time for ComfyUI jobs (seconds)",
    )
