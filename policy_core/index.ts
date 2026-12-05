/** Public fixed-table policy port. No I/O, hidden-state lookup or legacy fallback. */
export type Position = "BB" | "BTN/SB";
export type PolicyAction = {
  position: Position;
  kind: "fold" | "check" | "call" | "raise";
  amount?: number;
};
export type PolicyContext = {
  players: 2 | 6;
  position: Position;
  startingStacks: number[];
  smallBlind: number;
  bigBlind: number;
  board: string[];
  path: PolicyAction[];
  sourceHash?: string;
  /** Hash of the complete current public ledger/history, never private or future cards. */
  postflopStateHash?: string;
};
export type Context = PolicyContext;
export type PolicyRow = { frequencies: number[]; actionEvBb?: number[] };
export type PolicyNode = {
  path: PolicyAction[];
  actor: Position;
  actions: PolicyAction[];
  rows: Record<string, PolicyRow>;
  validation?: { status: string };
};
export type PolicyPack = {
  name: string;
  id: string;
  source: { kind: string; model?: unknown; quality?: string };
  rules: {
    players: number;
    stackCentibb: number;
    smallBlind: number;
    bigBlind: number;
    ante: number;
    rake: string;
    objective: string;
  };
  rootRanges: [Record<string, number>, Record<string, number>];
  nodes: PolicyNode[];
};
export type PolicySource = { hash: string; pack: PolicyPack };
export type SourceIdentity = { hash: string; name: string; depthBb: number };
export type PolicyModelEvidence = {
  scope: "given-range-discrete-tree";
  model: string;
  inputHash: string;
  solutionHash: string;
  exploitabilityBb: number;
  targetExploitabilityBb: number;
  conditionalEv?: "unavailable-zero-opponent-reach";
};
export type RangeOptions = {
  allowApproximateDepth: boolean;
  allowActionTemplate?: boolean;
  /** Query either player's reach at the SAME public node; does not change actor. */
  position?: Position;
};
export type RangeResult = {
  model?: PolicyModelEvidence;
  status: "available" | "unavailable";
  weights?: Record<string, number>;
  actualDepthBb?: number;
  source?: SourceIdentity;
  approximate: boolean;
  adjustments: string[];
  path: PolicyAction[];
  reason?: string;
  canUseActionTemplate?: boolean;
};
export type LegalAction = {
  kind: PolicyAction["kind"];
  position?: Position;
  amount?: number;
  min?: number;
  max?: number;
};
export type ActionFrequency = {
  action: PolicyAction;
  frequency: number;
  evBb?: number;
};
export type DistributionResult = {
  model?: PolicyModelEvidence;
  status: "available" | "unavailable";
  source?: SourceIdentity;
  actions?: ActionFrequency[];
  reason?: string;
};
export type DecisionResult = DistributionResult & {
  selectedAction?: PolicyAction;
  frequency?: number;
};
export type ComparisonResult = {
  model?: PolicyModelEvidence;
  status: "available" | "unavailable" | "uncovered";
  source?: SourceIdentity;
  actions?: ActionFrequency[];
  frequency?: number;
  chosenEvBb?: number;
  bestEvBb?: number;
  gapBb?: number;
  reason?: string;
};
export interface PolicyEngine {
  readonly id: string;
  range(context: PolicyContext, options: RangeOptions): RangeResult;
  distribution(
    context: PolicyContext,
    ownCards: readonly string[],
    legal?: readonly LegalAction[],
  ): DistributionResult;
  decide(
    context: PolicyContext,
    ownCards: readonly string[],
    unitRandom: number,
    legal?: readonly LegalAction[],
  ): DecisionResult;
  compare(
    context: PolicyContext,
    ownCards: readonly string[],
    actualAction: PolicyAction,
  ): ComparisonResult;
}

const card = /^[2-9TJQKA][cdhs]$/;
const positiveInt = (n: number) => Number.isSafeInteger(n) && n > 0;
const sameUnits = (a: number, aBb: number, b: number, bBb: number) =>
  BigInt(a) * BigInt(bBb) === BigInt(b) * BigInt(aBb);
