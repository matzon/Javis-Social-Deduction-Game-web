/* Autonomous Game Master — Public Town Square (TV / Host Screen) */
(() => {
  "use strict";

  let ws = null;
  let reconnectDelay = 800;
  let state = null;
  let lastQrUrl = "";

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

  function connect() {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    ws = new WebSocket(`${proto}//${location.host}/ws`);

    ws.onopen = () => {
      reconnectDelay = 800;
      $("tvConnDot").className = "dot online";
      $("tvConnText").textContent = "Live (Public)";
      ws.send(JSON.stringify({ type: "hello", role: "tv" }));
    };

    ws.onmessage = (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch { return; }
      if (msg.type === "state") {
        state = msg;
        render();
      }
    };

    ws.onclose = () => {
      $("tvConnDot").className = "dot offline";
      $("tvConnText").textContent = "Reconnecting...";
      setTimeout(() => {
        reconnectDelay = Math.min(reconnectDelay * 1.5, 5000);
        connect();
      }, reconnectDelay);
    };

    ws.onerror = () => {
      try { ws.close(); } catch {}
    };
  }

  function render() {
    if (!state) return;
    const { room, game } = state;

    $("tvRoomCode").textContent = room.room_code;
    $("tvLobbyCode").textContent = room.room_code;
    $("tvJoinUrl").textContent = room.join_url;
    if (room.join_url && room.join_url !== lastQrUrl) {
      lastQrUrl = room.join_url;
      const qrSrc = "/qr.png?u=" + encodeURIComponent(room.join_url);
      $("tvMainQr").src = qrSrc;
      $("tvCornerQr").src = qrSrc;
    }
    $("tvJoinHint").innerHTML = room.is_tunneled
      ? `Scan the QR code from <strong>any phone</strong> (works on eduroam, Wi-Fi, or cellular!).<br /><strong>Zero-Spoiler Screen:</strong> Secret roles are never shown here until Game Over.`
      : `Connect to the same Wi-Fi, scan the QR code (or type the address above), and enter your name.<br /><strong>Zero-Spoiler Screen:</strong> Secret roles are never shown here until Game Over.`;
    $("tvGameMode").textContent =
      room.game_type === "botc"
        ? "Blood on the Clocktower — Trouble Brewing (Autonomous GM)"
        : "Town of Javis — 25 Roles Mafia (Autonomous GM)";

    if (!game) {
      // LOBBY MODE
      $("tvPhaseTitle").textContent = "Lobby Open — Scan to Join!";
      $("tvPhaseSub").textContent =
        `${room.lobby_players.length} seated (need ${room.min_players}–${room.max_players} players)`;
      $("tvAliveBadge").textContent = `${room.lobby_players.length} / ${room.max_players} seated`;
      $("tvTableHeading").textContent = "Seating Circle (Clockwise)";

      $("tvLobbyCard").classList.remove("hidden");
      $("tvCornerQr").classList.add("hidden");
      $("tvSpotlightCard").classList.add("hidden");
      $("tvFeedCard").classList.add("hidden");
      $("tvRevealCard").classList.add("hidden");

      renderTableSvg(
        room.lobby_players.map((p) => ({
          id: p.id,
          seat: p.seat,
          name: p.name,
          alive: true,
          sublabel: p.is_leader ? "Leader" : p.connected ? "Ready" : "Offline",
        })),
        { centerTop: `${room.lobby_players.length}`, centerBottom: "players" }
      );
      return;
    }

    // IN-GAME OR GAME OVER
    $("tvLobbyCard").classList.add("hidden");
    $("tvCornerQr").classList.remove("hidden");
    $("tvFeedCard").classList.remove("hidden");
    $("tvAliveBadge").textContent = `${game.alive_count} / ${game.players.length} alive`;

    const headlines = {
      night_actions: [`Night ${game.night} — Check Your Phones`, "Submit your night choice (or tap Confirm Ready)"],
      night_ravenkeeper: [`Night ${game.night} — Finalizing...`, "A night event is resolving..."],
      night_results: [`Night ${game.night} — Read Your Report`, "Tap Ready for Day once you've read your phone"],
      day_discussion: [`Day ${game.day} — Town Square`, `Discuss & nominate! Needs ${game.votes_needed} votes for the block`],
      day_vote: [`Vote on ${game.vote?.nominee_label || ""}`, `Raise or lower your hand on your phone!`],
      day_nominations: [`Day ${game.day} — Nominations`, `Needs ${game.nominations?.needed || "?"} votes to put someone on trial`],
      day_trial: [`Trial: ${game.trial?.accused_label || ""}`, "Hear the defense, then cast your secret verdict!"],
      game_over: [`${game.winner} Wins!`, game.win_reason || "Full role reveal below"],
    };
    const [hTitle, hSub] = headlines[game.phase] || [game.phase, ""];
    $("tvPhaseTitle").textContent = hTitle;
    $("tvPhaseSub").textContent = hSub;
    $("tvTableHeading").textContent = game.phase === "game_over" ? "Final Grimoire Reveal" : "Town Square";

    // Render SVG circle
    const yesSet = new Set(game.vote?.yes_ids || []);
    const tablePlayers = game.players.map((p) => {
      let sub = "";
      let badge = "";
      let highlight = null;

      if (game.phase === "game_over") {
        sub = p.role || "";
        highlight = p.team === "Evil" || p.team === "Mafia" ? "evil" : p.team === "Neutral" ? "neutral" : "good";
      } else {
        if (!p.alive) {
          sub = p.role ? p.role : p.has_ghost_vote ? "Dead • 👻 Vote" : "Dead";
        } else if (p.revealed_mayor) {
          sub = `👑 Mayor (${p.vote_weight}x)`;
        }
        if (game.vote?.nominee_id === p.id || game.trial?.accused_id === p.id) {
          highlight = "accused";
        } else if (game.block_id === p.id) {
          highlight = "block";
        }
        if (yesSet.has(p.id)) {
          badge = "✋";
        }
      }
      return {
        id: p.id,
        seat: p.seat,
        name: p.name,
        alive: p.alive,
        sublabel: sub,
        badge,
        highlight,
      };
    });

    const centerTop =
      game.phase === "game_over"
        ? `${game.winner}`
        : game.phase.startsWith("night")
        ? `Night ${game.night}`
        : `Day ${game.day}`;
    const centerBottom =
      game.phase === "game_over"
        ? "WINS!"
        : `${game.alive_count} alive`;

    renderTableSvg(tablePlayers, { centerTop, centerBottom });

    // Spotlight Card (Vote / Trial / Block / Progress)
    const spot = $("tvSpotlightCard");
    if (game.phase === "day_vote" && game.vote) {
      const v = game.vote;
      const namesById = Object.fromEntries(game.players.map((p) => [p.id, p.name]));
      const hands = v.yes_ids.map((id) => namesById[id] || id).join(", ") || "None yet";
      spot.classList.remove("hidden");
      spot.innerHTML = `
        <div class="card-title">
          <span>Active Vote: ${esc(v.nominee_label)}</span>
          <span class="badge badge-evil">${v.yes_count} / ${v.needed} needed</span>
        </div>
        <div class="alert-banner alert-gold" style="margin:6px 0;">
          <strong>Hands Raised (${v.yes_count}):</strong> ${esc(hands)}
        </div>
        <div class="small muted">${v.responded_count} / ${v.eligible_count} eligible voters have responded.</div>
      `;
    } else if (game.phase === "day_trial" && game.trial) {
      const tr = game.trial;
      spot.classList.remove("hidden");
      spot.innerHTML = `
        <div class="card-title">
          <span>On Trial: ${esc(tr.accused_label)}</span>
          <span class="badge badge-evil">${tr.voted_count} / ${tr.eligible_count} voted</span>
        </div>
        <div class="muted">Secret votes are being cast on phones...</div>
      `;
    } else if (game.block_label) {
      spot.classList.remove("hidden");
      spot.innerHTML = `
        <div class="card-title">
          <span>On the Execution Block</span>
          <span class="badge badge-evil">${game.block_votes} votes</span>
        </div>
        <div style="font-size:1.25rem; font-weight:800; color:var(--crimson);">${esc(game.block_label)}</div>
        <div class="small muted" style="margin-top:4px;">Needs ${game.block_votes + 1} votes to replace.</div>
      `;
    } else if (game.progress) {
      const pct = game.progress.total > 0 ? Math.min(100, Math.round((game.progress.done / game.progress.total) * 100)) : 0;
      spot.classList.remove("hidden");
      spot.innerHTML = `
        <div class="card-title">
          <span>${esc(game.progress.label)}</span>
          <span class="badge badge-gold">${game.progress.done} / ${game.progress.total}</span>
        </div>
        <div class="progress-bar" style="height:12px;"><div class="progress-fill" style="width:${pct}%"></div></div>
      `;
    } else {
      spot.classList.add("hidden");
    }

    // Announcements Feed
    const logs = (game.public_log || []).slice().reverse();
    $("tvFeedList").innerHTML = logs.length
      ? logs.map((l) => `<div class="log-item kind-${esc(l.kind)}">${mdBold(l.text)}</div>`).join("")
      : `<div class="muted">Game started!</div>`;

    // Game Over Details
    const revCard = $("tvRevealCard");
    if (game.phase === "game_over" && game.reveal) {
      revCard.classList.remove("hidden");
      const parts = [];
      if (game.reveal.bluffs?.length) {
        parts.push(`<div class="alert-banner alert-gold" style="margin:0;"><strong>Demon Bluffs:</strong> ${esc(game.reveal.bluffs.join(", "))}</div>`);
      }
      if (game.reveal.drunk_shown_as) {
        parts.push(`<div class="alert-banner alert-blue" style="margin:0;"><strong>The Drunk</strong> thought they were the <strong>${esc(game.reveal.drunk_shown_as)}</strong></div>`);
      }
      if (game.reveal.red_herring_label) {
        parts.push(`<div class="alert-banner alert-blue" style="margin:0;"><strong>Fortune Teller Red Herring:</strong> ${esc(game.reveal.red_herring_label)}</div>`);
      }
      if (game.reveal.lovebirds?.length) {
        parts.push(`<div class="alert-banner alert-crimson" style="margin:0;"><strong>Lovebirds:</strong> ${esc(game.reveal.lovebirds.join(" ♥ "))}</div>`);
      }
      if (game.reveal.secondary_winners?.length) {
        parts.push(`<div class="alert-banner alert-green" style="margin:0;"><strong>Secondary Winners:</strong> ${esc(game.reveal.secondary_winners.join(", "))}</div>`);
      }
      if (game.reveal.storyteller_notes?.length) {
        parts.push(
          `<div class="log-list" style="max-height:220px;">${game.reveal.storyteller_notes
            .map((n) => `<div class="log-item">${esc(n)}</div>`)
            .join("")}</div>`
        );
      }
      $("tvRevealDetails").innerHTML = parts.join("") || `<div class="muted small">Complete!</div>`;
    } else {
      revCard.classList.add("hidden");
    }
  }

  function renderTableSvg(players, { centerTop, centerBottom }) {
    const W = 720, H = 560, CX = W / 2, CY = H / 2;
    const RX = 265, RY = 205;
    const n = Math.max(players.length, 1);

    const nodes = players
      .map((p, i) => {
        // Seat 1 at top (-90 deg), going clockwise
        const angle = -Math.PI / 2 + (2 * Math.PI * i) / n;
        const x = CX + RX * Math.cos(angle);
        const y = CY + RY * Math.sin(angle);

        let fill = p.alive ? "#1f2a40" : "#1a1d24";
        let stroke = p.alive ? "#58709e" : "#475569";
        let sw = 2.5;

        if (p.highlight === "accused") { fill = "#4c1d24"; stroke = "#f87171"; sw = 4; }
        else if (p.highlight === "block") { fill = "#3d2614"; stroke = "#e5b85b"; sw = 3.5; }
        else if (p.highlight === "evil") { fill = "#4b181d"; stroke = "#e05252"; sw = 3; }
        else if (p.highlight === "good") { fill = "#163326"; stroke = "#3fb950"; sw = 3; }
        else if (p.highlight === "neutral") { fill = "#2e1f47"; stroke = "#b388ff"; sw = 3; }

        const nameTrunc = p.name.length > 11 ? p.name.slice(0, 10) + "…" : p.name;
        const subTrunc = (p.sublabel || "").length > 15 ? p.sublabel.slice(0, 14) + "…" : (p.sublabel || "");

        return `
          <g transform="translate(${x.toFixed(1)}, ${y.toFixed(1)})" opacity="${p.alive || p.highlight ? 1 : 0.62}">
            <circle r="44" fill="${fill}" stroke="${stroke}" stroke-width="${sw}" />
            <text y="-16" text-anchor="middle" fill="#94a3b8" font-size="11" font-weight="700">#${p.seat}</text>
            <text y="2" text-anchor="middle" fill="#f8fafc" font-size="14" font-weight="800">${esc(nameTrunc)}</text>
            <text y="19" text-anchor="middle" fill="#e5b85b" font-size="11" font-weight="600">${esc(subTrunc)}</text>
            ${p.badge ? `<circle cx="32" cy="-30" r="16" fill="#d4a03f" /><text x="32" y="-25" text-anchor="middle" font-size="16">${p.badge}</text>` : ""}
          </g>`;
      })
      .join("");

    const emptyHint =
      players.length === 0
        ? `<text x="${CX}" y="${CY + 52}" text-anchor="middle" fill="#94a3b8" font-size="15">Scan the QR code to join</text>`
        : "";

    $("tvTableWrap").innerHTML = `
      <svg class="table-svg" viewBox="0 0 ${W} ${H}" xmlns="http://www.w3.org/2000/svg">
        <ellipse cx="${CX}" cy="${CY}" rx="175" ry="125" fill="#182030" stroke="#2c3852" stroke-width="3" />
        <ellipse cx="${CX}" cy="${CY}" rx="163" ry="113" fill="none" stroke="rgba(229,184,91,0.18)" stroke-width="1.5" stroke-dasharray="6 6" />
        <text x="${CX}" y="${CY - 8}" text-anchor="middle" fill="#e5b85b" font-size="30" font-weight="900">${esc(centerTop)}</text>
        <text x="${CX}" y="${CY + 22}" text-anchor="middle" fill="#94a3b8" font-size="16" font-weight="700">${esc(centerBottom)}</text>
        ${emptyHint}
        ${nodes}
      </svg>`;
  }

  connect();
})();
