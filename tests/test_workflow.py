import json, os, sys, unittest
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT,"tools"))
import kb_agent, copilot, sim

kb_agent._lazy()

class WorkflowTests(unittest.TestCase):
    def test_engine_parts_and_connections(self):
        asm=kb_agent.kb_get("ASM-ENGINE-BAY-01")
        self.assertEqual(len(asm["placements"]), 9)
        self.assertGreaterEqual(len(asm["graph"]["edges"]), 5)
        for p in asm["graph"]["parts"]:
            self.assertIn(p["part"], kb_agent._COMPONENTS)
    def test_diff_and_before_after(self):
        res=copilot.configure("ASM-ENGINE-BAY-01", {"required_power_kw":90,"budget_band":"budget","cooling_mode":"closed loop","shaft_angle_deg":14})
        self.assertIn("diff", res)
        self.assertTrue(res["refused_swaps"])
    def test_thermal_inputs(self):
        s=sim.thermal_engine_bay(60,"nominal",2,300,450,["coolant flow rate"])
        self.assertEqual(s["unit"] if "unit" in s else "C", "C")
        self.assertIn("coolant", s["warnings"][0])
        for name in ("nominal","best","adverse"):
            r=sim.thermal_engine_bay(60,name,2,300,450,[])
            self.assertGreaterEqual(r["temperature_rise_c"], 0)
    def test_api_http_flows(self):
        from http.server import ThreadingHTTPServer
        import serve, threading, time, urllib.request
        srv=serve.ThreadingHTTPServer(("127.0.0.1",8796),serve.Handler)
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        time.sleep(0.4)
        try:
            data=json.load(urllib.request.urlopen("http://127.0.0.1:8796/api/assembly?id=ASM-ENGINE-BAY-01"))
            self.assertEqual(len(data["assembly"]["placements"]),9)
            req=urllib.request.Request("http://127.0.0.1:8796/api/sim",data=__import__("json").dumps({"assembly":"ASM-ENGINE-BAY-01"}).encode(),headers={"Content-Type":"application/json"})
            sd=json.load(urllib.request.urlopen(req))
            self.assertIn("adverse",sd["scenarios"])
            self.assertIn("warnings",sd["scenarios"]["nominal"] if False else sd["scenarios"]["adverse"])
        finally:
            srv.shutdown(); srv.server_close()
    def test_thermal_components_and_warnings(self):
        comps=sim.thermal_components("ASM-ENGINE-BAY-01","nominal",90,2,300,450,["coolant flow rate"])
        self.assertIn("engine-block-proxy", comps)
        self.assertIn("heat_share", comps["engine-block-proxy"])
        self.assertIn("temperature_c", comps["engine-block-proxy"])
    def test_diff_before_after(self):
        cfg=copilot.configure("ASM-ENGINE-BAY-01",{"required_power_kw":90,"budget_band":"standard","cooling_mode":"sea water","shaft_angle_deg":6})
        self.assertEqual(cfg["diff"]["added"], ["sea-water-strainer-75mm"])
        self.assertEqual(cfg["diff"]["removed"], ["sea-water-strainer-50mm"])
        self.assertTrue(cfg["accepted_swaps"])
        self.assertIn("sea-water-strainer-75mm", cfg["proposed_placements"])
        self.assertNotIn("sea-water-strainer-50mm", cfg["proposed_placements"])
        budget=copilot.configure("ASM-ENGINE-BAY-01",{"required_power_kw":90,"budget_band":"budget","cooling_mode":"sea water","shaft_angle_deg":6})
        self.assertTrue(budget["refused_swaps"])
    def test_gear_regression_label(self):
        import kb_agent
        p=kb_agent.propose_change("ASM-GEARTRAIN-01", {"spur-gear-30t-m2":{"teeth":45},"centre_distance_mm":63.0})
        self.assertEqual(p["label"],"verified-with-open-items")
    def test_engine_kb_validation(self):
        import kb_agent
        v=kb_agent.validate_assembly("ASM-ENGINE-BAY-01")
        self.assertTrue(v["all_pass"])
        self.assertTrue(v["has_open_items"])
        self.assertTrue(any(r["check"]=="R-CAPACITY" for r in v["results"]))
    def test_interview_defaults_validate(self):
        slots = copilot.interview_slots("ASM-ENGINE-BAY-01")
        self.assertTrue(slots)
        for s in slots:
            self.assertIn("default", s, "slot %s has no grounded default" % s["name"])
        answers = {s["name"]: s["default"] for s in slots}
        self.assertEqual(copilot.validate_answers("ASM-ENGINE-BAY-01", answers), [],
                         "built-in interview defaults must pass validation")

    def test_readonly(self):
        import pathlib
        txt=pathlib.Path(ROOT,"web","app.js").read_text()
        for bad in ("DragControls","TransformControls","contenteditable"):
            self.assertNotIn(bad, txt)