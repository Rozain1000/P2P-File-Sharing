"""Wire format used by the tracker, the peers and the downloader.

Every message is:   4-byte length  +  JSON header  +  optional raw bytes

The header has a "size" field when raw bytes (a file chunk) follow it.
TCP is a byte stream with no message borders, so the length prefix is what
tells the receiver where one message ends and the next one starts.
"""
import json
import socket
import struct

LENGTH = struct.Struct("!I")          # 4 bytes, network byte order
MAX_HEADER = 16 * 1024 * 1024         # refuse nonsense lengths


class ProtocolError(ConnectionError):
    """The other side closed early or sent something we cannot read."""


def recv_exact(sock, n):
    """Read exactly n bytes. One recv() may return less than we asked for."""
    buf = bytearray(n)
    view = memoryview(buf)
    got = 0
    while got < n:
        k = sock.recv_into(view[got:])
        if k == 0:
            raise ProtocolError("connection closed by the other side")
        got += k
    return buf


def send_msg(sock, header, payload=None):
    if payload is not None:
        header = dict(header, size=len(payload))
    raw = json.dumps(header).encode()
    sock.sendall(LENGTH.pack(len(raw)) + raw)
    if payload is not None:
        sock.sendall(payload)


def recv_msg(sock):
    """Return (header, payload). payload is None when there is none."""
    (n,) = LENGTH.unpack(recv_exact(sock, LENGTH.size))
    if n > MAX_HEADER:
        raise ProtocolError(f"header of {n} bytes is too large")
    header = json.loads(recv_exact(sock, n))
    size = header.get("size")
    if size is None:
        return header, None
    if not 0 <= size <= MAX_HEADER * 4:
        raise ProtocolError(f"bad payload size {size}")
    return header, recv_exact(sock, size)


def connect(addr, timeout=5.0):
    sock = socket.create_connection(tuple(addr), timeout=timeout)
    # Requests are tiny. Without NODELAY the kernel may hold them back.
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return sock


def ask(addr, header, timeout=5.0):
    """One request, one reply, then close. Used to talk to the tracker."""
    with connect(addr, timeout) as sock:
        send_msg(sock, header)
        reply, _ = recv_msg(sock)
    return reply
