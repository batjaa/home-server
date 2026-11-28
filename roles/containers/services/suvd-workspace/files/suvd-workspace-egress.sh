#!/bin/bash
# Isolate suvd-net (172.30.80.0/24 by default):
#   * egress: the workspace can reach the public internet and DNS, but not
#     the LAN or other Docker networks
#   * ingress: the published Webtop port is only reachable from andromon
#     (SWAG) and wormmon itself
# Inserts dedicated chains jumped from DOCKER-USER; does not flush
# existing DOCKER-USER rules (Coolify / libvirt may already use that chain).
set -euo pipefail

CHAIN="SUVD-WORKSPACE"
CHAIN_IN="SUVD-WORKSPACE-IN"
SUBNET="${SUVD_WORKSPACE_SUBNET:-172.30.80.0/24}"
DNS_SERVERS="${SUVD_WORKSPACE_DNS:-192.168.50.10 1.1.1.1 1.0.0.1 8.8.8.8}"
# Space-separated source IPs allowed to reach the published Webtop port
# after Docker DNAT (container port 3000).
INGRESS_ALLOW="${SUVD_WORKSPACE_INGRESS_ALLOW:-192.168.50.20 192.168.50.40}"
WEB_PORT="${SUVD_WORKSPACE_WEB_PORT:-3000}"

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

# Keep a single jump at the top of DOCKER-USER for this subnet (egress).
if ! iptables -C DOCKER-USER -s "$SUBNET" -j "$CHAIN" 2>/dev/null; then
  iptables -I DOCKER-USER 1 -s "$SUBNET" -j "$CHAIN"
fi

# Ingress: after DNAT, published :3015 traffic is dest $SUBNET:$WEB_PORT.
iptables -N "$CHAIN_IN" 2>/dev/null || iptables -F "$CHAIN_IN"
iptables -A "$CHAIN_IN" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
iptables -A "$CHAIN_IN" -s "$SUBNET" -j RETURN
for src in $INGRESS_ALLOW; do
  iptables -A "$CHAIN_IN" -s "$src" -p tcp --dport "$WEB_PORT" -j RETURN
done
iptables -A "$CHAIN_IN" -p tcp --dport "$WEB_PORT" -j DROP
iptables -A "$CHAIN_IN" -j RETURN

if ! iptables -C DOCKER-USER -d "$SUBNET" -j "$CHAIN_IN" 2>/dev/null; then
  iptables -I DOCKER-USER 1 -d "$SUBNET" -j "$CHAIN_IN"
fi
