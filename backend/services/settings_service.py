# ============== [SETTINGS SERVICE] ==============
# The app_state-driven settings registry (FR-12): every mutable value of config lives
# under settings.* with a default, a validation range and a restart-required mapping.
# Groups: Generation / Chunking / Retrieval / Evidence / Model (R3.Q5). Retrieval and
# Evidence stay as COMPATIBILITY keys only - their features were removed in R7 (PRD open
# issue G3): evidence.enabled only ever accepts false (ERD: always false), retrieval.top_k
# stays editable 1-20.
#
# C16 fixes (F01):
# - ONE source of truth for the model (B1): model.name reads/writes selection.json
#   through models_service.apply_model; the app_state row is only a mirror.
# - ONE LFM3 validator (B2): the strict clients.validate_lfm3_tag regex everywhere.
# - ollama_host is structurally validated and normalized (B3); a host that is not
#   loopback/private is accepted (PRD: overridable) but warns "data would leave this
#   machine".
# - Cross-field rule (B4): generation.per_section_default can never exceed
#   generation.max_per_section, in both directions.
# - No-op writes (B6): a PUT/reset that does not change the effective value reports NO
#   restart_required and starts NO reload.
# - Corrupt stored values (B7): they fall back to the default, log a warning and flag
#   the field invalid_stored_value - GET /api/settings never 500s.
# - reset deletes in ONE transaction (B8) via app_state_delete_many; every write is
#   atomic per key.
# - Error messages never echo a hostile submitted key back.

import re

from core.logging import get_logger
from database.queries.app_state import (
    app_state_delete,
    app_state_delete_many,
    app_state_get,
    app_state_set,
)
from core.errors import ConflictError, ValidationError
from shared.constants import (
    DEFAULT_MODEL,
    DEFAULT_NUM_CTX,
    DEFAULT_PER_SECTION,
    MAX_PER_SECTION,
    MAX_SECTIONS,
    SETTINGS_PREFIX,
)

logger = get_logger("settings")

RESTART_REQUIRED_GROUPS = ("chunking", "model")
UNREACHABLE_MACHINE_WARNING = "data would leave this machine"

# field_id, group, default, minimum, maximum, kind, restart_required
_FIELDS: tuple[dict, ...] = (
    {"key": "generation.max_sections", "group": "generation", "default": MAX_SECTIONS,
     "min": 1, "max": MAX_SECTIONS, "kind": "int", "restart": False},
    {"key": "generation.max_per_section", "group": "generation", "default": MAX_PER_SECTION,
     "min": 1, "max": MAX_PER_SECTION, "kind": "int", "restart": False},
    {"key": "generation.per_section_default", "group": "generation", "default": DEFAULT_PER_SECTION,
     "min": 1, "max": MAX_PER_SECTION, "kind": "int", "restart": False},
    {"key": "generation.temperature", "group": "generation", "default": 0.3,
     "min": 0.0, "max": 2.0, "kind": "float", "restart": False},
    {"key": "generation.retry_count", "group": "generation", "default": 1,
     "min": 0, "max": 5, "kind": "int", "restart": False},
    {"key": "generation.max_tokens", "group": "generation", "default": 2048,
     "min": 128, "max": 2048, "kind": "int", "restart": False},
    {"key": "chunking.chunk_size", "group": "chunking", "default": 1200,
     "min": 400, "max": 4000, "kind": "int", "restart": True},
    {"key": "chunking.chunk_overlap", "group": "chunking", "default": 150,
     "min": 0, "max": 800, "kind": "int", "restart": True},
    {"key": "chunking.min_chunk_chars", "group": "chunking", "default": 200,
     "min": 50, "max": 1000, "kind": "int", "restart": True},
    {"key": "retrieval.top_k", "group": "retrieval", "default": 5,
     "min": 1, "max": 20, "kind": "int", "restart": False},
    {"key": "evidence.enabled", "group": "evidence", "default": False,
     "min": False, "max": False, "kind": "bool", "restart": False},
    {"key": "model.name", "group": "model", "default": DEFAULT_MODEL,
     "min": None, "max": None, "kind": "lfm3", "restart": True},
    {"key": "model.num_ctx", "group": "model", "default": DEFAULT_NUM_CTX,
     "min": 1024, "max": 16384, "kind": "int", "restart": True},
    {"key": "model.ollama_host", "group": "model", "default": None,   # resolved per call (C23)
     "min": None, "max": None, "kind": "host", "restart": True},
)

_GROUP_ORDER = ("generation", "chunking", "retrieval", "evidence", "model")
_FIELDS_BY_KEY = {f["key"]: f for f in _FIELDS}

