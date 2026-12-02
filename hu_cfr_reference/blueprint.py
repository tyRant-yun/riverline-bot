"""Bounded schema/semantic validation and compiled public-prefix blueprint lookup."""
from array import array
from dataclasses import dataclass
import hashlib
from itertools import combinations
import json
import math
from pathlib import Path
import re

CONTRACT = 'riverline-hu-blueprint/1'
SCHEMA_SHA = 'fe41b81d8b10b354956d98a32096ff63b8044b5f85899143700c573ba732ca3d'
DECK = tuple(r + s for r in '23456789TJQKA' for s in 'cdhs')
CARD_INDEX = {card: i for i, card in enumerate(DECK)}
RANKS = '23456789TJQKA'
MAX_BYTES = 16 * 1024 * 1024


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf-8')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def strict_json(data):
    def pairs(rows):
        result = {}
        for key, value in rows:
            if key in result:
                raise ValueError('duplicate_json_key: ' + key)
            result[key] = value
        return result

    def invalid(value):
        raise ValueError('nonfinite_json: ' + value)

    return json.loads(data, object_pairs_hook=pairs, parse_constant=invalid)


def schema_validate(value, schema, root=None, path='$'):
    """The complete keyword subset used by the pinned shared schema, no dependencies."""
    root = schema if root is None else root
    if '$ref' in schema:
        target = root
        for key in schema['$ref'].removeprefix('#/').split('/'):
            target = target[key]
        return schema_validate(value, target, root, path)
    if 'oneOf' in schema:
        matches = 0
        for option in schema['oneOf']:
            try:
                schema_validate(value, option, root, path)
                matches += 1
            except ValueError:
                pass
        if matches != 1:
            raise ValueError('schema_oneOf: ' + path)
    checks = {'object': type(value) is dict, 'array': type(value) is list,
              'string': type(value) is str, 'integer': type(value) is int,
              'number': type(value) in (int, float) and math.isfinite(value)}
    if 'type' in schema and not checks.get(schema['type'], False):
        raise ValueError('schema_type: ' + path)
    if 'const' in schema and canonical(value) != canonical(schema['const']):
        raise ValueError('schema_const: ' + path)
    if 'enum' in schema and not any(canonical(value) == canonical(v) for v in schema['enum']):
        raise ValueError('schema_enum: ' + path)
    if isinstance(value, dict):
        if not set(schema.get('required', ())) <= value.keys():
            raise ValueError('schema_required: ' + path)
        props = schema.get('properties', {})
        if schema.get('additionalProperties') is False and not value.keys() <= props.keys():
            raise ValueError('schema_extra: ' + path)
        for key in value.keys() & props.keys():
            schema_validate(value[key], props[key], root, path + '.' + key)
    if isinstance(value, list):
        if not schema.get('minItems', 0) <= len(value) <= schema.get('maxItems', math.inf):
            raise ValueError('schema_items: ' + path)
        if schema.get('uniqueItems') and len({canonical(v) for v in value}) != len(value):
            raise ValueError('schema_unique: ' + path)
        if 'items' in schema:
            for index, item in enumerate(value):
                schema_validate(item, schema['items'], root, f'{path}[{index}]')
    if isinstance(value, str):
        if not schema.get('minLength', 0) <= len(value) <= schema.get('maxLength', math.inf):
            raise ValueError('schema_string_length: ' + path)
        if 'pattern' in schema and re.search(schema['pattern'], value) is None:
            raise ValueError('schema_pattern: ' + path)
    if type(value) in (int, float):
        if not math.isfinite(value) or not schema.get('minimum', -math.inf) <= value <= schema.get('maximum', math.inf):
            raise ValueError('schema_number: ' + path)
    if 'not' in schema:
        try:
            schema_validate(value, schema['not'], root, path)
        except ValueError:
            pass
        else:
            raise ValueError('schema_not: ' + path)
    if 'if' in schema:
        try:
            schema_validate(value, schema['if'], root, path)
            condition = True
        except ValueError:
            condition = False
        branch = 'then' if condition else 'else'
        if branch in schema:
            schema_validate(value, schema[branch], root, path)


def hand_class(cards):
    a, b = sorted(cards, key=lambda c: RANKS.index(c[0]), reverse=True)
    return a[0] + b[0] + ('' if a[0] == b[0] else 's' if a[1] == b[1] else 'o')


def combo_key(cards):
    if len(cards) != 2 or cards[0] == cards[1] or any(c not in CARD_INDEX for c in cards):
        raise ValueError('invalid_own_cards')
    return ''.join(sorted(cards, key=CARD_INDEX.get))


