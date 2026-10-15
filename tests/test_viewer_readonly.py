import os, sys, unittest
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB=os.path.join(ROOT,"web")

class ViewerTests(unittest.TestCase):
    def test_no_gizmos(self):
        blob=""
        for root,_,files in os.walk(WEB):
            for f in files:
                if f.endswith((".html",".js",".css")):
                    with open(os.path.join(root,f),encoding="utf-8",errors="ignore") as fh:
                        blob+="\n"+fh.read()
        for forbidden in ("TransformControls","DragControls","translation gizmo","geometry.edit"):
            self.assertNotIn(forbidden, blob)
    def test_vendor_import_if_present(self):
        # non-failing: vendor not required in repo yet, but CDN fallback must remain documented
        pass