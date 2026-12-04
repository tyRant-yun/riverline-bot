import { test } from "node:test";
import assert from "node:assert/strict";
import {
  FixedTablePolicyEngine,
  PolicyRegistry,
  type PolicyContext,
  type PolicySource,
  type PolicyEngine,
} from "../../policy_core/index.ts";

// Hand-authored solver-export-shaped fixtures test arithmetic, never poker/source qualification.
function source(depth = 100): PolicySource {
  const call = { position: "BTN/SB", kind: "call" } as const;
  return {
    hash: `test-only-table-${depth}`,
    pack: {
      id: "arithmetic-fixture",
      name: "Synthetic arithmetic fixture, not a source certificate",
      source: { kind: "solver-export", quality: "test fixture only" },
      rules: {
        players: 2,
        stackCentibb: depth * 100,
        smallBlind: 50,
        bigBlind: 100,
        ante: 0,
        rake: "none",
        objective: "chipEV",
      },
      rootRanges: [
        { AcAd: 1, KcKd: 0.5 },
        { AsAh: 1, KsKh: 1 },
      ],
      nodes: [
        {
          path: [],
          actor: "BTN/SB",
          actions: [call, { position: "BTN/SB", kind: "raise", amount: 250 }],
          rows: {
            AsAh: { frequencies: [0.2, 0.8], actionEvBb: [3, 3] },
            KsKh: { frequencies: [0.75, 0.25], actionEvBb: [1, 2] },
          },
          validation: { status: "qualified" },
        },
        {
          path: [call],
          actor: "BB",
          actions: [{ position: "BB", kind: "check" }],
          rows: { AcAd: { frequencies: [1] }, KcKd: { frequencies: [1] } },
          validation: { status: "qualified" },
        },
      ],
    },
  };
}
const context = (): PolicyContext => ({
  players: 2,
  position: "BTN/SB",
  startingStacks: [10000, 10000],
  smallBlind: 50,
  bigBlind: 100,
  board: [],
  path: [],
});
const exact = { allowApproximateDepth: false };

test("complete floating distribution is sampled, including cumulative boundary and zero mass", () => {
  const e = new FixedTablePolicyEngine([source()]),
    c = context();
  assert.equal(e.decide(c, ["As", "Ah"], 0).selectedAction?.kind, "call");
  assert.equal(e.decide(c, ["Ah", "As"], 0.199999).frequency, 0.2);
  assert.equal(e.decide(c, ["As", "Ah"], 0.2).selectedAction?.amount, 250);
  assert.equal(e.decide(c, ["As", "Ah"], 0.999999).frequency, 0.8);
  assert.equal(e.decide(c, ["As", "Ah"], 1).status, "unavailable");
  const s = source();
  s.pack.nodes[0].rows.AsAh.frequencies = [0, 1];
  assert.equal(
    new FixedTablePolicyEngine([s]).decide(c, ["As", "Ah"], 0).selectedAction
      ?.kind,
    "raise",
  );
});

test("range propagation is the same per-combo probability as distribution, with current blockers", () => {
  const e = new FixedTablePolicyEngine([source()]),
    c = context();
  const probability = e.distribution(c, ["As", "Ah"]).actions![0].frequency;
  c.path = [{ position: "BTN/SB", kind: "call" }];
  const r = e.range(c, exact);
  assert.equal(r.weights!.AhAs, probability);
  assert.equal(r.weights!.KhKs, 0.75);
  c.board = ["As", "7h", "8d"];
  assert.equal(e.range(c, exact).weights!.AhAs, undefined);
  assert.equal(e.range(c, exact).weights!.KhKs, 0.75);
  assert.equal(
    e.distribution(c, ["Kh", "Ks"]).status,
    "unavailable",
    "preflop frequency cannot masquerade as a postflop policy",
  );
});

test("low frequency is not an EV error; incomplete EV and uncovered actions stay unknown", () => {
  const e = new FixedTablePolicyEngine([source()]),
    c = context();
  const call = { position: "BTN/SB", kind: "call" } as const;
  const equal = e.compare(c, ["As", "Ah"], call);
  assert.equal(equal.frequency, 0.2);
  assert.equal(equal.gapBb, 0);
  assert.equal(e.compare(c, ["Ks", "Kh"], call).gapBb, 1);
  const absent = e.compare(c, ["As", "Ah"], {
    position: "BTN/SB",
    kind: "raise",
    amount: 251,
  });
  assert.equal(absent.status, "uncovered");
  assert.equal(absent.frequency, undefined);
  assert.equal(absent.gapBb, undefined);
  const s = source();
  s.pack.nodes[0].rows.AsAh.actionEvBb = [NaN, 3];
  assert.equal(
    new FixedTablePolicyEngine([s]).compare(c, ["As", "Ah"], call).gapBb,
    undefined,
  );
});

