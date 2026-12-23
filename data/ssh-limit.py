#!/usr/bin/env python3
"""Limit how many IPs may use one SSH account at the same time.

  katsu-limit set <user> <n>   allow n IPs (0 = unlimited)
  katsu-limit get <user>       print the limit (0 = unlimited)
  katsu-limit list             accounts, limits and the IPs in use
  katsu-limit watch            cron entry point, checks for about a minute
  katsu-limit cron             install or remove the cron job as needed

When an account is over its limit, the newest IPs are disconnected.
"""
import fcntl
import glob
import json
import os
from pathlib import Path
import pwd
import re
import signal
import subprocess
import sys
import tempfile
import time

LIMITS = Path(os.environ.get("KATSU_LIMIT_FILE", "/etc/xray/ssh-limit.txt"))
SSH_LIST = Path(os.environ.get("KATSU_SSH_LIST", "/etc/xray/ssh.txt"))
CRON = Path(os.environ.get("KATSU_LIMIT_CRON", "/etc/cron.d/katsu-limit"))
RUN = Path(os.environ.get("KATSU_LIMIT_RUN", "/run/katsu-limit"))
WS_DIR = os.environ.get("KATSU_WS_DIR", "/run/katsutun-ws")
LOGS = os.environ.get("KATSU_AUTH_LOG", "/var/log/auth.log.1:/var/log/auth.log").split(":")
MAX_LIMIT = 100
# A phone that changes network leaves its old connection behind. Connections
# that sent nothing for IDLE seconds do not count, and a new IP is only cut
# after GRACE seconds, so changing network never locks the owner out.
IDLE = 45
GRACE = 60
# An app reconnects by itself after being cut; do not give it GRACE again.
REMEMBER = 600

# Anchored right after "name[pid]: " so a login name cannot forge a match.
LOGIN = re.compile(
    r" (?:dropbear|sshd|sshd-session)\[(\d+)\]: (?:"
    r"(?:Password|Pubkey) auth succeeded for '([^']+)' .*?from (\S+):(\d+)$|"
    r"Accepted \S+ for (\S+) from (\S+) port (\d+) )")
SOCKET = re.compile(r'\("(?:dropbear|sshd|sshd-session)",pid=(\d+),')


def lock(name):
    RUN.mkdir(parents=True, exist_ok=True)
    return open(RUN / name, "w")


def read_limits():
    limits = {}
    try:
        lines = LIMITS.read_text().splitlines()
    except OSError:
        return limits
    for line in lines:
        user, _, value = line.partition(" ")
        if user and value.isdigit() and int(value) > 0:
            limits[user] = int(value)
    return limits


def write_limits(limits):
    LIMITS.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=str(LIMITS.parent))
    with os.fdopen(handle, "w") as out:
        out.writelines("%s %d\n" % item for item in sorted(limits.items()))
    os.replace(temp, str(LIMITS))
    update_cron(limits)


def update_cron(limits):
    if limits:
        text = ("PATH=/usr/local/sbin:/usr/local/bin:/sbin:/bin:/usr/sbin:/usr/bin\n"
                "* * * * * root /usr/bin/katsu-limit watch >/dev/null 2>&1\n")
        if not CRON.exists() or CRON.read_text() != text:
            CRON.write_text(text)
            CRON.chmod(0o644)
    elif CRON.exists():
        CRON.unlink()


def set_limit(user, value):
    if not value.isdigit() or int(value) > MAX_LIMIT:
        sys.exit("Limit harus angka 0-%d (0 = tanpa batas)" % MAX_LIMIT)
    try:
        known = user in SSH_LIST.read_text().splitlines()
    except OSError:
        known = False
    if int(value) and not known:
        sys.exit("Akun SSH tidak ditemukan: %s" % user)
    with lock("limits.lock") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        limits = read_limits()
        limits.pop(user, None)
        if int(value):
            limits[user] = int(value)
        write_limits(limits)


def split_address(address):
    host, _, port = address.rpartition(":")
    host = host.strip("[]").split("%")[0]
    return host[7:] if host.startswith("::ffff:") else host, port


def client_ip(host, local_port, peer_port):
    """Real client IP. Tunnels connect from localhost; the WebSocket proxies
    write down who is behind each of their connections."""
    if host not in ("127.0.0.1", "::1"):
        return host
    for path in glob.glob("%s/*/%s-%s" % (glob.escape(WS_DIR), local_port, peer_port)):
        try:
            return Path(path).read_text().strip()
        except OSError:
            pass
    return ""