function mapAmount(a: number, tableBb: number, currentBb: number) {
  const numerator = BigInt(a) * BigInt(currentBb),
    denominator = BigInt(tableBb);
  if (numerator % denominator !== 0n)
    throw Error("noninteger action unit mapping");
  const value = Number(numerator / denominator);
  if (!positiveInt(value)) throw Error("unsafe action unit mapping");
  return value;
}
const role = (p: Position) => {
  if (p !== "BB" && p !== "BTN/SB") throw Error("invalid range position");
  return p === "BB" ? 0 : 1;
};
const key = (path: PolicyAction[]) =>
  JSON.stringify(path.map((a) => [a.position, a.kind, a.amount ?? null]));
const same = (a: PolicyAction, b: PolicyAction) => key([a]) === key([b]);
function combo(value: string) {
  const cards = [value.slice(0, 2), value.slice(2)];
  if (
    value.length !== 4 ||
    !cards.every((c) => card.test(c)) ||
    cards[0] === cards[1]
  )
    throw Error("invalid combo");
  return cards.sort().join("");
}
const split = (c: string) => [c.slice(0, 2), c.slice(2)];
const disjoint = (a: string, b: string) =>
  !split(a).some((c) => split(b).includes(c));
function checkAction(a: PolicyAction) {
  if (
    !["BB", "BTN/SB"].includes(a.position) ||
    !["fold", "check", "call", "raise"].includes(a.kind) ||
    (a.kind === "raise" ? !positiveInt(a.amount!) : a.amount !== undefined)
  )
    throw Error("invalid action or raise-to unit");
}
function checkContext(c: PolicyContext) {
  if (c.players !== 2) throw Error("native HU tables cannot cover sixmax");
  if (
    !["BB", "BTN/SB"].includes(c.position) ||
    c.startingStacks.length !== 2 ||
    !c.startingStacks.every(positiveInt) ||
    !positiveInt(c.bigBlind) ||
    !positiveInt(c.smallBlind) ||
    c.smallBlind * 2 !== c.bigBlind
  )
    throw Error("invalid public depth or blinds");
  if (
    ![0, 3, 4, 5].includes(c.board.length) ||
    !c.board.every((v) => card.test(v)) ||
    new Set(c.board).size !== c.board.length
  )
    throw Error("invalid current board");
  c.path.forEach(checkAction);
}
function qualified(n: PolicyNode) {
  if (n.validation && n.validation.status !== "qualified")
    throw Error("quality-insufficient public node");
}
function rowAt(n: PolicyNode, c: string, tolerance = 1e-9) {
  const row = n.rows[c];
  if (!row) throw Error("missing-row; never infer zero frequency");
  if (
    row.frequencies.length !== n.actions.length ||
    row.frequencies.some((p) => !Number.isFinite(p) || p < 0 || p > 1) ||
    Math.abs(row.frequencies.reduce((a, b) => a + b, 0) - 1) > tolerance
  )
    throw Error("invalid executable distribution");
  return row;
}
function normalize(s: PolicySource): PolicySource {
  const source = structuredClone(s),
    p = source.pack;
  if (!source.hash || p.source.kind === "synthetic-test")
    throw Error("unqualified synthetic or missing source identity");
  if (
    p.rules.players !== 2 ||
    !positiveInt(p.rules.stackCentibb) ||
    !positiveInt(p.rules.bigBlind) ||
    p.rules.smallBlind * 2 !== p.rules.bigBlind ||
    p.rules.ante !== 0 ||
    p.rules.rake !== "none" ||
    p.rules.objective !== "chipEV"
  )
    throw Error("unsupported source rules");
  const keys = new Set<string>();
  for (const range of p.rootRanges) {
    const canonical: Record<string, number> = {};
    for (const [c, w] of Object.entries(range)) {
      const k = combo(c);
      if (k in canonical || !Number.isFinite(w) || w < 0 || w > 1)
        throw Error("invalid source range");
      canonical[k] = w;
    }
    for (const k of Object.keys(range)) delete range[k];
    Object.assign(range, canonical);
  }
  for (const n of p.nodes) {
    n.path.forEach(checkAction);
    n.actions.forEach(checkAction);
    if (
      keys.has(key(n.path)) ||
      !n.actions.length ||
      new Set(n.actions.map((a) => key([a]))).size !== n.actions.length ||
      n.actions.some((a) => a.position !== n.actor)
    )
      throw Error("ambiguous source node or action");
    keys.add(key(n.path));
    const rows: Record<string, PolicyRow> = {};
    for (const [c, r] of Object.entries(n.rows)) {
      const k = combo(c);
      if (k in rows) throw Error("duplicate source combo");
      rows[k] = r;
    }
    n.rows = rows;
  }
  return source;
}

