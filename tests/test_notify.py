import io
import sys
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import notify  # noqa: E402


class NotifyTest(unittest.TestCase):
    def run_main(self, args, env, side_effect=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict("os.environ", env, clear=True), \
                mock.patch.object(notify.urllib.request, "urlopen", side_effect=side_effect) as m, \
                redirect_stdout(out), redirect_stderr(err):
            m.return_value = mock.MagicMock()
            code = notify.main(args)
        return code, m, out.getvalue() + err.getvalue()

    def test_no_topic_sends_nothing(self):
        code, m, _ = self.run_main(["--failure"], {})
        self.assertEqual(code, 0)
        m.assert_not_called()

    def test_failure_sends_once_with_run_link(self):
        code, m, out = self.run_main(["--failure"], {
            "NTFY_TOPIC": "dummy-topic", "GITHUB_REPOSITORY": "netafull/100kin-pochi", "GITHUB_RUN_ID": "1"})
        self.assertEqual(code, 0)
        self.assertEqual(m.call_count, 1)
        self.assertIn(b"https://github.com/netafull/100kin-pochi/actions/runs/1", m.call_args[0][0].data)
        self.assertNotIn("dummy-topic", out)

    def test_send_error_does_not_raise_or_leak_topic(self):
        code, _, out = self.run_main(["--failure"], {"NTFY_TOPIC": "dummy-topic"},
                                     side_effect=urllib.error.URLError("x"))
        self.assertEqual(code, 0)
        self.assertNotIn("dummy-topic", out)

    def test_unknown_args(self):
        self.assertEqual(self.run_main([], {"NTFY_TOPIC": "t"})[0], 1)


if __name__ == "__main__":
    unittest.main()
