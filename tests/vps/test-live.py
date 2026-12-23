#!/usr/bin/env python3
"""Use a freshly installed VPS the way a customer does. Run as root in CI only.

Tests run in order and share the machine, like tests/vps/install.sh left it.
"""
from datetime import date, timedelta
import json
import os
from pathlib import Path
import shlex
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
            "ws-any", "ohp-ssh", "cron", "autosc-api"]
WORK = Path(tempfile.mkdtemp())
# Opens a tunnel like HTTP Custom / HTTP Injector: optional TLS, a payload, then
# raw SSH bytes. Used as ssh ProxyCommand: ws.py <port> <tls|plain> <source ip> <payload>
WS_CLIENT = '''
import os, socket, ssl, sys, threading
port, tls, source, payload = sys.argv[1:]
s = socket.create_connection(("127.0.0.1", int(port)), timeout=20, source_address=(source, 0))
if tls == "tls":
    context = ssl.create_default_context(cafile="%s")
    context.check_hostname = False
    if port == "2083": context.verify_mode = ssl.CERT_NONE  # stunnel has its own certificate
    s = context.wrap_socket(s, server_hostname="%s")
s.sendall(payload.replace("[crlf]", "\\r\\n").encode())
head = b""
while b"\\r\\n\\r\\n" not in head:
    data = s.recv(1)
    if not data: sys.exit("closed: %%r" %% head)
    head += data
if head.split(b" ")[1:2] not in ([b"101"], [b"200"]): sys.exit("no upgrade: %%r" %% head)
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
''' % (CERT, DOMAIN)
PAYLOAD = f"GET / HTTP/1.1[crlf]Host: {DOMAIN}[crlf]Connection: Upgrade[crlf]User-Agent: x[crlf]Upgrade: websocket[crlf][crlf]"
ENHANCED = ("PATCH / HTTP/1.1[crlf]Host: bug.com[crlf]Host: sunek[crlf]Connection: Upgrade[crlf]User-Agent: x[crlf]"
            "Upgrade: websocket[crlf][crlf]")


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


def ssh_tunnel(user, password, forward, port=443, tls="tls", payload=PAYLOAD, source="127.0.0.1"):
    """Start ssh through the tunnel; an empty payload means plain SSH to the port."""
    client = WORK / "ws.py"
    client.write_text(WS_CLIENT)
    log = WORK / f"ssh-{forward}.log"
    route = ["-p", str(port), f"{user}@127.0.0.1"]
    if payload:
        command = " ".join(shlex.quote(str(x)) for x in (sys.executable, client, port, tls, source, payload))
        route = ["-o", "ProxyCommand=" + command.replace("%", "%%"), f"{user}@{DOMAIN}"]
    proc = subprocess.Popen(
        ["sshpass", "-p", password, "ssh", "-N", "-L", f"{forward}:127.0.0.1:81", "-o", "StrictHostKeyChecking=no",
         "-o", "UserKnownHostsFile=/dev/null", "-o", "ExitOnForwardFailure=yes", "-o", "PubkeyAuthentication=no",
         "-o", "NumberOfPasswordPrompts=1", "-o", "ServerAliveInterval=5", *route],
        stdout=subprocess.DEVNULL, stderr=log.open("w"), stdin=subprocess.DEVNULL, start_new_session=True)
    wait_for(lambda: port_open(forward) or proc.poll() is not None)
    return proc, log


def stop(proc):
    if proc.poll() is None:
        os.killpg(proc.pid, signal.SIGTERM)
    proc.wait()