def action_key(action):
    return action['kind'], action.get('raiseTo', 0)


def path_key(path):
    if type(path) is not list or len(path) > 64:
        raise ValueError('invalid_public_path')
    for action in path:
        if (type(action) is not dict or action.get('actor') not in ('BB', 'SB')
                or action.get('kind') not in ('fold', 'check', 'call', 'raise')
                or action.keys() != ({'actor', 'kind', 'raiseTo'} if action['kind'] == 'raise' else {'actor', 'kind'})
                or (action['kind'] == 'raise' and (type(action['raiseTo']) is not int or not 1 <= action['raiseTo'] <= 10000))):
            raise ValueError('invalid_public_path_action')
    return tuple((0 if a['actor'] == 'BB' else 1, *action_key(a)) for a in path)


def tree_hash(document):
    return sha(canonical({'contract': CONTRACT, 'rules': document['rules'],
                         'nodes': [{key: node[key] for key in ('sourceOffset', 'path', 'actor', 'actions')}
                                   for node in sorted(document['nodes'], key=lambda n: n['sourceOffset'])]}))


def ledger(path):
    """Read-only preflop contribution accounting, never a rule/settlement engine."""
    bets, next_actor = [100, 50], 1
    for index, (actor, kind, amount) in enumerate(path):
        if actor != next_actor:
            raise ValueError('blueprint_path_actor')
        if kind == 'raise':
            if amount <= max(bets) or amount > 10000:
                raise ValueError('blueprint_raise_to')
            bets[actor] = amount
        elif kind == 'call':
            if bets[actor] >= max(bets):
                raise ValueError('blueprint_call_without_price')
            bets[actor] = max(bets)
            if index != 0 or actor != 1:
                raise ValueError('decision_after_preflop_terminal_call')
        elif kind == 'check':
            if bets[actor] != max(bets):
                raise ValueError('blueprint_check_with_price')
            raise ValueError('decision_after_preflop_terminal_check')
        elif kind == 'fold':
            raise ValueError('decision_after_fold')
        else:
            raise ValueError('blueprint_path_action')
        next_actor = 1 - actor
    return tuple(bets), next_actor


@dataclass(slots=True)
class Node:
    offset: int
    path: tuple
    actor: int
    actions: tuple
    rows: array | None
    unavailable: str | None
    bets: tuple
    factors: tuple | None = None
    own_mass: array | None = None
    opponent_compatible: array | None = None