test("nominal BB maps exact units reversibly; live menus reject rather than cap or prune", () => {
  const e = new FixedTablePolicyEngine([source()]),
    c = context();
  c.smallBlind = 75;
  c.bigBlind = 150;
  c.startingStacks = [15000, 15000];
  assert.equal(e.distribution(c, ["As", "Ah"]).actions![1].action.amount, 375);
  assert.equal(
    e.distribution(
      c,
      ["As", "Ah"],
      [
        { kind: "call", amount: 75 },
        { kind: "raise", min: 300, max: 375 },
      ],
    ).status,
    "available",
  );
  assert.equal(
    e.distribution(
      c,
      ["As", "Ah"],
      [{ kind: "call" }, { kind: "raise", min: 300, max: 374 }],
    ).status,
    "unavailable",
  );
  assert.equal(e.distribution(c, ["As", "Ah"], []).status, "unavailable");
  c.smallBlind = 51;
  c.bigBlind = 102;
  c.startingStacks = [10200, 10200];
  const s = source();
  s.pack.nodes[0].actions[1].amount = 251;
  assert.equal(
    new FixedTablePolicyEngine([s]).distribution(c, ["As", "Ah"]).status,
    "unavailable",
  );
});

test("unequal and adjacent depths are display-only; outside the domain remains unavailable", () => {
  const e = new FixedTablePolicyEngine([
      source(20),
      source(30),
      source(50),
      source(100),
    ]),
    c = context();
  c.startingStacks = [3450, 16550];
  const r = e.range(c, { allowApproximateDepth: true });
  assert.equal(r.source!.depthBb, 30);
  assert.equal(r.actualDepthBb, 34.5);
  assert.equal(r.approximate, true);
  assert.equal(e.distribution(c, ["As", "Ah"]).status, "unavailable");
  c.startingStacks = [3000, 17000];
  assert.equal(e.range(c, exact).status, "unavailable");
  c.startingStacks = [1900, 18100];
  assert.equal(
    e.range(c, { allowApproximateDepth: true }).status,
    "unavailable",
  );
});

test("templates are opt-in and exact numeric collisions cannot cross all-in semantics", () => {
  const s = source(30),
    e = new FixedTablePolicyEngine([s, source(50)]),
    c = context();
  c.startingStacks = [3450, 16550];
  c.path = [{ position: "BTN/SB", kind: "raise", amount: 200 }];
  assert.equal(
    e.range(c, { allowApproximateDepth: true }).canUseActionTemplate,
    true,
  );
  const approximate = e.range(c, {
    allowApproximateDepth: true,
    allowActionTemplate: true,
  });
  assert.equal(approximate.path[0].amount, 250);
  assert.equal(approximate.approximate, true);
  s.pack.nodes[0].actions[1].amount = 3000;
  const collision = new FixedTablePolicyEngine([s, source(50)]);
  c.path[0].amount = 3000;
  assert.equal(
    collision.range(c, { allowApproximateDepth: true }).status,
    "unavailable",
  );
  assert.equal(
    collision.range(c, {
      allowApproximateDepth: true,
      allowActionTemplate: true,
    }).status,
    "unavailable",
  );
  c.path[0].amount = 3450;
  assert.equal(
    collision.range(c, { allowApproximateDepth: true }).canUseActionTemplate,
    true,
  );
  assert.equal(
    collision.range(c, {
      allowApproximateDepth: true,
      allowActionTemplate: true,
    }).path[0].amount,
    3000,
  );
});

