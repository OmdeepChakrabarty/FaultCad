import json, sys, os, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import kb_agent

class CalcTests(unittest.TestCase):
    def test_centre(self):
        r = kb_agent.calc_centre_distance(18, 30, 2)
        self.assertAlmostEqual(r["value"], 48.0)
        self.assertEqual(r["label"], "verified-arithmetic")
    def test_grashof(self):
        r = kb_agent.calc_grashof(150, 60, 120, 80)
        self.assertFalse(r["value"])
    def test_stack(self):
        r = kb_agent.calc_stack([0.1, 0.05, 0.05])
        self.assertAlmostEqual(r["worst_case"], 0.2)
    def test_dof(self):
        self.assertEqual(kb_agent.calc_dof(4, 4)["value"], 1)