def ssh_login(user, password, **route):
    """Log in and fetch the local web server through the tunnel."""
    proc, log = ssh_tunnel(user, password, 18081, **route)
    try:
        if proc.poll() is not None or not port_open(18081):
            return False, log.read_text()
        with urllib.request.urlopen("http://127.0.0.1:18081/", timeout=10) as reply:
            return reply.status == 200, "tunnel ok"
    except OSError as exc:
        return False, f"{exc}; {log.read_text()}"
    finally:
        stop(proc)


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

    def test_02b_every_ssh_port(self):
        plain = {"payload": ""}
        routes = [dict(port=80, tls="plain"), dict(port=8080, tls="plain"), dict(port=8443),
                  dict(port=8880, tls="plain"), dict(port=2083),
                  dict(port=8880, tls="plain", payload=ENHANCED), dict(port=2083, payload=ENHANCED),
                  dict(port=2095, tls="plain", payload=ENHANCED), dict(port=9080, tls="plain", payload=ENHANCED),
                  dict(port=9080, tls="plain")]
        routes += [dict(port=port, **plain) for port in (444, 143, 90)]
        # Cloud images turn passwords off; port 22 must keep the owner's choice.
        open_22 = "passwordauthentication yes" in sh(
            "sshd", "-T", "-C", "user=nobody,host=x,addr=127.0.0.1,laddr=127.0.0.1,lport=22").stdout
        self.assertEqual(ssh_login("budi", "Rahasia-1!", port=22, **plain)[0], open_22)
        for route in routes:
            with self.subTest(**route):
                ok, detail = ssh_login("budi", "Rahasia-1!", **route)
                self.assertTrue(ok, detail)

    def test_02c_ip_limit_cuts_newest(self):
        status, reply = api("POST", "/ssh", {"username": "sunek-bantu", "password": "tess", "expired": 1, "limit_ip": 1})
        self.assertEqual((status, reply.get("limit_ip")), (201, 1), reply)
        first, log1 = ssh_tunnel("sunek-bantu", "tess", 18084)
        time.sleep(2)
        second, log2 = ssh_tunnel("sunek-bantu", "tess", 18085, port=80, tls="plain", source="127.0.0.2")
        other, _ = ssh_tunnel("budi", "Rahasia-1!", 18086, source="127.0.0.3")
        try:
            self.assertEqual((first.poll(), second.poll()), (None, None), log1.read_text() + log2.read_text())
            seen = sh("katsu-limit", "list")
            self.assertIn("127.0.0.1, 127.0.0.2", seen.stdout, seen.stderr + sh(
                "bash", "-c", "tail -n 5 /var/log/auth.log; systemctl cat dropbear; ss -Htnpi | grep -A1 dropbear").stdout)
            # The real cron job does this; nothing here calls katsu-limit.
            self.assertTrue(wait_for(lambda: second.poll() is not None, 200), sh("katsu-limit", "list").stdout)
            self.assertIsNone(first.poll(), log1.read_text())
            self.assertIsNone(other.poll())
        finally:
            for proc in (first, second, other):
                stop(proc)
        self.assertEqual(api("DELETE", "/ssh/sunek-bantu")[0], 200)
        self.assertEqual(sh("katsu-limit", "get", "sunek-bantu").stdout, "0\n")

    def test_02d_admins_need_keys_on_444(self):
        """With passwords off, port 444 opens them for SSH accounts only."""
        conf = Path("/etc/ssh/sshd_config")
        saved = conf.read_text()
        try:
            conf.write_text("PasswordAuthentication no\n" + saved.split("\n# KatsuTun: login password")[0] + "\n")
            sh("systemctl", "restart", "ssh")
            sh("katsu-fix-ssh")
            def allowed(user, port):
                spec = f"user={user},host=x,addr=9.9.9.9,laddr=1.1.1.1,lport={port}"
                return "passwordauthentication yes" in sh("sshd", "-T", "-C", spec).stdout
            self.assertEqual([allowed(*who) for who in (("budi", 444), ("budi", 22), ("root", 444), ("runner", 444))],
                             [True, False, False, False])
            ok, detail = ssh_login("budi", "Rahasia-1!", port=444, payload="")
            self.assertTrue(ok, detail)
        finally:
            conf.write_text(saved)
            sh("systemctl", "restart", "ssh")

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

        # What the old installer left behind on Debian 12 and Ubuntu 24.04,
        # without any of the ports added in 1.5.0.
        Path("/etc/default/dropbear").write_text("#DROPBEAR_PORT=143\n#DROPBEAR_EXTRA_ARGS=\"-p 109\"\n")
        stunnel = Path("/etc/stunnel/stunnel.conf")
        text = stunnel.read_text().split("\n[ws-any]")[0]
        stunnel.write_text("".join(l for l in text.splitlines(True) if not l.startswith("pid")))
        for conf, words in (("/etc/ssh/sshd_config", ("Port 22\n", "Port 444\n")),
                            ("/etc/nginx/conf.d/xray.conf", ("8443",))):
            lines = Path(conf).read_text().splitlines(True)
            Path(conf).write_text("".join(l for l in lines if not any(w in l for w in words)))
        log_fix = Path("/etc/systemd/system/dropbear.service.d/katsu-log.conf")
        had_log_fix = log_fix.exists()
        self.assertEqual(had_log_fix, "24.04" in Path("/etc/os-release").read_text())
        log_fix.unlink() if had_log_fix else None
        for name in ("ws-any", "ohp-ssh"):
            sh("systemctl", "disable", "--now", name)
            Path(f"/etc/systemd/system/{name}.service").unlink()
        sh("systemctl", "daemon-reload")
        sh("systemctl", "stop", "ssh.service", "ssh.socket")
        sh("systemctl", "restart", "ssh.socket") if "24.04" in Path("/etc/os-release").read_text() else None
        sh("systemctl", "restart", "ssh", "dropbear", "stunnel4")
        sh("systemctl", "stop", "nginx")
        self.assertFalse(any(map(port_open, (444, 8443, 8880, 2083, 9080))))
        for _ in range(2):
            result = sh("katsu-fix-ssh")
            self.assertEqual(result.stdout + result.stderr, "Port aktif      : 22 444 143 90 80 443 8443 8880 2083 9080\n")
        self.assertEqual(log_fix.exists(), had_log_fix)
        self.assertTrue(wait_for(lambda: all(map(port_open, (109, 69, 222, 777)))))
        for route in ({}, dict(port=2083, payload=ENHANCED), dict(port=444, payload="")):
            ok, detail = ssh_login("budi", "Rahasia-1!", **route)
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
