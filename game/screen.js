// Drawing, sound, menus and controls for the Play Ball game (rules: engine.js).
(function () {
  "use strict";
  const { Game, HOOPS, L, W, ARC, APEX } = window.PlayBall;
  const TEAMS = JSON.parse(document.getElementById("teams").textContent);
  const $ = (id) => document.getElementById(id);
  const screen = $("screen"), out = screen.getContext("2d"), panel = $("panel");
  // Everything is painted at 480x270 and doubled, for chunky pixels.
  const VW = 480, VH = 270;
  const low = document.createElement("canvas"); low.width = VW; low.height = VH;
  const c = low.getContext("2d");

  let game = null, running = false, muted = false, cam = 0, message = null, breakTimer = 0, colors = [];
  let setup = { us: TEAMS[0].id, them: TEAMS[1].id, level: "pro", len: "120" };
  const esc = (s) => String(s).replace(/[&<>"]/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[m]));
  const lastName = (n) => n.split(" ").slice(1).join(" ") || n;

  // ---- court ------------------------------------------------------------
  const MID = 370, BGW = 740, TOP = 118, DEEP = 2.75, FT = 6.2;
  const grow = (y) => 0.92 + 0.16 * y / W; // nearer the viewer is bigger
  const X = (x, y) => MID + (x - L / 2) * FT * grow(y);
  const Y = (y, z) => TOP + y * DEEP - (z || 0) * FT * grow(y);

  function paintBackground(home) {
    const bg = document.createElement("canvas"); bg.width = BGW; bg.height = VH;
    const g = bg.getContext("2d");
    let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    g.fillStyle = "#10132a"; g.fillRect(0, 0, BGW, VH);
    // crowd
    const shirts = [home, home, "#e9e4d0", "#8d99ae", "#5c677d", "#c44536", "#2a6f97", "#d9a441"];
    const skin = ["#8d5a3b", "#c68a5f", "#e0ac85", "#5e3b28"];
    for (let row = 0; row < 8; row++) for (let x = -4 + (row % 2) * 4; x < BGW; x += 8) {
      if (rnd() < 0.07) continue;
      const y = 14 + row * 11;
      g.fillStyle = shirts[Math.floor(rnd() * shirts.length)]; g.fillRect(x, y + 4, 6, 7);
      g.fillStyle = skin[Math.floor(rnd() * skin.length)]; g.fillRect(x + 1, y, 4, 4);
      g.fillStyle = "#1c1410"; g.fillRect(x + 1, y, 4, 1);
    }
    g.fillStyle = "#1d2447"; g.fillRect(0, 100, BGW, 12);
    g.fillStyle = home; g.fillRect(0, 100, BGW, 2);
    g.fillStyle = "#ffc400"; g.font = "bold 9px monospace";
    for (let x = 30; x < BGW; x += 118) g.fillText("PLAY BALL!", x, 110);
    // floor
    g.fillStyle = "#8a4f24"; g.fillRect(0, 112, BGW, VH);
    quad(g, "#d9964f", 0, 0, L, W);
    for (let y = 0; y < W; y += 2.5) for (let x = (y % 5) ? 0 : 4; x < L; x += 8) {
      if (rnd() < 0.5) quad(g, rnd() < 0.5 ? "#d08c46" : "#e0a05b", x, y, Math.min(x + 8, L), y + 2.5);
    }
    for (const h of [0, 1]) quad(g, home, h ? L - 19 : 0, 17, h ? L : 19, 33, 0.75);
    g.strokeStyle = "#fff8e7"; g.lineWidth = 1.5;
    line(g, [[0, 0], [L, 0], [L, W], [0, W], [0, 0]]);
    line(g, [[L / 2, 0], [L / 2, W]]);
    arc(g, L / 2, 25, 6, 0, 2 * Math.PI);
    HOOPS.forEach((h, i) => {
      const s = i ? -1 : 1, e = i ? L : 0, corner = Math.asin(22 / ARC);
      line(g, [[e, 17], [e + s * 19, 17], [e + s * 19, 33], [e, 33]]);
      arc(g, e + s * 19, 25, 6, 0, 2 * Math.PI);
      const bend = h.x + s * ARC * Math.cos(corner);
      line(g, [[e, 3], [bend, 3]]); line(g, [[e, 47], [bend, 47]]);
      if (i) arc(g, h.x, h.y, ARC, Math.PI - corner, Math.PI + corner); else arc(g, h.x, h.y, ARC, -corner, corner);
    });
    return bg;
  }
  function quad(g, color, x1, y1, x2, y2, alpha) {
    g.globalAlpha = alpha || 1; g.fillStyle = color; g.beginPath();
    g.moveTo(X(x1, y1), Y(y1)); g.lineTo(X(x2, y1), Y(y1)); g.lineTo(X(x2, y2), Y(y2)); g.lineTo(X(x1, y2), Y(y2));
    g.fill(); g.globalAlpha = 1;
  }
  function line(g, pts) {
    g.beginPath(); pts.forEach(([x, y], i) => g[i ? "lineTo" : "moveTo"](X(x, y), Y(y))); g.stroke();
  }
  function arc(g, x, y, r, a, b) {
    const pts = []; for (let i = 0; i <= 40; i++) { const t = a + (b - a) * i / 40; pts.push([x + Math.cos(t) * r, y + Math.sin(t) * r]); }
    line(g, pts);
  }

  // ---- players, hoops, ball -----------------------------------------------
  const R = (color, x, y, w, h) => { c.fillStyle = color; c.fillRect(Math.round(x), Math.round(y), Math.round(w), Math.round(h)); };
  const SKIN = "#a86f48", HAIR = "#23150e";

  function drawPlayer(p) {
    const x = X(p.x, p.y) - cam, g = Y(p.y), y = Y(p.y, p.z), f = p.face, [shirt, trim] = colors[p.team];
    c.globalAlpha = 0.3; R("#000", x - 7, g - 2, 14, 4); c.globalAlpha = 1;
    if (p === game.controlled) {
      c.strokeStyle = "#ffc400"; c.lineWidth = 2; c.beginPath(); c.ellipse(x, g, 10, 4, 0, 0, 7); c.stroke();
    }
    const tall = p.idx, moving = Math.hypot(p.vx, p.vy) > 2, air = p.z > 0.2 || p.drive;
    const swing = moving && !air ? Math.sin(game.time * 17 + p.idx * 2) : 0;
    const hip = y - 14 - tall * 0.6, neck = hip - 13 - tall * 0.6;
    // legs, socks and shoes
    for (const s of [-1, 1]) {
      const step = air ? s * 2 : swing * s * 4, lift = air ? (s > 0 ? 3 : 0) : Math.max(0, swing * s) * 3;
      R(SKIN, x + s * 2 - 1.5 + step * 0.5, hip + 3, 3, 7);
      R("#f7f3e8", x + s * 2 - 1.5 + step, y - 6 - lift, 3, 4);
      R(trim, x + s * 2 - 2 + step + (f > 0 ? 0 : -1), y - 2 - lift, 5, 2);
    }
    R(shirt, x - 5, hip - 1, 10, 6); R(trim, x - 5, hip + 4, 10, 1); // short shorts, of course
    const up = p.shooting || p.drive || (air && game.ball.holder !== p);
    const has = game.ball.holder === p, guard = !has && p.team !== game.offense && !air;
    const arm = (s) => {
      if (up) { R(SKIN, x + s * 5 - 1 + f, neck - 9, 3, 11); }
      else if (has && s === f) R(SKIN, x + s * 4, neck + 4, 6, 3);
      else if (guard) R(SKIN, x + (s > 0 ? 5 : -10), neck + 3, 5, 3);
      else R(SKIN, x + s * 6 - 1.5 + swing * s, neck + 3, 3, 9);
    };
    arm(-f);
    R(shirt, x - 5, neck, 10, 13 + tall * 0.6); R(trim, x - 5, neck, 1, 13); R(trim, x + 4, neck, 1, 13);
    R(trim, x - 1 + f, neck + 4, 3, 5);
    arm(f);
    R(SKIN, x - 3, neck - 7, 7, 7); R(HAIR, x - 3, neck - 9, 7, 3); R(HAIR, x + (f > 0 ? -4 : 3), neck - 8, 2, 5);
    R("#111", x + f * 2, neck - 5, 1, 2);
    if (p.stun > 0) { R("#fff", x - 6, neck - 13, 2, 2); R("#fff", x + 5, neck - 14, 2, 2); }
  }

  function drawHoop(i) {
    const h = HOOPS[i], s = i ? 1 : -1, bx = h.x + s * 1.3;
    R("#444c6e", X(h.x + s * 6, 25) - cam - 2, Y(25, 11), 4, 11 * FT);
    R("#444c6e", Math.min(X(bx, 25), X(h.x + s * 6, 25)) - cam, Y(25, 11.2), 32, 3);
    c.fillStyle = "#f3f6ff"; c.strokeStyle = "#b3261e"; c.lineWidth = 1; c.beginPath();
    c.moveTo(X(bx, 21) - cam, Y(21, 13.3)); c.lineTo(X(bx, 29) - cam + s * 2, Y(29, 13.3));
    c.lineTo(X(bx, 29) - cam + s * 2, Y(29, 9.6)); c.lineTo(X(bx, 21) - cam, Y(21, 9.6)); c.closePath();
    c.globalAlpha = 0.85; c.fill(); c.globalAlpha = 1; c.stroke();
    const x = X(h.x, 25) - cam, y = Y(25, 10);
    c.strokeStyle = "#ffffffcc"; c.beginPath();
    for (let k = -2; k <= 2; k++) { c.moveTo(x + k * 3, y); c.lineTo(x + k * 1.7, y + 10); }
    c.moveTo(x - 5, y + 5); c.lineTo(x + 5, y + 5); c.stroke();
    R("#ff5a1f", x - 7, y - 1, 14, 2);
  }

  function drawBall() {
    const b = game.ball, x = X(b.x, b.y) - cam, y = Y(b.y, b.z);
    c.globalAlpha = 0.3; R("#000", x - 3, Y(b.y) - 1, 6, 2); c.globalAlpha = 1;
    c.fillStyle = "#e8701a"; c.beginPath(); c.arc(x, y, 3.6, 0, 7); c.fill();
    R("#5c2a08", x - 3, y, 6, 1); R("#ffb06b", x - 2, y - 2, 1, 1);
  }

  function label(text, x, y, size, color, align) {
    out.font = `bold ${size}px "Courier New", monospace`; out.textAlign = align || "center";
    out.lineWidth = Math.max(3, size / 6); out.strokeStyle = "#000"; out.lineJoin = "round";
    out.strokeText(text, x, y); out.fillStyle = color; out.fillText(text, x, y);
  }

  let background = null;
  function draw() {
    const b = game.ball, lead = b.holder ? game.dir(b.holder.team) * 28 : 0;
    const want = Math.max(0, Math.min(BGW - VW, X(b.x, 25) + lead - VW / 2));
    cam += (want - cam) * 0.07;
    c.drawImage(background, -Math.round(cam), 0);
    const things = game.players.map((p) => [p.y, () => drawPlayer(p)]);
    things.push([25.2, () => drawHoop(0)], [25.2, () => drawHoop(1)]);
    things.push([b.holder ? b.holder.y + 0.1 : b.y, drawBall]);
    things.sort((a, d) => a[0] - d[0]).forEach((t) => t[1]());

    out.imageSmoothingEnabled = false; out.drawImage(low, 0, 0, 960, 540);
    const me = game.controlled;
    if (me) {
      const x = Math.max(70, Math.min(890, (X(me.x, me.y) - cam) * 2)), y = Y(me.y, me.z) * 2 - 82 - me.idx * 2;
      label(lastName(me.name), x, y, 16, "#ffc400");
      out.fillStyle = "#000"; out.fillRect(x - 26, y + 5, 52, 6);
      out.fillStyle = me.stamina > 0.3 ? "#4cd137" : "#ff6b5e"; out.fillRect(x - 25, y + 6, 50 * me.stamina, 4);
      if (me.shooting) { // shot meter: let go in the green
        const w = 90, full = APEX * 2, at = (t) => x - w / 2 + w * Math.min(1, t / full);
        out.fillStyle = "#000"; out.fillRect(x - w / 2 - 3, y - 36, w + 6, 16);
        out.fillStyle = "#5a6070"; out.fillRect(x - w / 2, y - 33, w, 10);
        out.fillStyle = "#4cd137"; out.fillRect(at(APEX - 0.07), y - 33, at(APEX + 0.07) - at(APEX - 0.07), 10);
        out.fillStyle = "#fff"; out.fillRect(at(me.air || 0) - 2, y - 36, 4, 16);
      }
    }
    if (message && message.left > 0) label(message.text, 480, 66, message.size, message.color);
    if (game.phase === "play" && game.shotClock < 6 && b.holder) label(Math.ceil(game.shotClock), 480, 110, 34, "#ff6b5e");
  }

  const ORD = ["", "1ST", "2ND", "3RD", "4TH"];
  const period = (q) => ORD[q] || (q === 5 ? "OT" : `${q - 4}OT`);
  function hud() {
    const t = game.clock, set = (id, v) => { if ($(id).textContent !== String(v)) $(id).textContent = v; };
    set("s0", game.score[0]); set("s1", game.score[1]);
    set("clock", t < 10 ? t.toFixed(1) : `${Math.floor(Math.ceil(t) / 60)}:${String(Math.ceil(t) % 60).padStart(2, "0")}`);
    set("info", `${period(game.quarter)} · SHOT ${Math.max(0, Math.ceil(game.shotClock))}`);
  }

  // ---- sound ------------------------------------------------------------
  let audio = null, noise = null;
  function tone(freq, len, type, vol, to) {
    if (muted || !audio) return;
    const o = audio.createOscillator(), g = audio.createGain(), t = audio.currentTime;
    o.type = type; o.frequency.setValueAtTime(freq, t); if (to) o.frequency.exponentialRampToValueAtTime(to, t + len);
    g.gain.setValueAtTime(vol, t); g.gain.exponentialRampToValueAtTime(0.0001, t + len);
    o.connect(g).connect(audio.destination); o.start(t); o.stop(t + len);
  }
  function hiss(len, vol, freq) {
    if (muted || !audio) return;
    if (!noise) {
      noise = audio.createBuffer(1, audio.sampleRate * 2, audio.sampleRate);
      const d = noise.getChannelData(0); for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
    }
    const s = audio.createBufferSource(), f = audio.createBiquadFilter(), g = audio.createGain(), t = audio.currentTime;
    s.buffer = noise; f.type = "bandpass"; f.frequency.value = freq;
    g.gain.setValueAtTime(vol, t); g.gain.exponentialRampToValueAtTime(0.0001, t + len);
    s.connect(f).connect(g).connect(audio.destination); s.start(t); s.stop(t + len);
  }

  function say(text, color, size, secs) { message = { text, color: color || "#fff", size: size || 34, left: secs || 1.3 }; }
  function react(e) {
    const mine = e.player && e.player.team === 0, who = e.player && lastName(e.player.name).toUpperCase();
    if (e.type === "score") {
      const what = e.how === "dunk" ? `${who} SLAMS IT!` : e.points === 3 ? `${who} FOR THREE!` : `${who} SCORES`;
      say(what, mine ? "#ffc400" : "#ff9d8a", e.how === "dunk" || e.points === 3 ? 42 : 34);
      hiss(0.25, 0.25, 3500); hiss(mine ? 1.6 : 0.7, mine ? 0.3 : 0.12, 900);
    } else if (e.type === "steal") { say(`STOLEN BY ${who}!`, mine ? "#ffc400" : "#ff9d8a", 32, 1); tone(500, 0.12, "square", 0.06, 900); }
    else if (e.type === "block") { say(`BLOCKED BY ${who}!`, mine ? "#ffc400" : "#ff9d8a", 34, 1); tone(140, 0.15, "square", 0.12, 60); }
    else if (e.type === "violation") { say("SHOT CLOCK!", "#ff6b5e"); tone(220, 0.5, "sawtooth", 0.1); }
    else if (e.type === "out") { say("OUT OF BOUNDS", "#fff", 30, 1); tone(2100, 0.25, "square", 0.05); }
    else if (e.type === "rim") tone(320, 0.12, "triangle", 0.2, 180);
    else if (e.type === "bounce") tone(110, 0.07, "sine", 0.25, 60);
    else if (e.type === "pass") tone(240, 0.05, "triangle", 0.08);
    else if (e.type === "buzzer") tone(150, 1, "sawtooth", 0.14);
    else if (e.type === "quarter") { say(`${period(e.quarter)}${e.quarter > 4 ? "" : " QUARTER"}`, "#fff", 40); tone(2100, 0.3, "square", 0.05); }
  }

  // ---- controls -----------------------------------------------------------
  const KEYS = {
    ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down",
    KeyA: "left", KeyD: "right", KeyW: "up", KeyS: "down",
    Space: "shoot", KeyX: "pass", KeyJ: "pass", KeyC: "steal", KeyK: "steal", ShiftLeft: "turbo", ShiftRight: "turbo",
  };
  const down = new Set(), hits = new Set(); let stick = { x: 0, y: 0 };
  const press = (a) => { if (!down.has(a)) hits.add(a); down.add(a); };
  const letGo = () => { down.clear(); stick = { x: 0, y: 0 }; };
  window.addEventListener("keydown", (e) => {
    if (!game || e.target.tagName === "SELECT") return;
    if (e.code === "KeyP" || e.code === "Escape") { if (!e.repeat) pause(); e.preventDefault(); return; }
    if (e.code === "KeyM") { if (!e.repeat) mute(); return; }
    const a = KEYS[e.code]; if (!a || !running || e.metaKey || e.ctrlKey) return;
    e.preventDefault(); if (!e.repeat) press(a);
  });
  window.addEventListener("keyup", (e) => { const a = KEYS[e.code]; if (a) down.delete(a); });
  window.addEventListener("blur", () => { letGo(); if (running) pause(); });
  document.addEventListener("visibilitychange", () => { if (document.hidden && running) pause(); });
  document.querySelectorAll("#acts button").forEach((el) => {
    el.addEventListener("pointerdown", (e) => { e.preventDefault(); press(el.dataset.act); });
    for (const t of ["pointerup", "pointercancel", "pointerleave"]) el.addEventListener(t, () => down.delete(el.dataset.act));
  });
  const pad = $("pad"), knob = $("knob");
  function drag(e) {
    const r = pad.getBoundingClientRect(); let x = (e.clientX - r.left) / r.width * 2 - 1, y = (e.clientY - r.top) / r.height * 2 - 1;
    const m = Math.max(1, Math.hypot(x, y)); x /= m; y /= m;
    stick = Math.hypot(x, y) < 0.2 ? { x: 0, y: 0 } : { x, y };
    knob.style.transform = `translate(${x * 38}px, ${y * 38}px)`;
  }
  pad.addEventListener("pointerdown", (e) => { pad.setPointerCapture(e.pointerId); drag(e); });
  pad.addEventListener("pointermove", (e) => { if (pad.hasPointerCapture(e.pointerId)) drag(e); });
  for (const t of ["pointerup", "pointercancel"]) pad.addEventListener(t, () => { stick = { x: 0, y: 0 }; knob.style.transform = ""; });

  function readInput() {
    const is = (a) => down.has(a) ? 1 : 0;
    return {
      dx: is("right") - is("left") || stick.x, dy: is("down") - is("up") || stick.y,
      turbo: down.has("turbo"), shoot: down.has("shoot"),
      shootHit: hits.has("shoot"), pass: hits.has("pass"), steal: hits.has("steal"),
    };
  }

  // ---- menus ----------------------------------------------------------------
  const KEY_HELP = `<ul class="keys">
    <li><b>ARROWS / WASD</b> move &nbsp; <b>SHIFT</b> turbo</li>
    <li><b>SPACE</b> hold to jump, let go at the top to shoot; near the hoop it lays the ball up (dunks with turbo). On defense: jump</li>
    <li><b>X</b> pass towards the arrow you hold; on defense, switch player</li>
    <li><b>C</b> steal &nbsp; <b>P</b> pause &nbsp; <b>M</b> sound</li></ul>`;
  function show(html) { panel.innerHTML = `<div class="box">${html}</div>`; panel.hidden = false; running = false; letGo(); }
  function menu() {
    const groups = [...new Set(TEAMS.map((t) => t.group))];
    const list = (sel) => groups.map((g) => `<optgroup label="${esc(g)}">` + TEAMS.filter((t) => t.group === g)
      .map((t) => `<option value="${esc(t.id)}"${t.id === sel ? " selected" : ""}>${esc(t.name)}</option>`).join("") + "</optgroup>").join("");
    const opts = (o, sel) => Object.entries(o).map(([v, n]) => `<option value="${v}"${v === sel ? " selected" : ""}>${n}</option>`).join("");
    show(`<h1>PLAY BALL!</h1><div>Five on five. No fouls. Short shorts.</div>
      <div class="pick"><label>You<select id="us">${list(setup.us)}</select></label>
      <label>Computer<select id="them">${list(setup.them)}</select></label>
      <label>Difficulty<select id="level">${opts({ rookie: "Rookie", pro: "Pro", legend: "Legend" }, setup.level)}</select></label>
      <label>Quarters<select id="len">${opts({ 60: "1 minute", 120: "2 minutes", 180: "3 minutes" }, setup.len)}</select></label></div>
      <button class="go" id="start">TIP OFF</button>${KEY_HELP}`);
    $("start").onclick = start;
  }
  function start() {
    if ($("us")) for (const k of Object.keys(setup)) setup[k] = $(k).value;
    const us = TEAMS.find((t) => t.id === setup.us), them = TEAMS.find((t) => t.id === setup.them);
    try { audio = audio || new (window.AudioContext || window.webkitAudioContext)(); audio.resume(); } catch (e) { audio = null; }
    // You wear your colours, the computer wears white, so the sides never clash.
    colors = [[us.color, us.trim], ["#f4f1ea", them.color === "#ffffff" ? them.trim : them.color]];
    [us, them].forEach((t, i) => { $("n" + i).textContent = t.abbr; });
    $("c0").style.background = us.color; $("c1").style.background = `linear-gradient(#f4f1ea 50%, ${colors[1][1]} 50%)`;
    background = paintBackground(us.color);
    game = new Game([us, them], { level: setup.level, quarterLength: Number(setup.len) });
    cam = (BGW - VW) / 2; play();
  }
  function play() { panel.hidden = true; running = true; last = 0; hits.clear(); letGo(); screen.focus({ preventScroll: true }); }
  function pause() {
    if (!game || game.phase === "over") return;
    if (running) {
      show(`<h2>PAUSED</h2><button class="go" id="resume">RESUME</button> <button class="go" id="quit">NEW GAME</button>${KEY_HELP}`);
      $("resume").onclick = play; $("quit").onclick = menu; $("resume").focus();
    } else if ($("resume")) play();
  }
  function mute() { muted = !muted; $("mute").textContent = `Sound: ${muted ? "off" : "on"} (M)`; }
  $("pause").onclick = pause;
  $("mute").onclick = () => { mute(); if (running) screen.focus({ preventScroll: true }); };

  function final() {
    const won = game.score[0] > game.score[1];
    const box = (t) => `<div class="scroll"><table><tr><th>${esc($("n" + t).textContent)}</th><th>PTS</th><th>REB</th><th>AST</th><th>STL</th><th>BLK</th><th>FG</th><th>3P</th></tr>`
      + game.side(t).map(({ name, stats: s }) => `<tr><td>${esc(name)}</td><td>${s.pts}</td><td>${s.reb}</td><td>${s.ast}</td><td>${s.stl}</td><td>${s.blk}</td><td>${s.fgm}/${s.fga}</td><td>${s.tpm}/${s.tpa}</td></tr>`).join("") + "</table></div>";
    show(`<h1>${won ? "YOU WIN!" : "YOU LOSE"}</h1><h2>${game.score[0]} - ${game.score[1]}</h2>${box(0)}${box(1)}
      <button class="go" id="again">REMATCH</button> <button class="go" id="quit">NEW GAME</button>`);
    $("again").onclick = start; $("quit").onclick = menu;
  }

  // ---- main loop ------------------------------------------------------------
  const STEP = 1 / 60; let last = 0, owed = 0;
  function frame(now) {
    requestAnimationFrame(frame);
    if (!running) return;
    const dt = last ? Math.min(0.1, (now - last) / 1000) : 0; last = now; owed += dt;
    while (owed >= STEP) {
      owed -= STEP;
      game.step(STEP, readInput()); hits.clear();
      if (message) message.left -= STEP;
      for (const e of game.events) react(e);
      game.events = [];
      if (game.phase === "break") {
        breakTimer += STEP;
        if (breakTimer < 0.05) say(game.quarter === 2 ? "HALF-TIME" : game.quarter >= 4 ? "OVERTIME!" : `END OF ${period(game.quarter)}`, "#fff", 40, 2.4);
        if (breakTimer > 2.4) { breakTimer = 0; game.nextQuarter(); }
      }
      if (game.phase === "over") break;
    }
    draw(); hud();
    if (game.phase === "over") final();
  }
  window.playBall = { get game() { return game; } }; // for browser tests
  menu(); requestAnimationFrame(frame);
})();
