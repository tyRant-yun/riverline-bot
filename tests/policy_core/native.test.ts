import { test } from "node:test";
import assert from "node:assert/strict";
import {
  NativePolicyEngine,
  PolicyRegistry,
  type NativePolicySnapshot,
  type PolicyContext,
} from "../../policy_core/index.ts";
const hash = (n: string) => n.repeat(64);
function context(): PolicyContext {
  return {
    players: 2,
    position: "BB",
    startingStacks: [10000, 10000],
    smallBlind: 50,
    bigBlind: 100,
    board: ["2c", "3d", "7h", "9s", "Jc"],
    path: [],
    postflopStateHash: hash("a"),
  };
}
function snapshot(): NativePolicySnapshot {
  return {
    context: context(),
    source: {
      hash: hash("b"),
      name: "Declared arithmetic fixture, not strength evidence",
      depthBb: 100,
    },
    inputHash: hash("c"),
    solutionHash: hash("b"),
    scope: "given-range-discrete-tree",
    model: "test-only-declared-tree",
    quality: {
      stopReason: "quality-target",
      exploitabilityBb: 0.00001,
      targetExploitabilityBb: 0.001,
    },
    actions: [
      { position: "BB", kind: "check" },
      { position: "BB", kind: "raise", amount: 100 },
    ],
    ranges: [{ AcAd: 1, QcQd: 0.5 }, { KcKd: 1 }],
    rows: {
      AcAd: { frequencies: [0, 1], actionEvBb: [2, 3] },
      QcQd: { frequencies: [0.333333343, 0.666666687], actionEvBb: [0, 0] },
    },
  };
}
test("native provider preserves float reach, shares sampling/comparison and never substitutes a suit hash", () => {
  const engine = new NativePolicyEngine(() => snapshot()),
    c = context();
  assert.equal(
    engine.range(c, { allowApproximateDepth: true }).weights!.QcQd,
    0.5,
  );
  assert.deepEqual(
    engine.range(c, { allowApproximateDepth: false, position: "BTN/SB" })
      .weights,
    { KcKd: 1 },
    "opponent reach is read from the same node, without forging a different actor",
  );
  assert.equal(
    engine.range(c, {
      allowApproximateDepth: false,
      position: "invalid" as any,
    }).status,
    "unavailable",
  );
  const legal = [
    { kind: "check" },
    { kind: "raise", min: 100, max: 1000 },
  ] as const;
  assert.equal(
    engine.decide(c, ["Qc", "Qd"], 0.2, legal).selectedAction!.kind,
    "check",
  );
  assert.equal(
    engine.decide(c, ["Qc", "Qd"], 0.7, legal).selectedAction!.kind,
    "raise",
  );
  const tied = engine.compare(c, ["Qc", "Qd"], {
    position: "BB",
    kind: "check",
  });
  assert.equal(tied.gapBb, 0);
  assert.equal(tied.frequency, 0.333333343);
  assert.equal(
    engine.compare(c, ["Ac", "Ad"], { position: "BB", kind: "check" }).gapBb,
    1,
  );
  assert.equal(
    engine.compare(c, ["Qc", "Qd"], {
      position: "BB",
      kind: "raise",
      amount: 101,
    }).status,
    "uncovered",
  );
});
test("native provider rejects mismatched state, identity, quality, reach and executable menu", () => {
  const c = context();
  const mutations: ((s: NativePolicySnapshot) => void)[] = [
    (s) => (s.context.board[0] = "2d"),
    (s) => (s.context.postflopStateHash = hash("f")),
    (s) => (s.solutionHash = hash("f")),
    (s) => (s.inputHash = "missing"),
    (s) => (s.quality.stopReason = "time-limit"),
    (s) => (s.quality.exploitabilityBb = 0.1),
    (s) => (s.quality.targetExploitabilityBb = NaN),
    (s) => (s.actions[0].position = "BTN/SB"),
    (s) => (s.ranges[0].AcAd = 2),
    (s) => (s.ranges[0].JcJs = 1),
    (s) => (s.rows.AcAd.frequencies = [0, 0.9]),
    (s) => (s.rows.AcAd.actionEvBb = [3]),
  ];
  for (const mutate of mutations) {
    const s = snapshot();
    mutate(s);
    const d = new NativePolicyEngine(() => s).decide(c, ["Ac", "Ad"], 0.5);
    assert.equal(d.status, "unavailable", JSON.stringify(s));
    assert.equal(d.selectedAction, undefined);
  }
  const engine = new NativePolicyEngine(() => snapshot());
  assert.equal(engine.distribution(c, ["2c", "As"]).status, "unavailable");
  assert.equal(engine.distribution(c, ["Ah", "As"]).status, "unavailable");
  assert.equal(
    engine.distribution(c, ["Ac", "Ad"], [{ kind: "check" }]).status,
    "unavailable",
  );
  assert.equal(
    engine.distribution({ ...c, postflopStateHash: undefined }, ["Ac", "Ad"])
      .status,
    "unavailable",
  );
  assert.equal(
    new NativePolicyEngine(() => undefined).decide(c, ["Ac", "Ad"], 0.5)
      .selectedAction,
    undefined,
  );
});
test("native callback receives only whitelisted public context; global replacement affects every consumer", () => {
  const c = context();
  Object.assign(c, { opponentCards: ["Kc", "Kd"], futureBoard: ["As"] });
  let observed: unknown;
  const registry = new PolicyRegistry().register(
    new NativePolicyEngine((publicOnly) => {
      observed = publicOnly;
      return snapshot();
    }),
  );
  registry.distribution(c, ["Ac", "Ad"]);
  assert(!("opponentCards" in (observed as object)));
  assert(!("futureBoard" in (observed as object)));
  registry.replace(new NativePolicyEngine(() => undefined));
  assert.equal(
    registry.range(c, { allowApproximateDepth: false }).status,
    "unavailable",
  );
  assert.equal(registry.distribution(c, ["Ac", "Ad"]).status, "unavailable");
  assert.equal(registry.decide(c, ["Ac", "Ad"], 0.5).status, "unavailable");
  assert.equal(
    registry.compare(c, ["Ac", "Ad"], { position: "BB", kind: "check" }).status,
    "unavailable",
  );
});

test("only the original complete fixed-tree policy may execute an opponent zero-reach path; range and conditional EV stay unknown", () => {
  const s = snapshot(),
    c = context();
  s.ranges[1] = { KcKd: 0 };
  const engine = new NativePolicyEngine(() => s);
  assert.equal(engine.distribution(c, ["Qc", "Qd"]).status, "unavailable");
  s.policyCompleteness = "original-fixed-tree";
  const policy = engine.distribution(c, ["Qc", "Qd"]);
  assert.equal(policy.status, "available");
  assert.equal(policy.actions![1].frequency, 0.666666687);
  assert(policy.actions!.every((a) => a.evBb === undefined));
  assert.equal(policy.model!.conditionalEv, "unavailable-zero-opponent-reach");
  assert.equal(
    engine.range(c, { allowApproximateDepth: false }).status,
    "unavailable",
  );
  assert.equal(
    engine.decide(c, ["Qc", "Qd"], 0.8).selectedAction!.kind,
    "raise",
  );
  assert.equal(
    engine.compare(c, ["Qc", "Qd"], { position: "BB", kind: "check" }).gapBb,
    undefined,
  );
  s.ranges[0].QcQd = 0;
  assert.equal(engine.distribution(c, ["Qc", "Qd"]).status, "unavailable");
});
