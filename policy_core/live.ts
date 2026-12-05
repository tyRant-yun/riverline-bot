import type {
  PolicyAction,
  PolicyContext,
  PolicyEngine,
  LegalAction,
} from "./index.ts";

export type PublicObservation = {
  originPlayers: number;
  actor: number;
  dealerSeat: number;
  street: number;
  board: string[];
  stacks: number[];
  startingStacks: number[];
  bets: number[];
  active: boolean[];
  pot: number;
  smallBlind: number;
  bigBlind: number;
  history: {
    actor: number;
    street: number;
    kind: PolicyAction["kind"];
    amount?: number;
  }[];
  legal: LegalAction[];
};
export type MenuProfile = {
  bets: Record<"flop" | "turn" | "river", [string, string]>;
  raiseRootPotFractions: Record<
    "flop" | "turn" | "river",
    [number | null, number | null]
  >;
  raiseCap: number;
};
export type FlopPolicyPlan = {
  sourceHash: string;
  root: PublicObservation;
  board: string[];
  pot: number;
  stack: number;
  ranges: [Record<string, number>, Record<string, number>];
  streetMenus: Record<
    "flop" | "turn" | "river",
    [{ bet: string; raise: string }, { bet: string; raise: string }]
  >;
};
export type NativePath = (
  | { kind: "action"; index: number }
  | { kind: "deal"; card: string }
)[];
export type NativePublicNode = {
  kind: "chance" | "decision" | "terminal";
  board: string[];
  player: 0 | 1 | null;
  actions: string[];
  invested: [number, number];
};
const integer = (n: number) => Number.isSafeInteger(n) && n >= 0;
const sum = (a: number[]) => a.reduce((x, y) => x + y, 0);
const role = (s: PublicObservation, seat: number) =>
  seat === s.dealerSeat ? 1 : 0;
export const physicalSeats = (s: PublicObservation): [number, number] => [
  1 - s.dealerSeat,
  s.dealerSeat,
];

/** Whitelist before crossing the strategy boundary. No hole/revealed/future fields. */
export function publicPolicyFacts(raw: PublicObservation): PublicObservation {
  const s: PublicObservation = {
    originPlayers: raw.originPlayers,
    actor: raw.actor,
    dealerSeat: raw.dealerSeat,
    street: raw.street,
    board: [...raw.board],
    stacks: [...raw.stacks],
    startingStacks: [...raw.startingStacks],
    bets: [...raw.bets],
    active: [...raw.active],
    pot: raw.pot,
    smallBlind: raw.smallBlind,
    bigBlind: raw.bigBlind,
    history: raw.history.map((e) => ({
      actor: e.actor,
      street: e.street,
      kind: e.kind,
      ...(e.kind === "raise" ? { amount: e.amount } : {}),
    })),
    legal: raw.legal.map((a) => ({
      kind: a.kind,
      ...(a.amount === undefined ? {} : { amount: a.amount }),
      ...(a.min === undefined ? {} : { min: a.min }),
      ...(a.max === undefined ? {} : { max: a.max }),
    })),
  };
  if (
    s.originPlayers !== 2 ||
    ![0, 1].includes(s.actor) ||
    ![0, 1].includes(s.dealerSeat) ||
    ![0, 1, 2, 3].includes(s.street) ||
    s.board.length !== [0, 3, 4, 5][s.street] ||
    s.board.some((c) => !/^[2-9TJQKA][cdhs]$/.test(c)) ||
    new Set(s.board).size !== s.board.length ||
    [s.stacks, s.startingStacks, s.bets, s.active].some(
      (a) => a.length !== 2,
    ) ||
    ![
      ...s.stacks,
      ...s.startingStacks,
      ...s.bets,
      s.pot,
      s.smallBlind,
      s.bigBlind,
    ].every(integer) ||
    s.startingStacks.some((n) => n <= 0) ||
    s.smallBlind <= 0 ||
    s.smallBlind * 2 !== s.bigBlind ||
    !s.active.every(Boolean) ||
    s.stacks[s.actor] <= 0 ||
    s.stacks.some((n, i) => n > s.startingStacks[i]) ||
    s.bets.some((n, i) => n > s.startingStacks[i] - s.stacks[i]) ||
    sum(s.startingStacks) - sum(s.stacks) !== s.pot
  )
    throw Error("invalid native HU public chip ledger");
  let street = 0;
  for (const e of s.history) {
    if (
      ![0, 1].includes(e.actor) ||
      !integer(e.street) ||
      e.street < street ||
      e.street > s.street ||
      !["fold", "check", "call", "raise"].includes(e.kind) ||
      (e.kind === "raise" && (!integer(e.amount!) || e.amount! <= 0))
    )
      throw Error("invalid public action prefix");
    street = e.street;
  }
  return s;
}
export function livePolicyContext(
  raw: PublicObservation,
  sourceHash?: string,
  publicStateHash?: string,
): PolicyContext {
  const s = publicPolicyFacts(raw);
  return {
    players: 2,
    position: role(s, s.actor) === 0 ? "BB" : "BTN/SB",
    startingStacks: s.startingStacks,
    smallBlind: s.smallBlind,
    bigBlind: s.bigBlind,
    board: s.board,
    path: s.history
      .filter((e) => e.street === 0)
      .map((e) => ({
        position: role(s, e.actor) === 0 ? "BB" : "BTN/SB",
        kind: e.kind,
        ...(e.kind === "raise" ? { amount: e.amount } : {}),
      })),
    ...(sourceHash ? { sourceHash } : {}),
    ...(publicStateHash ? { postflopStateHash: publicStateHash } : {}),
  };
}