def read_logins():
    """{(pid, client port): user} for every login still in the log."""
    logins = {}
    found = False
    for name in LOGS:
        try:
            with open(name, errors="replace") as log:
                found = True
                lines = [l for l in log if "auth succeeded" in l or "]: Accepted " in l]
        except OSError:
            continue
        logins.update(parse_logins(lines))
    if not found:  # journald only, no rsyslog
        result = subprocess.run(["journalctl", "-t", "dropbear", "-t", "sshd", "-t", "sshd-session", "--since",
                                 "-7 days", "--no-pager"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        logins.update(parse_logins(result.stdout.decode("utf-8", "replace").splitlines()))
    return logins


def parse_logins(lines):
    logins = {}
    for line in lines:
        match = LOGIN.search(line.rstrip("\n") + ("" if "auth succeeded" in line else " "))
        if match:
            pid, user, _, port, user2, _, port2 = match.groups()
            logins[(int(pid), port or port2)] = user or user2
    return logins


def process_age(pid):
    try:
        started = int(Path("/proc/%d/stat" % pid).read_text().rpartition(")")[2].split()[19])
        uptime = float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, IndexError, ValueError):
        return 0
    return uptime - started / os.sysconf("SC_CLK_TCK")


def read_sessions():
    """Live SSH logins: user, ip ("" when unknown), pids, age and idle seconds."""
    output = subprocess.run(["ss", "-Htnpi"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode()
    logins = read_logins()
    sessions = []
    lines = output.splitlines()
    for index, line in enumerate(lines):
        pids = [int(pid) for pid in SOCKET.findall(line)]
        fields = line.split()
        if not pids or fields[0] != "ESTAB":
            continue
        local_port = split_address(fields[3])[1]
        host, port = split_address(fields[4])
        user = next((logins[(pid, port)] for pid in pids if (pid, port) in logins), None)
        if user is None:
            continue
        details = lines[index + 1] if index + 1 < len(lines) else ""
        idle = re.search(r"\blastrcv:(\d+)", details)
        sessions.append({"user": user, "ip": client_ip(host, local_port, port), "pids": pids,
                         "age": max(process_age(pid) for pid in pids),
                         "idle": int(idle.group(1)) / 1000 if idle else 0})
    return sessions


def devices(sessions, user):
    """Active connections of one user grouped by IP, oldest first."""
    groups = {}
    for item in sessions:
        if item["user"] == user and item["idle"] <= IDLE:
            # Without a known IP every connection is its own device.
            groups.setdefault(item["ip"] or "pid %d" % min(item["pids"]), []).append(item)
    return sorted(groups.items(), key=lambda group: -max(item["age"] for item in group[1]))


def over_limit(sessions, limits, kicked, now):
    """Yield (user, ip, connections) that must be disconnected."""
    for user, limit in limits.items():
        for ip, items in devices(sessions, user)[limit:]:
            recent = now - kicked.get("%s %s" % (user, ip), -REMEMBER) < REMEMBER
            if recent or max(item["age"] for item in items) > GRACE:
                yield user, ip, items


def enforce():
    limits = read_limits()
    if not limits:
        return
    state = RUN / "kicked.json"
    now = time.time()
    try:
        kicked = {key: at for key, at in json.loads(state.read_text()).items() if now - at < REMEMBER}
    except (OSError, ValueError, AttributeError):
        kicked = {}
    for user, ip, items in list(over_limit(read_sessions(), limits, kicked, now)):
        for pid in {pid for item in items for pid in item["pids"]}:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        kicked["%s %s" % (user, ip)] = now
        subprocess.run(["logger", "-t", "katsu-limit", "%s: %s diputus, limit %d IP" % (user, ip, limits[user])])
    state.write_text(json.dumps(kicked))


def watch():
    with lock("watch.lock") as guard:
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return
        for turn in range(4):
            if turn:
                time.sleep(14)
            enforce()


def show():
    limits = read_limits()
    sessions = read_sessions()
    try:
        users = [user for user in SSH_LIST.read_text().split("\n") if user]
    except OSError:
        users = []
    print("%-20s %-7s %s" % ("AKUN", "LIMIT", "IP AKTIF"))
    for user in users:
        try:
            pwd.getpwnam(user)
        except KeyError:
            continue
        active = ", ".join(ip for ip, _ in devices(sessions, user))
        print("%-20s %-7s %s" % (user, limits.get(user, "bebas"), active or "-"))


def main(args):
    if args[:1] == ["set"] and len(args) == 3:
        set_limit(args[1], args[2])
    elif args[:1] == ["get"] and len(args) == 2:
        print(read_limits().get(args[1], 0))
    elif args == ["list"]:
        show()
    elif args == ["watch"]:
        watch()
    elif args == ["cron"]:
        update_cron(read_limits())
    else:
        sys.exit(__doc__.strip())


if __name__ == "__main__":
    main(sys.argv[1:])
