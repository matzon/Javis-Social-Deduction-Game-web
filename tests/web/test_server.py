"""End-to-end HTTP + WebSocket integration tests for Host Control, 4-letter Code Login, and Gameplay."""

import asyncio
import inspect
import json
import random
import urllib.error
import urllib.request

import pytest
import websockets

from javis.web.server import GameRoom, start_server


def _websocket_headers(headers: dict[str, str]) -> dict[str, dict[str, str]]:
    """Use the header option supported by the installed websockets API."""
    parameter = (
        "additional_headers"
        if "additional_headers" in inspect.signature(websockets.connect).parameters
        else "extra_headers"
    )
    return {parameter: headers}


async def _http_get(url: str, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
    def _fetch():
        req = urllib.request.Request(url, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=3) as resp:
                return resp.status, dict(resp.headers.items()), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers.items()), e.read()

    return await asyncio.to_thread(_fetch)


async def _recv_until(ws, msg_type: str, predicate=None, timeout: float = 3.0) -> dict:
    deadline = asyncio.get_event_loop().time() + timeout
    while True:
        remaining = deadline - asyncio.get_event_loop().time()
        assert remaining > 0, f"Timed out waiting for WebSocket message type={msg_type}"
        raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
        msg = json.loads(raw)
        if msg.get("type") == msg_type and (predicate is None or predicate(msg)):
            return msg


async def _recv_until_state(ws, predicate=None, timeout: float = 3.0) -> dict:
    return await _recv_until(ws, "state", predicate, timeout=timeout)


def test_http_routes_qr_host_security_and_cloudflare_isolation(tmp_path):
    async def run():
        room = GameRoom(
            lan_ip="127.0.0.1",
            port=0,
            public_url="https://play.jarvisgamesuite.dk",
            state_file=tmp_path / "state.json",
        )
        server = await start_server(room, host="127.0.0.1", port=0)
        base = f"http://127.0.0.1:{room.port}"
        cf_headers = {"CF-Connecting-IP": "203.0.113.42", "CF-Ray": "abc123-CPH"}
        try:
            # Public player login page works both locally and via Cloudflare
            status, _, body = await _http_get(f"{base}/", headers=cf_headers)
            assert status == 200
            assert b"ROOM CODE" in body

            # /host works on direct localhost, BLOCKED (403) through Cloudflare!
            status, _, body = await _http_get(f"{base}/host")
            assert status == 200
            assert b"Host Gamemaster Console" in body

            status, _, _ = await _http_get(f"{base}/host", headers=cf_headers)
            assert status == 403

            # /tv works on direct localhost, BLOCKED (403) through Cloudflare!
            status, _, body = await _http_get(f"{base}/tv")
            assert status == 200
            assert b"Town Square" in body

            status, _, _ = await _http_get(f"{base}/tv", headers=cf_headers)
            assert status == 403

            # /api/info includes room_code ONLY on localhost, NEVER via Cloudflare!
            status, _, body = await _http_get(f"{base}/api/info")
            assert status == 200
            info_local = json.loads(body.decode("utf-8"))
            assert info_local["room_code"] == room.room_code
            assert info_local["url"] == "https://play.jarvisgamesuite.dk/"

            status, _, body = await _http_get(f"{base}/api/info", headers=cf_headers)
            assert status == 200
            info_ext = json.loads(body.decode("utf-8"))
            assert "room_code" not in info_ext
            assert info_ext["requires_code"] is True

            # QR PNG works and updates when public URL changes
            qr_before = room.qr_png()
            status, _, body = await _http_get(f"{base}/qr.png")
            assert status == 200 and body.startswith(b"\x89PNG\r\n\x1a\n")
            room.set_public_url("https://other.jarvisgamesuite.dk")
            status, _, qr_after = await _http_get(f"{base}/qr.png")
            assert status == 200 and qr_after != qr_before

            # Path traversal blocked
            status, _, _ = await _http_get(f"{base}/static/../server.py")
            assert status in (403, 404)
        finally:
            server.close()
            await server.wait_closed()

    asyncio.run(run())


