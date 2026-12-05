/** Bounded HU training policy. These are theory-based approximations, never GTO EVs. */
import {
  DistributionPolicyEngine,
  type PolicyContext,
  type PolicyAction,
  type RangeOptions,
  type RangeResult,
  type DistributionResult,
  type LegalAction,
} from "./index.ts";
import {
  publicPolicyFacts,
  livePolicyContext,
  type PublicObservation,
} from "./live.ts";

export type PracticalProfile = {
  version: "hu-practical/1";
  equitySamples: number;
  openBb: number;
  threeBetMultiplier: number;
  betPotFractions: [number, number, number];
  realization: [number, number, number, number];
  valueEquity: number;
  transitionWidth: number;
  humanActionNoise: number;
  bluffEquity: number;
  bluffWidth: number;
  bluffWeight: number;
  improvementAggression: number;
  openEquity: number;
  openAggression: number;
  outOfPositionPenalty: number;
};
export type PracticalRow = {
  frequencies: number[];
  equity: number;
  standardError: number;
  improvementProbability?: number;
};
export type PracticalSnapshot = {
  context: PolicyContext;
  observation: PublicObservation;
  sourceHash: string;
  profile: PracticalProfile;
  ranges: [Record<string, number>, Record<string, number>];
  actions: PolicyAction[];
  rows: Record<string, PracticalRow>;
};
const contextKey = (c: PolicyContext) =>
  JSON.stringify([
    c.players,
    c.position,
    c.startingStacks,
    c.smallBlind,
    c.bigBlind,
    c.board,
    c.path.map((a) => [a.position, a.kind, a.amount ?? null]),
    c.sourceHash ?? null,
    c.postflopStateHash ?? null,
  ]);
const ranks = "23456789TJQKA",
  suits = "cdhs";
export const practicalCards = [...ranks].flatMap((r) =>
  [...suits].map((s) => r + s),
);
export const practicalCombos = practicalCards.flatMap((a, i) =>
  practicalCards.slice(i + 1).map((b) => [a, b].sort().join("")),
);
export const practicalCombo = (cards: readonly string[]) =>
  [...cards].sort().join("");