export abstract class DistributionPolicyEngine implements PolicyEngine {
  abstract readonly id: string;
  abstract range(c: PolicyContext, options: RangeOptions): RangeResult;
  abstract distribution(
    c: PolicyContext,
    ownCards: readonly string[],
    legal?: readonly LegalAction[],
  ): DistributionResult;
  decide(
    c: PolicyContext,
    cards: readonly string[],
    unitRandom: number,
    legal?: readonly LegalAction[],
  ): DecisionResult {
    if (!Number.isFinite(unitRandom) || unitRandom < 0 || unitRandom >= 1)
      return { status: "unavailable", reason: "random must be in [0,1)" };
    const d = this.distribution(c, cards, legal);
    if (d.status !== "available") return d;
    const target = unitRandom * d.actions!.reduce((s, a) => s + a.frequency, 0);
    let mass = 0;
    for (const a of d.actions!) {
      mass += a.frequency;
      if (target < mass)
        return {
          ...d,
          selectedAction: { ...a.action },
          frequency: a.frequency,
        };
    }
    return { status: "unavailable", reason: "empty executable distribution" };
  }
  compare(
    c: PolicyContext,
    cards: readonly string[],
    actual: PolicyAction,
  ): ComparisonResult {
    const d = this.distribution(c, cards);
    if (d.status !== "available") return d;
    const chosen = d.actions!.find((a) => same(a.action, actual));
    if (!chosen)
      return {
        ...d,
        status: "uncovered",
        reason: "actual action not in exact reference menu",
      };
    const r: ComparisonResult = { ...d, frequency: chosen.frequency };
    if (d.actions!.every((a) => Number.isFinite(a.evBb))) {
      r.chosenEvBb = chosen.evBb!;
      r.bestEvBb = Math.max(...d.actions!.map((a) => a.evBb!));
      const gap = r.bestEvBb - r.chosenEvBb;
      if (Number.isFinite(gap)) r.gapBb = gap;
    }
    return r;
  }
}

