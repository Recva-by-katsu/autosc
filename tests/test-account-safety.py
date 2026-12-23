#!/usr/bin/env python3
"""Regression tests for data loss and privilege bugs (accounts, API, backup,
updater, WS proxy). Everything runs in temp dirs with stubbed system commands.
"""
from contextlib import ExitStack
from datetime import date, timedelta
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
UUID = "11111111-1111-1111-1111-111111111111"
CONFIG = """{"inbounds": [
 {"settings": {"clients": [{"id": "x"
#vmess
 }]}},
 {"settings": {"clients": [{"id": "x"
#vmessgrpc
 }]}},
 {"settings": {"clients": [{"id": "x"
#vless
 }]}},
 {"settings": {"clients": [{"password": "x"
#trojanws
 }]}},
 {"settings": {"clients": [{"password": "x"
#ssws
 }]}}
]}
"""


def day(offset):
    return (date.today() + timedelta(days=offset)).isoformat()


def parse(text):
    return json.loads("\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#")))


def load_api():
    loader = importlib.machinery.SourceFileLoader("autosc_api", str(DATA / "api/autosc-api.py"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("autosc_api", loader))
    loader.exec_module(module)
    return module


class Sandbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.calls = self.tmp / "calls"
        self.calls.touch()
        self.config = self.tmp / "config.json"
        self.config.write_text(CONFIG)
        self.stub("systemctl", 'echo "systemctl $*" >> "$CALLS"')
        # No TERM, like cron.
        self.env = {
            "PATH": f"{self.bin}:/usr/bin:/bin:/usr/sbin:/sbin", "CALLS": str(self.calls), "LC_ALL": "C.UTF-8",
            "KATSU_XRAY_CONFIG": str(self.config), "KATSU_XRAY_LOCK": str(self.tmp / "xray.lock"),
            "KATSU_XRAY_LIB": str(DATA / "katsu-xray.sh"), "HOME": str(self.tmp),
        }

    def stub(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/bash\n" + body + "\n")
        path.chmod(0o755)

    def bash(self, script, *args, **kw):
        return subprocess.run(["bash", *(["-c", script, "x"] if "\n" in script or " " in script else [script]), *args],
                              env={**self.env, **kw.pop("env", {})}, capture_output=True, text=True, timeout=60, **kw)

    def lib(self, command, *args):
        return self.bash('. "$KATSU_XRAY_LIB"; ' + command, *args)


class XrayAccounts(Sandbox):
    def add(self, proto, user, exp=None, secret=UUID):
        result = self.lib('xray_add "$@"', proto, user, exp or day(10), secret)
        self.assertEqual(result.returncode, 0, result.stderr)

    def markers(self):
        return [l for l in self.config.read_text().splitlines() if l.startswith("#") and " " in l]

    def test_add_keeps_config_valid_and_mode(self):
        self.config.chmod(0o640)
        for proto in ("vmess", "vless", "trojan", "ss"):
            self.add(proto, "budi")
        clients = [ib["settings"]["clients"] for ib in parse(self.config.read_text())["inbounds"]]
        self.assertEqual([len(c) for c in clients], [2] * 5)
        self.assertEqual(clients[0][1], {"id": UUID, "alterId": 0, "email": "budi"})
        self.assertEqual(clients[4][1], {"password": UUID, "method": "aes-128-gcm", "email": "budi"})
        self.assertEqual(stat.S_IMODE(self.config.stat().st_mode), 0o640)

    def test_renew_touches_only_the_exact_user_and_protocol(self):
        for user in ("budi", "budi2", "xbudi"):
            self.add("vmess", user)
        self.add("ss", "budi")
        result = self.lib("xray_renew '###' budi 5")
        self.assertEqual(result.stdout.strip(), day(15))
        self.lib("xray_renew '##' budi 7")
        self.assertEqual(sorted(set(self.markers())), sorted([
            f"### budi {day(15)}", f"### budi2 {day(10)}", f"### xbudi {day(10)}", f"## budi {day(17)}"]))

    def test_delete_exact_user_and_unknown_user_changes_nothing(self):
        self.add("vmess", "budi")
        self.add("vmess", "budi2")
        before = self.config.read_text()
        for command in ("xray_del '###' bud", "xray_renew '###' bud 5", "xray_exp '###' bud"):
            self.assertNotEqual(self.lib(command).returncode, 0)
        self.assertEqual(self.config.read_text(), before)
        self.assertEqual(self.lib("xray_del '###' budi").returncode, 0)
        self.assertEqual(self.markers(), [f"### budi2 {day(10)}"] * 2)
        parse(self.config.read_text())

    def test_invalid_input_is_rejected(self):
        before = self.config.read_text()
        for args in (("vmess", "budi", day(1), 'a"b'), ("vmess", "budi", day(1), "a/b&c"), ("vmess", "budi", "", UUID),
                     ("vmess", "bu di", day(1), UUID), ("vmess", "budi", day(1), "z" * 31), ("trojan", "b", day(1), "z" * 65)):
            self.assertNotEqual(self.lib('xray_add "$@"', *args).returncode, 0, args)
        for value in ("0", "-1", "", "abc", "3651", "08"):
            self.assertNotEqual(self.lib('xray_valid_days "$1"', value).returncode, 0, value)
        self.assertEqual(self.config.read_text(), before)
        self.add("vless", "short", secret="z" * 30)

    def test_xp_removes_expired_and_keeps_unreadable_dates(self):
        self.add("vmess", "aktif")
        self.add("vmess", "habis", day(-1))
        self.add("vless", "hariini", day(0))
        self.add("ss", "rusak")
        text = self.config.read_text().replace(f"## rusak {day(10)}", "## rusak bukan-tanggal")
        self.config.write_text(text)
        script = (DATA / "xp.sh").read_text().replace("/etc/shadow", "/dev/null")
        result = self.bash(script)
        self.assertEqual(sorted(set(self.markers())), sorted([f"### aktif {day(10)}", "## rusak bukan-tanggal"]))
        self.assertIn("rusak", result.stderr)
        self.assertEqual(self.calls.read_text(), "systemctl reset-failed xray\nsystemctl restart xray\n")
        parse(self.config.read_text())


class Api(Sandbox):
    KEY = {"scopes": ["*"]}

    def setUp(self):
        super().setUp()
        self.api = api = load_api()
        self.commands = []
        self.systemctl_rc = 0
        api.CONFIG_JSON = str(self.config)
        api.CONFIG_LOCK_FILE = str(self.tmp / "xray.lock")
        api.API_DIR = str(self.tmp / "api")
        api.KEYS_FILE = api.API_DIR + "/keys.json"
        api.KEYS_LOCK_FILE = api.API_DIR + "/keys.lock"
        api.SSH_LIST = str(self.tmp / "ssh.txt")
        Path(api.SSH_LIST).write_text("root\nbudi\n")
        uids = {"root": 0, "budi": 1001, "ubuntu": 1000}

        def run(cmd, **kw):
            self.commands.append((cmd, kw.get("input")))
            rc = self.systemctl_rc if cmd[0] == "systemctl" else int(cmd[0] == "id" and cmd[-1] not in uids)
            return SimpleNamespace(returncode=rc, stdout="", stderr="")

        def getpwnam(name):
            if name not in uids:
                raise KeyError(name)
            return SimpleNamespace(pw_uid=uids[name])

        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(api.subprocess, "run", run))
        stack.enter_context(patch.object(api.pwd, "getpwnam", getpwnam))

    def status(self, method, path, body=None, key=None):
        try:
            return self.api.dispatch(method, path, body or {}, key or self.KEY)[0]
        except self.api.ApiError as exc:
            return exc.status

    def test_ssh_password_cannot_inject_another_account(self):
        for password in ("x\nroot:pwned", "x\rroot:pwned", "x\0", "", None, ["x"], "z" * 129):
            self.assertEqual(self.status("POST", "/ssh", {"username": "baru", "password": password, "expired": 1}), 400)
        self.assertEqual(self.commands, [])
        self.assertEqual(self.status("POST", "/ssh", {"username": "baru", "password": "p:a s$", "expired": 1}), 201)
        self.assertIn((["chpasswd"], "baru:p:a s$\n"), self.commands)

    def test_ssh_delete_and_renew_only_touch_managed_accounts(self):
        for user, expected in (("root", 403), ("ubuntu", 403), ("tidakada", 404)):
            self.assertEqual(self.status("DELETE", f"/ssh/{user}"), expected)
            self.assertEqual(self.status("POST", f"/ssh/{user}/renew", {"expired": 1}), expected)
        self.assertEqual(self.commands, [])
        self.assertEqual(self.status("DELETE", "/ssh/budi"), 200)
        self.assertIn((["userdel", "-f", "budi"], None), self.commands)

    def test_invalid_names_and_ids_never_reach_the_config(self):
        before = self.config.read_text()
        for body in ({"username": "budi\n"}, {"username": 12345}, {"username": "ok", "uuid": "abc\n"},
                     {"username": "ok", "uuid": "z" * 31}):
            self.assertEqual(self.status("POST", "/vmess", {**body, "expired": 1}), 400, body)
        self.assertEqual(self.config.read_text(), before)

    def test_config_owner_and_mode_survive_a_write(self):
        self.config.chmod(0o640)
        owner = self.config.stat()
        with patch.object(self.api.os, "chown") as chown:
            self.assertEqual(self.status("POST", "/vmess", {"username": "budi", "expired": 1}), 201)
        chown.assert_called_once_with(str(self.config) + ".tmp", owner.st_uid, owner.st_gid)
        self.assertEqual(stat.S_IMODE(self.config.stat().st_mode), 0o640)
        parse(self.config.read_text())

    def test_owner_left_by_older_versions_is_repaired(self):
        def info(mode, gid):
            return SimpleNamespace(st_uid=0, st_gid=gid, st_mode=mode)
        for value, expected in ((info(0o100640, 0), True), (info(0o100640, 33), False), (info(0o100644, 0), False)):
            with patch.object(self.api.os, "stat", return_value=value), \
                 patch.object(self.api.grp, "getgrnam", return_value=SimpleNamespace(gr_gid=33)), \
                 patch.object(self.api.os, "chown") as chown, patch.object(self.api.os, "chmod"):
                self.assertEqual(self.api.repair_config_owner(), expected)
                self.assertEqual(chown.called, expected)

    def test_failed_xray_restart_is_reported(self):
        self.systemctl_rc = 1
        self.assertEqual(self.status("POST", "/vmess", {"username": "budi", "expired": 1}), 500)
        self.assertIn((["systemctl", "reset-failed", "xray"], None), self.commands)

    def test_key_cannot_grant_more_than_it_has(self):
        manager = {"scopes": ["keys:manage", "accounts:read"]}
        for scopes in (["*"], ["system:write"], [], "x"):
            self.assertIn(self.status("POST", "/keys", {"scopes": scopes}, manager), (400, 403))
        _, created = self.api.dispatch("POST", "/keys", {}, manager)
        self.assertEqual(created["scopes"], manager["scopes"])
        self.assertEqual(self.status("POST", "/keys", {"scopes": ["*"]}), 201)

    def test_revoke_from_another_process_is_not_undone(self):
        created = self.api.create_key("bocor")
        load, started = self.api._load_keys, threading.Event()
        code = ("import sys, runpy; m = runpy.run_path(sys.argv[1]); g = m['revoke_key'].__globals__; "
                "g.update(API_DIR=sys.argv[2], KEYS_FILE=sys.argv[2] + '/keys.json', KEYS_LOCK_FILE=sys.argv[2] + '/keys.lock'); "
                "sys.exit(not m['revoke_key'](sys.argv[3]))")
        child = []

        def slow_load():
            keys = load()
            if not started.is_set():
                started.set()
                child.append(subprocess.Popen(
                    [sys.executable, "-c", code, str(DATA / "api/autosc-api.py"), self.api.API_DIR, created["id"]]))
                time.sleep(1)
            return keys

        with patch.object(self.api, "_load_keys", slow_load):
            self.api.authenticate(created["key"])
        self.assertEqual(child[0].wait(timeout=20), 0)
        self.assertIsNone(self.api.authenticate(created["key"]))


class BackupRestore(Sandbox):
    def setUp(self):
        super().setUp()
        self.vps = self.tmp / "vps"
        self.remote = self.tmp / "remote"
        self.remote.mkdir()
        (self.tmp / "conf").mkdir()
        (self.tmp / "conf/backup.conf").write_text(
            "RCLONE_REMOTE=r\nBACKUP_EMAIL=a@b.c\nBACKUP_ENCRYPTION_PASSWORD='ra hasia'\n")
        self.env.update(KATSU_ROOT=str(self.vps), KATSU_CONF_DIR=str(self.tmp / "conf"),
                        KATSU_BACKUP_LOCK=str(self.tmp / "b.lock"), REMOTE=str(self.remote), TMPDIR=str(self.tmp / "work"))
        (self.tmp / "work").mkdir()
        self.stub("wget", 'if [ "$1" = -O ]; then cp "$3" "$2"; else echo 192.0.2.1; fi')
        self.stub("rclone", 'if [ "$1" = copy ]; then cp "$2" "$REMOTE/"; else echo "https://drive.google.com/open?id=abc"; fi')
        self.stub("mail", "exit 1")
        self.stub("chown", 'echo "chown $*" >> "$CALLS"')
        self.fill("lama")

    def fill(self, tag):
        for name in ("etc/passwd", "etc/shadow"):
            self.write(name, f"root:{tag}\n")
        for name in ("etc/group", "etc/gshadow", "etc/crontab", "etc/xray/config.json", "home/vps/public_html/index.html"):
            self.write(name, tag)

    def write(self, name, text):
        path = self.vps / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def restore(self, password="ra hasia"):
        archive = next(self.remote.iterdir())
        return self.bash(str(DATA / "restore.sh"), input=f"{archive}\n{password}\n")

    def test_backup_without_terminal_then_restore(self):
        # cwd "/" and no TERM: the cron environment.
        result = self.bash(str(DATA / "backup.sh"), cwd="/")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("id=abc", result.stdout)
        self.assertIn("[WARN]", result.stdout)  # mail failure is not a backup failure
        self.fill("baru")
        result = self.restore()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for name in ("etc/passwd", "etc/shadow", "etc/crontab", "etc/xray/config.json", "home/vps/public_html/index.html"):
            self.assertIn("lama", (self.vps / name).read_text(), name)
        self.assertIn("chown root:www-data", self.calls.read_text())
        self.assertIn("restart xray", self.calls.read_text())
        saved = next((self.vps / "root").glob("pre-restore-*"))
        self.assertEqual((saved / "passwd").read_text(), "root:baru\n")
        self.assertEqual(stat.S_IMODE(saved.stat().st_mode), 0o700)
        self.assertEqual(list((self.tmp / "work").iterdir()), [])

    def test_bad_archive_or_password_changes_nothing(self):
        (self.vps / "etc/xray/config.json").write_text("")  # incomplete backup
        self.assertEqual(self.bash(str(DATA / "backup.sh")).returncode, 0)
        self.fill("baru")
        for password in ("ra hasia", "salah"):
            result = self.restore(password)
            self.assertEqual(result.returncode, 1)
            self.assertIn("Tidak ada file sistem yang diubah", result.stdout)
            self.assertEqual((self.vps / "etc/passwd").read_text(), "root:baru\n")
        self.assertFalse((self.vps / "root").exists())

    def test_autobackup_replaces_and_stops_the_legacy_schedule(self):
        crontab = self.tmp / "crontab"
        crontab.write_text("0 0 * * * root xp\n5 0 * * * root backup\n")
        self.env.update(KATSU_CRONTAB=str(crontab), KATSU_BACKUP_CRON=str(self.tmp / "cron"))
        script = str(DATA / "autobackup.sh")
        self.assertIn(": aktif", self.bash(script, "status").stdout)
        self.assertEqual(self.bash(script, "start").returncode, 0)
        self.assertEqual(crontab.read_text(), "0 0 * * * root xp\n")
        self.bash(script, "stop")
        self.assertIn("nonaktif", self.bash(script, "status").stdout)
        self.assertNotIn("root backup", (DATA / "addons/crontab.sh").read_text())


class Updater(Sandbox):
    A, B, C = "a" * 40, "b" * 40, "c" * 40

    def setUp(self):
        super().setUp()
        self.env.update(
            KATSU_CONF_DIR=str(self.tmp / "conf"), KATSU_LOCK=str(self.tmp / "l"), KATSU_CRON_FILE=str(self.tmp / "cron"),
            KATSU_ROOT=str(self.tmp / "root"), KATSU_GH_RAW=f"file://{self.tmp}/raw", KATSU_GH_API=f"file://{self.tmp}/api")

    def publish(self, sha, version):
        base = self.tmp / "raw/Recva-by-katsu/autosc" / sha / "data"
        base.mkdir(parents=True)
        (base / "version").write_text(version + "\n")
        (base / "manifest.txt").write_text("data/version /opt/.ver 644 demo-svc\n")
        head = self.tmp / "api/repos/Recva-by-katsu/autosc/commits/main"
        head.parent.mkdir(parents=True, exist_ok=True)
        head.write_text(sha)

    def update(self, *args):
        return self.bash(str(DATA / "katsu-update.sh"), *args)

    def version(self):
        return (self.tmp / "root/opt/.ver").read_text().strip()

    def test_auto_does_not_reinstall_a_rolled_back_commit(self):
        self.publish(self.A, "1")
        self.update("apply")
        self.publish(self.B, "2")
        self.update("auto")
        self.assertEqual(self.version(), "2")
        self.calls.write_text("")
        self.assertEqual(self.update("rollback").returncode, 0)
        self.assertEqual(self.version(), "1")
        self.assertIn("restart demo-svc", self.calls.read_text())
        self.update("auto")
        self.assertEqual(self.version(), "1")
        self.assertNotEqual(self.update("rollback").returncode, 0)
        self.publish(self.C, "3")
        self.update("auto")
        self.assertEqual(self.version(), "3")

    def test_manual_apply_reinstalls_and_backup_survives_noop(self):
        self.publish(self.A, "1")
        self.update("apply")
        self.publish(self.B, "2")
        self.update("apply")
        self.update("apply", "--force")  # changes nothing, must keep the backup
        self.assertEqual(self.update("rollback").returncode, 0)
        self.update("apply")
        self.assertEqual(self.version(), "2")


class WsProxy(unittest.TestCase):
    PROXIES = ("ws-stunnel", "dropbear-ws.py", "ws-ovpn.py")

    def test_survives_socket_exhaustion_and_exits_on_bind_failure(self):
        for name in self.PROXIES:
            with self.subTest(proxy=name), socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
                probe.close()
                command = ["bash", "-c", 'ulimit -n 32; exec python3 "$0" "$1"', str(DATA / name), str(port)]
                proxy = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                clients = []
                try:
                    clients.append(self.connect(port))
                    second = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
                    self.assertEqual(second.returncode, 1)
                    for _ in range(40):
                        clients.append(self.connect(port))
                    time.sleep(1)
                    for client in clients:
                        client.close()
                    time.sleep(1.5)
                    with self.connect(port) as client:
                        client.sendall(b"GET / HTTP/1.1\r\nX-Real-Host: example.com:443\r\n\r\n")
                        self.assertIn(b"403", client.recv(100))
                finally:
                    proxy.kill()
                    proxy.wait()

    @staticmethod
    def connect(port):
        for _ in range(50):
            try:
                return socket.create_connection(("127.0.0.1", port), timeout=5)
            except ConnectionRefusedError:
                time.sleep(0.1)
        raise AssertionError("proxy is not listening")


if __name__ == "__main__":
    unittest.main()
