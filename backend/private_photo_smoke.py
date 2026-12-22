"""Start one disposable, bounded private beta stack; never reuse external DBs."""
import base64
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import time

from alembic import command
from alembic.config import Config
import httpx


ERASURE_FIXTURE_CLOCK_SQL = """
UPDATE public.photo_account_erasure e
SET requested_at=least(e.requested_at, now()-interval '61 minutes')
FROM public.users u
WHERE e.user_id=u.id AND u.email=:'fixture_email'
AND e.completed_at IS NULL AND NOT u.is_active
AND (SELECT count(*) FROM public.analysis_requests
WHERE user_id=u.id AND status='COMPLETED') >= 2
AND NOT EXISTS (
SELECT 1 FROM public.analysis_requests WHERE user_id=u.id
AND (image_object_key IS NOT NULL OR status NOT IN ('COMPLETED','FAILED'))
);
"""

def stop_process(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def main(*, erasure_fixture: bool = False):
    if os.environ.get("PRIVATE_PHOTO_BETA") != "true":
        raise SystemExit("Refusing to start without explicit PRIVATE_PHOTO_BETA=true")
    allowed_env = {
        "LANG", "LC_ALL", "PATH", "HOME", "PYTHONUNBUFFERED",
        "PYTHONDONTWRITEBYTECODE", "R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID",
        "R2_SECRET_ACCESS_KEY", "R2_BUCKET", "R2_ENDPOINT",
    }
    workers = {name: os.environ[name] for name in allowed_env if name in os.environ}
    if workers.get("R2_BUCKET") != "niziri-analysis-staging-private":
        raise SystemExit("Refusing to start without the dedicated staging bucket")
    if not all(workers.get(key) for key in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")):
        raise SystemExit("Missing staging storage credentials")
    gateway_token = os.environ.get("PRIVATE_PHOTO_GATEWAY_TOKEN", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", gateway_token):
        raise SystemExit("Missing or invalid server-side gateway token")
    fixture_email = os.environ.get("PRIVATE_PHOTO_ERASURE_FIXTURE_EMAIL", "")
    if erasure_fixture and not re.fullmatch(r"qa-erasure-[a-z0-9]{12,48}@example[.]com", fixture_email):
        raise SystemExit("Fixture mode requires an isolated qa-erasure-<random>@example.com account")
    workers.update(ENVIRONMENT="staging", PRIVATE_PHOTO_BETA="true", DB_POOL_MIN_SIZE="1", DB_POOL_MAX_SIZE="2")

    stopping = False

    def request_stop(_signal, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    deadline = time.monotonic() + 900  # includes startup; runtime cannot be extended
    pg = next(Path("/usr/lib/postgresql").glob("*/bin/initdb")).parent
    with tempfile.TemporaryDirectory(prefix="niz-private-photo-") as work:
        data = f"{work}/pg"
        pg_started = False
        stack = []
        try:
            def run_pg(name, *args, env_password=None, **kwargs):
                env = {**workers}
                if env_password is not None:
                    env["PGPASSWORD"] = env_password
                return subprocess.run([str(pg / name), *args], env=env, check=True, timeout=40, **kwargs)

            run_pg("initdb", "-D", data, "-U", "postgres",
                   "--auth-local=trust", "--auth-host=scram-sha-256", stdout=subprocess.DEVNULL)
            run_pg("pg_ctl", "-D", data, "-o", f"-h 127.0.0.1 -k {work} -p 5432",
                   "-w", "-l", f"{work}/pg.log", "start", stdout=subprocess.DEVNULL)
            pg_started = True
            run_pg("createdb", "-h", work, "-U", "postgres", "skincare_test")
            cfg = Config("/app/alembic.ini")
            cfg.set_main_option("sqlalchemy.url", f"postgresql://postgres@/skincare_test?host={work}")
            command.upgrade(cfg, "head")
            app_password = secrets.token_hex(32)
            run_pg("psql", "-h", work, "-U", "postgres", "-d", "skincare_test", "-v", "ON_ERROR_STOP=1",
                   input=f"ALTER ROLE skincare_app PASSWORD '{app_password}';\n",
                   text=True, stdout=subprocess.DEVNULL)
            workers["DATABASE_URL"] = f"postgresql://skincare_app:{app_password}@127.0.0.1:5432/skincare_test"
            cleanup_env = {**workers}
            if erasure_fixture:
                eraser_password = secrets.token_hex(32)
                run_pg("psql", "-h", work, "-U", "postgres", "-d", "skincare_test", "-v", "ON_ERROR_STOP=1",
                       input=("CREATE ROLE photo_fixture_eraser LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS "
                              f"PASSWORD '{eraser_password}' IN ROLE skincare_photo_eraser;\n"),
                       text=True, stdout=subprocess.DEVNULL)
                # Verify the restricted login works before the API can
                # ever accept a receipt. No owner DSN enters the worker.
                run_pg("psql", "-h", "127.0.0.1", "-p", "5432", "-U", "photo_fixture_eraser",
                       "-d", "skincare_test", "-c", "SELECT count(*) FROM public.ready_photo_erasures()",
                       env_password=eraser_password, stdout=subprocess.DEVNULL)
                cleanup_env["PHOTO_ERASURE_DATABASE_URL"] = (
                    f"postgresql://photo_fixture_eraser:{eraser_password}@127.0.0.1:5432/skincare_test"
                )
            stack.append(subprocess.Popen([
                "redis-server", "--bind", "127.0.0.1", "--protected-mode", "yes",
                "--port", "6379", "--save", "", "--appendonly", "no", "--dir", work,
            ], env={name: workers[name] for name in ("PATH", "HOME") if name in workers}))
            api_env = {
                **workers,
                "PRIVATE_PHOTO_BETA": "true",
                "PRIVATE_PHOTO_GATEWAY_TOKEN": gateway_token,
                "ASYNC_IMAGE_STORAGE_ENABLED": "true",
                "ACCOUNT_ONLY_BETA": "false",
                "REVENUECAT_BILLING_ENABLED": "false",
                "ENABLE_DOCS": "false",
                "EMAIL_PROVIDER": "none",
                "REDIS_URL": "redis://127.0.0.1:6379/0",
                "JWT_SECRET": secrets.token_hex(32),
                "PASSWORD_RESET_EMAIL_DELIVERY_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
            }
            if erasure_fixture:
                api_env.update(
                    PRIVATE_PHOTO_ERASURE_INTAKE_ENABLED="true",
                    PRIVATE_PHOTO_ERASURE_FIXTURE_EMAIL=fixture_email,
                )
            stack.append(subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "::", "--port", "8000"],
                env=api_env,
            ))
            stack.append(subprocess.Popen(
                [sys.executable, "-m", "app.workers.analysis_worker"], env=workers,
            ))
            next_cleanup = time.monotonic()
            ready = False
            cleanup = None
            with httpx.Client(trust_env=False, timeout=2) as http:
                while not stopping and time.monotonic() < deadline:
                    if any(proc.poll() is not None for proc in stack[:3]):
                        raise RuntimeError("A private photo beta service exited unexpectedly")
                    if not ready:
                        try:
                            ready = http.get("http://[::1]:8000/health/ready").is_success
                        except httpx.HTTPError:
                            pass
                        if ready:
                            print("PRIVATE_PHOTO_BETA_READY", flush=True)
                    if cleanup and cleanup.poll() not in (None, 0):
                        raise RuntimeError("Private photo cleanup exited unsuccessfully")
                    if (cleanup is None or cleanup.poll() == 0) and time.monotonic() >= next_cleanup:
                        if erasure_fixture:
                            # No API hook, shared DB or arbitrary user: only
                            # this fresh loopback cluster's named synthetic
                            # fixture can age, and only after two completed
                            # scans with no remaining tracked R2 objects.
                            run_pg(
                                "psql", "-h", work, "-U", "postgres", "-d", "skincare_test",
                                "-v", "ON_ERROR_STOP=1", "-v", f"fixture_email={fixture_email}",
                                input=ERASURE_FIXTURE_CLOCK_SQL,
                                text=True, stdout=subprocess.DEVNULL,
                            )
                        cleanup = subprocess.Popen(
                            [sys.executable, "-m", "app.workers.image_cleanup"], env=cleanup_env,
                        )
                        stack[3:] = [cleanup]
                        next_cleanup = time.monotonic() + 60
                    time.sleep(0.5)
        finally:
            for proc in reversed(stack):
                stop_process(proc)
            if pg_started:
                subprocess.run([str(pg / "pg_ctl"), "-D", data, "-m", "fast", "-w", "stop"],
                               env=workers, timeout=25, stdout=subprocess.DEVNULL, check=True)


if __name__ == "__main__":
    main()
