import { test } from "node:test";
import assert from "node:assert/strict";
import {
  practicalHandRank,
  practicalEquity,
  practicalMenu,
  practicalFrequencies,
  practicalCombos,
  preparePracticalSnapshot,
  PracticalPolicyEngine,
  type PracticalProfile,
} from "../../policy_core/practical.ts";
import {
  livePolicyContext,
  type PublicObservation,
} from "../../policy_core/live.ts";

const profile: PracticalProfile = {
  version: "hu-practical/1",
  equitySamples: 16,
  openBb: 2.5,
  threeBetMultiplier: 3.2,
  betPotFractions: [0.5, 0.66, 0.75],
  realization: [0.7, 0.86, 0.94, 1],
  valueEquity: 0.72,
  transitionWidth: 0.05,
  humanActionNoise: 0.03,
  bluffEquity: 0.48,
  bluffWidth: 0.25,
  bluffWeight: 0.22,
  improvementAggression: 0.3,
  openEquity: 0.51,
  openAggression: 0.85,
  outOfPositionPenalty: 0.04,
};
const state = (): PublicObservation => ({
  originPlayers: 2,
  actor: 0,
  dealerSeat: 1,
  street: 1,
  board: ["5d", "Ts", "9d"],
  stacks: [9900, 9900],
  startingStacks: [10000, 10000],
  bets: [0, 0],
  active: [true, true],
  pot: 200,
  smallBlind: 50,
  bigBlind: 100,
  history: [
    { actor: 1, street: 0, kind: "call" },
    { actor: 0, street: 0, kind: "check" },
  ],
  legal: [{ kind: "check" }, { kind: "raise", min: 100, max: 9900 }],
});
test("showdown ranking handles wheel, double trips, board chops and category order", () => {
  const rank = (s: string) => practicalHandRank(s.split(" "));
  assert(rank("Ac 2d 3h 4s 5c Kc Qd") < rank("2c 3d 4h 5s 6c Ad Qd"));
  assert(rank("Ac Ad Ah Kc Kd Kh 2s") > rank("Kc Kd Kh Qc Qd 2c 3d"));
  assert(rank("Ac Kc Qc Jc Tc 2d 3s") === rank("Ac Kc Qc Jc Tc 9d 9s"));
  assert(rank("2c 4c 6c 8c Tc Ad Ah") > rank("Ac 2d 3h 4s 5c Kc Qd"));
  assert.throws(() => rank("Ac Ac 2c 3c 4c"));
});
test("equity honors actual suits, blockers and weighted exact river outcomes", () => {
  const e = practicalEquity(
    ["Kc", "Kd"],
    ["2c", "3d", "7h", "9s", "Jc"],
    { AcAd: 1, QcQd: 0.5 },
    16,
    "x",
  );
  assert(Math.abs(e.equity - 1 / 3) < 1e-12);
  assert.equal(e.standardError, 0);
  const draw = practicalEquity(
      ["5c", "6c"],
      ["Ah", "7c", "2c"],
      { AsAd: 1 },
      4096,
      "draw",
    ),
    dry = practicalEquity(
      ["5d", "6d"],
      ["Ah", "7c", "2c"],
      { AsAd: 1 },
      4096,
      "draw",
    );
  assert(draw.equity > dry.equity + 0.15);
});
test("all-in price, uncallable excess and legal effective raise-to remain bounded", () => {
  const s = {
    ...state(),
    street: 3,
    board: ["2c", "3d", "7h", "9s", "Jc"],
    stacks: [9000, 0],
    startingStacks: [10000, 20000],
    bets: [1000, 20000],
    pot: 21000,
    history: [],
    legal: [{ kind: "fold" as const }, { kind: "call" as const, amount: 9000 }],
  };
  const menu = practicalMenu(s, profile),
    freq = practicalFrequencies(s, profile, menu, {
      equity: 0.8,
      standardError: 0,
    });
  assert.equal(freq[0], 0);
  assert.equal(freq[1], 1);
  const short = {
    ...state(),
    stacks: [9900, 50],
    startingStacks: [10000, 150],
    pot: 200,
    legal: [
      { kind: "check" as const },
      { kind: "raise" as const, min: 100, max: 9900 },
    ],
  };
  const raise = practicalMenu(short, profile).find((a) => a.kind === "raise")!;
  assert.equal(
    raise.amount,
    100,
    "legal minimum can exceed the effective all-in; rules refund excess",
  );
});
test("one approximate node shares range/distribution/sampling/comparison, never emits solver EV", () => {
  const s = state(),
    c = livePolicyContext(s, "a".repeat(64), "b".repeat(64)),
    range = Object.fromEntries(practicalCombos.map((h) => [h, 1]));
  const started = performance.now(),
    snapshot = preparePracticalSnapshot({
      context: c,
      observation: s,
      ranges: [range, range],
      sourceHash: "a".repeat(64),
      profile,
    });
  const engine = new PracticalPolicyEngine(() => snapshot),
    d = engine.distribution(c, ["Ac", "Ad"], s.legal);
  assert.equal(d.status, "available");
  assert(d.actions!.every((a) => a.evBb === undefined));
  assert(Math.abs(d.actions!.reduce((n, a) => n + a.frequency, 0) - 1) < 1e-12);
  assert.equal(
    engine.range(c, { allowApproximateDepth: false }).approximate,
    true,
  );
  assert.equal(
    engine.compare(c, ["Ac", "Ad"], d.actions![0].action).gapBb,
    undefined,
  );
  assert(engine.decide(c, ["Ac", "Ad"], 0.1, s.legal).selectedAction);
  assert.equal(
    engine.distribution({ ...c, postflopStateHash: "c".repeat(64) }, [
      "Ac",
      "Ad",
    ]).status,
    "unavailable",
  );
  assert(
    performance.now() - started < 5000,
    "full-range compact policy must remain bounded on this host",
  );
});
