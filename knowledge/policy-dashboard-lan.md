---
id: policy-dashboard-lan
type: policy
source: internal
owner: system
confidence: 1.0
effective_from: 2026-12-28
tags: [dashboard, hosting, security]
---

When hosting or restarting the RealityRode dashboard for the owner, keep the full desktop server on loopback port 5173. On the owner's confirmed trusted LAN also start the read-only phone viewer on the selected private IPv4 address, port 5174. Follow the dashboard README. Reuse healthy listeners. Stop the companion when stopping the dashboard or leaving the trusted network.

If the network is new, unconfirmed or ambiguous, keep the desktop available and confirm the LAN before sharing. Never bind the development server to all interfaces, expose editing credentials or control endpoints, open a public tunnel, or change router or firewall settings as part of hosting.

Verify the desktop and phone pages and a live report, confirm authoring and writes are unavailable on the LAN, and give the owner the phone URL. Distinguish checks on the host from a successful connection on the phone. The viewer shares default-organization reports over HTTP with other devices on the permitted subnet. Use only where those devices are trusted.
