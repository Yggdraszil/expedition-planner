// Expedition route planner. Pure functions: no DOM, runs in the page and in node.
//
// Model (assumptions, all tunable in DEFAULTS):
//  - You visit remnants in some order and pick one reward (rune combination) at each.
//  - Monsters at a remnant get the runes of the reward picked there plus every rune
//    carried on from earlier remnants. Duplicates do not stack.
//  - The runes sitting in a remnant's carry slots (for the reward picked) carry on.
//  - Monster loot at a remnant = (distinct runes active) x (1 + sum of rune bonuses), in
//    "loot units". So good runes are worth more the earlier they are picked up, and long
//    combinations are worth more late, which is what Fubgun's rules say.
//  - Loot units become divines through one number you supply: what the monsters of a whole
//    map drop when you only chase runes (mapLootDiv). Each reward adds its market price.
//  - A reroll (Liquid Verisium) fills the remnant with one random finished reward; you do not get
//    to choose. Its value is the average over real results (opt.rolls), each put in the
//    remnant's place in the plan. Without those, the other rolls seen on the map stand in, and a
//    random one of their rewards is what you get.
//  - Style "fubgun" (default) plays the way 13 of his maps showed: take one of the longest
//    rewards (62 of 63 picks), reroll remnants of 4 runes or fewer, keep 6 or more, and let the
//    values decide at 5. A reward worth keepDiv or more beats both rules, and so does a pick
//    that brings a new S-tier rune (Opulent, Power, Death, Bond) into the plan when keeping it
//    is worth at least as much as a reroll (his guide: keep a good purple rune even at 4 runes). Style "value" goes by
//    the estimated divines alone.
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.Planner = factory();
})(typeof self !== "undefined" ? self : this, function () {
  const DEFAULTS = {
    // Extra loot multiplier per active rune (Fubgun's tiers: SS, S, A).
    bonus: { opulent: 1.0, power: 0.4, death: 0.4, bond: 0.4, time: 0.2, oath: 0.2, rebirth: 0.2 },
    beam: 3000,       // states kept per step
    maxPath: 0,       // longest route, in the units legCost returns (charges); 0 = no limit
    legCost: null,    // (fromId or null for the start, toId) => cost; default straight-line pixels
    hop: null,        // {dist: (fromId or null, toId) => pixels, reach}: count charges from distances instead of legCost.
                      // A charge catches a remnant from up to catchMargin x blast away, so it need not stand on it;
                      // what one charge stops short of a remnant, the next leg has to make up.
    catchMargin: 0.75,
    order: null,      // remnant ids in the order you want; the planner then only picks the rewards
    blast: 0,         // blast radius in pixels: remnants that fit in one circle of this radius share a charge
    shareMargin: 0.75, // only count on sharing when the circle needed is this fraction of the blast or less
    waveCost: 0,      // divines of your time one wave of monsters costs; a remnant spawns one wave per rune of the reward picked
    chargeCost: 0.03, // divines a spent charge is worth (it could have dug up chests instead)
    mapLootDiv: 4,    // divines of monster loot in a whole map when only chasing runes
    rerollCost: 0.05, // divines of Verisium spent on one reroll
    minSamples: 3,    // rolls needed before a reroll's value is estimated
    rolls: null,      // real Liquid Verisium results: [{runes, value}]
    style: "fubgun",  // "fubgun" or "value", see above
    keepDiv: 0.5,     // fubgun style: a reward worth this much is taken and kept whatever its length
    rerollUpTo: 4,    // fubgun style: reroll remnants whose longest reward has at most this many runes
    keepFrom: 6,      // fubgun style: never reroll remnants whose longest reward has at least this many
    keepCarryBonus: 0.4, // fubgun style: keep a short remnant whose pick newly carries a rune with at least this bonus (S tier: Opulent, Power, Death, Bond), unless a reroll is worth more
  };

  const pop = v => { v = v - ((v >>> 1) & 0x55555555); v = (v & 0x33333333) + ((v >>> 2) & 0x33333333); return (((v + (v >>> 4)) & 0x0f0f0f0f) * 0x01010101) >>> 24; };
  const round = (v, d = 2) => Math.round(v * 10 ** d) / 10 ** d;

  // Remnants: {id, name, x, y, items:[{qty,item,runes,value}], carrySlots, pinned, rerolled}.
  // Samples (optional): other rolls seen, {owner, items, carrySlots}.
  function plan(remnants, start, options, samples) {
    const opt = Object.assign({}, DEFAULTS, options);
    // A totem ({totem: true, boost: 0.15}) has no rewards: blowing it up raises the loot of
    // everything dug up after it by that fraction. Boosts from several totems add up.
    const usable = remnants.filter(r => r.totem ? r.boost > 0 : r.items.some(it => it.runes.length));
    const n = usable.length;
    if (!start) start = null;
    const empty = { steps: [], total: 0, lootDiv: 0, rewardDiv: 0, pathLength: 0, unplanned: remnants.filter(r => !r.totem).map(r => r.name), skippedTotems: [], advice: [] };
    if (!usable.some(r => !r.totem)) return empty;

    // Rune names -> bit positions, split over two 32-bit words.
    const index = new Map();
    const bit = name => { const k = name.toLowerCase(); if (!index.has(k)) index.set(k, index.size); return index.get(k); };
    const compile = (r, usePin) => {
      const slots = r.carrySlots ? r.carrySlots : [0];
      let items = r.items.map((it, i) => ({ it, i })).filter(o => o.it.runes.length);
      if (usePin && r.pinned != null && items.some(o => o.i === r.pinned)) items = items.filter(o => o.i === r.pinned);
      if (usePin && opt.style === "fubgun" && r.pinned == null && items.length) {
        const longest = Math.max(...items.map(o => o.it.runes.length));
        items = items.filter(o => o.it.runes.length === longest || (o.it.value || 0) >= opt.keepDiv);
      }
      return items.map(({ it, i }) => {
        const own = [0, 0], carry = [0, 0];
        it.runes.forEach((name, s) => {
          const b = bit(name); own[b >> 5] |= 1 << (b & 31);
          if (slots.includes(s)) carry[b >> 5] |= 1 << (b & 31);
        });
        return { itemIndex: i, own, carry, len: it.runes.length, value: it.value || 0 };
      });
    };
    const node = usable.map(r => r.totem
      ? { r, totem: true, choices: [{ itemIndex: -1, own: [0, 0], carry: [0, 0], len: 0, value: 0, boost: r.boost }] }
      : { r, choices: compile(r, true) });
    const pool = (samples || []).map(s => ({ owner: s.owner, choices: compile(s, false) })).filter(s => s.choices.length);

    // Compiled per remnant, since which runes carry on depends on that remnant's slots.
    const rollsFor = new Map((opt.rolls || []).length >= opt.minSamples
      ? node.filter(x => !x.totem).map(x => [x.r.id, compile({ items: opt.rolls, carrySlots: x.r.carrySlots }, false)]) : []);

    const names = [...index.keys()];
    const bonusOf = names.map(k => opt.bonus[k] || 0);
    const count = (lo, hi) => pop(lo) + pop(hi);
    const bonus = (lo, hi) => { let b = 0; for (let i = 0; i < names.length; i++) if ((i < 32 ? lo >>> i : hi >>> (i - 32)) & 1) b += bonusOf[i]; return b; };
    const lootAt = (clo, chi, c) => { const lo = clo | c.own[0], hi = chi | c.own[1]; return count(lo, hi) * (1 + bonus(lo, hi)); };
    const diggers = node.filter(x => !x.totem);
    const avgLen = diggers.reduce((s, x) => s + Math.max(...x.choices.map(c => c.len)), 0) / diggers.length;
    const cost = opt.legCost
      ? (from, to) => opt.legCost(from === start ? null : from.id, to.id)
      : (from, to) => (from ? Math.hypot(from.x - to.x, from.y - to.y) : 0);
    // Can these remnants (a bit mask) all be caught by one explosive? True when the smallest
    // circle around them is no bigger than the blast. The explosive then sits at its centre,
    // so two remnants up to two radii apart can share one.
    const shareCache = new Map();
    const canShare = mask => {
      if (!opt.blast) return false;
      if (!shareCache.has(mask)) {
        const pts = node.filter((_, i) => mask & (1 << i)).map(x => x.r);
        shareCache.set(mask, enclosingRadius(pts) <= opt.blast * opt.shareMargin + 1e-6);
      }
      return shareCache.get(mask);
    };
    // Leg costs never change during the search, so work them out once.
    const price = opt.hop ? (from, to) => opt.hop.dist(from === start ? null : from.id, to.id) : cost;
    const startCost = node.map(x => price(start, x.r));
    const legs = node.map(a => node.map(b => (a === b ? 0 : price(a.r, b.r))));
    const near = opt.blast * opt.catchMargin;

    // Beam search over orders and reward picks. k = divines per loot unit, useValue = count reward prices.
    // A fixed order, as indexes into node; ids that are not plannable are skipped.
    const wanted = opt.order ? opt.order.map(id => node.findIndex(x => x.r.id === id)).filter(i => i >= 0) : null;
    function search(k, useValue, budget, fixed, noTotems) {
      // group: the remnants caught by the latest explosive.
      let beam = [{ mask: 0, last: -1, group: 0, clo: 0, chi: 0, boost: 0, score: 0, path: 0, prev: null, pick: null, loot: 0, short: 0 }];
      let best = null;
      for (let depth = 0; depth < (fixed ? fixed.length : n); depth++) {
        const next = new Map();
        for (const s of beam) {
          for (let j = 0; j < n; j++) {
            if (s.mask & (1 << j)) continue;
            if (fixed && fixed[depth] !== j) continue;
            if (noTotems && node[j].totem) continue;
            const shared = s.last >= 0 && canShare(s.group | (1 << j));
            let leg = shared ? 0 : s.last < 0 ? startCost[j] : legs[s.last][j], short = 0;
            if (opt.hop && isFinite(leg)) {
              if (shared) short = legs[s.last][j] / 2;       // the charge stands in the middle
              else {
                const way = leg + s.short;
                leg = Math.max(s.last < 0 ? 1 : 0, Math.ceil((way - near) / opt.hop.reach - 1e-9));
                short = Math.max(0, way - leg * opt.hop.reach);
              }
            }
            const group = shared || (leg === 0 && opt.hop) ? s.group | (1 << j) : 1 << j;
            if (!isFinite(leg)) continue;  // walled off
            const path = s.path + leg;
            if (budget && path > budget) continue;
            for (const c of node[j].choices) {
              const loot = c.boost ? 0 : lootAt(s.clo, s.chi, c) * (1 + s.boost);
              const t = { mask: s.mask | (1 << j), last: j, group, clo: s.clo | c.carry[0], chi: s.chi | c.carry[1], boost: s.boost + (c.boost || 0),
                          score: s.score + k * loot + (useValue ? c.value - opt.chargeCost * leg - opt.waveCost * c.len : 0), path, leg, prev: s, pick: c, loot, short };
              const key = t.mask + ":" + j + ":" + group + ":" + t.clo + ":" + t.chi;
              const old = next.get(key);
              if (!old || t.score > old.score || (t.score === old.score && (t.path < old.path || t.path === old.path && t.short < old.short))) next.set(key, t);
            }
          }
        }
        if (!next.size) break;
        const left = Math.max(0, diggers.length - depth - 1);
        // Rank by value so far plus a rough estimate of what the carried runes will earn later.
        const rank = t => t.score + k * left * (count(t.clo, t.chi) + avgLen) * (1 + bonus(t.clo, t.chi)) * (1 + t.boost) - t.path * 1e-9;
        beam = [...next.values()].sort((a, b) => rank(b) - rank(a)).slice(0, opt.beam);
        for (const t of beam) if (!best || t.score > best.score || (t.score === best.score && t.path < best.path)) best = t;
      }
      const chain = [];
      for (let s = best; s && s.prev; s = s.prev) chain.unshift(s);
      return chain;
    }

    // Calibrate: a runes-only plan of the whole map, with no charge limit, is worth mapLootDiv
    // divines of monster loot. The limit must not move this yardstick.
    // Totems are left out of the yardstick too, so a totem's boost shows up as extra loot.
    const lootOnly = search(1, false, 0, null, true).reduce((s, x) => s + x.loot, 0);
    const k = lootOnly ? opt.mapLootDiv / lootOnly : 0;
    let chain = search(k, true, opt.maxPath, wanted);
    // The search can overlook a totem that costs little or nothing (one inside a remnant's
    // blast, say), because a totem earns nothing at the moment it is visited. So try each
    // unused totem at every place in the route and keep whatever improves the plan.
    if (!wanted && chain.length) {
      const scoreOf = c => (c.length ? c[c.length - 1].score : -Infinity);
      for (let improved = true; improved;) {
        improved = false;
        const used = chain.map(s => s.last);
        for (let j = 0; j < n; j++) {
          if (!node[j].totem || used.includes(j)) continue;
          for (let at = 0; at <= used.length; at++) {
            const order = used.slice(0, at).concat(j, used.slice(at));
            const tried = search(k, true, opt.maxPath, order);
            if (tried.length === order.length && scoreOf(tried) > scoreOf(chain) + 1e-9) { chain = tried; improved = true; }
          }
          if (improved) break;
        }
      }
    }

    // Value of a fixed sequence of picks.
    const evalSeq = seq => { let clo = 0, chi = 0, boost = 0, v = 0; for (const c of seq) { if (c.boost) { boost += c.boost; continue; } v += k * lootAt(clo, chi, c) * (1 + boost) + c.value - opt.waveCost * c.len; clo |= c.carry[0]; chi |= c.carry[1]; } return v; };
    const picks = chain.map(s => s.pick);
    const total = evalSeq(picks);

    const toNames = (lo, hi) => names.filter((_, i) => (i < 32 ? lo >>> i : hi >>> (i - 32)) & 1).map(x => x[0].toUpperCase() + x.slice(1));
    const steps = chain.map((s, i) => {
      const r = node[s.last].r, item = r.items[s.pick.itemIndex];
      if (node[s.last].totem) return {
        order: i + 1, id: r.id, name: r.name, x: r.x, y: r.y, itemIndex: -1, totem: true,
        reward: `+${Math.round(r.boost * 100)}% loot from here on`, runes: [], adds: [], active: 0,
        lootDiv: round(total - evalSeq(picks.filter((_, q) => q !== i))), rewardDiv: 0, priced: true, leg: s.leg,
      };
      return {
        order: i + 1, id: r.id, name: r.name, x: r.x, y: r.y, itemIndex: s.pick.itemIndex,
        reward: `${item.qty}x ${item.item}`, runes: item.runes,
        adds: toNames(s.clo & ~s.prev.clo, s.chi & ~s.prev.chi),
        active: count(s.prev.clo | s.pick.own[0], s.prev.chi | s.pick.own[1]),
        lootDiv: round(k * s.loot), rewardDiv: round(s.pick.value), priced: item.value != null, leg: s.leg, waves: s.pick.len,
      };
    });

    // Reroll verdicts: this remnant's worth in the plan against other rolls put in its place.
    const advice = chain.map((s, p) => {
      const r = node[s.last].r;
      if (node[s.last].totem) return null;
      const without = evalSeq(picks.filter((_, i) => i !== p));
      const worth = total - without;
      const withPick = c => { const seq = picks.slice(); seq[p] = c; return evalSeq(seq) - without; };
      const mean = list => list.reduce((t, v) => t + v, 0) / list.length;
      const rolls = rollsFor.get(r.id), others = pool.filter(x => x.owner !== r.id);
      const typical = rolls ? mean(rolls.map(withPick))
        : others.length >= opt.minSamples ? mean(others.map(o => mean(o.choices.map(withPick)))) : null;
      const gain = typical == null ? null : typical - worth - opt.rerollCost;
      const real = r.items.filter(it => it.runes.length);
      const longest = Math.max(...real.map(it => it.runes.length)), top = Math.max(...real.map(it => it.value || 0));
      // Good runes this pick carries on that nothing earlier in the plan already carries.
      const newGood = toNames(s.pick.carry[0] & ~s.prev.clo, s.pick.carry[1] & ~s.prev.chi)
        .filter(n => (opt.bonus[n.toLowerCase()] || 0) >= opt.keepCarryBonus);
      const fubgun = opt.style === "fubgun", sums = typical == null ? "" : `; worth ${round(worth)} div here, a random roll ${round(typical)}`;
      let verdict = "keep", why;
      if (r.rerolled) why = "already rerolled, and a remnant can only be rerolled once";
      else if (r.pinned != null && !r.chosen) why = "you pinned a reward here";
      else if (fubgun && top >= opt.keepDiv) why = `has a reward worth ${round(top)} div`;
      else if (fubgun && longest >= opt.keepFrom) why = `long remnant (${longest} runes)` + sums;
      else if (fubgun && newGood.length && (typical == null || worth >= typical + opt.rerollCost))
        why = `carries on ${newGood.join(", ")}, new to the plan here` + sums;
      else if (fubgun && longest <= opt.rerollUpTo) { verdict = "reroll"; why = `short remnant (${longest} runes)` + sums; }
      else if (typical == null) why = `worth ${round(worth)} div here; too few other rolls seen to judge a reroll`;
      else if (gain > 0) { verdict = "reroll"; why = `worth ${round(worth)} div here, a random roll ${round(typical)} div on average: about +${round(gain)} div after the reroll cost`; }
      else why = `worth ${round(worth)} div here, a random roll ${round(typical)} div on average` + (typical > worth ? ", less than the reroll costs" : "");
      return { id: r.id, name: r.name, verdict, why, worth: round(worth), typical: typical == null ? null : round(typical), rerolled: !!r.rerolled };
    }).filter(Boolean);

    const planned = new Set(steps.map(s => s.id));
    const rewardDiv = picks.reduce((s, c) => s + c.value, 0);
    const waves = picks.reduce((s, c) => s + c.len, 0), timeDiv = opt.waveCost * waves;
    return {
      steps, advice, total: round(total), rewardDiv: round(rewardDiv), lootDiv: round(total + timeDiv - rewardDiv), waves, timeDiv: round(timeDiv),
      pathLength: chain.length ? chain[chain.length - 1].path : 0, samples: pool.length,
      unplanned: remnants.filter(r => !r.totem && !planned.has(r.id)).map(r => r.name),
      skippedTotems: usable.filter(r => r.totem && !planned.has(r.id)).map(r => r.name),
    };
  }

  // Radius of the smallest circle containing all points (brute force; groups are tiny).
  function enclosingRadius(pts) {
    if (pts.length < 2) return 0;
    const fits = (cx, cy, r) => pts.every(p => Math.hypot(p.x - cx, p.y - cy) <= r + 1e-6);
    let best = Infinity;
    for (let i = 0; i < pts.length; i++) for (let j = i + 1; j < pts.length; j++) {
      const a = pts[i], b = pts[j], cx = (a.x + b.x) / 2, cy = (a.y + b.y) / 2, r = Math.hypot(a.x - b.x, a.y - b.y) / 2;
      if (r < best && fits(cx, cy, r)) best = r;
      for (let k = j + 1; k < pts.length; k++) {
        const c = pts[k], d = 2 * (a.x * (b.y - c.y) + b.x * (c.y - a.y) + c.x * (a.y - b.y));
        if (Math.abs(d) < 1e-9) continue;
        const ux = ((a.x * a.x + a.y * a.y) * (b.y - c.y) + (b.x * b.x + b.y * b.y) * (c.y - a.y) + (c.x * c.x + c.y * c.y) * (a.y - b.y)) / d;
        const uy = ((a.x * a.x + a.y * a.y) * (c.x - b.x) + (b.x * b.x + b.y * b.y) * (a.x - c.x) + (c.x * c.x + c.y * c.y) * (b.x - a.x)) / d;
        const cr = Math.hypot(a.x - ux, a.y - uy);
        if (cr < best && fits(ux, uy, cr)) best = cr;
      }
    }
    return best;
  }

  // Can this remnant's reroll be decided on sight, whatever else is on the map? True only when no route
  // could make plan() above say "keep": short, no reward worth keeping, no rune that is kept for carrying.
  // More rewards than it really has (read off its rune bar) can only turn a yes into a no.
  function surelyReroll(r, options) {
    const opt = Object.assign({}, DEFAULTS, options), items = r.items || [];
    if (opt.style !== "fubgun" || r.rerolled || r.pinned != null || !items.length || items.some(it => !it.runes.length)) return false;
    return items.every(it => it.runes.length <= opt.rerollUpTo && (it.value || 0) < opt.keepDiv
      && !it.runes.some((n, i) => (!r.carrySlots || r.carrySlots.includes(i)) && (opt.bonus[n.toLowerCase()] || 0) >= opt.keepCarryBonus));
  }

  return { plan, surelyReroll, DEFAULTS };
});