const cardId = (card: string) => {
  if (!/^[2-9TJQKA][cdhs]$/.test(card)) throw Error("invalid card");
  return ranks.indexOf(card[0]) * 4 + suits.indexOf(card[1]);
};
const encode = (category: number, kickers: number[]) => {
  let value = category;
  for (let i = 0; i < 5; i++) value = value * 15 + (kickers[i] ?? 0);
  return value;
};
function straight(mask: number) {
  for (let high = 14; high >= 6; high--)
    if (((mask >> (high - 4)) & 31) === 31) return high;
  return (mask & ((1 << 14) | (1 << 5) | (1 << 4) | (1 << 3) | (1 << 2))) ===
    ((1 << 14) | (1 << 5) | (1 << 4) | (1 << 3) | (1 << 2))
    ? 5
    : 0;
}
/** Exact 5-7 card showdown order, including wheel, double trips and board chops. */
export function practicalRank(ids: readonly number[]): number {
  const count = new Uint8Array(15),
    suitCount = new Uint8Array(4),
    suitMask = new Uint16Array(4);
  let mask = 0;
  for (const id of ids) {
    const r = (id >> 2) + 2,
      s = id & 3;
    count[r]++;
    suitCount[s]++;
    suitMask[s] |= 1 << r;
    mask |= 1 << r;
  }
  const top = (m: number, n: number) => {
    const out: number[] = [];
    for (let r = 14; r >= 2 && out.length < n; r--)
      if (m & (1 << r)) out.push(r);
    return out;
  };
  let flush = 0;
  for (let s = 0; s < 4; s++)
    if (suitCount[s] >= 5) {
      const sf = straight(suitMask[s]);
      if (sf) return encode(8, [sf]);
      flush = suitMask[s];
    }
  const groups: number[][] = [[], [], [], [], []];
  for (let r = 14; r >= 2; r--) if (count[r]) groups[count[r]].push(r);
  if (groups[4].length)
    return encode(7, [groups[4][0], ...top(mask & ~(1 << groups[4][0]), 1)]);
  if (groups[3].length && (groups[3].length > 1 || groups[2].length))
    return encode(6, [
      groups[3][0],
      Math.max(groups[3][1] ?? 0, groups[2][0] ?? 0),
    ]);
  if (flush) return encode(5, top(flush, 5));
  const st = straight(mask);
  if (st) return encode(4, [st]);
  if (groups[3].length)
    return encode(3, [groups[3][0], ...top(mask & ~(1 << groups[3][0]), 2)]);
  if (groups[2].length > 1)
    return encode(2, [
      groups[2][0],
      groups[2][1],
      ...top(mask & ~(1 << groups[2][0]) & ~(1 << groups[2][1]), 1),
    ]);
  if (groups[2].length)
    return encode(1, [groups[2][0], ...top(mask & ~(1 << groups[2][0]), 3)]);
  return encode(0, top(mask, 5));
}
export const practicalHandRank = (cards: readonly string[]) => {
  if (
    cards.length < 5 ||
    cards.length > 7 ||
    new Set(cards).size !== cards.length
  )
    throw Error("invalid evaluation cards");
  return practicalRank(cards.map(cardId));
};
function generator(seed: string) {
  let state = 2166136261;
  for (const c of seed) state = Math.imul(state ^ c.charCodeAt(0), 16777619);
  return () => {
    state += 0x6d2b79f5;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
export function practicalEquity(
  own: readonly string[],
  board: readonly string[],
  opponent: Readonly<Record<string, number>>,
  samples: number,
  seed: string,
) {
  if (
    ![0, 3, 4, 5].includes(board.length) ||
    !Number.isInteger(samples) ||
    samples < 1 ||
    samples > 65536
  )
    throw Error("invalid equity sample/board domain");
  const dead = new Set([...own, ...board]),
    ownIds = own.map(cardId),
    boardIds = board.map(cardId);
  if (own.length !== 2 || dead.size !== own.length + board.length)
    throw Error("invalid own/public cards");
  const entries = Object.entries(opponent).filter(
    ([c, w]) => w > 0 && !dead.has(c.slice(0, 2)) && !dead.has(c.slice(2)),
  );
  const mass = entries.reduce((n, [, w]) => n + w, 0);
  if (!mass || !Number.isFinite(mass))
    throw Error("no compatible opponent hypothesis");
  if (board.length === 5) {
    const ours = practicalRank([...ownIds, ...boardIds]);
    let value = 0;
    for (const [c, w] of entries) {
      const theirs = practicalRank([
        cardId(c.slice(0, 2)),
        cardId(c.slice(2)),
        ...boardIds,
      ]);
      value += w * (ours > theirs ? 1 : ours === theirs ? 0.5 : 0);
    }
    return {
      equity: value / mass,
      standardError: 0,
      improvementProbability: 0,
    };
  }
  const random = generator(seed),
    cumulative: number[] = [];
  let sum = 0;
  for (const [, w] of entries) cumulative.push((sum += w));
  let value = 0,
    improvement = 0,
    squares = 0;
  const madeCategory =
    board.length >= 3
      ? Math.floor(practicalRank([...ownIds, ...boardIds]) / 15 ** 5)
      : 8;
  for (let n = 0; n < samples; n++) {
    const pick = random() * mass;
    let low = 0,
      high = cumulative.length - 1;
    while (low < high) {
      const mid = (low + high) >> 1;
      if (cumulative[mid] < pick) low = mid + 1;
      else high = mid;
    }
    const h = entries[low][0],
      other = [cardId(h.slice(0, 2)), cardId(h.slice(2))];
    const used = new Set([...ownIds, ...boardIds, ...other]),
      runout = [...boardIds];
    while (runout.length < 5) {
      const c = Math.floor(random() * 52);
      if (!used.has(c)) {
        used.add(c);
        runout.push(c);
      }
    }
    const a = practicalRank([...ownIds, ...runout]),
      b = practicalRank([...other, ...runout]),
      win = a > b ? 1 : a === b ? 0.5 : 0;
    value += win;
    squares += win * win;
    if (
      win > 0 &&
      madeCategory < 4 &&
      Math.floor(a / 15 ** 5) >= 4 &&
      a > practicalRank(runout)
    )
      improvement += win;
  }
  const equity = value / samples;
  return {
    equity,
    improvementProbability: improvement / samples,
    standardError: Math.sqrt(
      Math.max(0, squares / samples - equity * equity) / samples,
    ),
  };
}
const clip = (x: number) => Math.max(0, Math.min(1, x));
const sigmoid = (x: number) =>
  1 / (1 + Math.exp(-Math.max(-35, Math.min(35, x))));
export function validatePracticalProfile(p: PracticalProfile) {
  if (
    p.version !== "hu-practical/1" ||
    !Number.isInteger(p.equitySamples) ||
    p.equitySamples < 16 ||
    p.equitySamples > 512 ||
    !Number.isFinite(p.openBb) ||
    p.openBb < 2 ||
    p.openBb > 4 ||
    !Number.isFinite(p.threeBetMultiplier) ||
    p.threeBetMultiplier < 2 ||
    p.threeBetMultiplier > 5 ||
    p.betPotFractions.length !== 3 ||
    p.betPotFractions.some((x) => !Number.isFinite(x) || x < 0.1 || x > 2) ||
    p.realization.length !== 4 ||
    p.realization.some((x) => !Number.isFinite(x) || x <= 0 || x > 1) ||
    !Number.isFinite(p.valueEquity) ||
    p.valueEquity < 0.55 ||
    p.valueEquity > 0.95 ||
    !Number.isFinite(p.transitionWidth) ||
    p.transitionWidth < 0.01 ||
    p.transitionWidth > 0.2 ||
    !Number.isFinite(p.humanActionNoise) ||
    p.humanActionNoise < 0 ||
    p.humanActionNoise > 0.2 ||
    ![
      p.bluffEquity,
      p.bluffWidth,
      p.bluffWeight,
      p.improvementAggression,
      p.openEquity,
      p.openAggression,
      p.outOfPositionPenalty,
    ].every((x) => Number.isFinite(x) && x >= 0 && x <= 1) ||
    p.bluffWidth <= 0
  )
    throw Error("invalid practical profile");
}
/** One compact action menu, with exact rules and effective raise-to boundaries. */
export function practicalMenu(
  raw: PublicObservation,
  p: PracticalProfile,
): PolicyAction[] {
  const s = publicPolicyFacts(raw),
    position = s.actor === s.dealerSeat ? "BTN/SB" : "BB",
    actions: PolicyAction[] = [];
  for (const a of s.legal)
    if (a.kind !== "raise") actions.push({ position, kind: a.kind });
  const r = s.legal.find((a) => a.kind === "raise");
  if (r) {
    const other = 1 - s.actor,
      call = Math.max(
        0,
        Math.min(s.bets[other], s.bets[s.actor] + s.stacks[s.actor]) -
          s.bets[s.actor],
      );
    const effectiveMax = Math.min(r.max!, s.bets[other] + s.stacks[other]);
    let size =
      s.street === 0
        ? s.history.some((e) => e.street === 0 && e.kind === "raise")
          ? Math.max(...s.bets) * p.threeBetMultiplier
          : p.openBb * s.bigBlind
        : Math.max(...s.bets) +
          p.betPotFractions[s.street - 1] * (s.pot + call);
    size = Math.min(
      r.max!,
      Math.max(r.min!, Math.min(effectiveMax, Math.round(size))),
    );
    actions.push({ position, kind: "raise", amount: size });
  }
  return actions;
}
/** Heuristic distribution from range equity, price and a polarized sizing prior.
 * No action EV is emitted: future response/value assumptions are not a solver. */
export function practicalFrequencies(
  s: PublicObservation,
  p: PracticalProfile,
  actions: PolicyAction[],
  e: { equity: number; standardError: number; improvementProbability?: number },
) {
  const other = 1 - s.actor,
    call = Math.max(
      0,
      Math.min(s.bets[other], s.bets[s.actor] + s.stacks[s.actor]) -
        s.bets[s.actor],
    );
  const excess = Math.max(
    0,
    s.bets[other] - (s.bets[s.actor] + s.stacks[s.actor]),
  );
  const pot = s.pot - excess,
    odds = call / (pot + call),
    allIn = call >= s.stacks[s.actor] || s.stacks[other] === 0;
  const width = Math.max(p.transitionWidth, e.standardError),
    realized =
      e.equity *
      (allIn
        ? 1
        : Math.max(
            0.1,
            p.realization[s.street] -
              (s.actor !== s.dealerSeat ? p.outOfPositionPenalty : 0),
          ));
  let continueFrequency = call ? sigmoid((realized - odds) / width) : 1;
  if (call && allIn && e.equity - 2 * e.standardError > odds)
    continueFrequency = 1;
  if (call && e.equity === 1 && e.standardError === 0) continueFrequency = 1;
  const raise = actions.find((a) => a.kind === "raise"),
    value = sigmoid((e.equity - p.valueEquity) / width);
  let aggression = 0;
  if (raise) {
    const extra =
        Math.min(raise.amount!, s.bets[other] + s.stacks[other]) -
        Math.max(...s.bets),
      fraction = Math.max(0, extra) / Math.max(1, pot + call);
    // B/(P+B) is the bluff:value ratio in the polarized river model;
    // here it only controls a heuristic bluff budget, not a general equilibrium claim.
    const bluffRatio = fraction / (1 + fraction),
      weak = clip((p.bluffEquity - e.equity) / p.bluffWidth);
    const drawPotential =
      s.street > 0 && s.street < 3 ? (e.improvementProbability ?? 0) : 0;
    aggression = clip(
      value +
        bluffRatio * p.bluffWeight * weak +
        p.improvementAggression * drawPotential,
    );
    if (call) aggression *= value;
    if (
      s.street === 0 &&
      !s.history.some((a) => a.street === 0 && a.kind === "raise")
    )
      aggression = clip(
        sigmoid((e.equity - p.openEquity) / width) * p.openAggression,
      );
  }
  const frequencies = actions.map((a) =>
    a.kind === "fold"
      ? 1 - continueFrequency
      : a.kind === "raise"
        ? continueFrequency * aggression
        : continueFrequency * (1 - aggression),
  );
  const sum = frequencies.reduce((a, b) => a + b, 0);
  if (!(sum > 0)) throw Error("empty practical distribution");
  return frequencies.map((x) => x / sum);
}
export function preparePracticalSnapshot(options: {
  context: PolicyContext;
  observation: PublicObservation;
  ranges: PracticalSnapshot["ranges"];
  sourceHash: string;
  profile: PracticalProfile;
}) {
  validatePracticalProfile(options.profile);
  if (
    !/^[0-9a-f]{64}$/.test(options.sourceHash) ||
    !options.context.postflopStateHash ||
    contextKey(options.context) !==
      contextKey(
        livePolicyContext(
          options.observation,
          options.context.sourceHash,
          options.context.postflopStateHash,
        ),
      )
  )
    throw Error("practical context/public ledger mismatch");
  for (const range of options.ranges)
    for (const [c, w] of Object.entries(range))
      if (
        !/^(?:[2-9TJQKA][cdhs]){2}$/.test(c) ||
        c.slice(0, 2) === c.slice(2) ||
        !Number.isFinite(w) ||
        w < 0 ||
        w > 1
      )
        throw Error("invalid practical range");
  const s = publicPolicyFacts(options.observation),
    actions = practicalMenu(s, options.profile),
    rows: PracticalSnapshot["rows"] = {},
    role = s.actor === s.dealerSeat ? 1 : 0,
    board = new Set(s.board),
    ranges = options.ranges.map((r) =>
      Object.fromEntries(
        Object.entries(r).filter(
          ([c, w]) =>
            w > 0 && !board.has(c.slice(0, 2)) && !board.has(c.slice(2)),
        ),
      ),
    ) as PracticalSnapshot["ranges"];
  for (const combo of practicalCombos) {
    if (board.has(combo.slice(0, 2)) || board.has(combo.slice(2))) continue;
    if (
      !Object.entries(ranges[1 - role]).some(
        ([c, w]) =>
          w > 0 &&
          !c.includes(combo.slice(0, 2)) &&
          !c.includes(combo.slice(2)),
      )
    )
      continue;
    const e = practicalEquity(
      [combo.slice(0, 2), combo.slice(2)],
      s.board,
      ranges[1 - role],
      options.profile.equitySamples,
      `${options.context.postflopStateHash}/${combo}`,
    );
    rows[combo] = {
      ...e,
      frequencies: practicalFrequencies(s, options.profile, actions, e),
    };
  }
  return { ...options, observation: s, ranges, actions, rows };
}
export class PracticalPolicyEngine extends DistributionPolicyEngine {
  readonly id = "theory-practical/1";
  constructor(
    private read: (c: PolicyContext) => PracticalSnapshot | undefined,
  ) {
    super();
  }
  private snapshot(c: PolicyContext) {
    const safe: PolicyContext = {
      players: c.players,
      position: c.position,
      startingStacks: [...c.startingStacks],
      smallBlind: c.smallBlind,
      bigBlind: c.bigBlind,
      board: [...c.board],
      path: c.path.map((a) => ({
        position: a.position,
        kind: a.kind,
        ...(a.kind === "raise" ? { amount: a.amount } : {}),
      })),
      postflopStateHash: c.postflopStateHash,
      sourceHash: c.sourceHash,
    };
    const s = this.read(safe);
    if (!s || contextKey(s.context) !== contextKey(safe))
      throw Error("practical public state differs");
    return s;
  }
  range(c: PolicyContext, o: RangeOptions): RangeResult {
    try {
      const s = this.snapshot(c),
        position = o.position ?? c.position;
      return {
        status: "available",
        weights: s.ranges[position === "BB" ? 0 : 1],
        approximate: true,
        adjustments: ["理论近似范围模型，不用于严格EV评分"],
        path: c.path,
        source: {
          hash: s.sourceHash,
          name: "HU理论近似",
          depthBb: Math.min(...c.startingStacks) / c.bigBlind,
        },
      };
    } catch (e) {
      return {
        status: "unavailable",
        approximate: true,
        adjustments: [],
        path: c.path,
        reason: (e as Error).message,
      };
    }
  }
  distribution(
    c: PolicyContext,
    cards: readonly string[],
    legal?: readonly LegalAction[],
  ): DistributionResult {
    try {
      const s = this.snapshot(c),
        r = s.rows[practicalCombo(cards)];
      if (!r) throw Error("practical own hand unavailable");
      if (
        legal &&
        s.actions.some(
          (a) =>
            !legal.some(
              (l) =>
                l.kind === a.kind &&
                (a.kind !== "raise" ||
                  (a.amount! >= l.min! && a.amount! <= l.max!)),
            ),
        )
      )
        throw Error("practical menu illegal");
      return {
        status: "available",
        source: {
          hash: s.sourceHash,
          name: "HU理论近似（无GTO EV评分）",
          depthBb: Math.min(...c.startingStacks) / c.bigBlind,
        },
        actions: s.actions.map((action, i) => ({
          action,
          frequency: r.frequencies[i],
        })),
      };
    } catch (e) {
      return { status: "unavailable", reason: (e as Error).message };
    }
  }
}
