// Rules, physics and computer players for the Play Ball game. No drawing and no
// browser APIs, so it also runs in Node (tests/test_play_ball.py).
// Units are feet and seconds: x along the court, y towards the viewer, z up.
(function (root) {
  "use strict";
  const L = 94, W = 50, RIM = 10, G = 32, ARC = 23.75;
  const HOOPS = [{ x: 5.25, y: 25 }, { x: 88.75, y: 25 }];
  const JUMP = 13, APEX = JUMP / G;
  // Half-court spots: feet out from the hoop, then y. Order: guards to center.
  const SPOTS = [[26, 25], [21, 8], [21, 42], [9, 14], [7, 35]];
  // How sharp the computer opponent is.
  const LEVELS = {
    rookie: { speed: 0.88, shot: 0.86, steal: 0.5, contest: 0.3 },
    pro: { speed: 0.96, shot: 0.97, steal: 1, contest: 0.55 },
    legend: { speed: 1.02, shot: 1.06, steal: 1.5, contest: 0.8 },
  };
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

  class Game {
    // teams: [yours, theirs], each {name, abbr, players: [5 of {name, fg, fg3, reb, ast, stl, blk}]}
    constructor(teams, opts) {
      opts = opts || {};
      this.rnd = opts.random || Math.random;
      this.level = LEVELS[opts.level] || LEVELS.pro;
      this.quarterLength = opts.quarterLength || 120;
      this.auto = !!opts.auto; // computer plays both sides
      this.score = [0, 0];
      this.quarter = 1;
      this.events = [];
      this.players = [];
      teams.forEach((t, team) => t.players.forEach((r, idx) => this.players.push({
        team, idx, name: r.name, r, x: 0, y: 0, z: 0, vx: 0, vy: 0, vz: 0, face: 1,
        stamina: 1, stun: 0, stealWait: 0, think: 0, tx: 0, ty: 0, shooting: false, drive: null,
        stats: { pts: 0, reb: 0, ast: 0, stl: 0, blk: 0, fgm: 0, fga: 0, tpm: 0, tpa: 0 },
      })));
      this.firstBall = this.rnd() < 0.5 ? 0 : 1;
      this.controlled = this.side(0)[0];
      this.ball = { mode: "held", holder: null, x: 47, y: 25, z: 4, vx: 0, vy: 0, vz: 0 };
      this.startQuarter();
    }

    side(team) { return this.players.filter((p) => p.team === team); }
    // You attack to the right in the first half; sides swap at half-time.
    hoop(team) { return HOOPS[(team === 0) === (this.quarter <= 2) ? 1 : 0]; }
    dir(team) { return this.hoop(team).x > 47 ? 1 : -1; }
    emit(type, data) { this.events.push(Object.assign({ type }, data)); }
    isThree(p, h) {
      return Math.abs(p.y - 25) > 22 || dist(p, h) > ARC;
    }
    nearest(list, pt) {
      let best = null, d = Infinity;
      for (const p of list) { const e = dist(p, pt); if (e < d) { d = e; best = p; } }
      return best;
    }
    guardDistance(p) {
      return Math.min(...this.side(1 - p.team).map((q) => dist(p, q)));
    }

    startQuarter() {
      this.clock = this.quarter > 4 ? Math.max(60, this.quarterLength / 2) : this.quarterLength;
      const team = this.quarter === 1 || this.quarter === 4 ? this.firstBall
        : this.quarter > 4 ? (this.rnd() < 0.5 ? 0 : 1) : 1 - this.firstBall;
      for (const p of this.players) {
        const d = this.dir(p.team), own = p.team === team;
        const h = this.hoop(own ? p.team : 1 - p.team);
        p.x = own ? 47 - d * (p.idx ? 2 : 8) : h.x + d * SPOTS[p.idx][0] * 0.8;
        p.y = SPOTS[p.idx][1];
        p.z = p.vx = p.vy = p.vz = p.stun = 0; p.stamina = 1; p.shooting = false; p.drive = null;
      }
      this.give(this.side(team)[0]);
      this.phase = "play";
      this.emit("quarter", { quarter: this.quarter });
    }

    give(p) {
      const b = this.ball, changed = this.offense !== p.team;
      b.mode = "held"; b.holder = p; b.last = p.team; b.shot = null;
      p.shooting = false; p.drive = null; p.think = 0.3;
      if (changed) { this.offense = p.team; this.shotClock = 24; this.passer = null; }
      if (p.team === 0) this.controlled = p;
      else if (changed) this.controlled = this.nearest(this.side(0), p);
    }

    // Stop play, then hand the ball to `team` (the player closest to `spot`).
    whistle(team, spot, delay) {
      this.phase = "dead"; this.deadTime = delay;
      this.restart = { team, x: clamp(spot.x, 1, L - 1), y: clamp(spot.y, 1, W - 1) };
      for (const p of this.players) { p.shooting = false; p.drive = null; }
    }

    // ---- shooting ---------------------------------------------------------
    contest(p) {
      let c = 0;
      for (const q of this.side(1 - p.team)) {
        c = Math.max(c, clamp(1 - (dist(p, q) - 1.5) / 4.5, 0, 1) * (q.z > 0.5 ? 1 : 0.65));
      }
      return c;
    }
    // Chance of a perfectly timed jump shot.
    chance(p, contest) {
      const h = this.hoop(p.team), d = dist(p, h), three = this.isThree(p, h);
      let base = three ? clamp(p.r.fg3, 0.12, 0.45) * 1.22 : clamp(p.r.fg, 0.38, 0.62) * (d < 10 ? 1.2 : 1.05);
      if (d > 26) base *= Math.max(0.04, 1 - (d - 26) * 0.09);
      const lvl = p.team === 1 ? this.level.shot : 1;
      return clamp(base * lvl * (1.12 - 0.55 * contest), 0.01, 0.92);
    }

    startShot(p, turbo) {
      if (p.z > 0 || p.shooting || p.drive) return;
      const h = this.hoop(p.team), d = dist(p, h);
      p.face = h.x > p.x ? 1 : -1;
      if (d < 8) {
        const dunk = turbo && d > 2 && p.idx > 0 || p.idx > 2 && this.contest(p) < 0.5;
        p.drive = { t: 0, x: p.x, y: p.y, dunk };
        p.vx = p.vy = 0;
        this.emit("jump");
        return;
      }
      p.shooting = true; p.air = 0; p.vz = JUMP; p.z = 0.01; p.vx *= 0.3; p.vy *= 0.3;
      p.releaseAt = clamp(APEX + (this.rnd() - 0.5) * 0.22, 0.2, 0.7);
      this.emit("jump");
    }

    attempt(p) {
      const three = this.isThree(p, this.hoop(p.team));
      p.stats.fga++; if (three) p.stats.tpa++;
      return three;
    }

    blocked(p, reach, scale) {
      for (const q of this.side(1 - p.team)) {
        if (q.z > 0.8 && dist(p, q) < reach && this.rnd() < scale * (0.12 + 0.1 * q.r.blk)) {
          const b = this.ball;
          q.stats.blk++;
          b.mode = "loose"; b.holder = null; b.last = q.team; b.wait = 0.25; b.shotMiss = true;
          b.x = p.x; b.y = p.y; b.z = p.z + 8;
          b.vx = (p.x - this.hoop(p.team).x > 0 ? 1 : -1) * (8 + this.rnd() * 8);
          b.vy = (this.rnd() - 0.5) * 16; b.vz = 4;
          p.shooting = false; p.drive = null;
          this.emit("block", { player: q });
          return true;
        }
      }
      return false;
    }

    release(p, timing) {
      const b = this.ball, h = this.hoop(p.team);
      const three = this.attempt(p);
      p.shooting = false;
      if (this.blocked(p, 3.6, 1)) return;
      const good = this.rnd() < this.chance(p, this.contest(p)) * (0.35 + 0.65 * timing);
      const d = dist(p, h), t = 0.6 + d * 0.026;
      const off = good ? 0 : 0.8, a = this.rnd() * 7;
      b.mode = "shot"; b.holder = null; b.last = p.team;
      b.x = p.x + p.face * 0.8; b.y = p.y; b.z = p.z + 7.5;
      b.tx = h.x + Math.cos(a) * off; b.ty = h.y + Math.sin(a) * off;
      b.vx = (b.tx - b.x) / t; b.vy = (b.ty - b.y) / t; b.vz = (RIM - b.z + 0.5 * G * t * t) / t;
      b.shot = { by: p, three, good, left: t };
      this.emit("shot", { player: p, timing });
    }

    made(p, points, how) {
      this.score[p.team] += points;
      p.stats.pts += points; p.stats.fgm++; if (points === 3) p.stats.tpm++;
      const a = this.passer;
      const assist = a && a.to === p && a.age < 4 ? a.from : null;
      if (assist) assist.stats.ast++;
      const b = this.ball, h = this.hoop(p.team);
      b.mode = "drop"; b.holder = null; b.x = h.x; b.y = h.y; b.z = RIM; b.vx = b.vy = 0; b.vz = -6;
      this.emit("score", { player: p, points, how, assist });
      this.whistle(1 - p.team, { x: h.x + (h.x > 47 ? 4 : -4), y: 25 }, 1.3);
    }

    rimOut() {
      const b = this.ball, h = b.x > 47 ? HOOPS[1] : HOOPS[0], a = this.rnd() * Math.PI * 2;
      const v = 5 + this.rnd() * 9;
      b.mode = "loose"; b.holder = null; b.wait = 0.1; b.shotMiss = true; b.shot = null;
      b.z = RIM + 0.3; b.vz = 6 + this.rnd() * 9;
      b.vx = Math.cos(a) * v * 0.7 + (h.x > 47 ? -5 : 5); b.vy = Math.sin(a) * v;
      this.shotClock = 24;
      this.emit("rim");
      if (!this.auto && this.controlled) {
        this.controlled = this.nearest(this.side(0), { x: b.x + b.vx * 0.7, y: b.y + b.vy * 0.7 });
      }
    }

    // ---- passing and stealing --------------------------------------------
    pass(p, to) {
      const b = this.ball;
      if (!to || to === p) return;
      p.shooting = false; p.drive = null;
      p.face = to.x > p.x ? 1 : -1;
      b.mode = "pass"; b.holder = null; b.to = to; b.from = p; b.age = 0; b.tried = new Set();
      b.x = p.x + p.face; b.y = p.y; b.z = p.z + 5;
      if (p.team === 0) this.controlled = to;
      this.emit("pass");
    }
    passTarget(p, dx, dy) {
      const mates = this.side(p.team).filter((q) => q !== p);
      const value = (q) => {
        const d = Math.max(dist(p, q), 1);
        if (dx || dy) {
          const aim = ((q.x - p.x) * dx + (q.y - p.y) * dy) / d / Math.hypot(dx, dy);
          return aim * 30 - d * 0.15;
        }
        return Math.min(this.guardDistance(q), 10) - d * 0.12;
      };
      return mates.sort((a, b) => value(b) - value(a))[0];
    }
    laneClear(p, q) {
      const d = dist(p, q);
      return this.side(1 - p.team).every((r) => {
        const t = clamp(((r.x - p.x) * (q.x - p.x) + (r.y - p.y) * (q.y - p.y)) / (d * d || 1), 0, 1);
        return Math.hypot(p.x + (q.x - p.x) * t - r.x, p.y + (q.y - p.y) * t - r.y) > 3;
      });
    }
    trySteal(q) {
      const h = this.ball.holder;
      if (q.stealWait > 0 || q.stun > 0) return;
      q.stealWait = 0.7;
      this.emit("reach");
      if (!h || h.team === q.team || h.drive || h.z > 0.5 || dist(q, h) > 4) return;
      const lvl = q.team === 1 ? this.level.steal : 1;
      if (this.rnd() < (0.1 + 0.07 * q.r.stl) * lvl) {
        q.stats.stl++; h.stun = 0.5;
        this.give(q); this.emit("steal", { player: q });
      } else q.stun = 0.35;
    }
    jump(p) {
      if (p.z > 0 || p.stun > 0 || p.drive) return;
      p.vz = JUMP; p.z = 0.01; this.emit("jump");
    }

    // ---- movement ---------------------------------------------------------
    move(p, dx, dy, turbo, dt) {
      const m = Math.hypot(dx, dy);
      if (p.stun > 0 || p.drive) { p.vx = p.vy = 0; return; }
      if (p.z > 0) return; // momentum carries in the air
      if (m > 1) { dx /= m; dy /= m; }
      const fast = turbo && p.stamina > 0.03 && m > 0.1;
      p.stamina = clamp(p.stamina + (fast ? -0.3 : 0.16) * dt, 0, 1);
      let speed = (fast ? 21 : 15.5) * (1.05 - p.idx * 0.025);
      if (this.ball.holder === p) speed *= 0.92;
      if (p.team === 1) speed *= this.level.speed;
      const k = Math.min(1, dt * 11);
      p.vx += (dx * speed - p.vx) * k; p.vy += (dy * speed - p.vy) * k;
      if (Math.abs(p.vx) > 1.5) p.face = p.vx > 0 ? 1 : -1;
    }
    goTo(p, x, y, turbo, dt) {
      const dx = x - p.x, dy = y - p.y, d = Math.hypot(dx, dy);
      const f = d < 0.6 ? 0 : Math.min(1, d / 3) / d;
      this.move(p, dx * f, dy * f, turbo, dt);
    }

    // ---- computer players -------------------------------------------------
    thinkBall(p, dt) {
      const h = this.hoop(p.team), d = dist(p, h);
      p.think -= dt;
      const late = this.shotClock < 5 || this.clock < 3;
      if (p.think <= 0) {
        p.think = 0.22 + this.rnd() * 0.15;
        const cont = this.contest(p);
        if (d < 7 && (cont < 0.85 || this.rnd() < 0.4)) { this.startShot(p, true); return; }
        const mine = this.chance(p, cont) * (this.isThree(p, h) ? 3 : 2) * 0.88;
        const bar = late ? 0.3 : 1.0 - (24 - this.shotClock) * 0.012;
        if (d < 28 && mine > bar && this.rnd() < 0.4) { this.startShot(p, false); return; }
        if ((late && d < 32) || this.shotClock < 1.5 || this.clock < 1) { this.startShot(p, false); return; }
        let best = null, value = mine + 0.12;
        for (const q of this.side(p.team)) {
          if (q === p || dist(q, h) > 30 || !this.laneClear(p, q)) continue;
          const v = this.chance(q, this.contest(q)) * (this.isThree(q, h) ? 3 : 2);
          if (v > value) { value = v; best = q; }
        }
        if (best && this.rnd() < 0.3) { this.pass(p, best); return; }
        // Drive, sliding around anyone in the way.
        const guard = this.nearest(this.side(1 - p.team), p);
        p.tx = h.x; p.ty = h.y;
        if (dist(guard, p) < 6 && Math.abs(guard.x - h.x) < Math.abs(p.x - h.x)) {
          p.ty = clamp(p.y + (p.y >= guard.y ? 1 : -1) * 10, 3, W - 3);
          p.tx = p.x + this.dir(p.team) * 7;
        }
      }
      this.goTo(p, p.tx || h.x, p.ty || h.y, d < 16 || d > 50, dt);
    }

    runOffense(p, dt) {
      const h = this.hoop(p.team), s = SPOTS[p.idx], t = this.time * 0.7 + p.idx * 1.9;
      const cut = Math.sin(t * 0.6) > 0.82 ? 0.45 : 1;
      this.goTo(p, h.x - this.dir(p.team) * (s[0] * cut + Math.sin(t) * 2.5),
        clamp(25 + (s[1] - 25) * cut + Math.cos(t * 1.3) * 3, 3, W - 3), Math.abs(p.x - h.x) > 45, dt);
    }

    runDefense(p, dt) {
      const b = this.ball, man = this.side(1 - p.team)[p.idx], h = this.hoop(man.team);
      const holder = b.holder === man, d = dist(man, h) || 1;
      let gap = holder ? (d > 34 ? 9 : 3) : Math.min(d * 0.3, 7);
      if (d < 4) gap = Math.min(gap, 1.5);
      // Someone beating their man to the basket draws the nearest helper.
      let mark = man;
      const hb = b.holder;
      if (hb && hb !== man && hb.team !== p.team && dist(hb, h) < 15 && p.idx > 2 && dist(p, hb) < 11
          && dist(this.side(p.team)[hb.idx], hb) > 5) { mark = hb; gap = 2; }
      const md = dist(mark, h) || 1;
      this.goTo(p, mark.x + (h.x - mark.x) * gap / md, mark.y + (h.y - mark.y) * gap / md, md > 40 || dist(p, mark) > 12, dt);
      if (hb && hb.team !== p.team && dist(p, hb) < 5) {
        const eager = p.team === 1 ? this.level.contest : 0.5;
        if ((hb.shooting || hb.drive) && this.rnd() < eager * dt * 7) this.jump(p);
        else if (!hb.shooting && dist(p, hb) < 3.6 && this.rnd() < dt * 0.35) this.trySteal(p);
      }
    }

    chase(p, dt) {
      const b = this.ball, t = b.z > 3 ? clamp((b.vz + Math.sqrt(b.vz * b.vz + 2 * G * b.z)) / G, 0, 1) * 0.8 : 0.1;
      this.goTo(p, clamp(b.x + b.vx * t, 1, L - 1), clamp(b.y + b.vy * t, 1, W - 1), true, dt);
      if (b.vz < 0 && b.z > 8.5 && b.z < 11.5 && dist(p, b) < 3 && this.rnd() < dt * 9) this.jump(p);
    }

    computer(p, dt) {
      const b = this.ball;
      if (this.phase === "dead") {
        if (p === this.restart.player) this.goTo(p, this.restart.x, this.restart.y, true, dt);
        else if (p.team === this.restart.team) this.runOffense(p, dt);
        else this.runDefense(p, dt);
      } else if (b.mode === "held" && b.holder === p) {
        if (p.shooting) { if (p.air >= p.releaseAt) this.release(p, this.timing(p)); }
        else if (!p.drive) this.thinkBall(p, dt);
      } else if (b.mode === "loose" || (b.mode === "shot" && b.shot.left < 0.5 && p.idx > 1)) {
        const near = this.side(p.team).sort((a, c) => dist(a, b) - dist(c, b));
        if (near.indexOf(p) < 2) this.chase(p, dt);
        else if (p.team === this.offense) this.runOffense(p, dt); else this.runDefense(p, dt);
      } else if (b.mode === "pass" && b.to === p) this.goTo(p, b.x, b.y, false, dt);
      else if (p.team === this.offense) this.runOffense(p, dt);
      else this.runDefense(p, dt);
    }

    timing(p) { return clamp(1 - Math.max(0, Math.abs(p.air - APEX) - 0.05) / 0.3, 0, 1); }

    // input: {dx, dy, turbo, shoot (held), shootHit, pass, steal}; the last two
    // and shootHit are true only on the step the button went down.
    human(p, input, dt) {
      const b = this.ball;
      if (this.phase === "play") {
        if (b.holder === p) {
          if (p.shooting) {
            if (!input.shoot) { this.release(p, this.timing(p)); return; }
          } else if (input.shootHit) this.startShot(p, input.turbo);
          else if (input.pass) { this.pass(p, this.passTarget(p, input.dx, input.dy)); return; }
        } else {
          if (input.shootHit) this.jump(p);
          if (input.steal) this.trySteal(p);
          if (input.pass && this.offense !== 0) {
            const others = this.side(0).filter((q) => q !== p);
            this.controlled = this.nearest(others, b);
          }
        }
      }
      if (b.mode === "pass" && b.to === p && !input.dx && !input.dy) this.goTo(p, b.x, b.y, false, dt);
      else this.move(p, input.dx, input.dy, input.turbo, dt);
    }

    // ---- one tick -----------------------------------------------------------
    step(dt, input) {
      if (this.phase === "over" || this.phase === "break") return;
      this.time = (this.time || 0) + dt;
      if (this.passer) this.passer.age += dt;
      const me = this.auto ? null : this.controlled;
      for (const p of this.players) {
        p.stun = Math.max(0, p.stun - dt); p.stealWait = Math.max(0, p.stealWait - dt);
        if (p === me) this.human(p, input, dt); else this.computer(p, dt);
      }
      this.integrate(dt);
      this.moveBall(dt);
      if (this.phase === "dead") {
        this.deadTime -= dt;
        const r = this.restart;
        if (!r.player) r.player = this.nearest(this.side(r.team).slice(0, 3), r);
        if (this.deadTime <= 0) {
          if (this.clock <= 0) { this.endQuarter(); return; }
          if (dist(r.player, r) < 4 || this.deadTime < -2.5) { this.phase = "play"; this.offense = null; this.give(r.player); }
        }
        return;
      }
      this.clock = Math.max(0, this.clock - dt);
      const b = this.ball;
      const inAir = b.mode === "shot" || (b.holder && (b.holder.drive || b.holder.shooting));
      if (b.mode === "held" && !inAir) {
        this.shotClock -= dt;
        if (this.shotClock <= 0 && this.clock > 0) {
          this.emit("violation"); this.whistle(1 - b.holder.team, b, 1); return;
        }
      }
      if (this.clock <= 0 && !inAir) this.endQuarter();
    }

    endQuarter() {
      this.emit("buzzer");
      if (this.quarter >= 4 && this.score[0] !== this.score[1]) { this.phase = "over"; this.emit("over"); }
      else this.phase = "break";
    }
    nextQuarter() { this.quarter++; this.offense = null; this.startQuarter(); }

    integrate(dt) {
      for (const p of this.players) {
        if (p.drive) {
          const h = this.hoop(p.team), v = p.drive, side = h.x > 47 ? 1 : -1;
          v.t += dt / 0.48;
          const k = Math.min(1, v.t);
          p.x = v.x + (h.x - side * 1.6 - v.x) * k; p.y = v.y + (h.y - v.y) * k;
          p.z = Math.sin(Math.min(k, 0.75) / 0.75 * Math.PI / 2) * (v.dunk ? 3.4 : 2.2);
          if (k >= 1) this.finish(p);
          continue;
        }
        if (p.z > 0) {
          p.air = (p.air || 0) + dt;
          p.vz -= G * dt; p.z += p.vz * dt;
          if (p.z <= 0) { p.z = 0; p.vz = 0; if (p.shooting) this.release(p, 0); }
        } else p.air = 0;
        p.x += p.vx * dt; p.y += p.vy * dt;
        p.x = clamp(p.x, 0.8, L - 0.8); p.y = clamp(p.y, 0.8, W - 0.8);
      }
      // Players can't run through each other.
      for (let i = 0; i < this.players.length; i++) for (let j = i + 1; j < this.players.length; j++) {
        const a = this.players[i], c = this.players[j];
        if (a.drive || c.drive || a.z > 1 || c.z > 1) continue;
        const min = a.team === c.team ? 1.8 : 2.3, d = dist(a, c) || 0.01;
        if (d < min) {
          const push = (min - d) / 2, ux = (a.x - c.x) / d, uy = (a.y - c.y) / d;
          a.x += ux * push; a.y += uy * push; c.x -= ux * push; c.y -= uy * push;
        }
      }
    }

    finish(p) {
      const dunk = p.drive.dunk;
      p.drive = null; p.vz = 0; p.z = Math.max(p.z, 0.01);
      if (this.ball.holder !== p || this.phase !== "play") return;
      this.attempt(p);
      if (this.blocked(p, 4, 0.7)) return;
      const c = this.contest(p), lvl = p.team === 1 ? this.level.shot : 1;
      if (this.rnd() < (dunk ? 0.95 - 0.28 * c : 0.86 - 0.42 * c) * lvl) this.made(p, 2, dunk ? "dunk" : "layup");
      else {
        const h = this.hoop(p.team);
        this.ball.x = h.x; this.ball.y = h.y; this.ball.last = p.team;
        this.rimOut();
      }
    }

    moveBall(dt) {
      const b = this.ball;
      if (b.mode === "held") {
        const p = b.holder, up = p.shooting || p.drive;
        b.x = p.x + p.face * (up ? 0.7 : 1.4); b.y = p.y + 0.2;
        b.z = up ? p.z + 7.6 : 0.5 + 2.7 * Math.abs(Math.cos(this.time * 7.5));
        b.vx = b.vy = b.vz = 0;
      } else if (b.mode === "pass") {
        b.age += dt;
        const q = b.to, dx = q.x - b.x, dy = q.y - b.y, d = Math.hypot(dx, dy) || 0.01, v = 46;
        b.vx = dx / d * v; b.vy = dy / d * v;
        b.x += b.vx * dt; b.y += b.vy * dt; b.z += (4.5 + q.z - b.z) * Math.min(1, dt * 8);
        for (const r of this.side(1 - q.team)) {
          if (b.tried.has(r) || b.age < 0.06 || dist(r, b) > 2.1) continue;
          b.tried.add(r);
          const lvl = r.team === 1 ? this.level.steal : 1;
          if (this.rnd() < (0.22 + 0.1 * r.r.stl) * lvl) {
            r.stats.stl++; this.give(r); this.emit("steal", { player: r }); return;
          }
        }
        if (d < 1.8) { const from = b.from; this.give(q); this.passer = { from, to: q, age: 0 }; }
      } else if (b.mode === "shot") {
        b.shot.left -= dt;
        b.vz -= G * dt; b.x += b.vx * dt; b.y += b.vy * dt; b.z += b.vz * dt;
        if (b.shot.left <= 0) {
          const s = b.shot;
          if (s.good) this.made(s.by, s.three ? 3 : 2, "jumper"); else this.rimOut();
        }
      } else {
        b.vz -= G * dt; b.x += b.vx * dt; b.y += b.vy * dt; b.z += b.vz * dt;
        if (b.z < 0.5) {
          b.z = 0.5; if (b.vz < -4) this.emit("bounce");
          b.vz = Math.abs(b.vz) * 0.62; b.vx *= 0.8; b.vy *= 0.8;
        }
        if (b.mode !== "loose" || this.phase !== "play") return;
        b.wait -= dt;
        if (b.x < 0 || b.x > L || b.y < 0 || b.y > W) {
          this.emit("out"); this.whistle(1 - b.last, b, 1); return;
        }
        if (b.wait > 0) return;
        const near = this.players.filter((p) => !p.stun && dist(p, b) < 2.4 && b.z < p.z + 8.2);
        if (near.length) {
          // Better rebounders win the crowded ones.
          const w = near.map((p) => (1 + (b.shotMiss ? p.r.reb * 0.12 : 0)) / (0.5 + dist(p, b)));
          let pick = this.rnd() * w.reduce((a, c) => a + c, 0), i = 0;
          while (i < near.length - 1 && (pick -= w[i]) > 0) i++;
          if (b.shotMiss) { near[i].stats.reb++; this.shotClock = 24; this.emit("rebound", { player: near[i] }); }
          b.shotMiss = false; this.passer = null;
          this.give(near[i]);
        }
      }
    }
  }

  const api = { Game, HOOPS, L, W, RIM, ARC, APEX, JUMP, G, LEVELS };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.PlayBall = api;
})(typeof window !== "undefined" ? window : globalThis);
