/* Host Gamemaster Console (Localhost Only) */
(() => {
  "use strict";

  let ws = null;
  let reconnectDelay = 800;
  let state = null;
  let showGrimoire = false;
  let lastQrUrl = "";
  let toastTimer = null;

  const $ = (id) => document.getElementById(id);

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function mdBold(str) {
    return esc(str).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  }

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 4000);
  }

  function send(payload) {
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      return showToast("Disconnected from server...");
    }
    ws.send(JSON.stringify(payload));
  }

  function connect() {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    ws = new WebSocket(`${proto}//${location.host}/ws`);

    ws.onopen = () => {
      reconnectDelay = 800;
      $("hostConnDot").className = "dot online";
      $("hostConnText").textContent = "Host Connected";
      send({ type: "hello", role: "host" });
    };

    ws.onmessage = (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch { return; }
      if (msg.type === "error") {
        showToast(msg.message || "Error");
        return;
      }
      if (msg.type === "state") {
        state = msg;
        render();
      }
    };

    ws.onclose = () => {
      $("hostConnDot").className = "dot offline";
      $("hostConnText").textContent = "Reconnecting...";
      setTimeout(() => {
        reconnectDelay = Math.min(reconnectDelay * 1.5, 5000);
        connect();
      }, reconnectDelay);
    };

    ws.onerror = () => {
      try { ws.close(); } catch {}
    };
  }

  // ---- Static Controls ----
  $("regenCodeBtn").addEventListener("click", () => send({ type: "regenerate_code" }));
  $("hostAddBotBtn").addEventListener("click", () => send({ type: "add_bot" }));
  $("hostRemBotBtn").addEventListener("click", () => send({ type: "remove_bot" }));
  $("hostShuffleBtn").addEventListener("click", () => send({ type: "shuffle_seats" }));
  $("hostResetRoomBtn").addEventListener("click", () => {
    if (confirm("Kick all players and generate a fresh 4-letter code?")) {
      send({ type: "reset_room" });
    }
  });
  $("hostStartBtn").addEventListener("click", () => send({ type: "start_game" }));

  $("hostPickBotc").addEventListener("click", () => send({ type: "set_config", game_type: "botc" }));
  $("hostPickJavis").addEventListener("click", () => send({ type: "set_config", game_type: "javis" }));
  $("hostOptSmallEvil").addEventListener("change", (e) => {
    send({ type: "set_config", small_game_evil_info: e.target.checked });
  });
  $("hostOptMisreg").addEventListener("change", (e) => {
    send({ type: "set_config", misregister_prob: parseFloat(e.target.value) });
  });

  $("toggleGrimoireBtn").addEventListener("click", () => {
    showGrimoire = !showGrimoire;
    render();
  });

  $("announceBtn").addEventListener("click", () => {
    const inp = $("announceInput");
    const text = inp.value.trim();
    if (!text) return;
    send({ type: "gm_announce", text });
    inp.value = "";
  });
  $("announceInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") $("announceBtn").click();
  });

  $("whisperBtn").addEventListener("click", () => {
    const pid = $("whisperSelect").value;
    const inp = $("whisperInput");
    const text = inp.value.trim();
    if (!pid || !text) return;
    send({ type: "gm_whisper", target_id: pid, text });
    inp.value = "";
  });
  $("whisperInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") $("whisperBtn").click();
  });

  function render() {
    if (!state) return;
    const { room, game, gm } = state;

    $("hostRoomCode").textContent = room.room_code || "----";
    $("hostRoomCode2").textContent = room.room_code || "----";
    $("hostJoinUrl").textContent = room.join_url;
    $("hostJoinUrl2").textContent = room.join_url;

    if (room.join_url && room.join_url !== lastQrUrl) {
      lastQrUrl = room.join_url;
      const qrSrc = "/qr.png?u=" + encodeURIComponent(room.join_url);
      $("hostQr").src = qrSrc;
      $("hostLobbyQr").src = qrSrc;
    }

    if (!game) {
      $("hostLobbyView").classList.remove("hidden");
      $("hostGameView").classList.add("hidden");
      renderLobby(room);
    } else {
      $("hostLobbyView").classList.add("hidden");
      $("hostGameView").classList.remove("hidden");
      renderGame(room, game, gm);
    }
  }

  function renderLobby(room) {
    const count = room.lobby_players.length;
    $("hostHeadline").textContent = `Lobby — ${count} Player${count === 1 ? "" : "s"} Seated`;
    $("hostLobbyCount").textContent = `${count} / ${room.max_players} players`;

    $("hostPickBotc").classList.toggle("active", room.game_type === "botc");
    $("hostPickJavis").classList.toggle("active", room.game_type === "javis");
    $("hostBotcOpts").classList.toggle("hidden", room.game_type !== "botc");
    $("hostOptSmallEvil").checked = !!room.config.small_game_evil_info;
    $("hostOptMisreg").value = String(room.config.misregister_prob ?? 0.5);

    const canStart = count >= room.min_players && count <= room.max_players;
    $("hostStartBtn").disabled = !canStart;
    $("hostStartBtn").textContent = canStart
      ? `Start ${room.game_type === "botc" ? "Blood on the Clocktower" : "Town of Javis"} (${count} Players)`
      : `Need at least ${room.min_players} players (${count}/${room.min_players})`;

    const list = $("hostLobbyList");
    if (!count) {
      list.innerHTML = `<div class="muted small" style="padding:12px 0;">No players yet. Share the URL and 4-letter code above!</div>`;
      return;
    }

    list.innerHTML = room.lobby_players
      .map((p, idx) => {
        const dot = `<span class="dot ${p.connected ? "online" : "offline"}"></span>`;
        const botTag = p.is_bot ? `<span class="badge badge-purple">Bot</span>` : "";
        return `
          <div class="seat-row">
            <div class="row">
              ${dot}
              <strong>#${p.seat} ${esc(p.name)}</strong>
              ${botTag}
            </div>
            <div class="row" style="gap:4px;">
              <button class="btn-sm" data-move="${esc(p.id)}" data-dir="up" ${idx === 0 ? "disabled" : ""}>▲</button>
              <button class="btn-sm" data-move="${esc(p.id)}" data-dir="down" ${idx === count - 1 ? "disabled" : ""}>▼</button>
              <button class="btn-sm btn-evil" data-kick="${esc(p.id)}">Kick</button>
            </div>
          </div>`;
      })
      .join("");

    list.querySelectorAll("[data-move]").forEach((b) => {
      b.addEventListener("click", () => send({ type: "move_seat", player_id: b.dataset.move, direction: b.dataset.dir }));
    });
    list.querySelectorAll("[data-kick]").forEach((b) => {
      b.addEventListener("click", () => send({ type: "kick_player", player_id: b.dataset.kick }));
    });
  }

  function renderGame(room, game, gm) {
    const modeName = game.game_type === "botc" ? "Blood on the Clocktower" : "Town of Javis";
    const headlineMap = {
      night_actions: `${modeName} — Night ${game.night} (Collecting Actions)`,
      night_ravenkeeper: `${modeName} — Night ${game.night} (Ravenkeeper Waking)`,
      night_results: `${modeName} — Night ${game.night} Report`,
      day_discussion: `${modeName} — Day ${game.day} Discussion`,
      day_vote: `${modeName} — Day ${game.day} Public Vote`,
      day_nominations: `${modeName} — Day ${game.day} Nominations`,
      day_trial: `${modeName} — Day ${game.day} Trial`,
      game_over: `GAME OVER — ${game.winner} Wins!`,
    };
    $("hostHeadline").textContent = headlineMap[game.phase] || game.phase;
    $("hostPhaseBadge").textContent = game.phase.replace(/_/g, " ");

    // Phase Status Banner
    let statusText = `${game.alive_count} / ${game.players.length} players alive.`;
    if (game.progress) {
      statusText += ` Progress: <strong>${game.progress.done} / ${game.progress.total}</strong> (${esc(game.progress.label)}).`;
    }
    if (game.vote) {
      statusText += ` Voting on <strong>${esc(game.vote.nominee_label)}</strong>: ${game.vote.yes_count}/${game.vote.needed} hands up (${game.vote.responded_count}/${game.vote.eligible_count} responded).`;
    }
    if (game.block_label) {
      statusText += ` On the Block: <strong>${esc(game.block_label)}</strong> (${game.block_votes} votes).`;
    }
    if (game.trial) {
      statusText += ` Trial of <strong>${esc(game.trial.accused_label)}</strong>: ${game.trial.voted_count}/${game.trial.eligible_count} voted.`;
    }
    if (game.phase === "game_over") {
      statusText = `<strong>${esc(game.winner)} wins!</strong> ${esc(game.win_reason || "")}`;
    }
    $("hostPhaseStatus").innerHTML = statusText;

    // Context-sensitive Host Phase Buttons
    const btns = [];
    if (game.phase === "night_actions" || game.phase === "night_ravenkeeper") {
      btns.push(`<button class="btn-primary" data-host-act="gm_force_resolve_night">⚡ Force Resolve Night Now</button>`);
    } else if (game.phase === "night_results") {
      btns.push(`<button class="btn-primary" data-host-act="gm_force_dawn">☀ Advance to Day Now</button>`);
    } else if (game.phase === "day_vote") {
      btns.push(`<button class="btn-primary" data-host-act="gm_close_vote">🔨 Close &amp; Tally Vote</button>`);
    } else if (game.phase === "day_discussion") {
      btns.push(`<button class="btn-primary" data-host-act="gm_end_day">🌙 End Day &amp; Execute Block</button>`);
      if (room.lobby_players.some((p) => p.is_bot)) {
        btns.push(`<button class="btn-blue" data-host-act="demo_bot_nominate">🤖 Let a Bot Nominate</button>`);
      }
    } else if (game.phase === "day_nominations") {
      btns.push(`<button class="btn-primary" data-host-act="gm_skip_day">🌙 Skip Day → Start Night</button>`);
      if (room.lobby_players.some((p) => p.is_bot)) {
        btns.push(`<button class="btn-blue" data-host-act="demo_bot_nominate">🤖 Let Bots Nominate</button>`);
      }
    } else if (game.phase === "day_trial") {
      btns.push(`<button class="btn-primary" data-host-act="gm_close_trial">🔨 Close Trial &amp; Tally</button>`);
      btns.push(`<button class="btn-ghost" data-host-act="gm_skip_day">Cancel Trial → Start Night</button>`);
    } else if (game.phase === "game_over") {
      btns.push(`<button class="btn-primary" data-host-act="play_again">▶ Play Again (Same Players)</button>`);
    }
    $("hostPhaseButtons").innerHTML = btns.join("");
    $("hostPhaseButtons").querySelectorAll("[data-host-act]").forEach((b) => {
      b.addEventListener("click", () => send({ type: b.dataset.hostAct }));
    });

    // Grimoire & Players Table
    const revealSecrets = showGrimoire || game.phase === "game_over";
    $("toggleGrimoireBtn").textContent = showGrimoire ? "🙈 Hide Secret Roles" : "👁 Show Secret Roles";
    $("grimoireHiddenNote").classList.toggle("hidden", revealSecrets);

    const metaBox = $("hostGrimoireMeta");
    if (revealSecrets && gm) {
      metaBox.classList.remove("hidden");
      const metaParts = [];
      if (gm.bluffs?.length) {
        metaParts.push(`<div class="alert-banner alert-gold" style="margin:0;"><strong>Demon Bluffs:</strong> ${esc(gm.bluffs.join(", "))}</div>`);
      }
      if (gm.red_herring_label) {
        metaParts.push(`<div class="alert-banner alert-blue" style="margin:0;"><strong>Red Herring:</strong> ${esc(gm.red_herring_label)}</div>`);
      }
      if (gm.poisoned_label) {
        metaParts.push(`<div class="alert-banner alert-crimson" style="margin:0;"><strong>Currently Poisoned:</strong> ${esc(gm.poisoned_label)}</div>`);
      }
      if (gm.lovebirds?.length) {
        metaParts.push(`<div class="alert-banner alert-crimson" style="margin:0;"><strong>Lovebirds:</strong> ${esc(gm.lovebirds.join(" ♥ "))}</div>`);
      }
      metaBox.innerHTML = metaParts.join("");
    } else {
      metaBox.classList.add("hidden");
    }

    const gmPlayers = gm?.players || game.players;
    $("hostPlayerList").innerHTML = gmPlayers
      .map((p) => {
        const pendingBadge = p.pending ? `<span class="badge badge-gold">Waiting...</span>` : "";
        const deadBadge = !p.alive ? `<span class="badge badge-dead">Dead</span>` : `<span class="badge badge-good">Alive</span>`;
        let roleHtml = "";
        if (revealSecrets && p.role) {
          const teamCls = p.team === "Evil" || p.team === "Mafia" ? "badge-evil" : p.team === "Neutral" ? "badge-purple" : "badge-blue";
          const flags = p.flags?.length ? `<span class="small muted">(${esc(p.flags.join(" • "))})</span>` : "";
          roleHtml = `<span class="badge ${teamCls}">${esc(p.role)}</span> ${flags}`;
        }
        const actionBtn = game.phase !== "game_over"
          ? p.alive
            ? `<button class="btn-sm btn-evil" data-kill="${esc(p.id)}">Kill</button>`
            : `<button class="btn-sm btn-good" data-revive="${esc(p.id)}">Revive</button>`
          : "";
        return `
          <div class="gm-row ${!p.alive ? "dead" : ""} ${p.pending ? "pending" : ""}">
            <div class="row-wrap" style="align-items:center;">
              <strong>#${p.seat} ${esc(p.name)}</strong>
              ${deadBadge}
              ${pendingBadge}
              ${roleHtml}
            </div>
            <div class="row" style="gap:6px;">
              ${actionBtn}
            </div>
          </div>`;
      })
      .join("");

    $("hostPlayerList").querySelectorAll("[data-kill]").forEach((b) => {
      b.addEventListener("click", () => send({ type: "gm_kill", target_id: b.dataset.kill }));
    });
    $("hostPlayerList").querySelectorAll("[data-revive]").forEach((b) => {
      b.addEventListener("click", () => send({ type: "gm_revive", target_id: b.dataset.revive }));
    });

    // Whisper dropdown (preserve current selection)
    const sel = $("whisperSelect");
    const prevVal = sel.value;
    sel.innerHTML = game.players
      .map((p) => `<option value="${esc(p.id)}">#${p.seat} ${esc(p.name)}${!p.alive ? " (Dead)" : ""}</option>`)
      .join("");
    if (prevVal && game.players.some((p) => p.id === prevVal)) {
      sel.value = prevVal;
    }

    // Public Log
    const logs = (game.public_log || []).slice().reverse();
    $("hostPublicLog").innerHTML = logs.length
      ? logs.map((l) => `<div class="log-item kind-${esc(l.kind)}">${mdBold(l.text)}</div>`).join("")
      : `<div class="muted small">No public events yet.</div>`;

    // Secret GM Decision Notes
    const notes = gm?.storyteller_notes || [];
    $("hostNotesCard").classList.toggle("hidden", !(revealSecrets && notes.length));
    $("hostNotesList").innerHTML = notes.slice().reverse().map((n) => `<div class="log-item">${esc(n)}</div>`).join("");

    // End / Override Buttons
    const endBtns = [];
    if (game.phase !== "game_over") {
      if (game.game_type === "botc") {
        endBtns.push(`<button class="btn-sm btn-good" data-win="Good">Declare Good Win</button>`);
        endBtns.push(`<button class="btn-sm btn-evil" data-win="Evil">Declare Evil Win</button>`);
      } else {
        endBtns.push(`<button class="btn-sm btn-good" data-win="Town">Declare Town Win</button>`);
        endBtns.push(`<button class="btn-sm btn-evil" data-win="Mafia">Declare Mafia Win</button>`);
      }
      endBtns.push(`<button class="btn-sm btn-ghost" id="hostAbortBtn">Abort to Lobby</button>`);
    } else {
      endBtns.push(`<button class="btn-sm btn-primary" id="hostPlayAgainBtn">Return to Lobby (Keep Players)</button>`);
    }
    endBtns.push(`<button class="btn-sm btn-evil" id="hostResetBtn">Reset Room &amp; New Code</button>`);

    $("hostEndButtons").innerHTML = endBtns.join("");
    $("hostEndButtons").querySelectorAll("[data-win]").forEach((b) => {
      b.addEventListener("click", () => {
        if (confirm(`Declare ${b.dataset.win} as the winner and end the game?`)) {
          send({ type: "gm_end_game", winner: b.dataset.win });
        }
      });
    });
    if ($("hostAbortBtn")) {
      $("hostAbortBtn").addEventListener("click", () => {
        if (confirm("Abort current game and return everyone to the lobby?")) send({ type: "abort_game" });
      });
    }
    if ($("hostPlayAgainBtn")) {
      $("hostPlayAgainBtn").addEventListener("click", () => send({ type: "play_again" }));
    }
    if ($("hostResetBtn")) {
      $("hostResetBtn").addEventListener("click", () => {
        if (confirm("End everything, kick all players, and generate a brand-new 4-letter code?")) {
          send({ type: "reset_room" });
        }
      });
    }
  }

  connect();
})();