test("missing rows, unqualified nodes, zero reach, invalid public facts and sixmax fail closed", () => {
  const s = source();
  delete s.pack.nodes[0].rows.AsAh;
  const c = context();
  c.path = [{ position: "BTN/SB", kind: "call" }];
  assert.equal(
    new FixedTablePolicyEngine([s]).range(c, exact).status,
    "unavailable",
  );
  const low = source();
  low.pack.nodes[1].validation = { status: "low-reach" };
  assert.equal(
    new FixedTablePolicyEngine([low]).range(c, exact).status,
    "unavailable",
  );
  const zero = source();
  Object.values(zero.pack.nodes[0].rows).forEach(
    (r) => (r.frequencies = [0, 1]),
  );
  assert.equal(
    new FixedTablePolicyEngine([zero]).range(c, exact).status,
    "unavailable",
  );
  const e = new FixedTablePolicyEngine([source()]);
  c.players = 6;
  assert.equal(e.range(c, exact).status, "unavailable");
  c.players = 2;
  c.board = ["As", "As", "7d"];
  assert.equal(e.range(c, exact).status, "unavailable");
  const synthetic = source();
  synthetic.pack.source.kind = "synthetic-test";
  assert.throws(() => new FixedTablePolicyEngine([synthetic]), /synthetic/);
});

test("public range ignores injected real/private/future facts and takes immutable source snapshot", () => {
  const s = source(),
    e = new FixedTablePolicyEngine([s]),
    c = context();
  c.path = [{ position: "BTN/SB", kind: "call" }];
  const first = e.range(c, exact);
  Object.assign(c, {
    heroCards: ["As", "Ah"],
    opponentCards: ["Ac", "Ad"],
    futureBoard: ["Ks", "Kh", "As"],
  });
  s.pack.nodes[0].rows.AsAh.frequencies = [1, 0];
  assert.deepEqual(e.range(c, exact), first);
});

test("one registry switch changes range, distribution, decision and comparison for every delegate", () => {
  const registry = new PolicyRegistry().register(
    new FixedTablePolicyEngine([source()]),
  );
  const future: PolicyEngine = {
    id: "future-native/1",
    range: () => ({
      status: "unavailable",
      approximate: false,
      adjustments: [],
      path: [],
      reason: "future range",
    }),
    distribution: () => ({
      status: "unavailable",
      reason: "future distribution",
    }),
    decide: () => ({ status: "unavailable", reason: "future decision" }),
    compare: () => ({ status: "unavailable", reason: "future comparison" }),
  };
  registry.register(future);
  assert.equal(registry.id, "fixed-table/1");
  registry.use(future.id);
  const c = context();
  assert.equal(registry.range(c, exact).reason, "future range");
  assert.equal(
    registry.distribution(c, ["As", "Ah"]).reason,
    "future distribution",
  );
  assert.equal(registry.decide(c, ["As", "Ah"], 0.4).reason, "future decision");
  assert.equal(
    registry.compare(c, ["As", "Ah"], { position: "BTN/SB", kind: "call" })
      .reason,
    "future comparison",
  );
  assert.throws(() => registry.use("unknown"), /not registered/);
});

test("frozen source hash never falls through to another accepted table", () => {
  const s = source(),
    e = new FixedTablePolicyEngine([s, source(50)]),
    c = context();
  c.sourceHash = s.hash;
  assert.equal(e.distribution(c, ["As", "Ah"]).source?.hash, s.hash);
  c.sourceHash = "missing";
  assert.equal(e.range(c, exact).status, "unavailable");
  assert.equal(e.distribution(c, ["As", "Ah"]).status, "unavailable");
  c.sourceHash = "test-only-table-50";
  assert.equal(
    e.distribution(c, ["As", "Ah"]).status,
    "unavailable",
    "a frozen wrong-depth source is not substituted",
  );
});

test("replacing same-id catalog updates delegates while preserving a different active engine", () => {
  const registry = new PolicyRegistry().register(
    new FixedTablePolicyEngine([source()]),
  );
  const c = context(),
    updated = source();
  updated.pack.nodes[0].rows.AsAh.frequencies = [0.6, 0.4];
  registry.replace(new FixedTablePolicyEngine([updated]));
  assert.equal(registry.id, "fixed-table/1");
  assert.equal(
    registry.distribution(c, ["As", "Ah"]).actions![0].frequency,
    0.6,
  );
  const alternate: PolicyEngine = {
    id: "alternate",
    range: (...args) => registry.get("fixed-table/1").range(...args),
    distribution: () => ({ status: "unavailable", reason: "alternate" }),
    decide: () => ({ status: "unavailable" }),
    compare: () => ({ status: "unavailable" }),
  };
  registry.register(alternate).use("alternate");
  registry.replace(new FixedTablePolicyEngine([source()]));
  assert.equal(registry.id, "alternate");
  assert.equal(registry.distribution(c, ["As", "Ah"]).reason, "alternate");
});
