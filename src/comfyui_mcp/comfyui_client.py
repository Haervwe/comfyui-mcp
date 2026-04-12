"""Async client for ComfyUI HTTP + WebSocket API."""

from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any, Optional
from urllib.parse import quote

import aiohttp

logger = logging.getLogger(__name__)

# File extension groups for output type detection
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
AUDIO_EXTS = (".wav", ".mp3", ".flac", ".ogg")
VIDEO_EXTS = (".mp4", ".webm", ".avi", ".mov", ".mkv")


class ComfyUIClient:
    """Async client for submitting workflows and retrieving outputs from ComfyUI."""

    def __init__(
        self,
        base_url: str = "http://localhost:8188",
        api_key: str = "",
        max_wait_time: int = 600,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.max_wait_time = max_wait_time

    @property
    def _headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    @property
    def _ws_url(self) -> str:
        return (
            self.base_url.replace("http://", "ws://").replace("https://", "wss://")
            + "/ws"
        )

    # ── Workflow submission ──────────────────────────────────────────────

    async def submit_workflow(
        self, workflow: dict[str, Any], client_id: str | None = None
    ) -> tuple[str, str]:
        """
        Submit a workflow to ComfyUI.

        Returns (prompt_id, client_id).
        """
        if client_id is None:
            client_id = str(uuid.uuid4())

        payload = {"prompt": workflow, "client_id": client_id}

        async with aiohttp.ClientSession(headers=self._headers) as session:
            async with session.post(
                f"{self.base_url}/prompt",
                json=payload,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                if resp.status != 200:
                    error_text = await resp.text()
                    raise RuntimeError(
                        f"ComfyUI submission failed ({resp.status}): {error_text}"
                    )
                result = await resp.json()
                prompt_id = result.get("prompt_id")
                if not prompt_id:
                    raise RuntimeError(
                        f"No prompt_id returned from ComfyUI: {json.dumps(result)}"
                    )
                return prompt_id, client_id

    # ── WebSocket completion tracking ────────────────────────────────────

    async def wait_for_completion(
        self,
        prompt_id: str,
        client_id: str,
        max_wait_time: int | None = None,
        progress_callback: Any | None = None,
    ) -> dict[str, Any]:
        """
        Wait for a ComfyUI job to complete via WebSocket.

        Returns the full job data from /history/{prompt_id}.
        """
        wait_time = max_wait_time or self.max_wait_time
        start_time = time.monotonic()

        session = aiohttp.ClientSession(headers=self._headers)
        try:
            ws = await session.ws_connect(
                f"{self._ws_url}?clientId={client_id}"
            )
            try:
                async for msg in ws:
                    elapsed = time.monotonic() - start_time
                    if elapsed > wait_time:
                        raise TimeoutError(
                            f"ComfyUI job timed out after {wait_time}s"
                        )

                    if msg.type == aiohttp.WSMsgType.TEXT:
                        try:
                            message = json.loads(msg.data)
                            msg_type = message.get("type")
                            data = message.get("data", {})

                            if (
                                msg_type == "progress"
                                and data.get("prompt_id") == prompt_id
                                and progress_callback
                            ):
                                current = data.get("value", 0)
                                total = data.get("max", 0)
                                await progress_callback(current, total)

                            elif (
                                msg_type == "executing"
                                and data.get("node") is None
                                and data.get("prompt_id") == prompt_id
                            ):
                                return await self._fetch_history(prompt_id)

                            elif (
                                msg_type == "execution_error"
                                and data.get("prompt_id") == prompt_id
                            ):
                                error_msg = data.get(
                                    "exception_message", "Unknown error"
                                )
                                node_id = data.get("node_id", "N/A")
                                node_type = data.get("node_type", "N/A")
                                raise RuntimeError(
                                    f"ComfyUI execution error on node {node_id} "
                                    f"({node_type}): {error_msg}"
                                )

                        except json.JSONDecodeError:
                            pass
                        except (RuntimeError, TimeoutError):
                            raise
                        except Exception:
                            pass

                    elif msg.type in (
                        aiohttp.WSMsgType.ERROR,
                        aiohttp.WSMsgType.CLOSED,
                    ):
                        break
            finally:
                await ws.close()
        finally:
            await session.close()

        raise TimeoutError("WebSocket closed before job completion")

    async def _fetch_history(self, prompt_id: str) -> dict[str, Any]:
        """Fetch job history from ComfyUI."""
        async with aiohttp.ClientSession(headers=self._headers) as session:
            async with session.get(
                f"{self.base_url}/history/{prompt_id}"
            ) as resp:
                if resp.status != 200:
                    raise RuntimeError(
                        f"Failed to fetch history for {prompt_id}: {resp.status}"
                    )
                history = await resp.json()
                if prompt_id in history:
                    return history[prompt_id]
                raise RuntimeError(
                    f"Prompt {prompt_id} not found in ComfyUI history"
                )

    # ── Output extraction ────────────────────────────────────────────────

    @staticmethod
    def extract_outputs(
        job_data: dict[str, Any],
        output_type: str = "image",
        target_node_id: str | None = None,
    ) -> list[dict[str, str]]:
        """
        Extract output file info from job data.

        Returns list of {"filename": ..., "subfolder": ...} dicts.
        """
        ext_map = {
            "image": IMAGE_EXTS,
            "audio": AUDIO_EXTS,
            "video": VIDEO_EXTS,
            "file": IMAGE_EXTS + AUDIO_EXTS + VIDEO_EXTS,
        }
        valid_exts = ext_map.get(output_type, IMAGE_EXTS + AUDIO_EXTS + VIDEO_EXTS)

        output_files: list[dict[str, str]] = []
        node_outputs = job_data.get("outputs", {})

        for node_id, node_output in node_outputs.items():
            if target_node_id and node_id != target_node_id:
                continue

            if not isinstance(node_output, dict):
                continue

            # Check multiple possible output keys
            for key in ("images", "audio", "files", "output", "outputs", "gifs", "videos"):
                items = node_output.get(key)
                if not isinstance(items, list):
                    continue
                for file_info in items:
                    filename = None
                    subfolder = ""

                    if isinstance(file_info, dict):
                        filename = file_info.get("filename")
                        subfolder = str(file_info.get("subfolder", "")).strip("/")
                        folder_type = file_info.get("type", "output")
                    elif isinstance(file_info, str):
                        filename = file_info
                        folder_type = "output"

                    if filename and any(
                        filename.lower().endswith(ext) for ext in valid_exts
                    ):
                        output_files.append(
                            {
                                "filename": filename, 
                                "subfolder": subfolder,
                                "type": folder_type
                            }
                        )

        return output_files

    # ── File Upload ──────────────────────────────────────────────────────
    
    async def upload_image(self, image_data: bytes, filename: str) -> dict[str, Any]:
        """Upload an image to ComfyUI's input directory (overwrite enabled)."""
        data = aiohttp.FormData()
        data.add_field('image', image_data, filename=filename, content_type='image/png')
        data.add_field('overwrite', 'true')
        
        async with aiohttp.ClientSession(headers=self._headers) as session:
            async with session.post(f"{self.base_url}/upload/image", data=data) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise RuntimeError(f"Failed to upload image: {resp.status} {text}")
                return await resp.json()

    # ── File download ────────────────────────────────────────────────────

    async def download_output(
        self, filename: str, subfolder: str = "", output_type: str = "output"
    ) -> bytes:
        """Download an output file from ComfyUI as raw bytes."""
        subfolder_param = f"&subfolder={quote(subfolder)}" if subfolder else ""
        url = (
            f"{self.base_url}/view"
            f"?filename={quote(filename)}"
            f"&type={output_type}"
            f"{subfolder_param}"
        )

        async with aiohttp.ClientSession(headers=self._headers) as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    raise RuntimeError(
                        f"Failed to download {filename}: HTTP {resp.status}"
                    )
                return await resp.read()

    def get_output_url(
        self, filename: str, subfolder: str = "", output_type: str = "output"
    ) -> str:
        """Get the direct download URL for an output file."""
        subfolder_param = f"&subfolder={quote(subfolder)}" if subfolder else ""
        return (
            f"{self.base_url}/view"
            f"?filename={quote(filename)}"
            f"&type={output_type}"
            f"{subfolder_param}"
        )

    # ── Utility endpoints ────────────────────────────────────────────────

    async def get_object_info(self) -> dict[str, Any]:
        """Fetch node type information from ComfyUI (for UI node inspection)."""
        async with aiohttp.ClientSession(headers=self._headers) as session:
            async with session.get(
                f"{self.base_url}/object_info",
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status != 200:
                    raise RuntimeError(
                        f"Failed to get object_info: HTTP {resp.status}"
                    )
                return await resp.json()

    async def health_check(self) -> bool:
        """Check if ComfyUI is reachable."""
        try:
            async with aiohttp.ClientSession(headers=self._headers) as session:
                async with session.get(
                    f"{self.base_url}/system_stats",
                    timeout=aiohttp.ClientTimeout(total=5),
                ) as resp:
                    return resp.status == 200
        except Exception:
            return False
