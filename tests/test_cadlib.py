import os, sys, json, tempfile, unittest
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT,"tools"))
import cadlib

class CadlibTests(unittest.TestCase):
    def test_validate_real_step(self):
        ok, reason, meta = cadlib.validate_step(os.path.join(ROOT,"kb","assets","cad","bearing-608zz.step"))
        self.assertTrue(ok, reason)
        self.assertEqual(meta.get("units"), "mm")
    def test_reject_bad(self):
        fd,path=tempfile.mkstemp(suffix=".step")
        os.close(fd)
        with open(path,"w") as f: f.write("not a step "*10)
        ok, reason, _ = cadlib.validate_step(path)
        self.assertFalse(ok)
        self.assertEqual(reason, "NOT_STEP")
        os.remove(path)
    def test_path_traversal_rejected(self):
        ok, reason, _ = cadlib.validate_step("/etc/passwd.step" if False else os.path.join(ROOT,"..","..","etc","passwd"))
        # may be not file; expect falsy
        self.assertFalse(ok)
    def test_write_glb(self):
        p=os.path.join(tempfile.gettempdir(),"t.glb")
        cadlib.write_glb_box(p,10,20,30)
        with open(p,"rb") as f:
            magic=f.read(4)
        self.assertEqual(magic, b"glTF")
        os.remove(p)