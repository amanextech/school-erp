"""Explicit trusted reverse-proxy configuration and client-IP resolution (AUTH-021)."""

from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass

from fastapi import Request


@dataclass(frozen=True, slots=True)
class TrustedProxyConfig:
    """CIDR networks permitted to supply ``X-Forwarded-For`` client addresses."""

    trusted_networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = ()

    @classmethod
    def from_env(cls, env_var: str = "SCHOOL_ERP_TRUSTED_PROXIES") -> TrustedProxyConfig:
        raw = os.environ.get(env_var, "").strip()
        if not raw:
            return cls(trusted_networks=())
        nets: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
        for entry in raw.split(","):
            token = entry.strip()
            if not token:
                continue
            net = ipaddress.ip_network(token, strict=False)
            if net.prefixlen == 0:
                raise ValueError(
                    f"Refusing overly broad trusted proxy network {token!r} (prefixlen=0)."
                )
            nets.append(net)
        return cls(trusted_networks=tuple(nets))

    def is_trusted(self, ip_str: str | None) -> bool:
        if not ip_str or not self.trusted_networks:
            return False
        try:
            addr = ipaddress.ip_address(ip_str.strip())
        except ValueError:
            return False
        return any(addr in net for net in self.trusted_networks)


def resolve_client_ip(
    request: Request,
    proxy_config: TrustedProxyConfig | None = None,
) -> str:
    """Resolve client IP safely, ignoring ``X-Forwarded-For`` from untrusted peers."""
    peer_ip = request.client.host if request.client and request.client.host else "unknown"
    if proxy_config is None or not proxy_config.is_trusted(peer_ip):
        return peer_ip

    xff = request.headers.get("x-forwarded-for", "")
    if not xff.strip():
        return peer_ip

    # Walk right-to-left: skip trusted proxies to find the first untrusted client hop.
    hops = [part.strip() for part in xff.split(",") if part.strip()]
    for hop in reversed(hops):
        try:
            ipaddress.ip_address(hop)
        except ValueError:
            continue
        if not proxy_config.is_trusted(hop):
            return hop
    return peer_ip
