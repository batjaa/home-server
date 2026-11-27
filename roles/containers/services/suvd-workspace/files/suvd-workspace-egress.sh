#!/bin/bash
# Restrict suvd-net (172.30.80.0/24 by default) so the workspace can reach
# the public internet and DNS, but not the LAN or other Docker networks.
# Inserts a dedicated chain jumped from DOCKER-USER; does not flush
# existing DOCKER-USER rules (Coolify / libvirt may already use that chain).
set -euo pipefail

CHAIN="SUVD-WORKSPACE"
SUBNET="${SUVD_WORKSPACE_SUBNET:-172.30.80.0/24}"
DNS_SERVERS="${SUVD_WORKSPACE_DNS:-192.168.50.10 1.1.1.1 1.0.0.1 8.8.8.8}"

iptables -N "$CHAIN" 2>/dev/null || iptables -F "$CHAIN"

iptables -A "$CHAIN" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN

for dns in $DNS_SERVERS; do
  iptables -A "$CHAIN" -p udp -d "$dns" --dport 53 -j RETURN
  iptables -A "$CHAIN" -p tcp -d "$dns" --dport 53 -j RETURN
done

# Drop RFC1918, link-local, and loopback so the container cannot probe
# Coolify, other apps, or home-lab services.
iptables -A "$CHAIN" -d 10.0.0.0/8 -j DROP
iptables -A "$CHAIN" -d 172.16.0.0/12 -j DROP
iptables -A "$CHAIN" -d 192.168.0.0/16 -j DROP
iptables -A "$CHAIN" -d 169.254.0.0/16 -j DROP
iptables -A "$CHAIN" -d 127.0.0.0/8 -j DROP

# Anything else (public internet) falls back to DOCKER-USER / default policy.
iptables -A "$CHAIN" -j RETURN

# Keep a single jump at the top of DOCKER-USER for this subnet.
if ! iptables -C DOCKER-USER -s "$SUBNET" -j "$CHAIN" 2>/dev/null; then
  iptables -I DOCKER-USER 1 -s "$SUBNET" -j "$CHAIN"
fi
