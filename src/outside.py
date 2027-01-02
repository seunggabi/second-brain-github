"""Connections to a server that somebody else names: only to a public address that was checked, and never without end."""
import contextlib
import http.client
import ipaddress
import re
import socket
import ssl
import threading

# Only a name, whose last part starts with a letter, so no address of a computer in any spelling, no user name and no other port. What the name leads to is checked too.
ADDRESS = re.compile(r"https://(?=[^/]{1,253}(?::443)?/)([A-Za-z0-9-]+\.)+[A-Za-z][A-Za-z0-9-]*(:443)?/[\w.~!$&'()*+,;=:@%/?-]{1,2000}", re.ASCII)


class NotPublic(ValueError):
    pass


def public(host):
    """Return the addresses of a server, or raise when one of them belongs to this computer or to a private network."""
    found = [ipaddress.ip_address(row[4][0]) for row in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
    for ip in found:
        # The rest of IPv6 and 6to4 can hold an address of a private network inside.
        inside = ip.version == 6 and (ip not in ipaddress.ip_network("2000::/3") or ip.sixtofour)
        if inside or not ip.is_global or ip.is_multicast:
            raise NotPublic
    return [str(ip) for ip in found]


def connect(host, limit):
    """Connect to an address that was checked. The name is not looked up again, because it could lead elsewhere by then."""
    connection = http.client.HTTPSConnection(host, timeout=limit)
    connection.auto_open = False
    addresses = public(host)[:3]
    for address in addresses:
        try:
            raw = socket.create_connection((address, 443), limit)
            break
        except OSError:
            if address == addresses[-1]:
                raise
    try:
        connection.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
    except BaseException:
        raw.close()
        raise
    return connection


@contextlib.contextmanager
def timed(connection, seconds):
    """Lend a connection for some seconds, then cut it. Its own limit starts again with each byte, so a slow server could hold it for ever."""
    stop = threading.Timer(seconds, connection.sock.shutdown, [socket.SHUT_RDWR])
    stop.start()
    try:
        yield connection
    finally:
        stop.cancel()
        connection.close()
