#!/usr/bin/env python3
"""IP limit per SSH account: login log, real client IP behind the proxies, and
which connections get cut."""
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load(path, name):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    sys.dont_write_bytecode = True
    loader.exec_module(module)
    return module


limit = load(ROOT / "data/ssh-limit.py", "katsu_limit")


def session(user, ip, pid, age, idle=0):
    return {"user": user, "ip": ip, "pids": [pid], "age": age, "idle": idle}


def cut(sessions, limits, kicked=None):
    return [(user, ip) for user, ip, _ in limit.over_limit(sessions, limits, kicked or {}, 1000)]


class Rules(unittest.TestCase):
    def test_newest_ip_is_cut(self):
        sessions = [session("budi", "1.1.1.1", 1, 500), session("budi", "2.2.2.2", 2, 100),
                    session("ani", "3.3.3.3", 3, 100)]
        self.assertEqual(cut(sessions, {"budi": 1, "ani": 1}), [("budi", "2.2.2.2")])
        self.assertEqual(cut(sessions, {"budi": 2}), [])
        self.assertEqual(cut(sessions, {}), [])

    def test_one_phone_with_many_connections_is_one_ip(self):
        self.assertEqual(cut([session("budi", "1.1.1.1", n, 100 * n) for n in range(1, 6)], {"budi": 1}), [])

    def test_changing_network_does_not_lock_out(self):
        # New network, old connection not yet silent for long: wait.
        self.assertEqual(cut([session("budi", "1.1.1.1", 1, 900, 20), session("budi", "2.2.2.2", 2, 20)],
                             {"budi": 1}), [])
        # Old connection went silent: only the new one counts.
        self.assertEqual(cut([session("budi", "1.1.1.1", 1, 900, 80), session("budi", "2.2.2.2", 2, 80)],
                             {"budi": 1}), [])

    def test_reconnecting_app_is_cut_at_once(self):
        sessions = [session("budi", "1.1.1.1", 1, 900), session("budi", "2.2.2.2", 2, 3)]
        self.assertEqual(cut(sessions, {"budi": 1}), [])
        self.assertEqual(cut(sessions, {"budi": 1}, {"budi 2.2.2.2": 900}), [("budi", "2.2.2.2")])
        self.assertEqual(cut(sessions, {"budi": 1}, {"budi 2.2.2.2": 100}), [])

    def test_unknown_ip_counts_per_connection(self):
        self.assertEqual(cut([session("budi", "", 1, 900), session("budi", "", 2, 100)], {"budi": 1}),
                         [("budi", "pid 2")])

    def test_login_log(self):
        lines = [
            "Dec 23 11:00:00 vps dropbear[11]: Password auth succeeded for 'sunek-bantu' from 127.0.0.1:40001",
            "2026-12-23T11:00:00.1+07:00 vps sshd[12]: Accepted password for budi from 9.9.9.9 port 40002 ssh2",
            # A login name must not be able to pose as somebody else's login.
            "Dec 23 11:00:00 vps sshd[13]: Failed password for invalid user x sshd[14]: Accepted from 1.1.1.1 port 1 ssh2",
            "Dec 23 11:00:00 vps dropbear[15]: Bad password attempt for 'budi' from 127.0.0.1:40005",
        ]
        self.assertEqual(limit.parse_logins(lines), {(11, "40001"): "sunek-bantu", (12, "40002"): "budi"})


