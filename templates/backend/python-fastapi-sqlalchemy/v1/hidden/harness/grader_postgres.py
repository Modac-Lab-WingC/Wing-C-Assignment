"""일회용 PostgreSQL — 테스트가 DB 를 스스로 띄우고 끝나면 지운다 (잠긴 파일).

DATABASE_URL 이 없을 때 쓴다: 임시 폴더에 `initdb`(fsync 끔) → `pg_ctl start`(TCP 없이 그 폴더의 유닉스 소켓만) → 데이터베이스 `app` 을
만들고 접속 주소를 돌려준다. 끝나면 서버를 멈추고 폴더를 지운다. 같은 기계에서 여러 번 동시에 돌려도 포트가 겹치지 않는다.

PostgreSQL 16 실행 파일(initdb·pg_ctl)을 찾는 순서: 환경 변수 PG_BIN(채점·응시 이미지가 넣는다) → `pg_config --bindir` →
흔한 설치 위치(/usr/lib/postgresql/16/bin · /usr/pgsql-16/bin …) → PATH 의 initdb. root 로 돌면(컨테이너) PostgreSQL 이 root 실행을 거부하므로
`postgres`(없으면 `nobody`) 사용자로 띄운다.

서버를 띄워 직접 확인하려면 (저장소 루트에서): `python -m tests.local_postgres` — 일회용 DB 로 `uvicorn app.main:app` 을
http://127.0.0.1:8000 에 띄운다 (Ctrl+C 로 끝내면 DB 도 지운다). 포트는 첫 인자로 바꾼다.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

DB_NAME = "app"
SUPERUSER = "postgres"
PORT = 5432  # TCP 는 열지 않는다 — 소켓 파일 이름(.s.PGSQL.5432)에만 쓰인다
KNOWN_BIN_DIRS = (
    "/usr/lib/postgresql/16/bin",  # Debian·Ubuntu (postgresql-16)
    "/usr/pgsql-16/bin",  # RHEL 계열 (PGDG postgresql16-server)
    "/opt/homebrew/opt/postgresql@16/bin",  # macOS Homebrew (Apple 칩)
    "/usr/local/opt/postgresql@16/bin",  # macOS Homebrew (Intel)
    "/usr/local/pgsql/bin",  # 소스 설치
)
SETTINGS = {
    "listen_addresses": "''",  # TCP 없음 — 유닉스 소켓만
    "fsync": "off",  # 일회용 — 내구성보다 속도
    "synchronous_commit": "off",
    "full_page_writes": "off",
    "max_connections": "600",  # 채점 운영 조건의 풀 크기(최대 500)를 받는다
}


class PostgresNotFound(RuntimeError):
    """PostgreSQL 실행 파일이 없다."""


def find_bin_dir() -> Path:
    """initdb·pg_ctl 이 있는 폴더."""
    candidates: list[Path] = []
    if os.environ.get("PG_BIN"):
        candidates.append(Path(os.environ["PG_BIN"]))
    pg_config = shutil.which("pg_config")
    if pg_config:
        try:
            out = subprocess.run(
                [pg_config, "--bindir"], capture_output=True, text=True, timeout=10, check=True
            )
            candidates.append(Path(out.stdout.strip()))
        except (OSError, subprocess.SubprocessError):
            pass
    candidates += [Path(d) for d in KNOWN_BIN_DIRS]
    initdb = shutil.which("initdb")
    if initdb:
        candidates.append(Path(initdb).parent)
    for d in candidates:
        if (d / "initdb").is_file() and (d / "pg_ctl").is_file():
            return d
    raise PostgresNotFound(
        "PostgreSQL 16 실행 파일(initdb·pg_ctl)을 찾지 못했다 — PostgreSQL 16 을 설치하거나 PG_BIN 에 그 bin 폴더를 주거나, "
        "이미 떠 있는 DB 를 DATABASE_URL 로 준다 (예: postgresql+psycopg://postgres:postgres@127.0.0.1:5432/app)"
    )


def _run_as() -> tuple[int, int] | None:
    """root 면 PostgreSQL 을 띄울 (uid, gid) — PostgreSQL 은 root 실행을 거부한다. root 가 아니면 None (지금 사용자 그대로)."""
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        return None
    import pwd

    for name in ("postgres", "nobody"):
        try:
            entry = pwd.getpwnam(name)
        except KeyError:
            continue
        return entry.pw_uid, entry.pw_gid
    raise PostgresNotFound("root 로 도는데 PostgreSQL 을 띄울 사용자(postgres·nobody)가 없다")


class LocalPostgres:
    """일회용 PostgreSQL 클러스터 하나. `url = pg.start()` … `pg.stop()`."""

    def __init__(self, bin_dir: Path | None = None) -> None:
        self.bin_dir = bin_dir
        self.base: Path | None = None  # 데이터 폴더(data/)·소켓·로그를 담는 임시 폴더
        self.url: str | None = None
        self._user = _run_as()

    def _tool(self, base: Path, name: str, *args: str) -> None:
        assert self.bin_dir is not None
        log = base / f"{name}.log"
        drop: dict[str, object] = {}
        if self._user is not None:
            drop = {"user": self._user[0], "group": self._user[1], "extra_groups": []}
        with log.open("a", encoding="utf-8") as fh:
            proc = subprocess.run(
                [str(self.bin_dir / name), *args],
                cwd=base,
                stdout=fh,
                stderr=subprocess.STDOUT,
                timeout=120,
                check=False,
                **drop,  # type: ignore[arg-type]
            )
        if proc.returncode != 0:
            tail = log.read_text("utf-8", errors="replace")[-1500:]
            raise RuntimeError(f"{name} 실패 (종료 코드 {proc.returncode}):\n{tail}")

    def _make_base(self) -> Path:
        # 유닉스 소켓 경로는 107바이트를 넘을 수 없다 — TMPDIR 이 길거나, root 가 다른 사용자로 띄울 때(그 사용자가 들어갈 수 있게)는 /tmp 에
        root = "/tmp" if self._user is not None or len(tempfile.gettempdir()) > 60 else None
        base = Path(tempfile.mkdtemp(prefix="pg-", dir=root))
        if self._user is not None:
            os.chown(base, *self._user)
        return base

    def start(self) -> str:
        """클러스터를 만들고 띄워 SQLAlchemy 접속 주소(postgresql+psycopg://…)를 돌려준다."""
        if self.url is not None:
            return self.url
        if self.bin_dir is None:
            self.bin_dir = find_bin_dir()
        base = self.base = self._make_base()
        data = base / "data"
        try:
            self._tool(
                base,
                "initdb",
                *("-D", str(data), "-U", SUPERUSER),
                *("--auth=trust", "--encoding=UTF8", "--no-locale", "--no-sync"),
            )
            lines = [f"{k} = {v}" for k, v in SETTINGS.items()]
            lines += [f"port = {PORT}", f"unix_socket_directories = '{base}'"]
            with (data / "postgresql.conf").open("a", encoding="utf-8") as fh:
                fh.write("\n# 일회용 테스트 DB\n" + "\n".join(lines) + "\n")
            self._tool(
                base,
                "pg_ctl",
                *("-D", str(data), "-l", str(base / "server.log"), "-w", "-t", "60", "start"),
            )
            import psycopg

            with psycopg.connect(
                host=str(base), port=PORT, user=SUPERUSER, dbname="postgres", autocommit=True
            ) as conn:
                conn.execute(f"CREATE DATABASE {DB_NAME}")
        except BaseException:
            self.stop()
            raise
        self.url = (
            f"postgresql+psycopg://{SUPERUSER}@/{DB_NAME}"
            f"?host={quote(str(base), safe='/')}&port={PORT}"
        )
        return self.url

    def stop(self) -> None:
        """서버를 멈추고(남은 연결은 끊는다) 폴더를 지운다. 여러 번 불러도 된다."""
        base, self.base, self.url = self.base, None, None
        if base is None:
            return
        try:
            if (base / "data" / "postmaster.pid").is_file():
                self._tool(
                    base, "pg_ctl", "-D", str(base / "data"), "-m", "immediate", "-w", "stop"
                )
        except (OSError, RuntimeError, subprocess.SubprocessError):
            pass
        finally:
            shutil.rmtree(base, ignore_errors=True)


def _exit_on_signal(signum: int, frame: object) -> None:
    raise SystemExit(128 + signum)


def main(argv: list[str]) -> None:
    """`python -m tests.local_postgres [포트]` — 일회용 DB 로 서버를 띄운다 (DATABASE_URL 이 있으면 그 DB 를 쓴다)."""
    port = int(argv[0]) if argv else 8000
    # uvicorn 은 받은 SIGTERM 을 끝난 뒤 기본 처리기로 다시 보낸다 — 그러면 아래 finally 가 돌지 않아 DB 가 남는다. 예외로 끝나게 한다
    signal.signal(signal.SIGTERM, _exit_on_signal)
    pg: LocalPostgres | None = None
    if not os.environ.get("DATABASE_URL"):
        pg = LocalPostgres()
        os.environ["DATABASE_URL"] = pg.start()
        print(f"일회용 PostgreSQL: {os.environ['DATABASE_URL']}", flush=True)
    try:
        import uvicorn

        uvicorn.run("app.main:app", host="127.0.0.1", port=port)
    finally:
        if pg is not None:
            pg.stop()


if __name__ == "__main__":
    main(sys.argv[1:])
