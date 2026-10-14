import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import sim

class SimTests(unittest.TestCase):
    def test_fourbar_min_angle(self):
        m, valid, total = sim.fourbar_min_transmission_angle(150,60,120,80)
        self.assertIsNotNone(m)
        self.assertGreaterEqual(valid, total * 0.7)
    def test_thermal_scenarios(self):
        r = sim.thermal_engine_bay(60, "adverse", 2.0, 300, 450, ["coolant flow rate"])
        self.assertEqual(r["status"], "critical" if r["steady_state_c"]>=100 else r["status"])
        self.assertIn("coolant flow rate", r["warnings"])
        self.assertEqual(r["label"], "estimate")
    def test_kinematics(self):
        self.assertAlmostEqual(sim.kinematics_engine_bay(0, 2.0)["propeller_rpm_factor"], 0.5)