class Blueprint:
    def __init__(self, document, *, file_sha, allow_synthetic=False):
        if document['source']['kind'] == 'synthetic-test' and not allow_synthetic:
            raise ValueError('synthetic_test_not_allowed')
        if tree_hash(document) != document['treeHash']:
            raise ValueError('blueprint_tree_hash')
        self.file_sha, self.tree_hash = file_sha, document['treeHash']
        self.id, self.source = document['id'], document['source']
        self.synthetic = self.source['kind'] == 'synthetic-test'
        self.class_order, self.combo_order = tuple(document['classOrder']), tuple(document['comboOrder'])
        expected_classes = {hand_class((a, b)) for a, b in combinations(DECK, 2)}
        if set(self.class_order) != expected_classes or len(self.class_order) != 169:
            raise ValueError('class_domain_mismatch')
        self.class_index = {value: i for i, value in enumerate(self.class_order)}
        self.combo_index = {}
        for index, combo in enumerate(self.combo_order):
            key = combo_key((combo[:2], combo[2:]))
            if key in self.combo_index:
                raise ValueError('duplicate_physical_combo')
            self.combo_index[key] = index
        if len(self.combo_index) != 1326:
            raise ValueError('combo_domain_mismatch')
        self.combo_classes = array('B', [self.class_index[hand_class((c[:2], c[2:]))]
                                         for c in self.combo_order])
        self.roots = tuple(array('d', weights) for weights in document['rootRanges'])
        if any(not math.isfinite(sum(weights)) for weights in self.roots):
            raise ValueError('invalid_root_range')
        self.nodes = {}
        offsets = set()
        for item in document['nodes']:
            path = path_key(item['path'])
            if path in self.nodes or item['sourceOffset'] in offsets:
                raise ValueError('duplicate_node_path_or_offset')
            offsets.add(item['sourceOffset'])
            bets, actor = ledger(path)
            if actor != (0 if item['actor'] == 'BB' else 1):
                raise ValueError('node_actor_mismatch')
            actions = tuple(action_key(a) for a in item['actions'])
            if len(set(actions)) != len(actions):
                raise ValueError('duplicate_action')
            for kind, amount in actions:
                if ((kind == 'raise' and not max(bets) < amount <= 10000)
                        or (kind == 'call' and bets[actor] == max(bets))
                        or (kind == 'check' and bets[actor] != max(bets))):
                    raise ValueError('menu_contribution_conflict')
            policy = item['policy']
            rows = None
            if policy['status'] == 'candidate':
                if any(len(row) != len(actions) or abs(math.fsum(row) - 1) > 1e-12 for row in policy['rows']):
                    raise ValueError('invalid_probability_row')
                rows = array('d', (p for row in policy['rows'] for p in row))
            self.nodes[path] = Node(item['sourceOffset'], path, actor, actions, rows,
                                    policy.get('reason'), bets)
        if () not in self.nodes:
            raise ValueError('missing_root_node')
        for path, node in sorted(self.nodes.items(), key=lambda row: len(row[0])):
            factors = [array('d', self.roots[0]), array('d', self.roots[1])]
            lineage_ok = True
            for index, (actor, kind, amount) in enumerate(path):
                parent = self.nodes.get(path[:index])
                if parent is None or parent.rows is None:
                    lineage_ok = False
                    break
                if actor != parent.actor or (kind, amount) not in parent.actions:
                    raise ValueError('action_not_in_parent_menu')
                action_index = parent.actions.index((kind, amount))
                width = len(parent.actions)
                for ci, class_index in enumerate(self.combo_classes):
                    factors[actor][ci] *= parent.rows[class_index * width + action_index]
            if lineage_ok:
                node.factors = tuple(factors)
                node.own_mass = factors[node.actor]
                opponent = factors[1 - node.actor]
                per_card = {c: 0.0 for c in DECK}
                total = math.fsum(opponent)
                for combo, weight in zip(self.combo_order, opponent):
                    per_card[combo[:2]] += weight
                    per_card[combo[2:]] += weight
                node.opponent_compatible = array('d', (
                    max(0.0, total - per_card[c[:2]] - per_card[c[2:]] + weight)
                    for c, weight in zip(self.combo_order, opponent)))

    def distribution(self, node, cards):
        index = self.combo_index[combo_key(cards)]
        if node.rows is None:
            return None, 'unavailable:' + node.unavailable
        if node.factors is None:
            return None, 'unavailable-prefix-policy'
        if node.own_mass[index] <= 0 or node.opponent_compatible[index] <= 0:
            return None, 'zero-reach'
        start = self.combo_classes[index] * len(node.actions)
        return tuple(node.rows[start:start + len(node.actions)]), None

    def public_prefix(self, path):
        node = self.nodes.get(path_key(path))
        if node is None or node.factors is None or node.rows is None:
            reason = ('off-tree' if node is None else node.unavailable
                      if node.rows is None else 'unavailable-prefix-policy')
            return {'status': 'unavailable', 'reason': reason,
                    'rangeOrigin': 'unavailable; frozen continuation requires Bot replay',
                    'actualCompleteBotRange': False}
        return {'status': 'candidate', 'blueprintId': self.id, 'blueprintSha256': self.file_sha,
                'treeHash': self.tree_hash, 'actor': 'BB' if node.actor == 0 else 'SB',
                'reachStatus': 'positive' if any(w > 0 and node.opponent_compatible[i] > 0
                                                for i, w in enumerate(node.own_mass)) else 'zero-reach',
                'rangeOrigin': 'source-blueprint-independent-factors', 'actualCompleteBotRange': False,
                'classOrder': self.class_order, 'comboOrder': self.combo_order,
                'rootToPrefixFactors': [list(w) for w in node.factors],
                'actions': [{'kind': k, **({'raiseTo': v} if k == 'raise' else {})} for k, v in node.actions],
                'rows': [list(node.rows[i:i + len(node.actions)])
                         for i in range(0, len(node.rows), len(node.actions))]}


def load_blueprint(path, expected_sha, schema_path, expected_tree, *, allow_synthetic=False):
    path, schema_path = Path(path), Path(schema_path)
    if path.is_symlink() or schema_path.is_symlink() or not 1 <= path.stat().st_size <= MAX_BYTES:
        raise ValueError('blueprint_size_or_symlink')
    schema_bytes = schema_path.read_bytes()
    if sha(schema_bytes) != SCHEMA_SHA:
        raise ValueError('shared_schema_hash_mismatch')
    data = path.read_bytes()
    if sha(data) != expected_sha:
        raise ValueError('blueprint_file_hash')
    document = strict_json(data)
    schema_validate(document, strict_json(schema_bytes))
    if document['treeHash'] != expected_tree:
        raise ValueError('expected_tree_mismatch')
    return Blueprint(document, file_sha=expected_sha, allow_synthetic=allow_synthetic)
