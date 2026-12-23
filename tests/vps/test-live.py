#!/usr/bin/env python3
"""Use a freshly installed VPS the way a customer does. Run as root in CI only.

Tests run in order and share the machine, like tests/vps/install.sh left it.
"""
from datetime import date, timedelta
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
DOMAIN = "vps.autosc.invalid"
CONFIG = Path("/etc/xray/config.json")
CERT = "/etc/xray/xray.crt"
SERVICES = ["ssh", "dropbear", "stunnel4", "squid", "nginx", "xray", "ws-dropbear", "ws-stunnel", "ws-ovpn",
            "cron", "autosc-api"]
WORK = Path(tempfile.mkdtemp())
# Opens an SSH-WS connection like HTTP Custom / HTTP Injector: TLS, upgrade
# payload, then raw SSH bytes. Used as ssh ProxyCommand.
WS_CLIENT = '''
import os, socket, ssl, sys, threading
context = ssl.create_default_context(cafile="%s")
context.check_hostname = False
raw = socket.create_connection(("127.0.0.1", 443), timeout=20)
s = context.wrap_socket(raw, server_hostname="%s")
s.sendall(b"GET / HTTP/1.1\\r\\nHost: %s\\r\\nUpgrade: websocket\\r\\nConnection: Upgrade\\r\\n\\r\\n")
head = b""
while b"\\r\\n\\r\\n" not in head:
    data = s.recv(1)
    if not data: sys.exit("closed: %%r" %% head)
    head += data
if b" 101 " not in head.split(b"\\r\\n")[0] + b" ": sys.exit("no upgrade: %%r" %% head)
s.settimeout(None)
def up():
    while True:
        data = os.read(0, 16384)
        if not data: os._exit(0)
        s.sendall(data)
threading.Thread(target=up, daemon=True).start()
while True:
    data = s.recv(16384)
    if not data: break
    os.write(1, data)
''' % (CERT, DOMAIN, DOMAIN)


def sh(*cmd, **kw):
    kw.setdefault("timeout", 120)
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def day(offset):
    return (date.today() + timedelta(days=offset)).isoformat()


def wait_for(check, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.3)
    return False


def port_open(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=2).close()
        return True
    except OSError:
        return False


def api(method, path, body=None):
    """Call the API through nginx + TLS, verifying the installed certificate."""
    key = Path("/etc/autosc-api/first-key.txt").read_text().strip()
    result = sh("curl", "-sS", "--cacert", CERT, "--resolve", f"{DOMAIN}:443:127.0.0.1", "-X", method,
                "-H", f"X-API-Key: {key}", "-w", "\n%{http_code}", f"https://{DOMAIN}/api{path}",
                *(["-d", json.dumps(body)] if body is not None else []))
    text, _, code = result.stdout.rpartition("\n")
    return int(code or 0), json.loads(text) if text.strip().startswith("{") else text + result.stderr