export class FixedTablePolicyEngine extends DistributionPolicyEngine {
  readonly id = "fixed-table/1";
  private readonly sources: PolicySource[];
  constructor(sources: readonly PolicySource[]) {
    super();
    this.sources = sources.map(normalize);
  }
  private select(c: PolicyContext, approximate: boolean) {
    checkContext(c);
    const depth = Math.min(...c.startingStacks) / c.bigBlind;
    const sources =
      c.sourceHash === undefined
        ? this.sources
        : this.sources.filter((s) => s.hash === c.sourceHash);
    const depths = sources.map(
      (s) => s.pack.rules.stackCentibb / s.pack.rules.bigBlind,
    );
    if (!depths.length) throw Error("no qualified reference sources");
    if (
      approximate &&
      (depth < Math.min(...depths) || depth > Math.max(...depths))
    )
      throw Error("depth outside reference domain");
    const source = [...sources]
      .sort(
        (a, b) =>
          Math.abs(a.pack.rules.stackCentibb / a.pack.rules.bigBlind - depth) -
            Math.abs(
              b.pack.rules.stackCentibb / b.pack.rules.bigBlind - depth,
            ) || a.pack.rules.stackCentibb - b.pack.rules.stackCentibb,
      )
      .find(
        (s) =>
          approximate ||
          (c.startingStacks[0] === c.startingStacks[1] &&
            sameUnits(
              s.pack.rules.stackCentibb,
              s.pack.rules.bigBlind,
              c.startingStacks[0],
              c.bigBlind,
            )),
      );
    if (!source) throw Error("no exact symmetric-depth source");
    return {
      source,
      depth,
      identity: {
        hash: source.hash,
        name: source.pack.name,
        depthBb: source.pack.rules.stackCentibb / source.pack.rules.bigBlind,
      },
    };
  }
  private propagate(
    c: PolicyContext,
    s: PolicySource,
    options: RangeOptions,
    result: RangeResult,
  ) {
    const p = s.pack,
      ranges = structuredClone(p.rootRanges);
    for (const event of c.path) {
      const n = p.nodes.find((n) => key(n.path) === key(result.path));
      if (!n || n.actor !== event.position)
        throw Error("uncovered public path or actor");
      qualified(n);
      const allIn =
        event.kind === "raise" &&
        event.amount! >= Math.min(...c.startingStacks);
      const candidates = n.actions.filter(
        (a) =>
          a.position === event.position &&
          a.kind === event.kind &&
          (event.kind !== "raise" ||
            a.amount! >= p.rules.stackCentibb === allIn),
      );
      let chosen = candidates.find(
        (a) =>
          event.kind !== "raise" ||
          sameUnits(a.amount!, p.rules.bigBlind, event.amount!, c.bigBlind),
      );
      if (!chosen && event.kind === "raise" && candidates.length) {
        if (!options.allowActionTemplate) {
          result.canUseActionTemplate = true;
          throw Error("size off-tree; explicit action template required");
        }
        chosen = [...candidates].sort(
          (a, b) =>
            Math.abs(
              a.amount! / p.rules.bigBlind - event.amount! / c.bigBlind,
            ) -
            Math.abs(b.amount! / p.rules.bigBlind - event.amount! / c.bigBlind),
        )[0];
        result.approximate = true;
        result.adjustments.push(
          `raise-to ${event.amount! / c.bigBlind}BB → template ${chosen.amount! / p.rules.bigBlind}BB`,
        );
      }
      if (!chosen) throw Error("uncovered action or all-in branch");
      const index = n.actions.findIndex((a) => same(a, chosen!));
      for (const [c, w] of Object.entries(ranges[role(n.actor)]))
        if (w > 0)
          ranges[role(n.actor)][c] = w * rowAt(n, c).frequencies[index];
      result.path.push({ ...chosen });
    }
    const final = p.nodes.find((n) => key(n.path) === key(result.path));
    if (final) qualified(final);
    for (const r of ranges)
      for (const c0 of Object.keys(r))
        if (split(c0).some((card) => c.board.includes(card))) r[c0] = 0;
    return ranges;
  }
  range(c: PolicyContext, options: RangeOptions): RangeResult {
    const r: RangeResult = {
      status: "unavailable",
      approximate: false,
      adjustments: [],
      path: [],
    };
    try {
      const { source, depth, identity } = this.select(
        c,
        options.allowApproximateDepth,
      );
      r.actualDepthBb = depth;
      r.source = identity;
      if (identity.depthBb !== depth)
        r.adjustments.push(
          `actual depth ${depth}BB → reference ${identity.depthBb}BB`,
        );
      if (c.startingStacks[0] !== c.startingStacks[1])
        r.adjustments.push(
          "unequal starting stacks; effective-depth comparison only",
        );
      r.approximate = r.adjustments.length > 0;
      const ranges = this.propagate(c, source, options, r);
      const positive = ranges.map((r) =>
        Object.entries(r).filter(([, w]) => w > 0),
      );
      if (!positive[0].some(([a]) => positive[1].some(([b]) => disjoint(a, b))))
        throw Error("zero joint-compatible reach");
      r.weights = Object.fromEntries(
        positive[role(options.position ?? c.position)],
      );
      r.status = "available";
    } catch (e) {
      r.reason = (e as Error).message;
    }
    return r;
  }
  distribution(
    c: PolicyContext,
    ownCards: readonly string[],
    legal?: readonly LegalAction[],
  ): DistributionResult {
    try {
      const { source, identity } = this.select(c, false);
      if (c.board.length)
        throw Error("preflop tables cannot execute postflop decisions");
      if (ownCards.length !== 2) throw Error("exactly two own cards required");
      const own = combo(ownCards.join(""));
      const r: RangeResult = {
        status: "unavailable",
        approximate: false,
        adjustments: [],
        path: [],
      };
      const ranges = this.propagate(
        c,
        source,
        { allowApproximateDepth: false },
        r,
      );
      if (
        !(ranges[role(c.position)][own] > 0) ||
        !Object.entries(ranges[1 - role(c.position)]).some(
          ([other, w]) => w > 0 && disjoint(own, other),
        )
      )
        throw Error("own combo zero compatible reach");
      const n = source.pack.nodes.find((n) => key(n.path) === key(r.path));
      if (!n || n.actor !== c.position)
        throw Error("uncovered current actor node");
      qualified(n);
      const row = rowAt(n, own);
      const actions = n.actions.map((a, i) => {
        const amount =
          a.amount === undefined
            ? undefined
            : mapAmount(a.amount, source.pack.rules.bigBlind, c.bigBlind);
        if (amount !== undefined && !positiveInt(amount))
          throw Error("noninteger action unit mapping");
        const action: PolicyAction = {
          position: a.position,
          kind: a.kind,
          ...(amount === undefined ? {} : { amount }),
        };
        const ev = row.actionEvBb?.[i];
        return {
          action,
          frequency: row.frequencies[i],
          ...(Number.isFinite(ev) ? { evBb: ev } : {}),
        };
      });
      if (
        legal !== undefined &&
        actions.some(
          ({ action }) =>
            !legal.some(
              (l) =>
                l.kind === action.kind &&
                (l.position === undefined || l.position === action.position) &&
                (action.kind !== "raise" ||
                  (l.amount !== undefined
                    ? l.amount === action.amount
                    : positiveInt(l.min!) &&
                      positiveInt(l.max!) &&
                      action.amount! >= l.min! &&
                      action.amount! <= l.max!)),
            ),
        )
      )
        throw Error("source menu not legal; no capping or renormalization");
      return { status: "available", source: identity, actions };
    } catch (e) {
      return { status: "unavailable", reason: (e as Error).message };
    }
  }
}

