/* Autonomous Game Master — Player Phone Client */
(() => {
  "use strict";

  const TOKEN_KEY = "agm_player_token";
  const NOTES_KEY_PREFIX = "agm_notes_";

  let ws = null;
  let reconnectDelay = 800;
  let reconnectTimer = null;

  let appState = null; // Latest server state payload
  let activeTab = "action";
  let roleShielded = true;

  // Preserved local UI selection state (only reset when prompt changes)
  let currentPromptKey = "";
  let selectedTargets = [];
  let selectedMode = null;
  let slayerOpen = false;
  let slayerTarget = null;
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

  function setConnStatus(online) {
    $("connDot").className = "dot " + (online ? "online" : "offline");
    $("connText").textContent = online ? "Live" : "Reconnecting...";
  }

  function send(payload) {
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      showToast("Reconnecting to table... please try again.");
      return;
    }
    ws.send(JSON.stringify(payload));
  }

  function connect() {
    clearTimeout(reconnectTimer);
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const url = `${proto}//${location.host}/ws`;
    ws = new WebSocket(url);

    ws.onopen = () => {
      reconnectDelay = 800;
      setConnStatus(true);
      const savedToken = localStorage.getItem(TOKEN_KEY) || null;
      send({ type: "hello", role: "player", token: savedToken });
    };

    ws.onmessage = (ev) => {
      let msg;
      try {
        msg = JSON.parse(ev.data);
      } catch {
        return;
      }
      if (msg.type === "error") {
        showToast(msg.message || "Action failed.");
        return;
      }
      if (msg.type === "joined") {
        localStorage.setItem(TOKEN_KEY, msg.token);
        return;
      }
      if (msg.type === "state") {
        appState = msg;
        render();
      }
    };

    ws.onclose = () => {
      setConnStatus(false);
      reconnectTimer = setTimeout(() => {
        reconnectDelay = Math.min(reconnectDelay * 1.5, 5000);
        connect();
      }, reconnectDelay);
    };

    ws.onerror = () => {
      try { ws.close(); } catch {}
    };
  }

  // Reconnect promptly when phone wakes from sleep
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      if (!ws || ws.readyState !== WebSocket.OPEN) {
        connect();
      } else {
        send({ type: "ping" });
      }
    }
  });

  // ---- Static button bindings ----
  $("joinCodeInput").addEventListener("input", (e) => {
    e.target.value = e.target.value.toUpperCase().replace(/[^A-Z]/g, "").slice(0, 4);
  });

  $("joinBtn").addEventListener("click", () => {
    const requiresCode = appState?.room?.requires_code !== false;
    const code = $("joinCodeInput").value.trim().toUpperCase();
    const name = $("joinNameInput").value.trim();
    if (requiresCode && code.length !== 4) {
      return showToast("Please enter the 4-letter room code.");
    }
    if (!name) return showToast("Please enter your name.");
    send({ type: "join", code, name });
  });

  $("joinCodeInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") $("joinNameInput").focus();
  });
  $("joinNameInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") $("joinBtn").click();
  });

  $("pickBotcBtn").addEventListener("click", () => send({ type: "set_config", game_type: "botc" }));
  $("pickJavisBtn").addEventListener("click", () => send({ type: "set_config", game_type: "javis" }));
  $("optSmallEvil").addEventListener("change", (e) => {
    send({ type: "set_config", small_game_evil_info: e.target.checked });
  });
  $("optMisreg").addEventListener("change", (e) => {
    send({ type: "set_config", misregister_prob: parseFloat(e.target.value) });
  });
  $("shuffleSeatsBtn").addEventListener("click", () => send({ type: "shuffle_seats" }));
  $("addBotBtn").addEventListener("click", () => send({ type: "add_bot" }));
  $("removeBotBtn").addEventListener("click", () => send({ type: "remove_bot" }));
  $("startGameBtn").addEventListener("click", () => send({ type: "start_game" }));
  $("leaveLobbyBtn").addEventListener("click", () => {
    localStorage.removeItem(TOKEN_KEY);
    send({ type: "leave" });
  });
  $("playAgainBtn").addEventListener("click", () => send({ type: "play_again" }));
  $("abortGameBtn").addEventListener("click", () => {
    if (confirm("End the current game early and return everyone to the lobby?")) {
      send({ type: "abort_game" });
    }
  });

  $("toggleRoleShieldBtn").addEventListener("click", () => {
    roleShielded = !roleShielded;
    updateRoleShield();
  });

  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeTab = btn.dataset.tab;
      updateTabs();
    });
  });

  $("mafiaChatSendBtn").addEventListener("click", () => {
    const input = $("mafiaChatInput");
    const text = input.value.trim();
    if (!text) return;
    send({ type: "mafia_chat", text });
    input.value = "";
  });
  $("mafiaChatInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") $("mafiaChatSendBtn").click();
  });

  $("personalNotes").addEventListener("input", (e) => {
    if (!appState) return;
    const key = NOTES_KEY_PREFIX + appState.room.room_code;
    localStorage.setItem(key, e.target.value);
  });

  function updateRoleShield() {
    const card = $("roleCard");
    card.classList.toggle("shielded", roleShielded);
    $("toggleRoleShieldBtn").textContent = roleShielded ? "Tap to Peek" : "Hide Role";
  }

  function updateTabs() {
    ["action", "table", "journal", "mafia"].forEach((t) => {
      const pane = $("tab" + t.charAt(0).toUpperCase() + t.slice(1));
      if (pane) pane.classList.toggle("hidden", activeTab !== t);
    });
    document.querySelectorAll(".nav-tab").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === activeTab);
    });
  }

  // ---- Main Render Router ----
  function render() {
    if (!appState) return;
    const { room, game, private: priv, my_id, is_leader } = appState;

    $("brandTitle").textContent =
      room.game_type === "botc" ? "Clocktower GM" : "Town of Javis GM";

    // Load saved personal notes for this room once (when room_code is known)
    if (room.room_code) {
      const notesKey = NOTES_KEY_PREFIX + room.room_code;
      const notesEl = $("personalNotes");
      if (notesEl.dataset.loadedRoom !== room.room_code) {
        notesEl.value = localStorage.getItem(notesKey) || "";
        notesEl.dataset.loadedRoom = room.room_code;
      }
    }

    // Hide all top-level views
    ["viewJoin", "viewLobby", "viewGame", "viewGameOver"].forEach((v) => $(v).classList.add("hidden"));
    $("bottomNav").classList.add("hidden");

    // 1. Not seated -> Login / Join view
    if (!my_id) {
      $("seatPill").classList.add("hidden");
      $("viewJoin").classList.remove("hidden");
      $("joinCodeGroup").classList.toggle("hidden", room.requires_code === false);
      $("joinBtn").disabled = !!room.in_game;
      $("joinBlockedNote").classList.toggle("hidden", !room.in_game);
      return;
    }

    // Update top-bar seat pill
    const meLobby = room.lobby_players.find((p) => p.id === my_id);
    if (meLobby) {
      $("seatPill").textContent = `#${meLobby.seat} ${meLobby.name}`;
      $("seatPill").classList.remove("hidden");
    }

    // 2. In Lobby
    if (!game) {
      $("viewLobby").classList.remove("hidden");
      renderLobby(room, my_id, is_leader);
      return;
    }

    // 3. Game Over
    if (game.phase === "game_over") {
      $("viewGameOver").classList.remove("hidden");
      renderGameOver(game, is_leader);
      return;
    }

    // 4. Active Game
    if (!priv) {
      // Edge case: joined lobby wasn't in active game
      $("viewJoin").classList.remove("hidden");
      $("joinBlockedNote").classList.remove("hidden");
      $("joinBtn").disabled = true;
      return;
    }

    $("viewGame").classList.remove("hidden");
    $("bottomNav").classList.remove("hidden");
    renderInGame(room, game, priv, is_leader);
  }

  // ---- Lobby Renderer ----
  function renderLobby(room, myId, isLeader) {
    const count = room.lobby_players.length;
    $("lobbyCountBadge").textContent = `${count} / ${room.max_players} players`;

    const gameLabel =
      room.game_type === "botc"
        ? "Blood on the Clocktower — Trouble Brewing (5–15 players)"
        : "Town of Javis — 25 Roles Mafia (6–15 players)";
    $("lobbyGameDisplay").innerHTML = `<strong>Game Mode:</strong> ${esc(gameLabel)}`;

    $("leaderConfigPanel").classList.toggle("hidden", !isLeader);
    $("shuffleSeatsBtn").classList.toggle("hidden", !isLeader);
    $("addBotBtn").classList.toggle("hidden", !(isLeader && room.demo_mode));
    $("removeBotBtn").classList.toggle("hidden", !(isLeader && room.demo_mode));
    $("startGameBtn").classList.toggle("hidden", !isLeader);
    $("waitingStartNote").classList.toggle("hidden", isLeader);

    if (isLeader) {
      $("pickBotcBtn").classList.toggle("active", room.game_type === "botc");
      $("pickJavisBtn").classList.toggle("active", room.game_type === "javis");
      $("botcOptionsBox").classList.toggle("hidden", room.game_type !== "botc");
      $("optSmallEvil").checked = !!room.config.small_game_evil_info;
      $("optMisreg").value = String(room.config.misregister_prob ?? 0.5);

      const canStart = count >= room.min_players && count <= room.max_players;
      $("startGameBtn").disabled = !canStart;
      $("startGameBtn").textContent = canStart
        ? `Start Game (${count} Players)`
        : `Need at least ${room.min_players} players (${count}/${room.min_players})`;
    }

    const list = $("lobbySeatList");
    list.innerHTML = room.lobby_players
      .map((p, idx) => {
        const youTag = p.id === myId ? `<span class="badge badge-gold">You</span>` : "";
        const leadTag = p.is_leader ? `<span class="badge badge-blue">Leader</span>` : "";
        const botTag = p.is_bot ? `<span class="badge badge-purple">Bot</span>` : "";
        const dot = `<span class="dot ${p.connected ? "online" : "offline"}"></span>`;
        const controls = isLeader
          ? `<div class="row" style="gap:4px;">
               <button class="btn-sm" data-move="${esc(p.id)}" data-dir="up" ${idx === 0 ? "disabled" : ""}>▲</button>
               <button class="btn-sm" data-move="${esc(p.id)}" data-dir="down" ${idx === count - 1 ? "disabled" : ""}>▼</button>
               ${!p.is_leader ? `<button class="btn-sm btn-evil" data-kick="${esc(p.id)}">✕</button>` : ""}
             </div>`
          : "";
        return `
          <div class="seat-row ${p.id === myId ? "highlight" : ""}">
            <div class="row">
              ${dot}
              <strong>#${p.seat} ${esc(p.name)}</strong>
              ${youTag} ${leadTag} ${botTag}
            </div>
            ${controls}
          </div>`;
      })
      .join("");

    list.querySelectorAll("[data-move]").forEach((b) => {
      b.addEventListener("click", () => {
        send({ type: "move_seat", player_id: b.dataset.move, direction: b.dataset.dir });
      });
    });
    list.querySelectorAll("[data-kick]").forEach((b) => {
      b.addEventListener("click", () => {
        send({ type: "kick_player", player_id: b.dataset.kick });
      });
    });
  }

  // ---- In-Game Renderer ----
  function renderInGame(room, game, priv, isLeader) {
    const me = priv.me;

    // Phase Banner
    const banner = $("phaseBanner");
    const isNight = game.phase.startsWith("night");
    const isVote = game.phase === "day_vote" || game.phase === "day_trial";
    banner.className = "phase-banner " + (isVote ? "vote" : isNight ? "night" : "day");

    const phaseLabels = {
      night_actions: [`Night ${game.night}`, "Submit your night choice"],
      night_ravenkeeper: [`Night ${game.night}`, "Finalizing night..."],
      night_results: [`Night ${game.night} Report`, "Read your info, then tap Ready"],
      day_discussion: [`Day ${game.day} — Discussion`, "Talk IRL, nominate, or end the day"],
      day_vote: [`Day ${game.day} — Vote`, game.vote ? `Voting on ${game.vote.nominee_label}` : ""],
      day_nominations: [`Day ${game.day} — Nominations`, "Nominate someone for trial or skip"],
      day_trial: [`Day ${game.day} — Trial`, game.trial ? `${game.trial.accused_label} is on trial` : ""],
    };
    const [pTitle, pSub] = phaseLabels[game.phase] || [game.phase, ""];
    $("phaseTitle").textContent = pTitle;
    $("phaseSub").textContent = pSub;

    if (game.progress) {
      const pct = game.progress.total > 0 ? Math.min(100, Math.round((game.progress.done / game.progress.total) * 100)) : 0;
      $("phaseRight").innerHTML = `
        <div class="small" style="font-weight:700; color:var(--gold);">${game.progress.done} / ${game.progress.total}</div>
        <div class="small muted">${esc(game.progress.label)}</div>
        <div class="progress-bar"><div class="progress-fill" style="width:${pct}%"></div></div>
      `;
    } else if (game.vote) {
      $("phaseRight").innerHTML = `
        <div class="small" style="font-weight:700; color:var(--gold);">${game.vote.yes_count} / ${game.vote.needed}</div>
        <div class="small muted">Hands up</div>
      `;
    } else if (game.trial) {
      $("phaseRight").innerHTML = `
        <div class="small" style="font-weight:700; color:var(--gold);">${game.trial.voted_count} / ${game.trial.eligible_count}</div>
        <div class="small muted">Votes cast</div>
      `;
    } else {
      $("phaseRight").innerHTML = `<span class="badge ${me.alive ? "badge-good" : "badge-dead"}">${me.alive ? "Alive" : "Dead"}</span>`;
    }

    // Blackmailed alert
    $("blackmailedBanner").classList.toggle("hidden", !me.is_blackmailed);

    // Role Card
    $("roleNameText").textContent = me.shown_role;
    const teamBadge = $("roleTeamBadge");
    teamBadge.textContent = me.team;
    teamBadge.className = "badge " + (me.team === "Evil" || me.team === "Mafia" ? "badge-evil" : me.team === "Neutral" ? "badge-purple" : "badge-good");
    $("roleCatBadge").textContent = me.category;
    $("roleCatBadge").className = "badge badge-blue";
    $("roleAbilityText").textContent = me.ability;

    const extras = me.extra_info || [];
    $("roleExtraInfo").innerHTML = extras
      .map((line) => `<div class="small" style="color:var(--gold); font-weight:600;">• ${esc(line)}</div>`)
      .join("");
    updateRoleShield();

    // Mafia chat tab visibility
    const showMafiaTab = game.game_type === "javis" && me.is_mafia;
    $("mafiaNavTab").classList.toggle("hidden", !showMafiaTab);
    if (!showMafiaTab && activeTab === "mafia") {
      activeTab = "action";
    }
    $("leaderAbortBox").classList.toggle("hidden", !isLeader);
    updateTabs();

    // Render Action Tab
    renderActionPanel(game, priv, isLeader);

    // Render Table Tab
    renderTableTab(game, me.id);

    // Render Journal Tab
    renderJournalTab(priv);

    // Render Mafia Chat
    if (showMafiaTab && priv.mafia_chat) {
      const box = $("mafiaChatBox");
      box.innerHTML = priv.mafia_chat.length
        ? priv.mafia_chat
            .map((m) => `<div class="chat-msg"><span class="who">${esc(m.sender)} (${esc(m.role)}):</span>${esc(m.text)}</div>`)
            .join("")
        : `<div class="muted small">No messages yet. Plan your Mafia strategy here!</div>`;
      box.scrollTop = box.scrollHeight;
    }
  }

  // ---- Action Panel Renderer ----
  function renderActionPanel(game, priv, isLeader) {
    const action = priv.action;
    const container = $("actionContainer");
    if (!action) {
      container.innerHTML = "";
      return;
    }

    const promptKey = `${game.game_type}:${game.phase}:${game.night}:${game.day}:${action.type}:${game.vote ? game.vote.nominee_id : ""}:${game.trial ? game.trial.accused_id : ""}`;
    if (promptKey !== currentPromptKey) {
      currentPromptKey = promptKey;
      selectedTargets = [];
      selectedMode = action.modes && action.modes.length ? action.modes[0].id : null;
      slayerOpen = false;
      slayerTarget = null;
    }

    const playersById = Object.fromEntries(game.players.map((p) => [p.id, p]));

    // 1. Waiting / Submitted
    if (action.type === "wait" || action.type === "submitted") {
      container.innerHTML = `
        <div class="card">
          <div class="card-title">${esc(action.title)}</div>
          <p class="muted" style="margin:0;">${esc(action.prompt)}</p>
        </div>`;
      return;
    }

    // 2. Decoy Night Ready button
    if (action.type === "decoy") {
      container.innerHTML = `
        <div class="card stack">
          <div class="card-title">${esc(action.title)}</div>
          <p class="muted" style="margin:0;">${esc(action.prompt)}</p>
          <button id="decoyConfirmBtn" class="btn-primary btn-full">Confirm Ready</button>
        </div>`;
      $("decoyConfirmBtn").addEventListener("click", () => {
        send({ type: "night_action", targets: [], skip: true });
      });
      return;
    }

    // 3. Toggle self action (Veteran alert / Survivor vest / GA protect)
    if (action.type === "toggle_self") {
      container.innerHTML = `
        <div class="card stack">
          <div class="card-title">${esc(action.title)}</div>
          <p class="muted" style="margin:0;">${esc(action.prompt)}</p>
          <button id="selfActBtn" class="btn-primary btn-full">${esc(action.action_label)}</button>
          <button id="selfSkipBtn" class="btn-ghost btn-full">${esc(action.skip_label)}</button>
        </div>`;
      $("selfActBtn").addEventListener("click", () => {
        send({ type: "night_action", mode: action.action_id, targets: [], skip: false });
      });
      $("selfSkipBtn").addEventListener("click", () => {
        send({ type: "night_action", mode: "skip", targets: [], skip: true });
      });
      return;
    }

    // 4. Arsonist Douse / Ignite
    if (action.type === "ars_action") {
      const canIgnite = action.modes.some((m) => m.id === "ignite");
      const igniteMode = action.modes.find((m) => m.id === "ignite");
      const gridHtml = renderPickGrid(action.allowed, playersById, 1, false);
      container.innerHTML = `
        <div class="card stack">
          <div class="card-title">${esc(action.title)}</div>
          <p class="muted" style="margin:0;">${esc(action.prompt)}</p>
          ${canIgnite ? `<button id="arsIgniteBtn" class="btn-evil btn-full">${esc(igniteMode.label)}</button>` : ""}
          <div class="small muted" style="margin-top:4px;">Or choose 1 player to douse:</div>
          ${gridHtml}
          <button id="arsDouseBtn" class="btn-primary btn-full" ${selectedTargets.length !== 1 ? "disabled" : ""}>Douse Selected</button>
          <button id="arsSkipBtn" class="btn-ghost btn-sm btn-full">Skip Tonight</button>
        </div>`;
      bindPickGrid(container, 1, false, () => renderActionPanel(game, priv, isLeader));
      if (canIgnite) {
        $("arsIgniteBtn").addEventListener("click", () => send({ type: "night_action", mode: "ignite", targets: [] }));
      }
      $("arsDouseBtn").addEventListener("click", () => send({ type: "night_action", mode: "douse", targets: selectedTargets }));
      $("arsSkipBtn").addEventListener("click", () => send({ type: "night_action", mode: "skip", skip: true }));
      return;
    }

    // 5. Pick 1 or 2 players (BotC & Javis night actions + Ravenkeeper)
    if (action.type === "pick_players") {
      const picks = action.picks || 1;
      const isWitch = !!action.first_excludes_self;
      const modesHtml = action.modes && action.modes.length > 1
        ? `<div class="seg-control">${action.modes
            .map((m) => `<button class="seg-btn ${selectedMode === m.id ? "active" : ""}" data-mode="${esc(m.id)}">${esc(m.label)}</button>`)
            .join("")}</div>`
        : "";
      const gridHtml = renderPickGrid(action.allowed, playersById, picks, isWitch);
      const ready = selectedTargets.length === picks;
      const skipBtn = action.allow_skip
        ? `<button id="pickSkipBtn" class="btn-ghost btn-sm btn-full">Skip Tonight</button>`
        : "";
      container.innerHTML = `
        <div class="card stack">
          <div class="card-title">${esc(action.title)}</div>
          <p class="muted" style="margin:0;">${esc(action.prompt)}</p>
          ${modesHtml}
          ${gridHtml}
          <button id="pickSubmitBtn" class="btn-primary btn-full" ${ready ? "" : "disabled"}>
            Confirm Choice (${selectedTargets.length}/${picks})
          </button>
          ${skipBtn}
        </div>`;

      container.querySelectorAll("[data-mode]").forEach((btn) => {
        btn.addEventListener("click", () => {
          selectedMode = btn.dataset.mode;
          renderActionPanel(game, priv, isLeader);
        });
      });
      bindPickGrid(container, picks, isWitch, () => renderActionPanel(game, priv, isLeader), priv.me.id);
      $("pickSubmitBtn").addEventListener("click", () => {
        send({ type: "night_action", targets: selectedTargets, mode: selectedMode, skip: false });
      });
      if ($("pickSkipBtn")) {
        $("pickSkipBtn").addEventListener("click", () => {
          send({ type: "night_action", targets: [], skip: true });
        });
      }
      return;
    }

    // 6. Night Results Briefing (both games)
    if (action.type === "night_results") {
      const msgsHtml = action.messages
        .map((m) => `<div class="log-item kind-night">${mdBold(m)}</div>`)
        .join("");
      const readyBtn = action.ready
        ? `<button class="btn-good btn-full" disabled>Ready — Waiting for others...</button>`
        : `<button id="readyDawnBtn" class="btn-primary btn-full">I Read My Report — Ready for Day</button>`;
      const forceBtn = isLeader
        ? `<button id="forceDawnBtn" class="btn-ghost btn-sm btn-full">Leader: Advance to Day Now</button>`
        : "";
      container.innerHTML = `
        <div class="card stack">
          <div class="card-title">${esc(action.title)}</div>
          <div class="stack" style="gap:8px;">${msgsHtml}</div>
          ${readyBtn}
          ${forceBtn}
        </div>`;
      if ($("readyDawnBtn")) {
        $("readyDawnBtn").addEventListener("click", () => send({ type: "ready_dawn" }));
      }
      if ($("forceDawnBtn")) {
        $("forceDawnBtn").addEventListener("click", () => send({ type: "ready_dawn", force: true }));
      }
      return;
    }

    // 7. BotC Day Discussion
    if (action.type === "day_discussion") {
      const blockBanner = game.block_label
        ? `<div class="alert-banner alert-crimson">On the Block: <strong>${esc(game.block_label)}</strong> (${game.block_votes} votes). Needs ${game.block_votes + 1} to replace.</div>`
        : `<div class="alert-banner alert-gold">Nobody is on the block yet. Needs <strong>${game.votes_needed}</strong> votes to put someone on the block.</div>`;

      let nomHtml = "";
      if (action.can_nominate && action.nominatable.length) {
        nomHtml = `
          <div class="card stack">
            <div class="card-title">Nominate a Player</div>
            <p class="muted small" style="margin:0;">Tap a player to put them up for a public vote (once per day).</p>
            ${renderPickGrid(action.nominatable, playersById, 1, false)}
            <button id="botcNominateBtn" class="btn-evil btn-full" ${selectedTargets.length !== 1 ? "disabled" : ""}>Nominate Selected</button>
          </div>`;
      } else if (action.is_alive) {
        nomHtml = `<div class="card"><div class="muted small">You have already used your nomination today (or everyone has been nominated).</div></div>`;
      }

      let slayerHtml = "";
      if (action.can_claim_slayer) {
        const aliveIds = game.players.filter((p) => p.alive).map((p) => p.id);
        const slayerBody = slayerOpen
          ? `<div class="stack" style="margin-top:8px;">
               <div class="pick-grid">${aliveIds
                 .map((id) => {
                   const p = playersById[id];
                   return `<button class="pick-btn ${slayerTarget === id ? "selected" : ""}" data-slayer-pick="${esc(id)}">
                     <span class="seat-num">Seat #${p.seat}</span>
                     <span class="seat-name">${esc(p.name)}</span>
                   </button>`;
                 })
                 .join("")}</div>
               <button id="fireSlayerBtn" class="btn-evil btn-full" ${!slayerTarget ? "disabled" : ""}>Publicly Shoot Selected Player</button>
             </div>`
          : "";
        slayerHtml = `
          <div class="card">
            <div class="row" style="justify-content:space-between;">
              <strong>Slayer Power (Public Claim)</strong>
              <button id="toggleSlayerBtn" class="btn-sm">${slayerOpen ? "Cancel" : "Claim Slayer"}</button>
            </div>
            <p class="muted small" style="margin:6px 0 0;">Once per game, any living player may publicly claim Slayer and shoot someone.</p>
            ${slayerBody}
          </div>`;
      }

      const endDayBtn = action.is_alive
        ? `<button id="endDayReadyBtn" class="${action.end_day_ready ? "btn-good" : "btn-primary"} btn-full">
             ${action.end_day_ready ? "Voted to End Day (Tap to Undo)" : "Ready to End Day & Execute"}
           </button>`
        : `<div class="muted small" style="text-align:center;">Living players decide when to end the day.</div>`;
      const demoNomBtn = isLeader && appState.room.demo_mode
        ? `<button id="demoBotNomBtn" class="btn-blue btn-sm btn-full">🤖 Demo: Let a Bot Nominate</button>`
        : "";
      const forceEndBtn = isLeader
        ? `<button id="forceEndDayBtn" class="btn-ghost btn-sm btn-full">Leader: End Day &amp; Execute Now</button>`
        : "";

      container.innerHTML = `
        ${blockBanner}
        ${nomHtml}
        ${slayerHtml}
        <div class="card stack">
          <div class="card-title">Finish Day ${game.day}</div>
          ${demoNomBtn}
          ${endDayBtn}
          ${forceEndBtn}
        </div>`;

      if (action.can_nominate && action.nominatable.length) {
        bindPickGrid(container, 1, false, () => renderActionPanel(game, priv, isLeader));
        $("botcNominateBtn").addEventListener("click", () => {
          send({ type: "nominate", target_id: selectedTargets[0] });
        });
      }
      if ($("toggleSlayerBtn")) {
        $("toggleSlayerBtn").addEventListener("click", () => {
          slayerOpen = !slayerOpen;
          renderActionPanel(game, priv, isLeader);
        });
      }
      container.querySelectorAll("[data-slayer-pick]").forEach((b) => {
        b.addEventListener("click", () => {
          slayerTarget = b.dataset.slayerPick;
          renderActionPanel(game, priv, isLeader);
        });
      });
      if ($("fireSlayerBtn")) {
        $("fireSlayerBtn").addEventListener("click", () => {
          send({ type: "claim_slayer", target_id: slayerTarget });
          slayerOpen = false;
          slayerTarget = null;
        });
      }
      if ($("demoBotNomBtn")) {
        $("demoBotNomBtn").addEventListener("click", () => send({ type: "demo_bot_nominate" }));
      }
      if ($("endDayReadyBtn")) {
        $("endDayReadyBtn").addEventListener("click", () => send({ type: "end_day_ready" }));
      }
      if ($("forceEndDayBtn")) {
        $("forceEndDayBtn").addEventListener("click", () => send({ type: "end_day_ready", force: true }));
      }
      return;
    }

    // 8. BotC Public Vote
    if (action.type === "day_vote" && game.vote) {
      const v = game.vote;
      const yesNames = v.yes_ids.map((id) => playersById[id]?.name || id).join(", ") || "nobody yet";
      const butlerNote = action.butler_master_label
        ? `<div class="alert-banner alert-blue">Butler reminder: Your master is <strong>${esc(action.butler_master_label)}</strong>. You may only raise your hand while they do.</div>`
        : "";
      const ghostNote = action.is_ghost_vote
        ? `<div class="alert-banner alert-gold">You are dead — voting YES spends your <strong>1 remaining ghost vote</strong> permanently!</div>`
        : "";
      const canClose = isLeader;

      container.innerHTML = `
        <div class="card stack">
          <div class="card-title">
            <span>Vote on ${esc(v.nominee_label)}</span>
            <span class="badge badge-gold">${v.yes_count} / ${v.needed} needed</span>
          </div>
          <div class="small muted">Nominated by ${esc(v.nominator_label)} • ${v.responded_count}/${v.eligible_count} responded</div>
          <div class="alert-banner alert-gold" style="margin:0;">
            <strong>Hands Up (${v.yes_count}):</strong> ${esc(yesNames)}
          </div>
          ${butlerNote}
          ${ghostNote}
          ${
            action.can_vote
              ? `<div class="row">
                   <button id="voteYesBtn" class="btn-full ${action.my_choice === "yes" ? "btn-evil" : ""}" ${action.butler_blocked ? "disabled" : ""}>
                     ✋ ${action.my_choice === "yes" ? "Hand Raised (YES)" : "Raise Hand (YES)"}
                   </button>
                   <button id="voteNoBtn" class="btn-full ${action.my_choice === "no" ? "btn-blue" : ""}">
                     ${action.my_choice === "no" ? "Passing (NO)" : "Lower / Pass"}
                   </button>
                 </div>`
              : `<div class="muted small">You are dead and have already spent your ghost vote.</div>`
          }
          ${canClose ? `<button id="closeVoteBtn" class="btn-primary btn-full">Close &amp; Tally Vote</button>` : ""}
        </div>`;

      if ($("voteYesBtn")) $("voteYesBtn").addEventListener("click", () => send({ type: "vote", choice: "yes" }));
      if ($("voteNoBtn")) $("voteNoBtn").addEventListener("click", () => send({ type: "vote", choice: "no" }));
      if ($("closeVoteBtn")) $("closeVoteBtn").addEventListener("click", () => send({ type: "close_vote" }));
      return;
    }

    // 9. Town of Javis Day Nominations
    if (action.type === "javis_nominate" && game.nominations) {
      const nom = game.nominations;
      const aliveIds = game.players.filter((p) => p.alive).map((p) => p.id);
      const counts = nom.counts || {};
      const mayorBtn = action.can_reveal_mayor
        ? `<button id="revealMayorBtn" class="btn-primary btn-full">👑 Reveal Yourself as Mayor</button>`
        : "";

      const rows = aliveIds
        .map((id) => {
          const p = playersById[id];
          const c = counts[id] || 0;
          const isMine = action.my_choice === id;
          return `<button class="pick-btn ${isMine ? "selected" : ""}" data-jnom="${esc(id)}" ${!action.is_alive ? "disabled" : ""}>
            <span class="seat-num">Seat #${p.seat} • ${c}/${nom.needed} votes</span>
            <span class="seat-name">${esc(p.name)}</span>
          </button>`;
        })
        .join("");
      const skipCount = counts["skip"] || 0;
      const demoJNomBtn = isLeader && appState.room.demo_mode
        ? `<button id="demoBotNomBtn" class="btn-blue btn-sm btn-full">🤖 Demo: Let Bots Nominate Someone</button>`
        : "";

      container.innerHTML = `
        <div class="card stack">
          <div class="card-title">
            <span>Day ${game.day} Nominations</span>
            <span class="badge badge-gold">${nom.needed} votes for trial</span>
          </div>
          ${mayorBtn}
          <p class="muted small" style="margin:0;">Tap a player to nominate them for trial, or vote to skip to night.</p>
          <div class="pick-grid">${rows}</div>
          <button id="jnomSkipBtn" class="btn-full ${action.my_choice === "skip" ? "btn-blue" : "btn-ghost"}" ${!action.is_alive ? "disabled" : ""}>
            Skip to Night (${skipCount}/${nom.needed})
          </button>
          ${demoJNomBtn}
        </div>`;

      if ($("revealMayorBtn")) $("revealMayorBtn").addEventListener("click", () => send({ type: "reveal_mayor" }));
      if ($("demoBotNomBtn")) $("demoBotNomBtn").addEventListener("click", () => send({ type: "demo_bot_nominate" }));
      container.querySelectorAll("[data-jnom]").forEach((b) => {
        b.addEventListener("click", () => send({ type: "nominate", target_id: b.dataset.jnom }));
      });
      $("jnomSkipBtn").addEventListener("click", () => send({ type: "nominate", target_id: "skip" }));
      return;
    }

    // 10. Town of Javis Secret Trial
    if (action.type === "javis_trial" && game.trial) {
      const tr = game.trial;
      const mayorBtn = action.can_reveal_mayor
        ? `<button id="revealMayorBtn" class="btn-primary btn-full">👑 Reveal Yourself as Mayor</button>`
        : "";
      let body = "";
      if (action.is_accused) {
        body = `<div class="alert-banner alert-crimson">You are on trial! Defend yourself out loud while the town votes.</div>`;
      } else if (action.can_vote) {
        body = `
          <p class="muted small" style="margin:0;">Your verdict is secret until everyone votes.</p>
          <div class="row">
            <button id="verdictGuilty" class="btn-full ${action.my_verdict === "guilty" ? "btn-evil" : ""}">Guilty</button>
            <button id="verdictInnocent" class="btn-full ${action.my_verdict === "innocent" ? "btn-good" : ""}">Innocent</button>
          </div>
          <button id="verdictAbstain" class="btn-sm btn-full ${action.my_verdict === "abstain" ? "btn-blue" : "btn-ghost"}">Abstain</button>
        `;
      } else {
        body = `<div class="muted small">Only living players vote in trials.</div>`;
      }
      const forceClose = isLeader
        ? `<button id="closeTrialBtn" class="btn-ghost btn-sm btn-full">Leader: Close Trial Now</button>`
        : "";

      container.innerHTML = `
        <div class="card stack">
          <div class="card-title">
            <span>Trial: ${esc(tr.accused_label)}</span>
            <span class="badge badge-evil">${tr.voted_count}/${tr.eligible_count} voted</span>
          </div>
          ${mayorBtn}
          ${body}
          ${forceClose}
        </div>`;

      if ($("revealMayorBtn")) $("revealMayorBtn").addEventListener("click", () => send({ type: "reveal_mayor" }));
      if ($("verdictGuilty")) $("verdictGuilty").addEventListener("click", () => send({ type: "trial_vote", verdict: "guilty" }));
      if ($("verdictInnocent")) $("verdictInnocent").addEventListener("click", () => send({ type: "trial_vote", verdict: "innocent" }));
      if ($("verdictAbstain")) $("verdictAbstain").addEventListener("click", () => send({ type: "trial_vote", verdict: "abstain" }));
      if ($("closeTrialBtn")) $("closeTrialBtn").addEventListener("click", () => send({ type: "close_trial" }));
    }
  }

  function renderPickGrid(allowedIds, playersById, picks, isWitch) {
    return `<div class="pick-grid">${allowedIds
      .map((id) => {
        const p = playersById[id];
        if (!p) return "";
        const selIdx = selectedTargets.indexOf(id);
        const isSel = selIdx !== -1;
        let tag = "";
        if (isSel && picks === 2) {
          tag = isWitch
            ? selIdx === 0
              ? " [1: CONTROL]"
              : " [2: TARGET]"
            : ` [#${selIdx + 1}]`;
        }
        return `<button class="pick-btn ${isSel ? "selected" : ""} ${!p.alive ? "dead-seat" : ""}" data-pick="${esc(id)}">
          <span class="seat-num">Seat #${p.seat}${!p.alive ? " (Dead)" : ""}${tag}</span>
          <span class="seat-name">${esc(p.name)}</span>
        </button>`;
      })
      .join("")}</div>`;
  }

  function bindPickGrid(container, picks, isWitch, onChange, myId = null) {
    container.querySelectorAll("[data-pick]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.dataset.pick;
        const idx = selectedTargets.indexOf(id);
        if (idx !== -1) {
          selectedTargets.splice(idx, 1);
          if (isWitch && selectedTargets.length > 0 && selectedTargets[0] === myId) {
            selectedTargets = [];
          }
        } else if (picks === 1) {
          selectedTargets = [id];
        } else {
          if (isWitch && selectedTargets.length === 0 && id === myId) {
            showToast("First pick must be another player to control.");
            return;
          }
          if (selectedTargets.length < picks) {
            selectedTargets.push(id);
          } else {
            selectedTargets[picks - 1] = id;
          }
        }
        onChange();
      });
    });
  }

  // ---- Table Tab Renderer ----
  function renderTableTab(game, myId) {
    $("aliveCountBadge").textContent = `${game.alive_count} / ${game.players.length} alive`;

    $("tableSeatList").innerHTML = game.players
      .map((p) => {
        const badges = [];
        if (p.id === myId) badges.push(`<span class="badge badge-gold">You</span>`);
        if (p.revealed_mayor) badges.push(`<span class="badge badge-gold">👑 Mayor (${p.vote_weight}x)</span>`);
        if (!p.alive) {
          badges.push(`<span class="badge badge-dead">Dead</span>`);
          if (p.role) badges.push(`<span class="badge badge-purple">${esc(p.role)}</span>`);
          if (p.has_ghost_vote) badges.push(`<span class="badge badge-blue">👻 Ghost Vote</span>`);
        }
        if (game.block_id === p.id) badges.push(`<span class="badge badge-evil">On Block</span>`);
        return `
          <div class="seat-row ${!p.alive ? "dead" : ""} ${p.id === myId ? "highlight" : ""}">
            <strong>#${p.seat} ${esc(p.name)}</strong>
            <div class="row-wrap">${badges.join(" ")}</div>
          </div>`;
      })
      .join("");

    const logs = (game.public_log || []).slice().reverse();
    $("publicLogList").innerHTML = logs.length
      ? logs.map((l) => `<div class="log-item kind-${esc(l.kind)}">${mdBold(l.text)}</div>`).join("")
      : `<div class="muted small">No announcements yet.</div>`;
  }

  // ---- Journal Tab Renderer ----
  function renderJournalTab(priv) {
    const logs = (priv.private_log || []).slice().reverse();
    $("privateLogList").innerHTML = logs.length
      ? logs.map((l) => `<div class="log-item kind-${esc(l.kind)}">${mdBold(l.text)}</div>`).join("")
      : `<div class="muted small">Your private messages will appear here.</div>`;
  }

  // ---- Game Over Renderer ----
  function renderGameOver(game, isLeader) {
    $("winnerHeadline").textContent = `${game.winner} Wins!`;
    $("winnerReason").textContent = game.win_reason || "";
    $("playAgainBtn").classList.toggle("hidden", !isLeader);
    $("waitPlayAgain").classList.toggle("hidden", isLeader);

    $("revealSeatList").innerHTML = game.players
      .map((p) => {
        const teamCls =
          p.team === "Evil" || p.team === "Mafia"
            ? "badge-evil"
            : p.team === "Neutral"
            ? "badge-purple"
            : "badge-good";
        const extra = [];
        if (p.initial_role && p.initial_role !== p.role) extra.push(`started as ${p.initial_role}`);
        if (p.is_drunk && game.reveal?.drunk_shown_as) extra.push(`thought: ${game.reveal.drunk_shown_as}`);
        if (p.is_red_herring) extra.push("Red Herring");
        if (!p.alive) extra.push("Dead");
        return `
          <div class="seat-row ${!p.alive ? "dead" : ""}">
            <div>
              <strong>#${p.seat} ${esc(p.name)}</strong>
              ${extra.length ? `<div class="small muted">${esc(extra.join(" • "))}</div>` : ""}
            </div>
            <span class="badge ${teamCls}">${esc(p.role || "?")}</span>
          </div>`;
      })
      .join("");

    const extras = [];
    if (game.reveal?.bluffs?.length) {
      extras.push(`<div class="alert-banner alert-gold" style="margin:0;"><strong>Demon Bluffs:</strong> ${esc(game.reveal.bluffs.join(", "))}</div>`);
    }
    if (game.reveal?.lovebirds?.length) {
      extras.push(`<div class="alert-banner alert-crimson" style="margin:0;"><strong>Lovebirds:</strong> ${esc(game.reveal.lovebirds.join(" ♥ "))}</div>`);
    }
    if (game.reveal?.secondary_winners?.length) {
      extras.push(`<div class="alert-banner alert-green" style="margin:0;"><strong>Secondary Winners:</strong> ${esc(game.reveal.secondary_winners.join(", "))}</div>`);
    }
    $("revealExtras").innerHTML = extras.join("");

    const notes = game.reveal?.storyteller_notes || [];
    $("storytellerNotesCard").classList.toggle("hidden", notes.length === 0);
    $("storytellerNotesList").innerHTML = notes
      .map((n) => `<div class="log-item">${esc(n)}</div>`)
      .join("");
  }

  connect();
})();