def test_room_code_gate_host_total_control_and_botc_round(tmp_path):
    async def run():
        state_path = tmp_path / "web_state.json"
        room = GameRoom(
            lan_ip="127.0.0.1",
            port=0,
            public_url="https://play.jarvisgamesuite.dk",
            state_file=state_path,
            rng=random.Random(42),
        )
        server = await start_server(room, host="127.0.0.1", port=0)
        ws_url = f"ws://127.0.0.1:{room.port}/ws"

        clients = []
        tokens = {}
        try:
            # 1. Proxied Cloudflare client CANNOT connect as host!
            cf_ws = await websockets.connect(
                ws_url, **_websocket_headers({"CF-Connecting-IP": "198.51.100.7"})
            )
            clients.append(cf_ws)
            await cf_ws.send(json.dumps({"type": "hello", "role": "host"}))
            err = await _recv_until(cf_ws, "error")
            assert "host computer" in err["message"].lower()

            # 2. Direct localhost Host Console connects and sees room code!
            host_ws = await websockets.connect(ws_url)
            clients.append(host_ws)
            await host_ws.send(json.dumps({"type": "hello", "role": "host"}))
            host_st = await _recv_until_state(host_ws)
            assert host_st["is_host"] is True
            code = host_st["room"]["room_code"]
            assert len(code) == 4

            # 3. Direct localhost TV connects with zero spoilers
            tv_ws = await websockets.connect(ws_url)
            clients.append(tv_ws)
            await tv_ws.send(json.dumps({"type": "hello", "role": "tv"}))
            tv_state = await _recv_until_state(tv_ws)
            assert tv_state["private"] is None and tv_state["gm"] is None

            # 4. External player sees LOCKED state (no room_code, no lobby_players), wrong code rejected!
            player_wss = []
            for i in range(1, 6):
                pws = await websockets.connect(
                    ws_url, **_websocket_headers({"CF-Connecting-IP": f"203.0.113.{i}"})
                )
                clients.append(pws)
                player_wss.append(pws)
                await pws.send(json.dumps({"type": "hello", "role": "player"}))
                locked_st = await _recv_until_state(pws)
                assert locked_st["locked"] is True
                assert "room_code" not in locked_st["room"]
                assert "lobby_players" not in locked_st["room"]

                if i == 1:
                    # Wrong code must be rejected!
                    wrong_code = "ZZZZ" if code != "ZZZZ" else "AAAA"
                    await pws.send(json.dumps({"type": "join", "code": wrong_code, "name": "Alice1"}))
                    bad = await _recv_until(pws, "error")
                    assert "code" in bad["message"].lower()

                # Correct 4-letter code admits player!
                await pws.send(json.dumps({"type": "join", "code": code, "name": f"Alice{i}"}))
                joined = await _recv_until(pws, "joined")
                tokens[joined["player_id"]] = joined["token"]

            # 5. Player CANNOT start game (only Host has control!)
            await player_wss[0].send(json.dumps({"type": "start_game"}))
            denied = await _recv_until(player_wss[0], "error")
            assert "host" in denied["message"].lower()

            # 6. Host configures & starts BotC game!
            await host_ws.send(json.dumps({"type": "set_config", "game_type": "botc", "small_game_evil_info": True}))
            await host_ws.send(json.dumps({"type": "start_game"}))

            # Host gets full secret GM Grimoire; TV gets ZERO secret roles!
            host_game = await _recv_until_state(host_ws, lambda m: m["game"] is not None)
            assert host_game["gm"] is not None
            assert len(host_game["gm"]["players"]) == 5
            assert all("role" in p for p in host_game["gm"]["players"])

            tv_started = await _recv_until_state(tv_ws, lambda m: m["game"] is not None)
            assert tv_started["gm"] is None
            for p in tv_started["game"]["players"]:
                assert "role" not in p

            # 7. Player reconnect via token works without re-entering code!
            p1_st = await _recv_until_state(player_wss[0], lambda m: m["game"] is not None and m["private"] is not None)
            p1_id = p1_st["my_id"]
            p1_role = p1_st["private"]["me"]["shown_role"]
            await player_wss[0].close()
            p1_new = await websockets.connect(
                ws_url, **_websocket_headers({"CF-Connecting-IP": "203.0.113.1"})
            )
            clients.append(p1_new)
            player_wss[0] = p1_new
            await p1_new.send(json.dumps({"type": "hello", "role": "player", "token": tokens[p1_id]}))
            reconn = await _recv_until_state(p1_new, lambda m: m["my_id"] == p1_id)
            assert reconn["private"]["me"]["shown_role"] == p1_role

            # 8. Host uses GM powers: Force Resolve Night -> Force Dawn -> Announce -> Whisper -> Kill -> Revive -> End Game
            await host_ws.send(json.dumps({"type": "gm_force_resolve_night"}))
            await _recv_until_state(host_ws, lambda m: m["game"]["phase"] == "night_results")

            await host_ws.send(json.dumps({"type": "gm_force_dawn"}))
            await _recv_until_state(host_ws, lambda m: m["game"]["phase"] == "day_discussion")

            await host_ws.send(json.dumps({"type": "gm_announce", "text": "3 minutes to talk!"}))
            tv_ann = await _recv_until_state(tv_ws, lambda m: any("3 minutes to talk!" in l["text"] for l in m["game"]["public_log"]))
            assert tv_ann is not None

            await host_ws.send(json.dumps({"type": "gm_whisper", "target_id": p1_id, "text": "Secret GM hint"}))
            p1_whisp = await _recv_until_state(p1_new, lambda m: any("Secret GM hint" in l["text"] for l in m["private"]["private_log"]))
            assert p1_whisp is not None

            await host_ws.send(json.dumps({"type": "gm_end_game", "winner": "Good"}))
            tv_over = await _recv_until_state(tv_ws, lambda m: m["game"]["phase"] == "game_over")
            assert tv_over["game"]["winner"] == "Good"

            # Verify persistence file saved & reloads cleanly
            assert state_path.exists()
            reloaded = GameRoom(lan_ip="127.0.0.1", port=0, state_file=state_path)
            assert reloaded.room_code == code
            assert reloaded.engine is not None and reloaded.engine.phase == "game_over"
        finally:
            for c in clients:
                try:
                    await c.close()
                except Exception:
                    pass
            server.close()
            await server.wait_closed()

    asyncio.run(run())