export type NativePolicySnapshot = {
  /** Only the unchanged complete strategy from the same solved root/path. */
  policyCompleteness?: "original-fixed-tree";
  context: PolicyContext;
  source: SourceIdentity;
  inputHash: string;
  solutionHash: string;
  scope: "given-range-discrete-tree";
  model: string;
  quality: {
    stopReason: string;
    exploitabilityBb: number;
    targetExploitabilityBb: number;
  };
  actions: PolicyAction[];
  // Current own reach factors, not per-hand strategy argmax or posterior mass.
  ranges: [Record<string, number>, Record<string, number>];
  rows: Record<string, PolicyRow>;
};
const publicIdentity = (c: PolicyContext) =>
  JSON.stringify([
    c.players,
    c.position,
    c.startingStacks,
    c.smallBlind,
    c.bigBlind,
    c.board,
    key(c.path),
    c.sourceHash ?? null,
    c.postflopStateHash,
  ]);
const publicContext = (c: PolicyContext): PolicyContext => ({
  players: c.players,
  position: c.position,
  startingStacks: [...c.startingStacks],
  smallBlind: c.smallBlind,
  bigBlind: c.bigBlind,
  board: [...c.board],
  path: c.path.map((a) => ({
    position: a.position,
    kind: a.kind,
    ...(a.amount === undefined ? {} : { amount: a.amount }),
  })),
  ...(c.sourceHash === undefined ? {} : { sourceHash: c.sourceHash }),
  ...(c.postflopStateHash === undefined
    ? {}
    : { postflopStateHash: c.postflopStateHash }),
});
const nativeEvidence = (s: NativePolicySnapshot): PolicyModelEvidence => ({
  scope: s.scope,
  model: s.model,
  inputHash: s.inputHash,
  solutionHash: s.solutionHash,
  exploitabilityBb: s.quality.exploitabilityBb,
  targetExploitabilityBb: s.quality.targetExploitabilityBb,
});

/** Pure consumer of a prepared, independently solved current-public-state node.
 * The trusted adapter owns native artifacts, full public-state hashing and I/O.
 * A local tree quality target is never a whole-poker composition certificate.
 */