# UI preferences persist in app_state through the same endpoint (FR-21/FR-22):
# ui.theme (dark|light), ui.language (en|ar). They belong to NO settings group.
UI_KEYS = {
    "ui.theme": ("dark", "light"),
    "ui.language": ("en", "ar"),
}


def defaults() -> dict[str, object]:
    return {f["key"]: _field_default(f) for f in _FIELDS}


def _field_default(field: dict):
    """C23 (2a): the model.ollama_host default is DYNAMIC - OLLAMA_HOST env wins over
    the constant, read at call time (FR-05), so the UI shows 'Default: <the value the
    app will actually use>' and a reset restores exactly that value. Every other field
    keeps its static registry default."""
    if field["key"] == "model.ollama_host":
        from shared.constants import default_ollama_host
        return default_ollama_host()
    return field["default"]


def groups() -> list[dict]:
    out = []
    for group in _GROUP_ORDER:
        fields = []
        for f in _FIELDS:
            if f["group"] != group:
                continue
            value, invalid = _effective(f)
            entry = {
                "key": f["key"],
                "value": value,
                "default": _field_default(f),
                "min": f["min"],
                "max": f["max"],
                "kind": f["kind"],
                "restart_required": f["restart"],
            }
            if invalid:
                entry["invalid_stored_value"] = True   # B7: visible, never hidden
            fields.append(entry)
        out.append({"group": group, "fields": fields})
    return out


def get_value(key: str):
    if key in UI_KEYS:
        stored = app_state_get(key)
        if stored is None:
            return UI_KEYS[key][0]
        return stored["value"]
    field = _FIELDS_BY_KEY.get(key)
    if field is None:
        raise ValidationError("unknown setting")
    return _effective(field)[0]


def _effective(field: dict) -> tuple[object, bool]:
    """The EFFECTIVE value of a registry field + whether the stored row was corrupt.
    model.name comes from selection.json (the source of truth, B1). A corrupt stored
    value falls back to the default with a warning - never a 500 (B7)."""
    key = field["key"]
    if key == "model.name":
        from core.config import load_selected_model
        return load_selected_model(), False
    stored = app_state_get(SETTINGS_PREFIX + key)
    if stored is None:
        return _field_default(field), False
    try:
        value = _coerce(stored["value"], field)
        if field["kind"] == "host":
            value = _validate_host(value)[0]   # a hand-edited bad host is CORRUPT, not used (C24)
        return value, False
    except (ValueError, TypeError, ValidationError):
        fallback = _field_default(field)       # the EFFECTIVE default (host default is dynamic)
        logger.warning("corrupt stored value for %s (%r) - using the default %r",
                       key, stored["value"], fallback)
        return fallback, True


def update(key: str, value) -> dict:
    """Validate + persist one setting ATOMICALLY. Returns
    {restart_required: [...], warnings: [...], reload_started: bool}.
    A write whose effective value does not change is a NO-OP (B6): nothing is stored,
    no restart is reported and no reload starts. model.name goes through the ONE
    model switch (models_service.apply_model, B1)."""
    if key in UI_KEYS:
        if value not in UI_KEYS[key]:
            raise ValidationError(f"{key} must be one of: {', '.join(UI_KEYS[key])}")
        if app_state_get(key) is not None and str(app_state_get(key)["value"]) == str(value):
            return _result()
        app_state_set(key, str(value))
        return _result()
    field = _FIELDS_BY_KEY.get(key)
    if field is None:
        raise ValidationError("unknown setting")   # never echo a hostile key back
    checked, warnings = _validate(field, value)
    current, _invalid = _effective(field)
    if key == "model.name":
        if checked == current:
            return _result()
        from services import models_service   # late import: models_service reads this module
        try:
            outcome = models_service.apply_model(checked)
        except ConflictError:
            # the values are already persisted (apply_model writes before the reload
            # starts); the running reload picks the new tag up when it finishes
            outcome = {"reload_started": False}
        # C17: outcome may carry "could not verify the tag" (daemon unreachable) or may
        # have raised ModelNotInstalledError (state untouched - the route answers 400)
        return {"restart_required": ["model"],
                "warnings": warnings + list(outcome.get("warnings", [])),
                "reload_started": bool(outcome.get("reload_started"))}
    if checked == current:
        return _result()   # no-op: same effective value, no restart, no reload (B6)
    _check_cross_field(field, checked, current)
    app_state_set(SETTINGS_PREFIX + key, _serialize(checked))
    restart = [field["group"]] if field["restart"] else []
    started = _start_reload(restart)
    return {"restart_required": restart, "warnings": warnings, "reload_started": started}


