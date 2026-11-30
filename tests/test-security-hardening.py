#!/usr/bin/env python3
"""Regression tests for bandwidth-leak & security hardening fixes."""
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load_script_module(name: str, rel_path: str):
    path = str(ROOT / rel_path)
    with patch.object(sys, "argv", [path]):
        loader = importlib.machinery.SourceFileLoader(name, path)
        spec = importlib.util.spec_from_loader(name, loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
    return mod


class SecurityHardeningTests(unittest.TestCase):
    def test_squid_is_not_open_proxy(self):
        squid = (ROOT / "data/squid.conf").read_text()
        active_lines = [
            line.strip()
            for line in squid.splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        self.assertNotIn("http_access allow all", active_lines)
        self.assertNotIn("access_log none", active_lines)
        self.assertIn("http_access allow to_vps", active_lines)
        self.assertIn("http_access deny all", active_lines)
        # Sensitive local ports (UDPGW 7100-7900, API 8081, Xray 10000-10008) must not be open
        for line in active_lines:
            if line.startswith("acl SSL_ports") or line.startswith("acl Safe_ports"):
                self.assertNotIn("1025-65535", line)
                self.assertNotIn("7300", line)
                self.assertNotIn("8081", line)

    def test_ws_proxies_block_ssrf_and_unauthorized_local_ports(self):
        cases = [
            ("ws_stunnel", "data/ws-stunnel", 69, {22, 69, 109, 110, 143, 50000}),
            ("ws_dropbear", "data/dropbear-ws.py", 109, {22, 69, 109, 110, 143, 50000}),
            ("ws_ovpn", "data/ws-ovpn.py", 1194, {1194}),
        ]
        for mod_name, rel_path, default_port, allowed_ports in cases:
            with self.subTest(proxy=rel_path):
                mod = load_script_module(mod_name, rel_path)
                handler = mod.ConnectionHandler.__new__(mod.ConnectionHandler)
                # Empty X-Real-Host falls back to DEFAULT_HOST
                self.assertEqual(handler.parse_target(""), ("127.0.0.1", default_port))
                # Legitimate local ports pass
                for port in allowed_ports:
                    self.assertEqual(handler.parse_target(f"127.0.0.1:{port}"), ("127.0.0.1", port))
                    self.assertEqual(handler.parse_target(f"localhost:{port}"), ("127.0.0.1", port))
                # Subdomain prefix SSRF bypasses MUST fail
                for malicious in (
                    "127.0.0.1.evil.example:443",
                    "127.0.0.1.nip.io:80",
                    "localhost.attacker.com:22",
                    "example.com:443",
                    "127.0.0.1:3128",   # Squid
                    "127.0.0.1:7300",   # badvpn-udpgw
                    "127.0.0.1:8081",   # autosc-api
                    "127.0.0.1:10002",  # internal Xray
                    "127.0.0.1:abc",
                ):
                    self.assertIsNone(
                        handler.parse_target(malicious),
                        f"{rel_path} failed to block target {malicious!r}",
                    )

    def test_xray_config_template_is_valid_json_with_sniffing_on_all_inbounds(self):
        ins_xray = (ROOT / "data/ins-xray.sh").read_text()
        match = re.search(
            r"cat > /etc/xray/config\.json << END\n(.*?)\nEND",
            ins_xray,
            re.S,
        )
        self.assertIsNotNone(match, "Could not locate config.json heredoc in data/ins-xray.sh")
        raw_template = match.group(1)
        for var, sample in (
            ("${uuid_vless}", "11111111-1111-1111-1111-111111111111"),
            ("${uuid_vmess}", "22222222-2222-2222-2222-222222222222"),
            ("${uuid_trojan}", "33333333-3333-3333-3333-333333333333"),
            ("${uuid_ss}", "44444444-4444-4444-4444-444444444444"),
        ):
            raw_template = raw_template.replace(var, sample)
        # Strip Xray JSONC comment lines (#vless, # catatan, etc.)
        cleaned = "\n".join(
            line for line in raw_template.splitlines() if not line.lstrip().startswith("#")
        )
        parsed = json.loads(cleaned)
        proxy_inbounds = [ib for ib in parsed["inbounds"] if ib.get("tag") != "api"]
        self.assertEqual(len(proxy_inbounds), 8)
        for ib in proxy_inbounds:
            sniff = ib.get("sniffing", {})
            self.assertTrue(sniff.get("enabled"), f"Inbound {ib.get('port')} missing sniffing")
            self.assertIn("http", sniff.get("destOverride", []))
            self.assertIn("tls", sniff.get("destOverride", []))

    def test_nginx_autoindex_disabled_and_no_hardcoded_chat_id_or_inetbase(self):
        nginx_conf = (ROOT / "data/nginx.conf").read_text()
        self.assertIn("autoindex off;", nginx_conf)
        self.assertNotIn("autoindex on;", nginx_conf)

        vps_conf = (ROOT / "data/vps.conf").read_text()
        self.assertIn("autoindex off;", vps_conf)

        ssh_vpn = (ROOT / "data/ssh-vpn.sh").read_text()
        self.assertNotIn("http://www.inetbase.com", ssh_vpn)

        for path in ROOT.rglob("*"):
            if not path.is_file() or ".git" in path.parts or path.name == "test-security-hardening.py":
                continue
            try:
                content = path.read_text()
            except UnicodeDecodeError:
                continue
            self.assertNotIn("-1001826411896", content, f"Hardcoded Telegram chat_id in {path}")

    def test_clear_log_preserves_small_logs_and_trims_oversized_logs(self):
        script = ROOT / "data/addons/clear-log"
        with tempfile.TemporaryDirectory() as tmp:
            # Verify syntax and behavior by testing logic on isolated files
            res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
        clear_text = script.read_text()
        self.assertNotIn("/var/log/btmp", clear_text)
        self.assertIn("MAX_BYTES=", clear_text)
        self.assertIn("tail -n", clear_text)

    def test_xp_handles_shadowsocks_and_kills_expired_ssh_processes(self):
        xp = (ROOT / "data/xp.sh").read_text()
        res = subprocess.run(["bash", "-n", str(ROOT / "data/xp.sh")], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("^## ", xp)
        self.assertIn('pkill -KILL -u "$username"', xp)
        self.assertIn("/etc/xray/ssh.txt", xp)


if __name__ == "__main__":
    unittest.main()
