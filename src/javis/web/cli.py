"""
Launch Jarvis Game Suite (Autonomous Game Master + Host GM Console)!

Usage:
    uv run run-web                       # Host Console on localhost
    uv run run-web --local               # Local LAN / Phone Hotspot mode
    uv run run-web --demo                # Solo mode with pre-populated bots
    uv run run-web --tunnel              # Quick Cloudflare tunnel
    uv run run-web --public-url URL      # Override public URL
    uv run run-web --fresh               # Start a fresh lobby
    uv run run-web --no-browser          # Don't auto-open browser
"""

from __future__ import annotations

import argparse
import asyncio
import signal
import webbrowser

from .lan import detect_lan_ip
from .server import GameRoom, start_server
from .tunnel import CloudflareTunnel
from ..shared.paths import PROJECT_ROOT

DEFAULT_STATE_FILE = PROJECT_ROOT / "web_state.json"
DEFAULT_PUBLIC_URL = "https://play.jarvisgamesuite.dk"


def print_banner(room: GameRoom) -> None:
    if room.demo_mode:
        mode = f"DEMO TESTING MODE ({len(room.bot_ids())} Bots Pre-Seated)"
    elif room.public_url:
        mode = "Host GM Mode (Public Domain + 4-Letter Code)"
    else:
        mode = "Host GM Mode (Local LAN + 4-Letter Code)"
    print()
    print("=" * 68)
    print(f"  JARVIS GAME SUITE  —  {mode}")
    print("=" * 68)
    if room.demo_mode:
        print(f"  Play solo right here  :  http://127.0.0.1:{room.port}/")
        print(f"  Host GM Console       :  http://127.0.0.1:{room.port}/host")
        print(f"  Town Square / TV view :  http://127.0.0.1:{room.port}/tv")
    else:
        print(f"  HOST GM CONSOLE       :  http://127.0.0.1:{room.port}/host   (localhost only)")
        print(f"  Public TV Display     :  http://127.0.0.1:{room.port}/tv     (zero spoilers)")
        print(f"  Players Join URL      :  {room.join_url}")
    print(f"  4-Letter Room Code    :  {room.room_code}")
    print("-" * 68)
    if room.demo_mode:
        print("  Enter your name to take Seat #1, then click Start!")
    else:
        print("  SECURITY: Players MUST enter the 4-letter Room Code above to join.")
        print("  HOST CONTROL: Only http://127.0.0.1/host can start & control games.")
    print("  Press Ctrl+C to stop the server.")
    print("=" * 68)
    print(flush=True)


async def main_async(args: argparse.Namespace) -> None:
    is_demo = args.demo is not None
    state_file = None if is_demo else DEFAULT_STATE_FILE
    if state_file and args.fresh and state_file.exists():
        state_file.unlink()

    lan_ip = args.lan_ip or detect_lan_ip()

    # Default to the permanent domain play.jarvisgamesuite.dk unless --local, --demo, or --tunnel
    if args.public_url is not None:
        public_url = args.public_url
    elif args.local or is_demo or args.tunnel:
        public_url = None
    else:
        public_url = DEFAULT_PUBLIC_URL

    room = GameRoom(
        lan_ip=lan_ip,
        port=args.port,
        public_url=public_url,
        state_file=state_file,
        demo_mode=is_demo,
        demo_bots=args.demo or 0,
    )
    server = await start_server(room, host=args.host, port=args.port)

    tunnel: CloudflareTunnel | None = None
    if args.tunnel:
        print("Starting Cloudflare Quick Tunnel (cloudflared)...", flush=True)
        tunnel = CloudflareTunnel(room.port)
        try:
            url = await tunnel.start()
            room.set_public_url(url)
            await room.broadcast()
        except Exception as exc:
            print(f"\n[ERROR] Could not start Cloudflare Tunnel:\n{exc}\n")
            server.close()
            await server.wait_closed()
            raise SystemExit(1)

    print_banner(room)

    if not args.no_browser:
        try:
            open_url = f"http://127.0.0.1:{room.port}/" if is_demo else f"http://127.0.0.1:{room.port}/host"
            webbrowser.open(open_url)
        except Exception:
            pass

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    try:
        await stop_event.wait()
    except KeyboardInterrupt:
        pass
    finally:
        if tunnel is not None:
            await tunnel.stop()
        server.close()
        await server.wait_closed()
        print("\nServer stopped cleanly.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Jarvis Game Suite web server.")
    parser.add_argument("--host", default="0.0.0.0", help="Bind address (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8000, help="Port number (default: 8000)")
    parser.add_argument("--lan-ip", default=None, help="Override detected LAN IP")
    parser.add_argument(
        "--local",
        action="store_true",
        help="Use local LAN IP instead of the default https://play.jarvisgamesuite.dk domain",
    )
    parser.add_argument(
        "--tunnel",
        action="store_true",
        help="Open a temporary Cloudflare Quick Tunnel (trycloudflare.com)",
    )
    parser.add_argument(
        "--public-url",
        default=None,
        help=f"Override public join URL (default: {DEFAULT_PUBLIC_URL})",
    )
    parser.add_argument(
        "--demo",
        nargs="?",
        const=6,
        type=int,
        default=None,
        help="Start in solo testing mode with N pre-populated bots (default: 6)",
    )
    parser.add_argument("--fresh", action="store_true", help="Start a fresh lobby (clears saved web_state.json)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")
    args = parser.parse_args()

    try:
        asyncio.run(main_async(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
