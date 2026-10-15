import os, subprocess, unittest, shutil
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB=os.path.join(ROOT,"web")

class FrontendTests(unittest.TestCase):
    def test_js_syntax(self):
        node=shutil.which("node")
        if not node:
            self.skipTest("node not available")
        r=subprocess.run([node,"--check",os.path.join(WEB,"app.js")],capture_output=True,text=True)
        self.assertEqual(r.returncode,0, r.stderr)
    def test_no_edit_controls(self):
        with open(os.path.join(WEB,"app.js")) as fa, open(os.path.join(WEB,"index.html")) as fh:
            blob=fa.read()+fh.read()
        for bad in ("TransformControls","DragControls","onPointerDrag","contenteditable"):
            self.assertNotIn(bad,blob)
    def test_vendor_present(self):
        self.assertTrue(os.path.isfile(os.path.join(WEB,"vendor","three","build","three.module.js")))
    def test_dom_ids_exist(self):
        import re
        with open(os.path.join(WEB,"app.js")) as fa, open(os.path.join(WEB,"index.html")) as fh:
            js=fa.read(); html=fh.read()
        ids=set(re.findall(r"getElementById\('([^']+)'\)", js))
        # ids may be created dynamically in JS; accept definitions in either file
        defined=set(re.findall(r'id="([^"]+)"', html)) | set(re.findall(r'id="([^"]+)"', js))
        for i in ids:
            self.assertIn(i, defined, f"missing #{i}")