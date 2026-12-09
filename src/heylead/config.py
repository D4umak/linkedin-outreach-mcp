"""HeyLead config management — ~/.heylead/config.json."""

from __future__ import annotations

import copy
import json
import logging
import os
import sys
import tempfile
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
from typing import Any, Optional

from . import constants

logger = logging.getLogger(__name__)


def _account_home() -> Path | None:
    """The account's home from the password database, whatever HOME says."""
    try:
        import pwd

        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError):  # no pwd module (Windows) or no entry
        return None


def refuse_real_home_in_tests(path: Path) -> Path:
    """Return ``path``, or raise if a test run reaches into the account's real home.

    tests/conftest.py redirects the home for every test it collects, but a test
    file run from anywhere else runs without it: on 27 Sep 2026 a copied test's
    fixture overwrote Denys's real backend URL and token (api #1568). A test
    process is one that imported pytest, the check logging_setup makes too.
    """
    if "pytest" not in sys.modules:
        return path
    account = _account_home()
    if account is None:
        return path
    real, target = os.path.realpath(account), os.path.realpath(path)
    if target == real or target.startswith(real + os.sep):
        raise RuntimeError(
            f"a test run reached the real HeyLead home ({path}); run tests from "
            f"tests/ so conftest redirects it, or point HOME at a temp folder"
        )
    return path


def _heylead_home() -> Path:
    """Return the HeyLead home directory (~/.heylead)."""
    return refuse_real_home_in_tests(Path.home() / constants.HEYLEAD_DIR_NAME)


def ensure_dirs() -> Path:
    """Create all required directories and return the home path."""
    home = _heylead_home()
    (home / constants.DB_DIR).mkdir(parents=True, exist_ok=True)
    (home / constants.AUTH_DIR).mkdir(parents=True, exist_ok=True)
    (home / constants.LOG_DIR).mkdir(parents=True, exist_ok=True)
    (home / constants.BACKUP_DIR).mkdir(parents=True, exist_ok=True)
    return home


def config_path() -> Path:
    return _heylead_home() / constants.CONFIG_FILE


def db_path() -> Path:
    return _heylead_home() / constants.DB_DIR / constants.DB_FILE


def cookie_path() -> Path:
    """Legacy — kept for cleanup of old installs."""
    return _heylead_home() / constants.AUTH_DIR / constants.COOKIE_FILE


def log_path() -> Path:
    return _heylead_home() / constants.LOG_DIR / constants.LOG_FILE


def json_log_path() -> Path:
    return _heylead_home() / constants.LOG_DIR / constants.LOG_FILE_JSON


# ──────────────────────────────────────────────
# Config read / write
# ──────────────────────────────────────────────

_DEFAULT_CONFIG: dict[str, Any] = {
    "llm_priority": constants.DEFAULT_LLM_PRIORITY,
    # No secret lives here (api #2061): provider keys, the Unipile key and
    # the backend JWT are in heylead.secret_store. See _SECRET_KEYS_IN_FILE.
    "timezone": "",
    "working_hours": {
        "start": constants.DEFAULT_START_HOUR,
        "end": constants.DEFAULT_END_HOUR,
        "days": constants.DEFAULT_ACTIVE_DAYS,
    },
    "unipile_api_url": "",
    "tier": constants.TIER_FREE,
    # Tool-call telemetry (api #1204): "on" unless the user ran
    # `heylead config telemetry off`. See telemetry_enabled().
    "telemetry": "on",
    "scheduler_enabled": False,
    "scheduler_always_on": False,
    # Hosted default is cloud. Unset reads as cloud in backend mode so every
    # existing install moves over without a migration write. Direct mode
    # ignores this and always sends from this machine.
    "sending_host": "",
    # Empty means "use the current tiered defaults from constants". Writing a
    # concrete model id here is what left installs pinned to gemini-2.0-flash
    # long after it was retired — only set these to override deliberately.
    "gemini_model": "",
    "claude_model": "",
    "openai_model": "",
    # Hosted status replies attach a PNG snapshot of the matching dashboard
    # page; the link is always shown, this only controls the image.
    "dashboard_snapshots": True,
}