def test_websocket_javis_host_start_and_mafia_chat(tmp_path):
    async def run():
        room = GameRoom(lan_ip="127.0.0.1", port=0, state_file=tmp_path / "j.json", rng=random.Random(7))
        server = await start_server(room, host="127.0.0.1", port=0)
        ws_url = f"ws://127.0.0.1:{room.port}/ws"

        wss = []
        host_ws = None
        try:
            host_ws = await websockets.connect(ws_url)
            await host_ws.send(json.dumps({"type": "hello", "role": "host"}))
            hst = await _recv_until_state(host_ws)
            code = hst["room"]["room_code"]

            for i in range(1, 7):
                ws = await websockets.connect(ws_url)
                wss.append(ws)
                await ws.send(json.dumps({"type": "hello", "role": "player"}))
                await _recv_until_state(ws)
                await ws.send(json.dumps({"type": "join", "code": code, "name": f"Bob{i}"}))
                await _recv_until(ws, "joined")

            await host_ws.send(json.dumps({"type": "set_config", "game_type": "javis"}))
            await host_ws.send(json.dumps({"type": "start_game"}))

            states = [
                await _recv_until_state(ws, lambda m: m["game"] is not None and m["game"]["game_type"] == "javis")
                for ws in wss
            ]
            mafia_idx = [i for i, s in enumerate(states) if s["private"]["me"]["is_mafia"]]
            town_idx = [i for i, s in enumerate(states) if not s["private"]["me"]["is_mafia"]]
            assert len(mafia_idx) >= 2
            assert states[town_idx[0]]["private"]["mafia_chat"] is None

            await wss[mafia_idx[0]].send(json.dumps({"type": "mafia_chat", "text": "Target #1 tonight"}))
            st_m2 = await _recv_until_state(
                wss[mafia_idx[1]],
                lambda m: m["private"]["mafia_chat"] and len(m["private"]["mafia_chat"]) == 1,
            )
            assert st_m2["private"]["mafia_chat"][0]["text"] == "Target #1 tonight"
        finally:
            if host_ws:
                await host_ws.close()
            for ws in wss:
                try:
                    await ws.close()
                except Exception:
                    pass
            server.close()
            await server.wait_closed()

    asyncio.run(run())