export class NativePolicyEngine extends DistributionPolicyEngine {
  readonly id = "native-declared-tree/1";
  constructor(
    private readonly read: (
      context: PolicyContext,
    ) => NativePolicySnapshot | undefined,
  ) {
    super();
  }
  private node(c: PolicyContext) {
    checkContext(c);
    if (
      ![3, 4, 5].includes(c.board.length) ||
      !/^[0-9a-f]{64}$/.test(c.postflopStateHash ?? "")
    )
      throw Error("exact current public-state hash required");
    const raw = this.read(publicContext(c));
    if (!raw) throw Error("no prepared native policy; no heuristic fallback");
    const s = structuredClone(raw);
    if (publicIdentity(s.context) !== publicIdentity(c))
      throw Error("native public-state binding differs");
    if (
      s.scope !== "given-range-discrete-tree" ||
      !s.model ||
      !/^[0-9a-f]{64}$/.test(s.inputHash) ||
      !/^[0-9a-f]{64}$/.test(s.solutionHash) ||
      s.source.hash !== s.solutionHash ||
      !s.source.name ||
      !Number.isFinite(s.source.depthBb) ||
      s.source.depthBb <= 0
    )
      throw Error("native source identity differs");
    const q = s.quality;
    if (
      q.stopReason !== "quality-target" ||
      !Number.isFinite(q.exploitabilityBb) ||
      q.exploitabilityBb < 0 ||
      !Number.isFinite(q.targetExploitabilityBb) ||
      q.targetExploitabilityBb <= 0 ||
      q.exploitabilityBb > q.targetExploitabilityBb
    )
      throw Error("quality-insufficient native policy");
    if (
      !s.actions.length ||
      s.actions.length > 16 ||
      new Set(s.actions.map((a) => key([a]))).size !== s.actions.length
    )
      throw Error("invalid native action menu");
    for (const a of s.actions) {
      checkAction(a);
      if (a.position !== c.position) throw Error("native actor differs");
    }
    s.ranges = s.ranges.map((range) => {
      const normalized: Record<string, number> = {};
      if (Object.keys(range).length > 1326)
        throw Error("native range overflow");
      for (const [h, w] of Object.entries(range)) {
        const hKey = combo(h);
        if (
          hKey in normalized ||
          !Number.isFinite(w) ||
          w < 0 ||
          w > 1 ||
          (w > 0 && split(hKey).some((card) => c.board.includes(card)))
        )
          throw Error("invalid native reach factors");
        normalized[hKey] = w;
      }
      return normalized;
    }) as NativePolicySnapshot["ranges"];
    const rows: Record<string, PolicyRow> = {};
    for (const [h, r] of Object.entries(s.rows)) {
      const hKey = combo(h);
      if (hKey in rows) throw Error("duplicate native row");
      rows[hKey] = r;
    }
    s.rows = rows;
    return s;
  }
  range(c: PolicyContext, options: RangeOptions): RangeResult {
    const result: RangeResult = {
      status: "unavailable",
      approximate: false,
      adjustments: [],
      path: structuredClone(c.path),
    };
    try {
      const s = this.node(c),
        own = s.ranges[role(options.position ?? c.position)],
        other = s.ranges[1 - role(options.position ?? c.position)];
      if (
        !Object.entries(own).some(
          ([h, w]) =>
            w > 0 &&
            Object.entries(other).some(([o, v]) => v > 0 && disjoint(h, o)),
        )
      )
        throw Error("zero joint-compatible reach");
      return {
        ...result,
        status: "available",
        weights: own,
        source: s.source,
        actualDepthBb: Math.min(...c.startingStacks) / c.bigBlind,
        model: nativeEvidence(s),
      };
    } catch (e) {
      return { ...result, reason: (e as Error).message };
    }
  }
  distribution(
    c: PolicyContext,
    ownCards: readonly string[],
    legal?: readonly LegalAction[],
  ): DistributionResult {
    try {
      const s = this.node(c);
      if (ownCards.length !== 2) throw Error("exactly two own cards required");
      const own = combo(ownCards.join(""));
      if (
        split(own).some((card) => c.board.includes(card)) ||
        !(s.ranges[role(c.position)][own] > 0)
      )
        throw Error("own combo zero compatible reach");
      const compatible = Object.entries(s.ranges[1 - role(c.position)]).some(
        ([h, w]) => w > 0 && disjoint(own, h),
      );
      if (!compatible && s.policyCompleteness !== "original-fixed-tree")
        throw Error("own combo zero compatible reach");
      const row = rowAt(
        { path: c.path, actor: c.position, actions: s.actions, rows: s.rows },
        own,
        1e-5,
      );
      if (row.actionEvBb && row.actionEvBb.length !== s.actions.length)
        throw Error("native action EV dimensions differ");
      const actions = s.actions.map((action, i) => ({
        action,
        frequency: row.frequencies[i],
        ...(compatible && Number.isFinite(row.actionEvBb?.[i])
          ? { evBb: row.actionEvBb![i] }
          : {}),
      }));
      if (
        legal &&
        actions.some(
          ({ action }) =>
            !legal.some(
              (l) =>
                l.kind === action.kind &&
                (l.position === undefined || l.position === action.position) &&
                (action.kind !== "raise" ||
                  (l.amount !== undefined
                    ? l.amount === action.amount
                    : positiveInt(l.min!) &&
                      positiveInt(l.max!) &&
                      action.amount! >= l.min! &&
                      action.amount! <= l.max!)),
            ),
        )
      )
        throw Error("source menu not legal; no capping or renormalization");
      return {
        status: "available",
        source: s.source,
        actions,
        model: {
          ...nativeEvidence(s),
          ...(!compatible
            ? { conditionalEv: "unavailable-zero-opponent-reach" as const }
            : {}),
        },
      };
    } catch (e) {
      return { status: "unavailable", reason: (e as Error).message };
    }
  }
}