def ssh_login(user, password):
    """Log in over SSH-WS and fetch the local web server through the tunnel."""
    client = WORK / "ws.py"
    client.write_text(WS_CLIENT)
    log = WORK / "ssh.log"
    proc = subprocess.Popen(
        ["sshpass", "-p", password, "ssh", "-N", "-L", "18081:127.0.0.1:81", "-o", "StrictHostKeyChecking=no",
         "-o", "UserKnownHostsFile=/dev/null", "-o", "ExitOnForwardFailure=yes", "-o", "PubkeyAuthentication=no",
         "-o", "NumberOfPasswordPrompts=1", "-o", f"ProxyCommand={sys.executable} {client}", f"{user}@{DOMAIN}"],
        stdout=subprocess.DEVNULL, stderr=log.open("w"), stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        if not wait_for(lambda: port_open(18081) or proc.poll() is not None) or proc.poll() is not None:
            return False, log.read_text()
        with urllib.request.urlopen("http://127.0.0.1:18081/", timeout=10) as reply:
            return reply.status == 200, "tunnel ok"
    except OSError as exc:
        return False, f"{exc}; {log.read_text()}"
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
        proc.wait()


def xray_connect(proto, secret, transport):
    """Browse through a real Xray client: TLS on 443 -> nginx -> server Xray."""
    der = subprocess.run(["openssl", "x509", "-in", CERT, "-outform", "der"], capture_output=True, check=True).stdout
    pin = subprocess.run(["sha256sum"], input=der, capture_output=True).stdout.decode().split()[0]
    settings = {"address": "127.0.0.1", "port": 443}
    settings.update({"vmess": {"id": secret, "security": "auto"}, "vless": {"id": secret, "encryption": "none"},
                     "trojan": {"password": secret}, "ss": {"password": secret, "method": "aes-128-gcm"}}[proto])
    path = {"vmess": "/vmess", "vless": "/vlessws", "trojan": "/trojan", "ss": "/ss-ws"}[proto]
    stream = {"network": transport, "security": "tls",
              "tlsSettings": {"serverName": DOMAIN, "pinnedPeerCertSha256": pin}}
    if transport == "ws":
        stream["wsSettings"] = {"path": path, "host": DOMAIN}
    else:
        stream["grpcSettings"] = {"serviceName": f"{proto}-grpc", "authority": DOMAIN}
    config = WORK / "client.json"
    config.write_text(json.dumps({
        "inbounds": [{"listen": "127.0.0.1", "port": 18082, "protocol": "socks", "settings": {}}],
        "outbounds": [{"protocol": "shadowsocks" if proto == "ss" else proto, "settings": settings,
                       "streamSettings": stream}]}))
    log = WORK / "client.log"
    proc = subprocess.Popen(["/usr/local/bin/xray", "run", "-config", str(config)], stdout=log.open("w"),
                            stderr=subprocess.STDOUT)
    try:
        wait_for(lambda: port_open(18082) or proc.poll() is not None)
        result = sh("curl", "-sS", "-m", "20", "-o", "/dev/null", "-w", "%{http_code}", "--socks5-hostname",
                    "127.0.0.1:18082", "https://github.com/robots.txt")
        return result.stdout == "200", result.stdout + result.stderr + log.read_text()[-1500:]
    finally:
        proc.kill()
        proc.wait()


def annotate(level, items):
    """Show failures on the pull request page; GitHub keeps 10 per step."""
    for title, text in items[:10]:
        text = text[-3500:].replace("%", "%25").replace("\r", "").replace("\n", "%0A")
        title = title.replace("%", "%25").replace(":", "%3A").replace(",", "%2C").replace("\n", " ")
        print(f"::{level} title={title}::{text}", flush=True)


def markers():
    return sorted({l for l in CONFIG.read_text().splitlines() if l.startswith("#") and len(l.split()) == 3})


class LiveVps(unittest.TestCase):
    longMessage = True
    accounts = {}

    def test_01_installed_files_and_services(self):
        self.assertEqual(Path("/opt/.ver").read_text(), (ROOT / "data/version").read_text())
        for line in (ROOT / "data/manifest.txt").read_text().splitlines():
            if line and not line.startswith("#"):
                source, target = line.split()[:2]
                with self.subTest(file=target):
                    self.assertEqual(Path(target).read_bytes(), (ROOT / source).read_bytes())
        for name in SERVICES:
            with self.subTest(service=name):
                self.assertTrue(wait_for(lambda: sh("systemctl", "is-active", name).stdout.strip() == "active"),
                                sh("systemctl", "status", name, "--no-pager").stdout)

    def test_02_ssh_over_websocket(self):
        for user, password in (("budi", "Rahasia-1!"), ("budi2", "p:a s$#")):
            status, reply = api("POST", "/ssh", {"username": user, "password": password, "expired": 3})
            self.assertEqual(status, 201, reply)
            ok, detail = ssh_login(user, password)
            self.assertTrue(ok, detail)
        self.assertFalse(ssh_login("budi", "salah")[0])

    def test_03_api_cannot_touch_root(self):
        def root_hash():
            return [l for l in Path("/etc/shadow").read_text().splitlines() if l.startswith("root:")]
        before = root_hash()
        self.assertEqual(api("POST", "/ssh", {"username": "jahat", "password": "x\nroot:pwned", "expired": 1})[0], 400)
        self.assertEqual(api("DELETE", "/ssh/root")[0], 403)
        self.assertEqual(api("DELETE", "/ssh/runner")[0], 403)
        self.assertEqual(root_hash(), before)

    def test_04_xray_accounts_connect(self):
        for proto in ("vmess", "vless", "trojan", "ss"):
            status, reply = api("POST", f"/{proto}", {"username": "budi", "expired": 10})
            self.assertEqual(status, 201, reply)
            self.accounts[proto] = reply.get("uuid") or reply["password"]
        info = CONFIG.stat()
        self.assertEqual((CONFIG.owner(), CONFIG.group(), oct(info.st_mode & 0o777)), ("root", "www-data", "0o640"))
        self.assertTrue(wait_for(lambda: port_open(10001)))
        for proto, secret in self.accounts.items():
            for transport in ("ws", "grpc"):
                with self.subTest(proto=proto, transport=transport):
                    ok, detail = xray_connect(proto, secret, transport)
                    self.assertTrue(ok, detail)
        with self.subTest("wrong id"):
            self.assertFalse(xray_connect("vless", "11111111-1111-1111-1111-111111111111", "ws")[0])

    def test_05_menu_renew_keeps_similar_names(self):
        self.assertEqual(api("POST", "/vmess", {"username": "budi2", "expired": 10})[0], 201)
        proc = subprocess.Popen(["menu-vmess"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True,
                                env={**os.environ, "TERM": "xterm", "HOME": "/root"})
        try:
            proc.stdin.write(b"2\nbudi\n5\n")
            proc.stdin.flush()
            self.assertTrue(wait_for(lambda: f"### budi {day(15)}" in markers()), markers())
        finally:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
        self.assertIn(f"### budi2 {day(10)}", markers())
        self.assertIn(f"## budi {day(10)}", markers())

    def test_06_xp_removes_only_expired(self):
        CONFIG.write_text(CONFIG.read_text().replace(f"### budi2 {day(10)}", f"### budi2 {day(-1)}"))
        self.assertEqual(sh("useradd", "-M", "-s", "/bin/false", "-e", day(-2), "habis").returncode, 0)
        result = sh("env", "-i", "PATH=/usr/sbin:/usr/bin:/sbin:/bin", "HOME=/root", "/usr/bin/xp")
        self.assertEqual(result.stderr, "")
        self.assertNotEqual(sh("id", "habis").returncode, 0)
        self.assertEqual(sh("id", "budi").returncode, 0)
        self.assertEqual(markers(), sorted([f"### budi {day(15)}"] + [f"{m} budi {day(10)}" for m in ("#&", "#!", "##")]))
        self.assertTrue(wait_for(lambda: port_open(10001)), sh("systemctl", "status", "xray", "--no-pager").stdout)
        ok, detail = xray_connect("vmess", self.accounts["vmess"], "ws")
        self.assertTrue(ok, detail)

    def test_07_backup_from_cron_and_restore(self):
        remote = WORK / "remote"
        remote.mkdir()
        conf = Path("/root/.config/rclone/rclone.conf")
        conf.parent.mkdir(parents=True, exist_ok=True)
        conf.write_text(f"[ci]\ntype = alias\nremote = {remote}\n")
        Path("/etc/katsutun/backup.conf").write_text(
            "RCLONE_REMOTE=ci\nBACKUP_EMAIL=ci@autosc.invalid\nBACKUP_ENCRYPTION_PASSWORD=rahasia\n")
        result = sh("env", "-i", "PATH=/usr/sbin:/usr/bin:/sbin:/bin", "HOME=/root", "/usr/bin/backup", cwd="/")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        archive = next((remote / "backup").iterdir())

        for path in ("/ssh/budi", "/vless/budi"):
            self.assertEqual(api("DELETE", path)[0], 200)
        self.assertFalse(xray_connect("vless", self.accounts["vless"], "ws")[0])
        server = subprocess.Popen([sys.executable, "-m", "http.server", "18083", "--bind", "127.0.0.1",
                                   "-d", str(archive.parent)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            self.assertTrue(wait_for(lambda: port_open(18083)))
            result = sh("restore", input=f"http://127.0.0.1:18083/{archive.name}\nrahasia\n")
        finally:
            server.kill()
            server.wait()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(wait_for(lambda: port_open(10001)))
        ok, detail = xray_connect("vless", self.accounts["vless"], "ws")
        self.assertTrue(ok, detail)
        ok, detail = ssh_login("budi", "Rahasia-1!")
        self.assertTrue(ok, detail)

    def test_08_fixes_for_vps_installed_before_1_4_6(self):
        dropin = Path("/etc/systemd/system/xray.service.d/ci.conf")
        dropin.parent.mkdir(exist_ok=True)
        dropin.write_text("[Unit]\nStartLimitIntervalSec=10\nStartLimitBurst=5\n")
        sh("systemctl", "daemon-reload")
        try:
            plain = [sh("systemctl", "restart", "xray").returncode for _ in range(8)]
            self.assertNotEqual(plain[-1], 0, "batas restart systemd tidak tercapai")
            library = "/usr/local/lib/katsutun/xray.sh"
            safe = [sh("bash", "-c", f". {library}; xray_restart").returncode for _ in range(8)]
            self.assertEqual(safe, [0] * 8)
        finally:
            shutil.rmtree(dropin.parent)
            sh("systemctl", "daemon-reload")

        # What the old installer left behind on Debian 12 and Ubuntu 24.04.
        Path("/etc/default/dropbear").write_text("#DROPBEAR_PORT=143\n#DROPBEAR_EXTRA_ARGS=\"-p 109\"\n")
        stunnel = Path("/etc/stunnel/stunnel.conf")
        stunnel.write_text("".join(l for l in stunnel.read_text().splitlines(True) if not l.startswith("pid")))
        sh("systemctl", "restart", "dropbear", "stunnel4")
        for _ in range(2):
            result = sh("katsu-fix-ssh")
            self.assertEqual(result.stdout + result.stderr, "")
        self.assertTrue(wait_for(lambda: all(map(port_open, (143, 109, 69, 222, 777)))))
        ok, detail = ssh_login("budi", "Rahasia-1!")
        self.assertTrue(ok, detail)

    def test_09_nothing_crashed(self):
        for name in SERVICES:
            with self.subTest(service=name):
                self.assertEqual(sh("systemctl", "is-active", name).stdout.strip(), "active")


if __name__ == "__main__":
    if os.geteuid() != 0 or os.environ.get("SUDO_USER") != "runner":
        sys.exit("Hanya untuk runner CI: tes ini mengubah akun dan layanan mesin.")
    if not shutil.which("sshpass"):
        subprocess.run(["apt-get", "install", "-y", "sshpass"], check=True, stdout=subprocess.DEVNULL)
    outcome = unittest.main(verbosity=2, exit=False).result
    annotate("error", [(str(test), trace) for test, trace in outcome.failures + outcome.errors])
    sys.exit(not outcome.wasSuccessful())