@pytest.mark.parametrize("game_type", ["botc", "javis"])
def test_demo_mode_solo_human_vs_populated_bots(game_type):
    """A single human joins a pre-populated 6-bot table and plays a complete round smoothly."""
    async def run():
        room = GameRoom(
            lan_ip="127.0.0.1",
            port=0,
            demo_mode=True,
            demo_bots=6,
            rng=random.Random(123),
        )
        server = await start_server(room, host="127.0.0.1", port=0)
        ws_url = f"ws://127.0.0.1:{room.port}/ws"

        try:
            async with websockets.connect(ws_url) as ws:
                await ws.send(json.dumps({"type": "hello", "role": "player"}))
                st0 = await _recv_until_state(ws)
                assert st0["room"]["demo_mode"] is True
                assert len(st0["room"]["lobby_players"]) == 6

                await ws.send(json.dumps({"type": "join", "name": "Tobias"}))
                st = await _recv_until_state(ws, lambda m: m["my_id"] is not None)
                assert st["is_leader"] is True
                assert st["room"]["lobby_players"][0]["name"] == "Tobias"
                assert len(st["room"]["lobby_players"]) == 7

                await ws.send(json.dumps({"type": "add_bot"}))
                st = await _recv_until_state(ws, lambda m: len(m["room"]["lobby_players"]) == 8)
                await ws.send(json.dumps({"type": "remove_bot"}))
                st = await _recv_until_state(ws, lambda m: len(m["room"]["lobby_players"]) == 7)

                await ws.send(json.dumps({"type": "set_config", "game_type": game_type}))
                await ws.send(json.dumps({"type": "start_game"}))
                st = await _recv_until_state(ws, lambda m: m["game"] is not None)
                assert st["game"]["phase"] == "night_actions"
                assert st["game"]["progress"]["done"] == 6

                act = st["private"]["action"]
                if act["type"] == "decoy":
                    await ws.send(json.dumps({"type": "night_action", "targets": [], "skip": True}))
                elif act["type"] == "toggle_self":
                    await ws.send(json.dumps({"type": "night_action", "mode": "skip", "skip": True}))
                elif act["type"] == "ars_action":
                    await ws.send(json.dumps({"type": "night_action", "mode": "douse", "targets": [act["allowed"][0]]}))
                else:
                    picks = act["picks"]
                    allowed = act["allowed"]
                    if act.get("first_excludes_self"):
                        first = next(p for p in allowed if p != st["my_id"])
                        chosen = [first, allowed[0]]
                    else:
                        chosen = allowed[:picks]
                    await ws.send(json.dumps({"type": "night_action", "targets": chosen}))

                st = await _recv_until_state(ws, lambda m: m["game"]["phase"] == "night_results")
                await ws.send(json.dumps({"type": "ready_dawn"}))
                target_day_phase = "day_discussion" if game_type == "botc" else "day_nominations"
                st = await _recv_until_state(ws, lambda m: m["game"]["phase"] == target_day_phase)
                assert st["game"]["day"] == 1

                await ws.send(json.dumps({"type": "demo_bot_nominate"}))
                st = await _recv_until_state(
                    ws,
                    lambda m: m["game"]["phase"] in ("day_vote", "day_trial", "night_actions", "game_over"),
                )
                assert st["game"]["phase"] in ("day_vote", "day_trial", "night_actions", "game_over")
        finally:
            server.close()
            await server.wait_closed()

    asyncio.run(run())
