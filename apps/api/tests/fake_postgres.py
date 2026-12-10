"""연결(인증)까지는 응답하고 쿼리에는 영원히 답하지 않는 가짜 PostgreSQL 서버.

서버 쪽에서는 drop_clients()·close()를 부르기 전까지 소켓을 닫지 않는다
(TCP는 살아 있고 응답만 멈춘 DB).

readiness가 "연결 후 응답이 끊기는" DB에서도 예산 안에 끝나는지 확인하는 데 쓴다.
"""

import contextlib
import socket
import struct
import threading
from types import TracebackType
from typing import Self


def _msg(kind: bytes, payload: bytes) -> bytes:
    return kind + struct.pack("!I", len(payload) + 4) + payload


def _param(name: str, value: str) -> bytes:
    return _msg(b"S", name.encode() + b"\0" + value.encode() + b"\0")


_HANDSHAKE = b"".join(
    [
        _msg(b"R", struct.pack("!I", 0)),  # AuthenticationOk
        _param("server_version", "16.0"),
        _param("server_encoding", "UTF8"),
        _param("client_encoding", "UTF8"),
        _param("DateStyle", "ISO, MDY"),
        _param("integer_datetimes", "on"),
        _param("standard_conforming_strings", "on"),
        _msg(b"K", struct.pack("!II", 1, 1)),  # BackendKeyData
        _msg(b"Z", b"I"),  # ReadyForQuery (idle)
    ]
)


def _read_exact(conn: socket.socket, n: int) -> bytes:
    data = b""
    while len(data) < n:
        chunk = conn.recv(n - len(data))
        if not chunk:
            raise ConnectionError
        data += chunk
    return data


class StalledPostgres:
    def __init__(self) -> None:
        self._server = socket.create_server(("127.0.0.1", 0))
        self.port: int = self._server.getsockname()[1]
        self._clients: list[socket.socket] = []
        self._closed = threading.Event()
        self.queries_received = threading.Event()
        self._count_lock = threading.Lock()
        self.connections = 0  # 받아들인 연결 수
        self.client_disconnects = 0  # 클라이언트가 먼저 끊은 연결 수(서버는 끊지 않는다)
        threading.Thread(target=self._serve, daemon=True).start()

    @property
    def url(self) -> str:
        return (
            f"postgresql://u:dummy-secret@127.0.0.1:{self.port}/db"
            "?sslmode=disable&gssencmode=disable"
        )

    def _serve(self) -> None:
        while not self._closed.is_set():
            try:
                conn, _ = self._server.accept()
            except OSError:
                return
            self._clients.append(conn)
            with self._count_lock:
                self.connections += 1
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket) -> None:
        try:
            length = struct.unpack("!I", _read_exact(conn, 4))[0]
            _read_exact(conn, length - 4)  # StartupMessage
            conn.sendall(_HANDSHAKE)
            # 이후 받은 쿼리에는 답하지 않고, 소켓도 먼저 닫지 않는다.
            if conn.recv(1):
                self.queries_received.set()
            while conn.recv(4096):
                pass
            # recv가 b""를 돌려줌 = 클라이언트가 연결을 끊었다.
            with self._count_lock:
                self.client_disconnects += 1
            self._closed.wait()
        except (ConnectionError, OSError):
            pass

    def drop_clients(self) -> None:
        """서버(DB) 쪽에서 지금까지의 연결을 끊는다. 새 연결은 계속 받는다."""
        for c in list(self._clients):
            with contextlib.suppress(OSError):
                c.shutdown(socket.SHUT_RDWR)
            c.close()

    def close(self) -> None:
        self._closed.set()
        self._server.close()
        for c in self._clients:
            with contextlib.suppress(OSError):
                c.shutdown(socket.SHUT_RDWR)
            c.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()
