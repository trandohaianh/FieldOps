"""Ký HMAC và chặn SSRF cho webhook CRM/NMS (dùng cho cả chiều VÀO lẫn RA)."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import socket
from urllib.parse import urlparse


def sign(secret: str, timestamp: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()


def _allow_private() -> bool:
    return os.getenv("FIELD_WEBHOOK_ALLOW_PRIVATE", "").lower() in ("1", "true", "yes")


def validate_outbound_url(url: str) -> list[str]:
    """Kiểm tra URL webhook ra; trả về các IP công khai đã kiểm (rỗng khi cho phép mạng nội bộ)."""
    parsed = urlparse(url)
    if parsed.scheme != "https" and not (_allow_private() and parsed.scheme == "http"):
        raise ValueError("URL webhook phải dùng https")
    if not parsed.hostname:
        raise ValueError("URL webhook không hợp lệ")
    if _allow_private():
        return []
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ValueError("Không phân giải được tên miền webhook") from exc
    checked: list[str] = []
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        mapped = getattr(ip, "ipv4_mapped", None)
        if mapped is not None:
            ip = mapped
        # is_private bỏ sót 100.64.0.0/10 (CGNAT, metadata của một số cloud) và 0.0.0.0;
        # chỉ cho phép địa chỉ định tuyến công khai.
        if (
            not ip.is_global
            or ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            raise ValueError("URL webhook không được trỏ vào mạng nội bộ")
        if str(ip) not in checked:
            checked.append(str(ip))
    if not checked:
        raise ValueError("Không phân giải được tên miền webhook")
    return checked


def _post_pinned(client, url: str, ips: list[str], *, content: bytes, headers: dict):
    """POST tới đúng IP vừa kiểm tra (chống DNS rebinding).

    Nếu để httpx tự phân giải lại tên miền, một DNS TTL ngắn có thể trả IP công khai lúc kiểm
    tra rồi 127.0.0.1/169.254.169.254 lúc kết nối. Ở đây URL dùng IP, còn Host và SNI giữ tên
    miền gốc nên chứng chỉ TLS vẫn được xác minh theo tên miền.
    """
    if not ips:
        return client.post(url, content=content, headers=headers)
    parsed = urlparse(url)
    ip = ips[0]
    host = f"[{ip}]" if ":" in ip else ip
    netloc = host + (f":{parsed.port}" if parsed.port else "")
    pinned = parsed._replace(netloc=netloc).geturl()
    host_header = parsed.hostname + (f":{parsed.port}" if parsed.port else "")
    return client.post(
        pinned, content=content, headers={**headers, "Host": host_header}, extensions={"sni_hostname": parsed.hostname}
    )