/** Declare a single complete remaining tree at the real flop start. Never reset
 * either range at later decisions or inspect the opponent's actual cards. */
export function createFlopPolicyPlan(
  raw: PublicObservation,
  policy: PolicyEngine,
  profile: MenuProfile,
  sourceHash?: string,
): FlopPolicyPlan {
  const s = publicPolicyFacts(raw);
  if (
    s.street !== 1 ||
    s.board.length !== 3 ||
    s.bets.some(Boolean) ||
    s.history.some((e) => e.street > 0)
  )
    throw Error("new native root requires the exact flop start");
  const context = livePolicyContext(s, sourceHash);
  const references = (["BB", "BTN/SB"] as const).map((position) =>
    policy.range({ ...context, position }, { allowApproximateDepth: false }),
  );
  if (
    references.some(
      (r) =>
        r.status !== "available" || r.approximate || !r.weights || !r.source,
    ) ||
    references[0].source!.hash !== references[1].source!.hash
  )
    throw Error("no exact common preflop range source");
  if (
    !integer(profile.raiseCap) ||
    profile.raiseCap < 1 ||
    profile.raiseCap > 3
  )
    throw Error("invalid configured raise cap");
  const streetMenus = {} as FlopPolicyPlan["streetMenus"];
  for (const street of ["flop", "turn", "river"] as const) {
    streetMenus[street] = ([0, 1] as const).map((player) => {
      const bet = profile.bets[street][player],
        fraction = profile.raiseRootPotFractions[street][player];
      if (
        typeof bet !== "string" ||
        bet.length > 160 ||
        (fraction !== null &&
          (!Number.isFinite(fraction) || fraction <= 0 || fraction > 100))
      )
        throw Error("invalid configured street menu");
      return {
        bet,
        raise:
          fraction === null
            ? ""
            : `${Math.max(s.bigBlind, Math.round(s.pot * fraction))}c${profile.raiseCap}r`,
      };
    }) as FlopPolicyPlan["streetMenus"][typeof street];
  }
  return {
    sourceHash: references[0].source!.hash,
    root: s,
    board: s.board,
    pot: s.pot,
    stack: Math.min(...s.stacks),
    ranges: references.map((r) => r.weights!) as FlopPolicyPlan["ranges"],
    streetMenus,
  };
}

/** Match the full public path to the original native tree, including deals and
 * uncallable excess. This does not solve a fresh local game after each action. */
export async function followLivePolicy(
  plan: FlopPolicyPlan,
  raw: PublicObservation,
  query: (path: NativePath) => Promise<NativePublicNode>,
): Promise<{ path: NativePath; node: NativePublicNode }> {
  const s = publicPolicyFacts(raw),
    root = publicPolicyFacts(plan.root),
    seats = physicalSeats(s);
  const canonical = (v: unknown) => JSON.stringify(v);
  if (
    canonical(s.startingStacks) !== canonical(root.startingStacks) ||
    s.dealerSeat !== root.dealerSeat ||
    s.bigBlind !== root.bigBlind ||
    s.smallBlind !== root.smallBlind ||
    canonical(s.board.slice(0, 3)) !== canonical(root.board) ||
    canonical(s.history.slice(0, root.history.length)) !==
      canonical(root.history)
  )
    throw Error("native root public-prefix binding differs");
  let path: NativePath = [],
    node = await query(path),
    sunk: [number, number] = [0, 0];
  const deal = async () => {
    if (node.kind !== "chance" || ![3, 4].includes(node.board.length))
      throw Error("public deal is outside declared native path");
    sunk = [...node.invested];
    const card = s.board[node.board.length];
    if (!card) throw Error("future public card is unavailable");
    path = [...path, { kind: "deal", card }];
    node = await query(path);
  };
  for (const e of s.history.slice(root.history.length)) {
    while (node.board.length < e.street + 2) await deal();
    if (
      node.kind !== "decision" ||
      node.player !== role(s, e.actor) ||
      node.board.length !== e.street + 2
    )
      throw Error("public actor/street is outside declared native path");
    const effective =
      e.kind === "raise"
        ? Math.min(e.amount!, plan.stack - sunk[role(s, e.actor)])
        : undefined;
    const index = node.actions.findIndex((name) =>
      e.kind === "raise"
        ? /^(Bet|Raise|AllIn)\((\d+)\)$/.test(name) &&
          Number(/\((\d+)\)/.exec(name)![1]) === effective
        : name.toLowerCase() === e.kind,
    );
    if (index < 0) throw Error("off-tree public action; no size translation");
    path = [...path, { kind: "action", index }];
    node = await query(path);
  }
  while (node.board.length < s.board.length) await deal();
  if (
    node.kind !== "decision" ||
    node.player !== role(s, s.actor) ||
    canonical(node.board) !== canonical(s.board)
  )
    throw Error("native current actor or board differs");
  const excess = [0, 0];
  for (const p of [0, 1]) {
    const seat = seats[p],
      other = seats[1 - p];
    excess[p] = Math.max(0, s.bets[seat] - (s.bets[other] + s.stacks[other]));
  }
  if (
    node.invested.some(
      (n, p) =>
        !integer(n) ||
        n > plan.stack ||
        root.stacks[seats[p]] - n - excess[p] !== s.stacks[seats[p]],
    ) ||
    plan.pot + sum(node.invested) !== s.pot - sum(excess)
  )
    throw Error("native current chip ledger differs");
  return { path, node };
}
