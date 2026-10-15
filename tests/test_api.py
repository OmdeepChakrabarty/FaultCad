import json, os, sys, threading, time, unittest, urllib.request, urllib.error
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT,"tools"))
import serve

class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv=serve.ThreadingHTTPServer(("127.0.0.1",8797), serve.Handler)
        cls.th=threading.Thread(target=cls.srv.serve_forever,daemon=True)
        cls.th.start(); time.sleep(0.5)
        cls.base="http://127.0.0.1:8797"
    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close()
    def get(self,p):
        with urllib.request.urlopen(self.base+p) as r: return r.status,json.loads(r.read())
    def post(self,p,body):
        req=urllib.request.Request(self.base+p,data=json.dumps(body).encode(),headers={"Content-Type":"application/json"})
        try:
            with urllib.request.urlopen(req) as r: return r.status,json.loads(r.read())
        except urllib.error.HTTPError as e: return e.code,json.loads(e.read())
    def test_kv(self):
        code,data=self.get("/api/kb")
        self.assertEqual(code,200); self.assertIn("counts",data)
    def test_traversal(self):
        for path in ("/kb-assets/../web/index.html","/web/../.git/HEAD"):
            try:
                urllib.request.urlopen(self.base+path)
                self.fail("expected block for "+path)
            except urllib.error.HTTPError as e:
                self.assertIn(e.code,(403,404))
    def test_geartrain_regression(self):
        code,res=self.post("/api/agent",{"prompt":"The output of my gear train turns too fast. Slow it down about 1.5x."})
        self.assertEqual(code,200)
        import json as _j
        # Proposed change through configure-like agent path already validated in kb_agent; service label could be corrected?
        self.assertEqual(res["label"],"verified-with-open-items")
    def test_configure(self):
        code,res=self.post("/api/configure",{"assembly":"ASM-ENGINE-BAY-01","answers":{"required_power_kw":60,"cooling_mode":"sea water","shaft_angle_deg":8}})
        self.assertEqual(code,200)
        self.assertIn("diff",res)
        # refused high power
        code2,res2=self.post("/api/configure",{"assembly":"ASM-ENGINE-BAY-01","answers":{"required_power_kw":90,"cooling_mode":"sea water","shaft_angle_deg":8,"budget_band":"budget"}})
        self.assertEqual(code2,200)
        self.assertTrue(res2["refused_swaps"])
    def test_sim(self):
        code,res=self.post("/api/sim",{"assembly":"ASM-ENGINE-BAY-01","rated_power_kw":60})
        self.assertEqual(code,200)
        self.assertIn("nominal",res["scenarios"])
        self.assertIn("adverse",res["scenarios"])
        self.assertIn("components",res)
        self.assertIn("engine-block-proxy",res["components"]["adverse"])
    def test_system(self):
        code,res=self.get("/api/system")
        self.assertEqual(code,200)
        self.assertIn("cad",res)
        self.assertIn("backend",res)
    def test_invalid_upload(self):
        code,res=self.post("/api/upload",{"filename":"x.txt","data_base64":"AAAA"})
        self.assertEqual(code,400)