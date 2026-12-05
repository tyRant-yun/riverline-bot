import { test } from "node:test";
import assert from "node:assert/strict";
import {
  createFlopPolicyPlan,
  followLivePolicy,
  livePolicyContext,
  publicPolicyFacts,
  type PublicObservation,
  type MenuProfile,
  type NativePublicNode,
  type NativePath,
} from "../../policy_core/live.ts";
import type { PolicyEngine } from "../../policy_core/index.ts";
function root(): PublicObservation {
  return {
    originPlayers: 2,
    actor: 0,
    dealerSeat: 1,
    street: 1,
    board: ["Ad", "3h", "7c"],
    startingStacks: [10000, 10000],
    stacks: [9750, 9750],
    bets: [0, 0],
    active: [true, true],
    pot: 500,
    smallBlind: 50,
    bigBlind: 100,
    history: [
      { actor: 1, street: 0, kind: "raise", amount: 250 },
      { actor: 0, street: 0, kind: "call" },
    ],
    legal: [{ kind: "check" }, { kind: "raise", min: 100, max: 9750 }],
  };
}
const profile: MenuProfile = {
  bets: { flop: ["50%", "50%"], turn: ["50%", "50%"], river: ["50%", "50%"] },
  raiseRootPotFractions: { flop: [1, 1], turn: [1, 1], river: [1, 1] },
  raiseCap: 1,
};
const prior: PolicyEngine = {
  id: "arithmetic-only-not-qualified-source",
  range: (c) => ({
    status: "available",
    source: { hash: "arithmetic-fixture", name: "test-only", depthBb: 100 },
    weights:
      c.position === "BB"
        ? ({ AcAh: 0.6, KcKd: 0.4 } as Record<string, number>)
        : ({ QcQd: 0.5, JcJd: 0.5 } as Record<string, number>),
    approximate: false,
    adjustments: [],
    path: c.path,
  }),
  distribution: () => ({ status: "unavailable" }),
  decide: () => ({ status: "unavailable" }),
  compare: () => ({ status: "unavailable" }),
};
const node = (
  board: string[],
  kind: NativePublicNode["kind"],
  player: 0 | 1 | null,
  actions: string[],
  invested: [number, number] = [0, 0],
): NativePublicNode => ({ board, kind, player, actions, invested });
const pathKey = (p: NativePath) =>
  p.map((s) => (s.kind === "action" ? s.index : s.card)).join(",");
test("live source adapter binds a conserved public ledger and never forwards injected hidden or future fields", () => {
  const raw = root();
  Object.assign(raw, {
    ownCards: ["Ac", "Ah"],
    opponentCards: ["Qc", "Qd"],
    futureBoard: ["8d", "Qs"],
  });
  const facts = publicPolicyFacts(raw);
  assert(!("ownCards" in facts));
  assert(!("opponentCards" in facts));
  assert(!("futureBoard" in facts));
  const c = livePolicyContext(raw, "frozen", "a".repeat(64));
  assert.equal(c.position, "BB");
  assert.equal(c.path[0].position, "BTN/SB");
  assert.equal(c.sourceHash, "frozen");
  const plan = createFlopPolicyPlan(raw, prior, profile);
  assert.equal(plan.ranges[0].AcAh, 0.6);
  assert.equal(plan.streetMenus.turn[1].raise, "500c1r");
  assert.throws(() => publicPolicyFacts({ ...raw, pot: 499 }), /ledger/);
  assert.throws(
    () =>
      createFlopPolicyPlan(
        { ...raw, street: 2, board: [...raw.board, "8d"] },
        prior,
        profile,
      ),
    /exact flop start/,
  );
  assert.throws(
    () =>
      createFlopPolicyPlan(
        raw,
        {
          ...prior,
          range: (c) => ({
            ...prior.range(c, { allowApproximateDepth: false }),
            approximate: true,
          }),
        },
        profile,
      ),
    /exact common/,
  );
});
test("live source adapter preserves physical seats and follows the original tree through a public deal", async () => {
  for (const dealerSeat of [0, 1]) {
    const r = root();
    if (dealerSeat === 0) {
      r.dealerSeat = 0;
      r.actor = 1;
      r.history = r.history.map((e) => ({ ...e, actor: 1 - e.actor }));
    }
    const plan = createFlopPolicyPlan(r, prior, profile),
      bb = 1 - dealerSeat,
      sb = dealerSeat;
    const s = {
      ...r,
      street: 2,
      board: [...r.board, "8d"],
      history: [
        ...r.history,
        { actor: bb, street: 1, kind: "check" as const },
        { actor: sb, street: 1, kind: "check" as const },
      ],
    };
    const nodes: Record<string, NativePublicNode> = {
      "": node(r.board, "decision", 0, ["Check", "Bet(250)"]),
      "0": node(r.board, "decision", 1, ["Check", "Bet(250)"]),
      "0,0": node(r.board, "chance", null, []),
      "0,0,8d": node(s.board, "decision", 0, ["Check", "Bet(250)"]),
    };
    const result = await followLivePolicy(plan, s, async (p) => {
      const n = nodes[pathKey(p)];
      assert(n);
      return n;
    });
    assert.equal(pathKey(result.path), "0,0,8d");
    assert.equal(result.node.player, 0);
  }
});
test("live source adapter rejects off-tree sizes and a different current ledger without resetting ranges", async () => {
  const r = root(),
    plan = createFlopPolicyPlan(r, prior, profile);
  const off = {
    ...r,
    actor: 1,
    pot: 800,
    stacks: [9450, 9750],
    bets: [300, 0],
    history: [
      ...r.history,
      { actor: 0, street: 1, kind: "raise" as const, amount: 300 },
    ],
  };
  await assert.rejects(
    () =>
      followLivePolicy(plan, off, async () =>
        node(r.board, "decision", 0, ["Check", "Bet(250)"]),
      ),
    /off-tree/,
  );
  const wrong = { ...r, pot: 600, stacks: [9650, 9750] };
  await assert.rejects(
    () =>
      followLivePolicy(plan, wrong, async () =>
        node(r.board, "decision", 0, ["Check", "Bet(250)"]),
      ),
    /chip ledger differs/,
  );
});
test("uncallable deep-stack excess maps to the same effective all-in while preserving the real public ledger", async () => {
  const r = root();
  r.startingStacks = [350, 1250];
  r.stacks = [100, 1000];
  r.legal = [{ kind: "check" }, { kind: "raise", min: 100, max: 100 }];
  const plan = createFlopPolicyPlan(r, prior, profile);
  const s = {
    ...r,
    actor: 0,
    pot: 1400,
    stacks: [100, 100],
    bets: [0, 900],
    history: [
      ...r.history,
      { actor: 0, street: 1, kind: "check" as const },
      { actor: 1, street: 1, kind: "raise" as const, amount: 900 },
    ],
  };
  const nodes: Record<string, NativePublicNode> = {
    "": node(r.board, "decision", 0, ["Check", "AllIn(100)"]),
    "0": node(r.board, "decision", 1, ["Check", "AllIn(100)"]),
    "0,1": node(r.board, "decision", 0, ["Fold", "Call"], [0, 100]),
  };
  const result = await followLivePolicy(
    plan,
    s,
    async (p) => nodes[pathKey(p)],
  );
  assert.equal(pathKey(result.path), "0,1");
  assert.equal(result.node.invested[1], 100);
});