def read_raw_config() -> dict[str, Any]:
    """The config file's JSON as it is on disk, or {} (no migration, no writes)."""
    path = config_path()
    try:
        with open(path, "r") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_raw(cfg: dict[str, Any], *, select_workspace: str | None = None) -> None:
    """Atomically save config while retaining the latest workspace selection."""
    ensure_dirs()
    path = config_path()
    lock_fd = os.open(path.with_suffix(".lock"), os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(lock_fd, "r+b") as lock:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)

        current = read_raw_config()
        if select_workspace is None:
            # Ordinary saves can carry a snapshot loaded before a separate
            # process switched workspaces. Only the selection path may change it.
            cfg = dict(cfg)
            if "active_org_id" in current:
                cfg["active_org_id"] = current["active_org_id"]
            if "active_org_revision" in current:
                cfg["active_org_revision"] = current["active_org_revision"]
        else:
            from uuid import uuid4

            if select_workspace == str(current.get("active_org_id") or "").strip():
                return
            cfg = current or _default_config()
            cfg["active_org_id"] = select_workspace
            cfg["active_org_revision"] = uuid4().hex

        tmp_fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".config-", suffix=".json")
        try:
            with os.fdopen(tmp_fd, "w") as f:
                json.dump(cfg, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise


def record_secret_backend(name: str) -> None:
    """Record which secret backend this install uses, once (api #2061)."""
    if not config_path().exists():
        _write_raw({**_default_config(), "secret_backend": name})
        return
    raw = read_raw_config()
    if raw.get("secret_backend"):
        return
    raw["secret_backend"] = name
    _write_raw(raw)


def load_config() -> dict[str, Any]:
    """Load config from disk, creating default if missing.

    Secrets found in the file are moved to the secret store (api #2061). That
    migration runs outside the parse error handling: a store failure must
    never make a readable file look corrupt, and it never raises here.
    """
    ensure_dirs()
    path = config_path()
    if not path.exists():
        save_config(_DEFAULT_CONFIG)
        return _default_config()
    try:
        with open(path, "r") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise json.JSONDecodeError("not an object", "", 0)
    except (json.JSONDecodeError, IOError) as e:
        # The unreadable bytes may be the only copy of the backend JWT and the
        # stored keys; the next save_config() would overwrite them with the
        # defaults returned here, so move them aside first.
        try:
            path.replace(path.with_suffix(".json.corrupt"))
        except OSError as move_err:
            logger.error(f"Could not preserve corrupt config: {move_err}")
        logger.error(
            f"Config file corrupt, using defaults (previous file kept as "
            f"config.json.corrupt): {e}"
        )
        return _default_config()

    merged = {**_DEFAULT_CONFIG, **data}
    for key in ("working_hours",):
        if key in _DEFAULT_CONFIG:
            merged[key] = {**_DEFAULT_CONFIG[key], **data.get(key, {})}
    # Migrate: the legacy defaults were weekdays 09:00–17:00.
    # Only that exact legacy pair is rewritten. A user-set window
    # (8–20, 9–18, …) must survive load_config().
    _LEGACY_START, _LEGACY_END = 9, 17
    wh = merged.get("working_hours", {})
    needs_save = False
    if wh.get("days") == [0, 1, 2, 3, 4]:
        wh["days"] = constants.DEFAULT_ACTIVE_DAYS
        needs_save = True
    if wh.get("start") == _LEGACY_START and wh.get("end") == _LEGACY_END:
        wh["start"] = constants.DEFAULT_START_HOUR
        wh["end"] = constants.DEFAULT_END_HOUR
        needs_save = True
    if needs_save:
        merged["working_hours"] = wh
        logger.info("Config migrated: legacy 09:00-17:00 working_hours replaced with the current default")

    if needs_save or _has_secret_fields(data):
        try:
            save_config(merged)  # moves confirmed secrets out of the file
        except OSError as e:
            logger.warning("config migration not written (%s); will retry", type(e).__name__)
    for field in _secret_top_level():
        merged.pop(field, None)
    merged.pop("api_keys", None)
    return merged


def _default_config() -> dict[str, Any]:
    """A copy no caller can use to mutate the module-level defaults."""
    return copy.deepcopy(_DEFAULT_CONFIG)


def save_config(cfg: dict[str, Any]) -> None:
    """Persist config to disk, never with a secret the store holds.

    Any secret ``cfg`` carries is written to the secret store and removed
    from the file only once it reads back equal; a secret the store refused
    stays in the file (and a warning names it), as does a legacy in-file
    secret ``cfg`` no longer carries but the store does not hold yet. So a
    broken keyring loses nothing and never stops a caller.
    """
    ensure_dirs()
    _write_raw(_strip_secrets(cfg))


# ──────────────────────────────────────────────
# Secrets: never in the config file (api #2061)
# ──────────────────────────────────────────────


def _secret_top_level() -> tuple[str, ...]:
    from . import secret_store

    return secret_store.TOP_LEVEL_SECRET_FIELDS


def _secret_items(cfg: dict[str, Any]) -> list[tuple[str, str]]:
    """(store name, value) for every non-empty secret carried by ``cfg``."""
    from . import secret_store

    items: list[tuple[str, str]] = []
    keys = cfg.get("api_keys")
    if isinstance(keys, dict):
        for provider, value in keys.items():
            name = f"api_key.{provider}"
            if value and isinstance(value, str) and name in secret_store.SECRET_FIELDS:
                items.append((name, value))
    for field in secret_store.TOP_LEVEL_SECRET_FIELDS:
        value = cfg.get(field)
        if value and isinstance(value, str):
            items.append((field, value))
    return items


def _store_confirmed(name: str, value: str) -> bool:
    """Store ``value`` and read it back. False (with a named warning) on any failure."""
    from . import secret_store

    try:
        if secret_store.get_secret(name) != value:
            secret_store.set_secret(name, value)
        if secret_store.get_secret(name) == value:
            return True
        reason = "it did not read back"
    except Exception as e:  # noqa: BLE001 - a store failure must not stop a save
        reason = type(e).__name__
    logger.warning(
        "secret %s kept in the config file for now: the %s store failed (%s)",
        name, secret_store.backend_name(), reason,
    )
    return False


def _put_in_file(out: dict[str, Any], name: str, value: str) -> None:
    if name.startswith("api_key."):
        out.setdefault("api_keys", {})[name.split(".", 1)[1]] = value
    else:
        out[name] = value


def _strip_secrets(cfg: dict[str, Any]) -> dict[str, Any]:
    """What the config file may hold: ``cfg`` without any secret the store
    confirmed. Unconfirmed ones (from ``cfg`` or already in the file) stay."""
    from . import secret_store

    carried = dict(_secret_items(cfg))
    for name, value in _secret_items(read_raw_config()):
        carried.setdefault(name, value)
    out = {k: v for k, v in cfg.items() if k not in secret_store.TOP_LEVEL_SECRET_FIELDS}
    out.pop("api_keys", None)
    moved = []
    for name, value in carried.items():
        if _store_confirmed(name, value):
            moved.append(name)
        else:
            _put_in_file(out, name, value)
    recorded = read_raw_config().get("secret_backend")
    if recorded and not out.get("secret_backend"):
        out["secret_backend"] = recorded
    if moved:
        logger.info(
            "moved %d secrets to %s: %s",
            len(moved), secret_store.backend_name(), ", ".join(moved),
        )
    return out


def _has_secret_fields(data: dict[str, Any]) -> bool:
    from . import secret_store

    return "api_keys" in data or any(f in data for f in secret_store.TOP_LEVEL_SECRET_FIELDS)


def _secret(name: str) -> str:
    """The store's value, else a legacy value still in the file, else ""."""
    from . import secret_store

    value = secret_store.get_secret(name)
    if value:
        return value
    return dict(_secret_items(read_raw_config())).get(name, "")


def migrate_secrets() -> list[str]:
    """Run the config file -> secret store migration now; return the names moved."""
    ensure_dirs()
    before = [n for n, _ in _secret_items(read_raw_config())]
    load_config()
    after = {n for n, _ in _secret_items(read_raw_config())}
    return [n for n in before if n not in after]


def get_api_key(provider: str) -> str:
    """Return API key for a given LLM provider, or empty string."""
    from . import secret_store

    name = f"api_key.{provider}"
    if name not in secret_store.SECRET_FIELDS:
        return ""
    return _secret(name)


def set_api_key(provider: str, key: str) -> None:
    """Store an API key (empty deletes it)."""
    from . import secret_store

    name = f"api_key.{provider}"
    if name not in secret_store.SECRET_FIELDS:
        raise ValueError(f"unknown API key provider: {provider!r}")
    secret_store.set_secret(name, key)


def get_api_keys() -> dict[str, str]:
    """Every provider's key ("" when unset), keyed by provider name."""
    from . import secret_store

    return {p: _secret(f"api_key.{p}") for p in secret_store.API_KEY_PROVIDERS}


def get_tier() -> str:
    """Return current tier ('free' or 'pro')."""
    cfg = load_config()
    return cfg.get("tier", constants.TIER_FREE)


def apply_free_monthly_caps() -> bool:
    """True when local product free-tier monthly quotas apply.

    Hosted accounts are billed by the host — leftover ``tier: free`` must
    not cap them. Self-hosted Pro is uncapped. Self-hosted free stays at
    the production monthly row (invites, messages, engagements).
    """
    return is_self_hosted() and get_tier() != constants.TIER_PRO


def _system_timezone() -> str:
    """The machine's IANA zone name, or "" when it cannot be determined.

    macOS and most Linux installs symlink /etc/localtime into a zoneinfo
    tree; Debian-style installs also write /etc/timezone. TZ in the
    environment wins when it names a real zone.
    """
    import os

    candidates: list[str] = []
    env_tz = os.environ.get("TZ", "").strip()
    if env_tz and not env_tz.startswith(":"):
        candidates.append(env_tz)
    try:
        link = os.readlink("/etc/localtime")
        if "zoneinfo/" in link:
            candidates.append(link.split("zoneinfo/", 1)[1])
    except OSError:
        pass
    try:
        with open("/etc/timezone") as fh:
            candidates.append(fh.read().strip())
    except OSError:
        pass
    for name in candidates:
        if not name or name in ("UTC", "Etc/UTC", "localtime"):
            continue
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo(name)
            return name
        except Exception:
            continue
    return ""


def get_timezone() -> str:
    """The timezone every local-time decision should use.

    Configured value first, then the machine's own zone, then UTC. The
    empty default used to reach the scheduler as "UTC" without anyone
    choosing that, which put a "morning" window an hour or more off.
    """
    cfg = load_config()
    configured = (cfg.get("timezone") or "").strip()
    if configured:
        return configured
    return _system_timezone() or "UTC"


def set_timezone(tz: str) -> None:
    cfg = load_config()
    cfg["timezone"] = tz
    save_config(cfg)


# ──────────────────────────────────────────────
# Unipile config helpers
# ──────────────────────────────────────────────

def get_unipile_config() -> tuple[str, str]:
    """Return (api_url, api_key) from config."""
    cfg = load_config()
    return cfg.get("unipile_api_url", ""), _secret("unipile_api_key")


def set_unipile_config(api_url: str, api_key: str) -> None:
    """Store Unipile credentials."""
    from . import secret_store

    cfg = load_config()
    cfg["unipile_api_url"] = api_url.strip()
    save_config(cfg)
    secret_store.set_secret("unipile_api_key", api_key)


# ──────────────────────────────────────────────
# Backend proxy config helpers
# ──────────────────────────────────────────────

def get_backend_config() -> tuple[str, str]:
    """Return (backend_url, jwt_token) from config.

    Defaults to the production backend URL if none is configured.
    Users only need to provide a JWT — the URL is automatic.
    """
    cfg = load_config()
    url = cfg.get("backend_url", "") or constants.DEFAULT_BACKEND_URL
    problem = backend_url_problem(url)
    if problem:
        # Enforced where the JWT is read, not only in the setters: a URL
        # written into the file by hand must not receive the token.
        logger.error("backend_url refused, using %s: %s", constants.DEFAULT_BACKEND_URL, problem)
        url = constants.DEFAULT_BACKEND_URL
    return url, _secret("backend_jwt")


_LOCAL_BACKEND_HOSTS = ("localhost", "127.0.0.1")


def backend_url_problem(url: str) -> str | None:
    """Why ``url`` may not receive the backend JWT, or None when it may.

    https on heylead.dev or a subdomain of it, or localhost/127.0.0.1 for
    development. HEYLEAD_ALLOW_CUSTOM_BACKEND=1 allows any URL.
    """
    if str(os.environ.get("HEYLEAD_ALLOW_CUSTOM_BACKEND") or "").strip() == "1":
        return None
    from urllib.parse import urlparse

    parsed = urlparse(str(url or "").strip())
    host = (parsed.hostname or "").lower()
    if host in _LOCAL_BACKEND_HOSTS and parsed.scheme in ("http", "https"):
        return None
    if parsed.scheme != "https":
        return "the backend URL must use https"
    if host == "heylead.dev" or host.endswith(".heylead.dev"):
        return None
    return (
        f"{host or 'that host'} is not a HeyLead backend; the token is only sent to "
        "heylead.dev (set HEYLEAD_ALLOW_CUSTOM_BACKEND=1 to allow your own)"
    )


def set_backend_config(backend_url: str, jwt_token: str) -> None:
    """Store backend proxy credentials."""
    cfg = load_config()
    cfg["backend_url"] = backend_url.strip()
    save_config(cfg)
    set_backend_jwt(jwt_token)


def set_backend_jwt(jwt_token: str) -> None:
    """Store the backend JWT in the secret store (empty deletes it)."""
    from . import secret_store

    secret_store.set_secret("backend_jwt", jwt_token)


_bound_active_org: ContextVar[tuple[str, tuple[str, str]] | None] = ContextVar("bound_active_org", default=None)


def scoped_active_org(function):
    """Keep an invocation's workspace binding local to its own task."""
    @wraps(function)
    async def run(*args, **kwargs):
        token = _bound_active_org.set(_bound_active_org.get())
        try:
            return await function(*args, **kwargs)
        finally:
            _bound_active_org.reset(token)

    return run


def bind_active_org(org_id: str, *, selection: tuple[str, str] | None = None) -> None:
    """Bind reads and headers to this invocation's authorized workspace."""
    _bound_active_org.set((org_id, selection if selection is not None else get_active_org_selection()))


def get_current_bound_active_org() -> str:
    """Workspace for a paid decision only while the captured selection is current."""
    scope = _bound_active_org.get()
    if scope is None or scope[1] != get_active_org_selection():
        return ""
    return scope[0]


def active_org_is_bound() -> bool:
    return _bound_active_org.get() is not None


def bound_active_org_changed() -> bool:
    scope = _bound_active_org.get()
    return scope is not None and scope[1] != get_active_org_selection()


def get_active_org_selection() -> tuple[str, str]:
    """Return the selected hosted organization and its selection revision."""
    cfg = read_raw_config()
    return str(cfg.get("active_org_id") or "").strip(), str(cfg.get("active_org_revision") or "")


def get_active_org_id() -> str:
    """Return the selected hosted organization id, or empty."""
    scope = _bound_active_org.get()
    return scope[0] if scope is not None else get_active_org_selection()[0]


def set_active_org_id(org_id: str) -> None:
    _write_raw({}, select_workspace=org_id.strip())


_TELEMETRY_OFF = frozenset({"off", "false", "0", "no"})


def telemetry_enabled() -> bool:
    """Whether tool-call telemetry (names, outcome, latency) may be sent.

    Off when the config says "off" (``heylead config telemetry off``) or
    ``DO_NOT_TRACK`` is set. A boolean ``false`` is the pre-#1204 default
    that every saved config carried and nothing ever read or set, so it is
    not a choice anybody made and reads as the default, on.
    """
    if str(os.environ.get("DO_NOT_TRACK") or "").strip() not in ("", "0"):
        return False
    value = load_config().get("telemetry", "on")
    if isinstance(value, bool):
        return True
    return str(value).strip().lower() not in _TELEMETRY_OFF


def set_telemetry(enabled: bool) -> None:
    """Record the user's telemetry choice as "on" or "off"."""
    cfg = load_config()
    cfg["telemetry"] = "on" if enabled else "off"
    save_config(cfg)


def is_backend_mode() -> bool:
    """Check if the MCP server should use the backend proxy.

    This answers "can this machine reach the backend right now", not "is
    this install self-hosted": a hosted install whose sign-in lapsed has no
    token either. Ask ``is_self_hosted()`` for that (heylead-api#5541).
    """
    url, jwt = get_backend_config()
    return bool(url and jwt)


def backend_jwt_expired(token: str, *, now: float | None = None) -> bool:
    """True when the token's own ``exp`` claim is in the past.

    Read without checking the signature: the backend checks it. This only
    asks whether the sign-in on this machine has lapsed. A token with no
    readable ``exp`` is not called expired; the backend's 401 says the rest.
    """
    import base64
    import time

    parts = str(token or "").split(".")
    if len(parts) != 3:
        return False
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except (ValueError, TypeError):
        return False
    exp = claims.get("exp") if isinstance(claims, dict) else None
    if isinstance(exp, bool) or not isinstance(exp, (int, float)):
        return False
    return exp <= (time.time() if now is None else now)


def is_self_hosted() -> bool:
    """Always False since heylead-api#2320: HeyLead runs only in the cloud.

    Until that outcome an install with no sign-in and its own Unipile URL and
    key was self-hosted: it built SchedulerEngine and wrote to LinkedIn from
    this machine, outside every guard the cloud has. The engine
    (``cloud_sync.local_scheduler_engine_enabled``), the laptop-send and
    laptop-write refusals, the leftover-job stand-down and the sending host
    all read this one function, so False here hands every one of them to the
    cloud on every install. A missing sign-in token was never self-hosted
    (heylead-api#5541). The function stays until the code behind it is
    deleted (heylead-api#5712); ``tests/test_self_hosting_is_removed_2320.py``
    fails if its body becomes anything but ``return False``.
    """
    return False


def self_hosted_leftover() -> bool:
    """True on a machine that was self-hosted: no sign-in token and a stored Unipile URL or key.

    It only chooses words: the removal sentence
    (``constants.SELF_HOSTING_REMOVED``) beside the not-signed-in one. It
    never decides whether anything runs.
    """
    if is_backend_mode():
        return False
    api_url, api_key = get_unipile_config()
    return bool(api_url or api_key)


def sign_in_lapsed() -> str:
    """Why a hosted install's sign-in lapsed, or "" when it has not.

    "" for a live token. A machine that was self-hosted has no token, so it
    reads as lapsed too (heylead-api#2320).
    """
    if is_self_hosted():
        return ""
    _url, jwt = get_backend_config()
    if not jwt:
        # "could be read", not "is stored": a keychain that times out with no
        # file copy also reads as no token (secret_store.get_secret, #4261).
        if is_backend_mode():
            return ""
        return "no sign-in token could be read"
    # Before expiry: a signed-out token may also have expired, and only the
    # sign-out says why refreshing will not help (guard 8, heylead-api#8592).
    from .device_sign_in import SIGNED_OUT_REASON, token_signed_out
    if token_signed_out(jwt):
        return SIGNED_OUT_REASON
    if backend_jwt_expired(jwt):
        return "the sign-in token expired"
    return ""


def dashboard_snapshots_enabled() -> bool:
    """Whether hosted status replies may attach a dashboard snapshot card."""
    from .flags import flag_enabled

    return flag_enabled(load_config(), "dashboard_snapshots", default=True)


def has_local_llm_key() -> bool:
    """Check if the user has any local LLM API key configured."""
    return any(v for v in get_api_keys().values() if v)


# ──────────────────────────────────────────────
# ICP / Ingestion config helpers
# ──────────────────────────────────────────────

def embeddings_path() -> Path:
    """Return the embeddings cache directory (~/.heylead/embeddings/)."""
    return _heylead_home() / constants.EMBEDDINGS_DIR


def get_firecrawl_api_key() -> str:
    """Return the Firecrawl API key from config, or empty string."""
    return _secret("firecrawl_api_key")


def get_serper_api_key() -> str:
    """Return the SERPER API key from config, or empty string."""
    return get_api_key("serper")


# ──────────────────────────────────────────────
# Scheduler config helpers
# ──────────────────────────────────────────────

SCHEDULER_MODES = ("off", "observe", "full")


def get_scheduler_mode() -> str:
    """How much of the scheduler is allowed to run.

    off      nothing on LinkedIn, reads included (D4umak/heylead-api#3545);
             local reporting only
    observe  reads inbound messages, collects and classifies signals, and
             checks replies. Never sends, invites, engages, or enrols anyone.
    full     everything

    A single on/off switch forced an all-or-nothing choice: stopping unreviewed
    sends also blinded the product to its own signals for days. observe is the
    setting that was missing.

    An unrecognised value resolves to "off" rather than being trusted.
    """
    cfg = load_config()
    mode = str(cfg.get("scheduler_mode") or "").strip().lower()
    if mode in SCHEDULER_MODES:
        return mode
    if mode:
        logger.warning("Unrecognised scheduler_mode %r — treating as off", mode)
        return "off"
    # Back-compat for configs written before modes existed.
    return "full" if cfg.get("scheduler_enabled", False) else "off"


def is_scheduler_enabled() -> bool:
    """Whether the scheduler may take outward action (i.e. mode is 'full').

    Deliberately stays False in observe mode, so every existing outbound gate
    that reads this keeps holding without needing to know modes exist.
    """
    return get_scheduler_mode() == "full"


def set_scheduler_mode(
    mode: str,
    *,
    caller: str = "unknown",
    reason: str = "",
) -> str:
    """Set how much of the scheduler may run, with attribution.

    Writes both keys every time, so the two can never disagree:

    * ``scheduler_mode`` — the authority for this build.
    * ``scheduler_enabled`` — the legacy boolean. It is what a pre-modes build
      reads, and what ``get_scheduler_mode()`` falls back to when
      ``scheduler_mode`` is absent. It is therefore False for BOTH "off" and
      "observe": observe never sends, so the only safe thing an older reader
      can conclude from it is "do not send".

    Args:
        mode: One of ``SCHEDULER_MODES``.
        caller: Who triggered this change (e.g., "mcp_tool", "campaign_launch",
                "always_on_guard", "config_edit").
        reason: Human-readable reason for the change.

    Returns:
        The mode that was in effect before this call.

    Raises:
        ValueError: If ``mode`` is not one of ``SCHEDULER_MODES``. An
            unrecognised mode is a caller bug; silently resolving it to "off"
            here would hide it.
    """
    import time as _time

    mode = str(mode).strip().lower()
    if mode not in SCHEDULER_MODES:
        raise ValueError(
            f"Unknown scheduler mode {mode!r} — expected one of {SCHEDULER_MODES}"
        )

    was_mode = get_scheduler_mode()
    cfg = load_config()
    cfg["scheduler_mode"] = mode
    cfg["scheduler_enabled"] = mode == "full"
    cfg["_last_scheduler_toggle"] = {
        "from": was_mode == "full",
        "to": mode == "full",
        "from_mode": was_mode,
        "to_mode": mode,
        "caller": caller,
        "reason": reason,
        "timestamp": int(_time.time()),
    }
    save_config(cfg)
    return was_mode


SENDING_HOSTS = ("cloud", "local")


def get_sending_host() -> str:
    """Which machine is allowed to send campaign outbound.

    cloud  every hosted account. The cloud plans, sends, spawns and alerts;
           this machine syncs. A stored ``sending_host`` has no say: until
           5 Oct 2026 a stored ``local`` started SchedulerEngine here, and a
           new user's laptop then sent 7 invitations and 4 DMs overnight
           through the api's proxy, spawned 7 "[Auto]" drafts and emailed
           him stall alerts at 01:45 his time (heylead-api#2120).
    local  self-hosted installs: no sign-in and their own Unipile key
           (``is_self_hosted``). A hosted install whose sign-in lapsed is
           still ``cloud``: it has no Unipile key to send with
           (heylead-api#5541).
    """
    if is_self_hosted():
        return "local"
    return "cloud"


def set_sending_host(
    host: str,
    *,
    caller: str = "unknown",
    reason: str = "",
) -> str:
    """Record where campaign outbound should run.

    Raises:
        ValueError: If ``host`` is not one of ``SENDING_HOSTS``.
    """
    host = str(host).strip().lower()
    if host not in SENDING_HOSTS:
        raise ValueError(
            f"Unknown sending_host {host!r} — expected one of {SENDING_HOSTS}"
        )
    if host == "local" and is_backend_mode():
        raise ValueError(
            "A hosted account sends from the cloud; this machine cannot be "
            "its sender (heylead-api#2120)."
        )
    was = get_sending_host()
    cfg = load_config()
    cfg["sending_host"] = host
    save_config(cfg)
    logger.info(
        "sending_host %s -> %s (caller=%s reason=%s)",
        was, host, caller, reason or "-",
    )
    return was


def is_scheduler_always_on() -> bool:
    """Check if scheduler always-on mode is active."""
    return load_config().get("scheduler_always_on", False)


def set_scheduler_always_on(enabled: bool) -> None:
    """Enable or disable scheduler always-on mode."""
    cfg = load_config()
    cfg["scheduler_always_on"] = enabled
    save_config(cfg)


def backups_dir() -> Path:
    """Return the backups directory (~/.heylead/backups/)."""
    return _heylead_home() / constants.BACKUP_DIR
