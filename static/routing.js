// The game draws the map tilted: one pixel up or down is TILT pixels long. Distances are upright.
// Walking distances on the map: the outline strokes are walls, everything beyond the outer
// border is off limits. Pure functions on a grid, so it runs in the page and in node.
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.Routing = factory();
})(typeof self !== "undefined" ? self : this, function () {
  const CELL = 4;  // screenshot pixels per grid cell
  const TILT = 1.25;

  // Draw each outline polygon's edge into a grid of wall cells, thickened by `grow` cells
  // so that small breaks in the detected outline do not leak.
  function buildGrid(outline, width, height, grow = 1) {
    const w = Math.ceil(width / CELL), h = Math.ceil(height / CELL);
    const wall = new Uint8Array(w * h);
    const mark = (x, y) => {
      const cx = Math.floor(x / CELL), cy = Math.floor(y / CELL);
      for (let dy = -grow; dy <= grow; dy++) for (let dx = -grow; dx <= grow; dx++) {
        const X = cx + dx, Y = cy + dy;
        if (X >= 0 && Y >= 0 && X < w && Y < h) wall[Y * w + X] = 1;
      }
    };
    for (const poly of outline) {
      for (let i = 0; i < poly.length; i++) {
        const [x0, y0] = poly[i], [x1, y1] = poly[(i + 1) % poly.length];
        const steps = Math.max(1, Math.ceil(Math.hypot(x1 - x0, y1 - y0) / (CELL / 2)));
        for (let s = 0; s <= steps; s++) mark(x0 + (x1 - x0) * s / steps, y0 + (y1 - y0) * s / steps);
      }
    }
    // Everything reachable from the image border without crossing a wall is outside the map.
    const blocked = Uint8Array.from(wall), stack = [];
    const push = i => { if (!blocked[i]) { blocked[i] = 2; stack.push(i); } };
    for (let x = 0; x < w; x++) { push(x); push((h - 1) * w + x); }
    for (let y = 0; y < h; y++) { push(y * w); push(y * w + w - 1); }
    while (stack.length) {
      const i = stack.pop(), x = i % w, y = (i - x) / w;
      if (x > 0) push(i - 1); if (x < w - 1) push(i + 1); if (y > 0) push(i - w); if (y < h - 1) push(i + w);
    }
    return { w, h, wall, blocked };
  }

  // Nearest walkable cell to a point (icons often sit on or next to a wall).
  function freeCell(grid, cells, x, y, area, main) {
    const cx = Math.min(grid.w - 1, Math.max(0, Math.floor(x / CELL))), cy = Math.min(grid.h - 1, Math.max(0, Math.floor(y / CELL)));
    for (let r = 0; r < 40; r++) {
      let best = -1, bd = Infinity;
      for (let dy = -r; dy <= r; dy++) for (let dx = -r; dx <= r; dx++) {
        if (Math.max(Math.abs(dx), Math.abs(dy)) !== r) continue;
        const X = cx + dx, Y = cy + dy;
        if (X < 0 || Y < 0 || X >= grid.w || Y >= grid.h || cells[Y * grid.w + X] || (area && area[Y * grid.w + X] !== main)) continue;
        const d = dx * dx + dy * dy; if (d < bd) { bd = d; best = Y * grid.w + X; }
      }
      if (best >= 0) return best;
    }
    return -1;
  }

  // Dijkstra over 16 neighbours from one cell. Distances in upright pixels.
  function flood(grid, cells, source) {
    const { w, h } = grid, n = w * h;
    const dist = new Float64Array(n).fill(Infinity), prev = new Int32Array(n).fill(-1);
    const heap = [[0, source]]; dist[source] = 0;
    const DX = [1, -1, 0, 0, 1, 1, -1, -1, 2, 2, -2, -2, 1, 1, -1, -1], DY = [0, 0, 1, -1, 1, -1, 1, -1, 1, -1, 1, -1, 2, -2, 2, -2];
    const LEN = DX.map((x, k) => CELL * Math.hypot(x, TILT * DY[k]));
    while (heap.length) {
      // pop the smallest
      const top = heap[0], last = heap.pop();
      if (heap.length) { heap[0] = last; let i = 0; for (;;) { let l = 2 * i + 1, r = l + 1, m = i; if (l < heap.length && heap[l][0] < heap[m][0]) m = l; if (r < heap.length && heap[r][0] < heap[m][0]) m = r; if (m === i) break; [heap[i], heap[m]] = [heap[m], heap[i]]; i = m; } }
      const [d, i] = top;
      if (d > dist[i]) continue;
      const x = i % w, y = (i - x) / w;
      for (let k = 0; k < 16; k++) {
        const X = x + DX[k], Y = y + DY[k];
        if (X < 0 || Y < 0 || X >= w || Y >= h) continue;
        const j = Y * w + X;
        if (cells[j]) continue;
        if (k >= 4 && k < 8 && (cells[y * w + X] || cells[Y * w + x])) continue;  // no cutting wall corners
        if (k >= 8) {   // two cells one way, one the other: both cells it passes between must be open
          const wide = k < 12, mx = x + DX[k] / 2, my = y + DY[k] / 2;
          if (wide ? cells[y * w + mx] || cells[Y * w + mx] : cells[my * w + x] || cells[my * w + X]) continue;
        }
        const nd = d + LEN[k];
        if (nd < dist[j]) {
          dist[j] = nd; prev[j] = i;
          heap.push([nd, j]); let c = heap.length - 1;
          while (c > 0) { const p = (c - 1) >> 1; if (heap[p][0] <= heap[c][0]) break; [heap[p], heap[c]] = [heap[c], heap[p]]; c = p; }
        }
      }
    }
    return { dist, prev };
  }

  // Walking distance and path between every pair of points [{id, x, y}].
  function distances(outline, width, height, points) {
    const grid = buildGrid(outline, width, height);
    // If the border has a hole big enough that "outside" leaked into the map, only walls block.
    let cells = grid.blocked;
    const inside = points.filter(p => freeCellNear(grid, grid.blocked, p)).length;
    const leaked = inside < points.length;
    if (leaked) cells = grid.wall;
    // An icon on a wall has open ground on both sides of it; the side that counts is the one the
    // rest of the map is on, not the closed-off space behind the wall.
    const area = areas(grid, cells), votes = new Map();
    for (const p of points) for (const a of near(grid, area, p)) votes.set(a, (votes.get(a) || 0) + 1);
    const main = [...votes].sort((a, b) => b[1] - a[1])[0]?.[0];
    const at = points.map(p => near(grid, area, p).has(main) ? freeCell(grid, cells, p.x, p.y, area, main) : freeCell(grid, cells, p.x, p.y));
    const fields = at.map(c => c < 0 ? null : flood(grid, cells, c));
    const px = i => [(i % grid.w + 0.5) * CELL, (Math.floor(i / grid.w) + 0.5) * CELL];
    return {
      leaked,
      length(a, b) { return fields[a] && at[b] >= 0 ? fields[a].dist[at[b]] : Infinity; },
      path(a, b) {
        if (!fields[a] || at[b] < 0 || !isFinite(fields[a].dist[at[b]])) return null;
        const out = [];
        for (let i = at[b]; i >= 0; i = fields[a].prev[i]) out.push(px(i));
        out.reverse();
        return [[points[a].x, points[a].y], ...out.filter((_, i) => i % 3 === 0), [points[b].x, points[b].y]];
      },
    };
  }
  // --- Charges: straight throws ---
  // One charge may stand anywhere on open ground within reach of the last one, in a straight line:
  // walls in between do not matter (seen in game 2026-12-24). So a route is counted by growing the
  // area the next charge can stand in, not by walking around the walls.
  const HOP = 8;
  // Squared upright distance from every cell to the nearest cell of `set` (two parabola passes).
  function nearest2(set, w, h) {
    const BIG = 1e12, out = new Float64Array(w * h);
    const pass = (n, step, get, put) => {
      const v = new Int32Array(n), z = new Float64Array(n + 1), f = new Float64Array(n), a = step * step;
      let k = -1;
      for (let q = 0; q < n; q++) {
        f[q] = get(q); if (f[q] >= BIG) continue;
        let x = -Infinity;
        while (k >= 0) { x = (f[q] + a * q * q - f[v[k]] - a * v[k] * v[k]) / (2 * a * (q - v[k])); if (x > z[k]) break; k--; }
        k++; v[k] = q; z[k] = k ? x : -Infinity; z[k + 1] = Infinity;
      }
      if (k < 0) { for (let q = 0; q < n; q++) put(q, BIG); return; }
      for (let q = 0, i = 0; q < n; q++) { while (z[i + 1] < q) i++; put(q, a * (q - v[i]) * (q - v[i]) + f[v[i]]); }
    };
    for (let x = 0; x < w; x++) pass(h, HOP * TILT, y => set[y * w + x] ? 0 : BIG, (y, d) => { out[y * w + x] = d; });
    for (let y = 0; y < h; y++) pass(w, HOP, x => out[y * w + x], (x, d) => { out[y * w + x] = d; });
    return out;
  }
  // The open ground inside the map. The outline always has gaps (doors, icons on the walls), so
  // "outside" may only come in through openings wider than `gap`, the smallest that keeps the icons in.
  function ground(outline, width, height, points) {
    const w0 = Math.ceil(width / HOP), h0 = Math.ceil(height / HOP), wall0 = new Uint8Array(w0 * h0);
    for (const poly of outline) for (let i = 0; i < poly.length; i++) {
      const [x0, y0] = poly[i], [x1, y1] = poly[(i + 1) % poly.length], n = Math.max(1, Math.ceil(Math.hypot(x1 - x0, y1 - y0) / (HOP / 2)));
      for (let s = 0; s <= n; s++) {
        const X = Math.floor((x0 + (x1 - x0) * s / n) / HOP), Y = Math.floor((y0 + (y1 - y0) * s / n) / HOP);
        if (X >= 0 && Y >= 0 && X < w0 && Y < h0) wall0[Y * w0 + X] = 1;
      }
    }
    const P = 12, w = w0 + 2 * P, h = h0 + 2 * P, wall = new Uint8Array(w * h);   // room around the picture's edge
    for (let y = 0; y < h0; y++) for (let x = 0; x < w0; x++) wall[(y + P) * w + x + P] = wall0[y * w0 + x];
    const toWall = nearest2(wall, w, h);
    let best = null;
    for (const gap of [12, 24, 32, 40, 52, 64, 76]) {
      const seen = new Uint8Array(w * h), stack = [0]; seen[0] = 1;
      while (stack.length) {
        const i = stack.pop(), x = i % w;
        for (const j of [x ? i - 1 : -1, x < w - 1 ? i + 1 : -1, i - w, i + w])
          if (j >= 0 && j < w * h && !seen[j] && toWall[j] > gap * gap) { seen[j] = 1; stack.push(j); }
      }
      const toOut = nearest2(seen, w, h), open = new Uint8Array(w0 * h0);
      for (let y = 0; y < h0; y++) for (let x = 0; x < w0; x++) {
        const j = (y + P) * w + x + P;
        open[y * w0 + x] = toOut[j] > gap * gap && !wall[j] ? 1 : 0;
      }
      const inside = points.filter(p => {
        const cx = Math.floor(p.x / HOP), cy = Math.floor(p.y / HOP);
        for (let y = Math.max(0, cy - 2); y <= Math.min(h0 - 1, cy + 2); y++) for (let x = Math.max(0, cx - 2); x <= Math.min(w0 - 1, cx + 2); x++) if (open[y * w0 + x]) return true;
        return false;
      }).length;
      if (!best || inside > best.inside) best = { open, inside, gap };
      if (inside === points.length) break;
    }
    // Rocks are closed curves: ground nobody's icon stands on is the inside of one.
    const area = areas({ w: w0, h: h0 }, best.open.map(v => 1 - v)), used = new Set();
    for (const p of points) {
      const cx = Math.floor(p.x / HOP), cy = Math.floor(p.y / HOP); let d = Infinity, a = 0;
      for (let y = Math.max(0, cy - 3); y <= Math.min(h0 - 1, cy + 3); y++) for (let x = Math.max(0, cx - 3); x <= Math.min(w0 - 1, cx + 3); x++) {
        const q = (x - cx) ** 2 + (y - cy) ** 2; if (area[y * w0 + x] && q < d) { d = q; a = area[y * w0 + x]; }
      }
      if (a) used.add(a);
    }
    return { w: w0, h: h0, open: best.open.map((v, i) => v && used.has(area[i]) ? 1 : 0), inside: best.inside, gap: best.gap };
  }
  // points: [{x, y}]; reach and catchR in upright pixels.
  function hops(outline, width, height, points, reach, catchR) {
    const g = ground(outline, width, height, points), { w, h, open } = g, n = w * h, r2 = reach * reach;
    const px = i => [(i % w + 0.5) * HOP, (Math.floor(i / w) + 0.5) * HOP];
    const far = (i, p) => { const [x, y] = px(i); return Math.hypot(x - p.x, (y - p.y) * TILT); };
    const cellOf = p => Math.min(h - 1, Math.max(0, Math.floor(p.y / HOP))) * w + Math.min(w - 1, Math.max(0, Math.floor(p.x / HOP)));
    // Where a charge catches the point; an icon deep in a wall is caught from the nearest ground.
    const goals = points.map(p => {
      let min = Infinity; for (let i = 0; i < n; i++) if (open[i]) min = Math.min(min, far(i, p));
      const lim = Math.max(catchR, min + HOP), out = new Uint8Array(n);
      for (let i = 0; i < n; i++) if (open[i] && far(i, p) <= lim) out[i] = 1;
      return out;
    });
    const seed = p => { const s = new Uint8Array(n); s[cellOf(p)] = 1; return s; };
    const grow = set => { const d = nearest2(set, w, h), out = new Uint8Array(n); for (let i = 0; i < n; i++) if (open[i] && d[i] <= r2) out[i] = 1; return out; };
    const table = points.map(() => null);
    function lengths(a) {
      const out = points.map(() => Infinity); let set = seed(points[a]), size = 0;
      for (let k = 0; k < 60; k++) {
        const d = nearest2(set, w, h); let left = 0;
        points.forEach((p, b) => { if (out[b] < Infinity) return; const l = Math.sqrt(d[cellOf(p)]); if (l <= reach) out[b] = k * reach + l; else left++; });
        if (!left) break;
        const next = new Uint8Array(n); let c = 0;
        for (let i = 0; i < n; i++) if (open[i] && d[i] <= r2) { next[i] = 1; c++; }
        if (c <= size) break;
        size = c; set = next;
      }
      return out;
    }
    return {
      inside: g.inside, gap: g.gap, open, w, h,
      length(a, b) { return (table[a] = table[a] || lengths(a))[b]; },
      // Fewest charges from points[from] past the stops in this order: charges per stop, and a spot for each.
      route(from, stops) {
        let cur = seed(points[from]); const layers = [cur], legs = [];
        for (const s of stops) {
          let k = 0, hit = null;
          for (;;) {
            if (layers.length > 1) { hit = cur.map((v, i) => v && goals[s][i] ? 1 : 0); if (hit.includes(1)) break; }
            if (++k > 60) return null;
            cur = grow(cur); layers.push(cur);
          }
          cur = layers[layers.length - 1] = hit; legs.push(k);
        }
        const spots = []; let at = null;
        for (let l = layers.length - 1; l > 0; l--) {
          let best = -1, bd = Infinity;
          for (let i = 0; i < n; i++) if (layers[l][i]) {
            const [x, y] = px(i), d = at ? Math.hypot(x - at[0], (y - at[1]) * TILT) : far(i, points[stops[stops.length - 1]]);
            if (d < bd) { bd = d; best = i; }
          }
          at = px(best); spots.unshift(at);
        }
        return { legs, total: spots.length, spots };
      },
    };
  }

  // Number every connected piece of open ground (0 = not open).
  function areas(grid, cells) {
    const { w, h } = grid, area = new Int32Array(w * h), stack = []; let n = 0;
    for (let s = 0; s < w * h; s++) {
      if (cells[s] || area[s]) continue;
      area[s] = ++n; stack.push(s);
      while (stack.length) {
        const i = stack.pop(), x = i % w;
        for (const j of [x > 0 ? i - 1 : -1, x < w - 1 ? i + 1 : -1, i - w, i + w])
          if (j >= 0 && j < w * h && !cells[j] && !area[j]) { area[j] = n; stack.push(j); }
      }
    }
    return area;
  }
  // The pieces of open ground right around a point.
  function near(grid, area, p, r = 7) {
    const cx = Math.floor(p.x / CELL), cy = Math.floor(p.y / CELL), out = new Set();
    for (let y = Math.max(0, cy - r); y <= Math.min(grid.h - 1, cy + r); y++)
      for (let x = Math.max(0, cx - r); x <= Math.min(grid.w - 1, cx + r); x++) if (area[y * grid.w + x]) out.add(area[y * grid.w + x]);
    return out;
  }
  // True when the point has a walkable cell within a few cells of it.
  function freeCellNear(grid, cells, p) {
    const c = freeCell(grid, cells, p.x, p.y);
    if (c < 0) return false;
    const x = c % grid.w, y = Math.floor(c / grid.w);
    return Math.hypot(x - p.x / CELL, y - p.y / CELL) <= 5;
  }

  return { distances, hops, buildGrid, CELL, TILT };
});
