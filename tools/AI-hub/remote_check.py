#!/usr/bin/env python3
"""Run a shell command on an Oracle host over SSH (paramiko). No secret values printed."""
import sys, paramiko

HOSTS = {
    "h1": ("132.145.127.123", "ubuntu"),
    "h2": ("168.110.58.196", "ubuntu"),
}
KEY = "/workspace/recovery/oracle-ssh/ssh-key-2026-12-02.key"


def run(host, cmd, timeout=120):
    ip, user = HOSTS[host]
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(ip, username=user, key_filename=KEY, timeout=20,
              allow_agent=False, look_for_keys=False)
    stdin, stdout, stderr = c.exec_command(cmd, timeout=timeout)
    out = stdout.read().decode("utf-8", "replace")
    err = stderr.read().decode("utf-8", "replace")
    rc = stdout.channel.recv_exit_status()
    c.close()
    return rc, out, err


if __name__ == "__main__":
    host = sys.argv[1]
    cmd = sys.argv[2] if len(sys.argv) > 2 else "hostname"
    t = int(sys.argv[3]) if len(sys.argv) > 3 else 120
    rc, out, err = run(host, cmd, t)
    print(f"=== {host} rc={rc} ===")
    print(out, end="")
    if err.strip():
        print("--- stderr ---")
        print(err, end="")
