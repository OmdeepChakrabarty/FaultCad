import json, os, sys, glob, unittest
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT,"tools"))
import kb_agent
kb_agent._lazy()

class IntegrityTests(unittest.TestCase):
    def test_no_dangling_parts(self):
        comps=set(kb_agent._COMPONENTS)
        for f in glob.glob(os.path.join(ROOT,"kb","assemblies","*.json")):
            a=json.load(open(f))
            for p in a["graph"]["parts"]:
                self.assertIn(p["part"], comps, f"{a['id']} missing {p['part']}")
    def test_component_props(self):
        for cid,e in kb_agent._COMPONENTS.items():
            self.assertIn("provenance", e)
            self.assertIn("id", e)
    def test_dangling_mates_fixed(self):
        pu=kb_agent.kb_get("pulley-gt2-16t")
        self.assertNotIn("belt-gt2", pu["connections"].get("mates_with",[]))