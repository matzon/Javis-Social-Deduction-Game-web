"""Managed Cloudflare Quick Tunnel (`cloudflared`) helper for bypassing campus/eduroam isolation."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
from pathlib import Path

TRYCLOUDFLARE_RE = re.compile(r"https://(?!api\.)([a-zA-Z0-9-]+\.trycloudflare\.com)")


def find_cloudflared() -> str | None:
    """Locate the `cloudflared` binary in PATH, ~/.local/bin, or the project folder."""
    found = shutil.which("cloudflared")
    if found:
        return found
    candidates = [
        Path.home() / ".local" / "bin" / "cloudflared",
        Path(__file__).resolve().parent.parent / "cloudflared",
        Path("/usr/local/bin/cloudflared"),
    ]
    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


class CloudflareTunnel:
    """Starts a temporary public HTTPS/WSS tunnel via `cloudflared tunnel --url`."""

    def __init__(self, local_port: int, binary: str | None = None):
        self.local_port = local_port
        self.binary = binary or find_cloudflared()
        self.proc: asyncio.subprocess.Process | None = None
        self.public_url: str | None = None
        self._drain_task: asyncio.Task | None = None

    async def start(self, timeout: float = 25.0) -> str:
        if not self.binary:
            raise RuntimeError(
                "cloudflared is not installed. Install it to ~/.local/bin/cloudflared:\n"
                "  curl -L https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 "
                "-o ~/.local/bin/cloudflared && chmod +x ~/.local/bin/cloudflared"
            )

        self.proc = await asyncio.create_subprocess_exec(
            self.binary,
            "tunnel",
            "--no-autoupdate",
            "--protocol",
            "http2",
            "--url",
            f"http://127.0.0.1:{self.local_port}",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        url_found: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        recent_lines: list[str] = []

        async def _watch(stream: asyncio.StreamReader | None) -> None:
            if stream is None:
                return
            while True:
                raw = await stream.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                if line:
                    recent_lines.append(line)
                    if len(recent_lines) > 25:
                        recent_lines.pop(0)
                    match = TRYCLOUDFLARE_RE.search(line)
                    if match and not url_found.done():
                        url_found.set_result(match.group(0))
                    elif "failed to request quick Tunnel" in line and not url_found.done():
                        url_found.set_exception(
                            RuntimeError(
                                f"Cloudflare Quick Tunnel was blocked or failed:\n  {line}\n"
                                "Note: Campus networks (like SDU eduroam / Cisco Umbrella) often block *.trycloudflare.com.\n"
                                "Use a phone hotspot (local LAN) or a named Cloudflare Tunnel on your own domain with --public-url."
                            )
                        )

        t1 = asyncio.create_task(_watch(self.proc.stderr))
        t2 = asyncio.create_task(_watch(self.proc.stdout))
        self._drain_task = asyncio.gather(t1, t2, return_exceptions=True)

        try:
            url = await asyncio.wait_for(url_found, timeout=timeout)
        except asyncio.TimeoutError:
            await self.stop()
            tail = "\n".join(recent_lines[-6:])
            raise RuntimeError(f"Timed out waiting for Cloudflare Tunnel URL.\n{tail}")

        self.public_url = url.rstrip("/")
        return self.public_url

    async def stop(self) -> None:
        if self.proc and self.proc.returncode is None:
            try:
                self.proc.terminate()
                await asyncio.wait_for(self.proc.wait(), timeout=5.0)
            except (ProcessLookupError, asyncio.TimeoutError):
                try:
                    self.proc.kill()
                except ProcessLookupError:
                    pass
        self.proc = None
        if self._drain_task is not None:
            self._drain_task.cancel()
            self._drain_task = None