class Command(unittest.TestCase):
    def test_set_list_and_cron(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "ssh.txt").write_text("budi\nsunek-bantu\n")
            env = dict(os.environ, KATSU_LIMIT_FILE=str(tmp / "limit.txt"), KATSU_SSH_LIST=str(tmp / "ssh.txt"),
                       KATSU_LIMIT_CRON=str(tmp / "cron"), KATSU_LIMIT_RUN=str(tmp / "run"))

            def call(*args):
                return subprocess.run([sys.executable, str(ROOT / "data/ssh-limit.py"), *args], env=env,
                                      capture_output=True, text=True)
            self.assertEqual(call("set", "sunek-bantu", "5").returncode, 0)
            self.assertEqual(call("set", "budi", "2").returncode, 0)
            self.assertEqual((tmp / "limit.txt").read_text(), "budi 2\nsunek-bantu 5\n")
            self.assertEqual(call("get", "sunek-bantu").stdout, "5\n")
            self.assertIn("katsu-limit watch", (tmp / "cron").read_text())
            for bad in (("set", "hantu", "1"), ("set", "budi", "-1"), ("set", "budi", "101"), ("set", "budi", "x"), ()):
                self.assertNotEqual(call(*bad).returncode, 0, bad)
            for user in ("budi", "sunek-bantu"):
                self.assertEqual(call("set", user, "0").returncode, 0)
            self.assertFalse((tmp / "cron").exists())


class ProxyKnowsClient(unittest.TestCase):
    def ask(self, script, request):
        """Send request through the real proxy; return the client IP katsu-limit sees."""
        with tempfile.TemporaryDirectory() as tmp:
            server = socket.create_server(("127.0.0.1", 0))
            probe = socket.create_server(("127.0.0.1", 0))
            port, target = probe.getsockname()[1], server.getsockname()[1]
            probe.close()
            code = (ROOT / "data" / script).read_text()
            code = code.replace("(22, 69, 109, 110, 143, 50000)", f"({target},)")
            code = code.replace("127.0.0.1:69'", f"127.0.0.1:{target}'").replace("127.0.0.1:109'", f"127.0.0.1:{target}'")
            path = Path(tmp) / "proxy.py"
            path.write_text(code)
            proc = subprocess.Popen([sys.executable, str(path), str(port)], env=dict(os.environ, KATSU_WS_DIR=tmp),
                                    stdout=subprocess.DEVNULL)
            try:
                for _ in range(50):
                    try:
                        client = socket.create_connection(("127.0.0.1", port), timeout=5)
                        break
                    except OSError:
                        time.sleep(0.1)
                for part in request:
                    client.sendall(part)
                    time.sleep(0.1)
                self.assertIn(b"101", client.recv(4096))
                conn, peer = server.accept()
                client.sendall(b"SSH-2.0-client\r\n")
                self.assertEqual(conn.recv(4096), b"SSH-2.0-client\r\n")
                limit.WS_DIR = tmp
                found = limit.client_ip("127.0.0.1", str(target), str(peer[1]))
                client.close()
                for _ in range(50):
                    if not limit.client_ip("127.0.0.1", str(target), str(peer[1])):
                        break
                    time.sleep(0.1)
                else:
                    self.fail("file IP tidak dihapus setelah koneksi selesai")
                conn.close()
                return found
            finally:
                proc.kill()
                proc.wait()
                server.close()

    def test_nginx_header(self):
        self.assertEqual(self.ask("ws-stunnel", [b"GET / HTTP/1.1\r\nX-Real-IP: 5.6.7.8\r\nHost: a\r\n\r\n"]), "5.6.7.8")

    def test_stunnel_proxy_line(self):
        hello = b"PROXY TCP4 5.6.7.8 10.0.0.1 1234 2083\r\n"
        enhanced = b"PATCH / HTTP/1.1\r\nHost: bug.com\r\nHost: a\r\nUpgrade: websocket\r\n\r\n"
        self.assertEqual(self.ask("dropbear-ws.py", [hello, enhanced]), "5.6.7.8")
        self.assertEqual(self.ask("dropbear-ws.py", [hello + enhanced]), "5.6.7.8")

    def test_direct_client_cannot_fake_ip(self):
        self.assertEqual(self.ask("dropbear-ws.py", [b"GET / HTTP/1.1\r\nX-Real-IP: 5.6.7.8\r\n\r\n"]), "")


if __name__ == "__main__":
    unittest.main()