def reset_one(key: str) -> dict:
    """Reset ONE key to its default. model.name resets THROUGH selection.json (B1);
    an already-default key is a no-op (B6); the reload starts only on a real change."""
    field = _FIELDS_BY_KEY.get(key)
    if field is None:
        raise ValidationError("unknown setting")
    if key == "model.name":
        from core.config import load_selected_model
        if load_selected_model() == field["default"]:
            app_state_delete(SETTINGS_PREFIX + key)   # drop a stale mirror row, no reload
            return _result()
        from services import models_service
        try:
            outcome = models_service.apply_model(field["default"])
        except ConflictError:
            outcome = {"reload_started": False}
        return {"restart_required": ["model"], "warnings": [],
                "reload_started": bool(outcome.get("reload_started"))}
    existed = app_state_delete(SETTINGS_PREFIX + key)
    restart = [field["group"]] if field["restart"] and existed else []
    started = _start_reload(restart)
    return {"restart_required": restart, "warnings": [], "reload_started": started}


def reset_everything() -> dict:
    """Reset ALL registry keys in ONE transaction (B8). restart_required lists only the
    groups whose effective value actually changed (B6); model.name resets through
    selection.json (B1); ui.* keys are NOT touched (they belong to no group)."""
    changed: set[str] = set()
    keys: list[str] = []
    for f in _FIELDS:
        if f["key"] == "model.name":
            continue
        keys.append(SETTINGS_PREFIX + f["key"])
        stored = app_state_get(SETTINGS_PREFIX + f["key"])
        if stored is not None:
            try:
                if _coerce(stored["value"], f) != _field_default(f):
                    changed.add(f["group"])
            except (ValueError, TypeError):
                pass   # corrupt row: the effective value was already the default
    app_state_delete_many(keys)   # ONE transaction - a failure rolls the whole reset back
    restart = [g for g in _GROUP_ORDER if g in changed and g in RESTART_REQUIRED_GROUPS]
    from core.config import load_selected_model
    if load_selected_model() != DEFAULT_MODEL:
        from services import models_service
        try:
            models_service.apply_model(DEFAULT_MODEL)
        except ConflictError:
            pass
        if "model" not in restart:
            restart.append("model")
    started = _start_reload([g for g in restart if g != "model"])
    return {"restart_required": restart, "warnings": [], "reload_started": started}


def set_value(key: str, value) -> list[str]:
    """Legacy list-returning wrapper (the SST and engine callers): restart groups only."""
    return update(key, value)["restart_required"]


def reset_value(key: str) -> list[str]:
    """Legacy list-returning wrapper: restart groups only."""
    return reset_one(key)["restart_required"]


def reset_all() -> list[str]:
    """Legacy list-returning wrapper: restart groups only."""
    return reset_everything()["restart_required"]


def _start_reload(groups_needed: list[str]) -> bool:
    if not groups_needed:
        return False
    from services import models_service   # late import (cycle-safe)
    # C21: the groups ARE the components - begin_reload_quietly merges them into a
    # running reload instead of dropping the second PUT's component.
    return models_service.begin_reload_quietly(groups_needed)


def _result() -> dict:
    return {"restart_required": [], "warnings": [], "reload_started": False}


def _check_cross_field(field: dict, checked, current) -> None:
    """B4: per_section_default may never exceed max_per_section - checked in BOTH
    directions against the EFFECTIVE other value, so no sequence leaves a bad pair."""
    key, value = field["key"], checked
    if key == "generation.per_section_default":
        other = get_value("generation.max_per_section")
        if value > other:
            raise ValidationError(
                f"generation.per_section_default ({value}) must not exceed "
                f"generation.max_per_section ({other})")
    if key == "generation.max_per_section":
        other = get_value("generation.per_section_default")
        if value < other:
            raise ValidationError(
                f"generation.max_per_section ({value}) must not go below "
                f"generation.per_section_default ({other})")


def lfm3_guard(name: str) -> None:
    """B2: ONE validator - the strict tag regex from the client factory."""
    from services.ai.clients import validate_lfm3_tag
    validate_lfm3_tag(name)


_HOSTNAME_RE = re.compile(r"^[A-Za-z0-9._\-]+$")


def _validate(field: dict, value):
    """Validate ONE submitted value. Hostile keys are never echoed; messages name only
    OUR registry keys and the bounds. Returns (checked_value, warnings)."""
    kind = field["kind"]
    key = field["key"]
    if kind == "int":
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValidationError(f"{key} must be an integer")
        if not field["min"] <= value <= field["max"]:
            raise ValidationError(f"{key} must be between {field['min']} and {field['max']}")
        return value, []
    if kind == "float":
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise ValidationError(f"{key} must be a number")
        value = float(value)
        if value != value or value in (float("inf"), float("-inf")):   # NaN / Infinity
            raise ValidationError(f"{key} must be a finite number")
        if not field["min"] <= value <= field["max"]:
            raise ValidationError(f"{key} must be between {field['min']} and {field['max']}")
        return value, []
    if kind == "bool":
        if not isinstance(value, bool):
            raise ValidationError(f"{key} must be true or false")
        if key == "evidence.enabled" and value is not False:
            raise ValidationError(
                "evidence.enabled must stay false (compatibility key - ERD: always false)")
        return value, []
    if kind == "lfm3":
        lfm3_guard(value)
        return str(value), []
    if kind == "host":
        return _validate_host(value)
    raise ValidationError(f"unsupported setting kind: {kind}")