/** Stage routing is centralized. Unprepared postflop decisions stay unavailable;
 * a public preflop-reference range remains available until a node hash is supplied.
 */
export class HeadsUpPolicyEngine extends DistributionPolicyEngine {
  readonly id = "hu-shared-model/1";
  constructor(
    private readonly preflop: () => PolicyEngine,
    private readonly postflop: () => PolicyEngine,
  ) {
    super();
  }
  range(c: PolicyContext, o: RangeOptions) {
    return c.board.length && c.postflopStateHash
      ? this.postflop().range(c, o)
      : this.preflop().range(c, o);
  }
  distribution(
    c: PolicyContext,
    h: readonly string[],
    l?: readonly LegalAction[],
  ) {
    return (c.board.length ? this.postflop() : this.preflop()).distribution(
      c,
      h,
      l,
    );
  }
}

/** Consumers delegate through this port on every call; use() replaces all consumers together. */
export class PolicyRegistry implements PolicyEngine {
  private engines = new Map<string, PolicyEngine>();
  private active?: string;
  get id() {
    return this.get().id;
  }
  register(engine: PolicyEngine) {
    if (this.engines.has(engine.id)) throw Error("engine already registered");
    this.engines.set(engine.id, engine);
    this.active ??= engine.id;
    return this;
  }
  replace(engine: PolicyEngine) {
    if (!this.engines.has(engine.id)) throw Error("engine not registered");
    this.engines.set(engine.id, engine);
    return this;
  }
  get(id = this.active) {
    const e = id && this.engines.get(id);
    if (!e) throw Error("policy engine not registered");
    return e;
  }
  use(id: string) {
    const e = this.get(id);
    this.active = id;
    return e;
  }
  range(c: PolicyContext, o: RangeOptions) {
    return this.get().range(c, o);
  }
  distribution(
    c: PolicyContext,
    h: readonly string[],
    l?: readonly LegalAction[],
  ) {
    return this.get().distribution(c, h, l);
  }
  decide(
    c: PolicyContext,
    h: readonly string[],
    r: number,
    l?: readonly LegalAction[],
  ) {
    return this.get().decide(c, h, r, l);
  }
  compare(c: PolicyContext, h: readonly string[], a: PolicyAction) {
    return this.get().compare(c, h, a);
  }
}
