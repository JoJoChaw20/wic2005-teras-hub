"""Compiler contracts and semantic edge cases; live packets are a separate gate."""
import copy
import pathlib
import unittest

import yaml

from comparison.backends import nft_normalize, nft_rule, openflow
from comparison.policy import compile_policy, multicast
from comparison.backends import Stage
from unittest.mock import Mock
from recovery.models import Policy, FORWARD, REPLY

ROOT = pathlib.Path(__file__).resolve().parents[1]


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.intent = yaml.safe_load((ROOT / 'intent/teras-hub.yaml').read_text())
        self.identities = {'a1': dict(mac='02:00:00:00:00:01', linklocal='fe80::1'),
                           'a2': dict(mac='02:00:00:00:00:02', linklocal='fe80::2')}
        self.entries = compile_policy(self.intent, self.identities)

    def test_logical_ids_survive_expansion(self):
        self.assertEqual({e.rule for e in self.entries},
                         {r['id'] for r in self.intent['policy']['rules']})
        self.assertEqual(len({(e.rule, e.part) for e in self.entries}), len(self.entries))

    def test_existing_c5_contract_and_single_forward_entry_preserved(self):
        baseline = Policy.from_intent(ROOT / 'intent/teras-hub.yaml')
        self.assertIn(FORWARD, baseline.rules)
        self.assertIn(REPLY, baseline.rules)
        self.assertEqual(len([e for e in self.entries if e.rule == 10]), 1)
        self.assertEqual(len([e for e in self.entries if e.rule == 11]), 1)

    def test_reply_is_bound_to_ingress_and_both_endpoints(self):
        reply = next(e for e in self.entries if e.rule == 11)
        self.assertEqual((reply.ingress, reply.egress, reply.src, reply.dst, reply.sport),
                         ('policy-out', 'eth3', '10.3.1.20', '10.3.1.10', 8080))
        self.assertIn('in_port=7', openflow(reply, {'eth3': 9, 'policy-out': 7}, 100))
        self.assertIn('oifname "eth3"', nft_rule(reply))

    def test_nd_is_targeted_and_dad_is_not_a_general_exception(self):
        nd = [e for e in self.entries if e.target]
        self.assertTrue(nd)
        self.assertTrue(all(e.hop == 255 and e.kind in (135, 136) for e in nd))
        dad = [e for e in nd if e.src == '::']
        self.assertEqual(len(dad), 4)
        self.assertTrue(all(e.dst == multicast(e.target) and e.kind == 135 for e in dad))
        self.assertFalse(any(e.kind in (133, 134, 137) for e in self.entries))

    def test_reject_cross_tenant_and_unknown_protocol(self):
        for field, value in [('dst', 'b2'), ('protocol', 'sctp'), ('action', 'deny')]:
            bad = copy.deepcopy(self.intent)
            bad['policy']['rules'][0][field] = value
            with self.assertRaises(ValueError):
                compile_policy(bad, self.identities)

    def test_duplicate_ids_and_invalid_port_rejected(self):
        for mutate in (lambda p: p['rules'].append(p['rules'][0]),
                       lambda p: p['rules'][0].update(dst_port=0),
                       lambda p: p.update(default_action='allow')):
            bad = copy.deepcopy(self.intent)
            mutate(bad['policy'])
            with self.assertRaises(ValueError):
                compile_policy(bad, self.identities)

    def test_nft_normalization_preserves_semantics_and_order(self):
        observed = {'nftables': [{'metainfo': {'version': 'x'}},
                    {'rule': {'handle': 12, 'expr': [{'counter': {'packets': 2, 'bytes': 9}},
                                                   {'accept': None}], 'comment': 'c3:10:0'}}]}
        normalized = nft_normalize(observed)
        self.assertNotIn('handle', str(normalized))
        self.assertNotIn('packets', str(normalized))
        changed = copy.deepcopy(observed)
        changed['nftables'][1]['rule']['expr'][-1] = {'drop': None}
        self.assertNotEqual(normalized, nft_normalize(changed))

    def test_unsupported_attachment_rejected(self):
        bad = copy.deepcopy(self.intent)
        next(a for a in bad['attachments'] if a['id'] == 'a1')['leaf'] = 'l2'
        with self.assertRaises(ValueError):
            compile_policy(bad, self.identities)

    def test_failed_verification_never_admits_and_reapply_never_writes(self):
        stage = Stage(self.intent, 'openflow')
        stage.verify = Mock(side_effect=RuntimeError('drift'))
        stage.gate = Mock()
        with self.assertRaises(RuntimeError):
            stage.admit()
        stage.gate.assert_called_once_with()
        stage.verify = Mock(return_value=True)
        stage.gate.reset_mock()
        self.assertEqual(stage.apply(), [])
        stage.gate.assert_not_called()

    def test_readback_command_failure_cannot_look_like_empty_diff(self):
        stage = Stage(self.intent, 'openflow')
        stage.lab = Mock()
        stage.lab.temp = pathlib.Path('/tmp/c3-test')
        stage.file = pathlib.Path('/tmp/c3-test/expected.flows')
        stage.membership = Mock()
        stage.lab.cmd.side_effect = RuntimeError('command failed with no stdout')
        with self.assertRaises(RuntimeError):
            stage.verify()
        self.assertEqual(stage.lab.cmd.call_args.kwargs['check'], True)


if __name__ == '__main__':
    unittest.main()
