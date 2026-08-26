#!/usr/bin/env python3
"""Name-resolution shim for running Univox on Apple's `container` runtime.

Why this exists
---------------
Univox addresses every peer by hostname (`redis://univox-redis:6379`,
`ws://univox-livekit:7880`, ...). On Docker that works because the daemon runs an
embedded DNS server for user-defined networks.

Under Apple `container` + socktainer, it does not:

  * socktainer starts a per-network DNS forwarder that forwards to the network
    gateway on port 2054, but the host never creates a gateway interface for the
    first network it builds, so that forwarder's upstream is unreachable and every
    lookup times out.
  * `ipv4_address` and `extra_hosts` are both accepted and then silently ignored,
    so the problem cannot be fixed declaratively in docker-compose.yml.

`/etc/hosts` inside a running container *is* writable, so this script derives the
name->address mapping from the addresses the runtime actually handed out and
installs it into each container.

Reachability is computed per pair rather than assumed. Two containers can only
talk over a network they both join, so each entry uses the target's address on a
shared network; peers with no shared network are correctly left unresolvable,
preserving the five-tier segmentation the compose file declares.

Idempotent: the managed block is delimited by markers and replaced wholesale, so
re-running after any `up`/`restart` converges rather than appending duplicates.

Usage:  python3 scripts/apple-container/sync-hosts.py [--project NAME] [--check]
"""
import argparse
import json
import re
import subprocess
import sys

BEGIN = "# >>> univox apple-container host shim"
END = "# <<< univox apple-container host shim"


def run(cmd, **kw):
    """Run a command, failing loudly. [LAW:no-silent-failure]"""
    p = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if p.returncode != 0:
        sys.exit(f"ERROR: command failed ({p.returncode}): {' '.join(cmd)}\n{p.stderr.strip()}")
    return p.stdout


def container_ids(project):
    out = run(["docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={project}"])
    ids = out.split()
    if not ids:
        sys.exit(f"ERROR: no running containers for compose project '{project}'. Start some first.")
    return ids


def inspect(ids):
    """Return [{name, service, hostname, nets:{net:ip}}] for running containers."""
    data = json.loads(run(["docker", "inspect", *ids]))
    out = []
    for d in data:
        labels = (d.get("Config") or {}).get("Labels") or {}
        raw = ((d.get("NetworkSettings") or {}).get("Networks") or {})
        nets = {n: (c or {}).get("IPAddress") for n, c in raw.items() if (c or {}).get("IPAddress")}
        gateways = {n: (c or {}).get("Gateway") for n, c in raw.items()}
        if not nets:
            continue
        out.append({
            "name": (d.get("Name") or "").lstrip("/"),
            "service": labels.get("com.docker.compose.service", ""),
            "hostname": (d.get("Config") or {}).get("Hostname", ""),
            "nets": nets,
            "gateways": gateways,
        })
    return out


def host_addresses():
    """IPv4 addresses that actually exist on this Mac.

    Needed because socktainer reports a Gateway for every network, but does not
    always create the matching host interface (the first network it builds gets
    none). Only a gateway present here is actually routable from a container.
    """
    out = run(["ifconfig", "-a"])
    return set(re.findall(r"inet (\d+\.\d+\.\d+\.\d+)", out))


def host_gateway_for(viewer, host_ips):
    """The viewer's gateway that resolves to a real host interface, if any."""
    for net in sorted(viewer["nets"]):
        gw = viewer["gateways"].get(net)
        if gw and gw in host_ips:
            return gw
    return None


SHIM_SUFFIX = ".univox"


def block_for(viewer, peers, host_ips):
    """Hosts lines letting `viewer` reach every peer it shares a network with."""
    lines = [BEGIN]
    # Native host services (e.g. the MPS inference servers) are reached through the
    # bridge gateway. socktainer provides no host.docker.internal, so publish the
    # conventional names here rather than hardcoding an address in every consumer.
    gw = host_gateway_for(viewer, host_ips)
    if gw:
        lines.append(f"{gw}\thost.docker.internal gateway.docker.internal univox-host")
    for peer in peers:
        if peer["name"] == viewer["name"]:
            continue
        shared = sorted(set(viewer["nets"]) & set(peer["nets"]))
        if not shared:
            continue  # different tiers by design — stays unresolvable
        ip = peer["nets"][shared[0]]
        # service name, compose hostname, and container name all point at one address
        names = [n for n in dict.fromkeys([peer["service"], peer["hostname"], peer["name"]]) if n]
        # Each of those also gets a suffixed twin. socktainer rewrites any environment
        # value shaped like a URL whose host matches a container name, substituting one
        # of that container's addresses picked arbitrarily - and for a multi-homed peer
        # that is regularly a network the viewer is not on. The consumer then fails as
        # a connection timeout with nothing pointing back at the substitution. A
        # suffixed name matches no container, so it reaches the container unrewritten
        # and resolves here, against the network the two actually share.
        names += [n + SHIM_SUFFIX for n in names]
        lines.append(f"{ip}\t{' '.join(names)}")
    lines.append(END)
    return "\n".join(lines) + "\n"


def strip_managed(text):
    kept, skip = [], False
    for line in text.splitlines():
        if line.startswith(BEGIN):
            skip = True
            continue
        if line.startswith(END):
            skip = False
            continue
        if not skip:
            kept.append(line)
    return "\n".join(kept).rstrip("\n") + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default="oss-twilio")
    ap.add_argument("--check", action="store_true",
                    help="verify each container resolves its peers; exit 1 if any fail")
    args = ap.parse_args()

    peers = inspect(container_ids(args.project))
    host_ips = host_addresses()
    print(f"discovered {len(peers)} running container(s) in project '{args.project}'\n")

    for viewer in peers:
        block = block_for(viewer, peers, host_ips)
        current = run(["docker", "exec", viewer["name"], "cat", "/etc/hosts"])
        new = strip_managed(current) + block
        # here-doc via sh -c keeps this to a single exec and avoids quoting games
        run(["docker", "exec", viewer["name"], "sh", "-c",
             "cat > /etc/hosts <<'UNIVOX_EOF'\n" + new + "UNIVOX_EOF"])
        n = len(block.splitlines()) - 2
        print(f"  {viewer['name']:<28} <- {n} peer entr{'y' if n == 1 else 'ies'}")

    if not args.check:
        print("\nhosts shim installed. Re-run after any `up` or `restart`.")
        return

    print("\nverifying resolution...")
    failures = []
    for viewer in peers:
        for peer in peers:
            if peer["name"] == viewer["name"]:
                continue
            if not (set(viewer["nets"]) & set(peer["nets"])):
                continue
            target = peer["hostname"] or peer["name"]
            p = subprocess.run(
                ["docker", "exec", viewer["name"], "getent", "hosts", target],
                capture_output=True, text=True)
            if p.returncode != 0 or not p.stdout.strip():
                failures.append(f"{viewer['name']} cannot resolve {target}")

    if failures:
        print(f"FAIL — {len(failures)} unresolved:")
        for f in failures:
            print(f"  x {f}")
        sys.exit(1)
    print("PASS — every container resolves every peer it shares a network with")


if __name__ == "__main__":
    main()