def _validate_host(raw) -> tuple[str, list[str]]:
    """B3: optional http/https scheme, hostname / IPv4 / bracketed IPv6, optional port
    1-65535, NO path/query/userinfo/credentials, length <= 255. The value is stored
    normalized. A host that is not loopback/private stays accepted (PRD: overridable)
    but warns that data would leave this machine."""
    text = str(raw).strip()
    if not text or len(text) > 255 or any(c.isspace() for c in text):
        raise ValidationError("model.ollama_host must be a host:port value")
    scheme = None
    rest = text
    match = re.match(r"^(https?)://", rest, re.IGNORECASE)
    if match:
        scheme = match.group(1).lower()
        rest = rest[match.end():]
    else:
        if "://" in rest:
            raise ValidationError("model.ollama_host scheme must be http or https")
    if "/" in rest or "?" in rest or "#" in rest:
        raise ValidationError("model.ollama_host must not contain a path, query or fragment")
    if "@" in rest:
        raise ValidationError("model.ollama_host must not contain userinfo or credentials")
    host_part = rest
    port: str | None = None
    if host_part.endswith("]"):
        if not host_part.startswith("["):
            raise ValidationError("model.ollama_host has an unmatched bracket")
        host_core = host_part                      # bare bracketed IPv6, no port
    elif host_part.startswith("["):
        head, sep, tail = host_part.partition("]")
        if not sep or not tail.startswith(":") or len(tail) < 2:
            raise ValidationError("model.ollama_host bracketed IPv6 must close before the port")
        host_core, port = head + "]", tail[1:]
    elif host_part.count(":") == 1:
        host_core, _, port = host_part.partition(":")
    elif host_part.count(":") > 1:
        raise ValidationError("model.ollama_host: bare IPv6 addresses must be bracketed")
    else:
        host_core = host_part
    if port is not None:
        if not port.isdigit() or not 1 <= int(port) <= 65535:
            raise ValidationError("model.ollama_host port must be between 1 and 65535")
    if host_core.startswith("["):
        if not host_core.endswith("]"):
            raise ValidationError("model.ollama_host has an unmatched bracket")
        inner = host_core[1:-1]
        if not inner or ":" not in inner or not re.fullmatch(r"[0-9a-fA-F:]+", inner):
            raise ValidationError("model.ollama_host IPv6 address is not valid")
    else:
        if not host_core or not _HOSTNAME_RE.fullmatch(host_core):
            raise ValidationError("model.ollama_host contains invalid hostname characters")
    bare = host_core[1:-1] if host_core.startswith("[") else host_core.lower()
    warnings = [] if _is_private_host(bare) else [UNREACHABLE_MACHINE_WARNING]
    normalized = (f"{scheme}://" if scheme else "") + host_core + (f":{port}" if port is not None else "")
    return normalized, warnings


def _is_private_host(bare: str) -> bool:
    """loopback or RFC1918/RFC4193 private space: no warning. Everything else
    (public, link-local 169.254 metadata, encoded IPs, unknown names) warns."""
    name = bare.strip("[]").lower()
    if name == "localhost" or name == "::1" or name.endswith(".localhost"):
        return True
    if re.fullmatch(r"127\.\d{1,3}\.\d{1,3}\.\d{1,3}", name):
        return True
    if re.fullmatch(r"10(\.\d{1,3}){3}", name):
        return True
    if re.fullmatch(r"192\.168(\.\d{1,3}){2}", name):
        return True
    match = re.fullmatch(r"172\.(\d{1,3})(\.\d{1,3}){2}", name)
    if match and 16 <= int(match.group(1)) <= 31:
        return True
    if name.startswith("fc") or name.startswith("fd") or name == "fe80::1":
        return False if name == "fe80::1" else True   # fc00::/7 private, link-local warns
    return False


def _coerce(raw: str, field: dict):
    if field["kind"] == "int":
        return int(raw)
    if field["kind"] == "float":
        value = float(raw)
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError(raw)
        return value
    if field["kind"] == "bool":
        if str(raw).lower() not in ("true", "false"):
            raise ValueError(raw)
        return str(raw).lower() == "true"
    return raw


def _serialize(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)
