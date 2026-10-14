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
        res=copilot.configure("ASM-ENGINE-BAY-01", {"required_power_kw":90,"cooling_mode":"closed loop","shaft_angle_deg":14})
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
    def test_readonly(self):
        import pathlib
        txt=pathlib.Path(ROOT,"web","app.js").read_text()
        for bad in ("DragControls","TransformControls","contenteditable"):
            self.assertNotIn(bad, txt)