"""Regressions for the browser's conversion contract and local/public split."""

import json
import shutil
import unittest
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from http.server import ThreadingHTTPServer

from workbench.app import BUILD, ROOT, WorkbenchHandler, convert_submission


class WorkbenchTest(unittest.TestCase):
    def test_form_validation(self):
        payload = dict(top="pipe3", mode="pipeline", source="module pipe3; endmodule")
        for change in ({"top": "two words"}, {"delays": [1, -1]}, {"mode": "autonomous", "enable": ""},
                       {"mode": "unknown"}, {"source": ""}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                convert_submission(payload | change, None)

    @unittest.skipUnless(shutil.which("yosys"), "Yosys required")
    def test_convert_user_file_in_directory_with_spaces(self):
        BUILD.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="user design ", dir=BUILD) as tmp:
            source = (ROOT / "examples/pipe3/pipe3.v").read_text()
            design = convert_submission(dict(top="pipe3", mode="pipeline", source=source), Path(tmp))
            self.assertEqual(design["delays"], [1, 1])
            self.assertEqual(design["stages"][1], [dict(name="s2", bits=9, inputs=["s1_a", "s1_b"])])
            self.assertIn("module pipe3_async", design["verilog"])
            self.assertNotIn("trace", design)

    def test_local_http_contract(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), WorkbenchHandler) as server:
            server.authority = f"127.0.0.1:{server.server_port}"
            server.gallery = b'{"local":true,"examples":[]}'
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                conn.request("GET", "/gallery.json")
                self.assertTrue(json.loads(conn.getresponse().read())["local"])
                conn.request("POST", "/api/convert", b"{}", {"Content-Type":"application/json"})
                response = conn.getresponse()
                self.assertEqual(response.status, 403)
                response.read()
                conn.request("POST", "/api/convert", b"{}", {"Content-Type":"application/json",
                             "Origin":f"http://{server.authority}"})
                response = conn.getresponse()
                self.assertEqual(response.status, 422)
                self.assertIn("module name", json.loads(response.read())["error"])
                conn.close()
            finally:
                server.shutdown()
                worker.join()
