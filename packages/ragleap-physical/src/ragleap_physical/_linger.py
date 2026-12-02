"""Close a refused connection the way HTTP servers are meant to (the "lingering close" of the HTTP specification).

A server that answers a request and then closes a socket that still holds unread data makes the operating system send a reset.
On Windows that reset can destroy the answer before the client has read it, and the client reports WinError 10053. The remedy:
after the answer is sent, stop sending, then read and throw away what the client is still sending, for a short and bounded time.
"""
import socket
import time

LINGER_SECONDS = 0.5      # the longest a refused connection is kept open waiting for the client to finish
LINGER_MAX_BYTES = 1 << 20  # the most that is read and discarded; a client that sends more than this is cut off
DRAIN_MAX_BYTES = 64 * 1024  # the most that drain_now reads in the accept loop (a provisional value, to be set by measurement)


def linger(connection, seconds: float = LINGER_SECONDS, max_bytes: int = LINGER_MAX_BYTES) -> int:
    """Half-close, then discard incoming data until the client closes, the time or the byte limit is reached. Returns the bytes discarded."""
    total = 0
    try:
        connection.shutdown(socket.SHUT_WR)
        deadline = time.monotonic() + seconds
        while total < max_bytes:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            connection.settimeout(left)
            chunk = connection.recv(65536)
            if not chunk:
                break
            total += len(chunk)
    except OSError:
        pass
    return total


def drain_now(connection, max_bytes=None) -> int:
    """Read and discard what the client has ALREADY sent, without ever waiting, up to max_bytes (DRAIN_MAX_BYTES by default). Returns the bytes discarded.

    For the accept loop: the socket is put in non-blocking mode, so a client that has sent nothing costs one failed read, and a client that keeps sending
    cannot hold the loop beyond the cap. The caller closes the connection afterwards."""
    if max_bytes is None:
        max_bytes = DRAIN_MAX_BYTES
    total = 0
    try:
        connection.setblocking(False)
        while total < max_bytes:
            chunk = connection.recv(min(65536, max_bytes - total))
            if not chunk:
                break
            total += len(chunk)
    except OSError:  # nothing more to read right now (BlockingIOError), or the connection is already gone
        pass
    return total
