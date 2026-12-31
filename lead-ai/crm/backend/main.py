"""
🏥 MEDICAL EDUCATION CRM - AI-POWERED BACKEND
Complete CRM system with AI lead scoring and automation

FEATURES:
✅ Lead management with AI scoring
✅ Revenue tracking (Expected vs Actual)
✅ WhatsApp & Email integration
✅ Hospital collaboration management
✅ Course catalog with pricing
✅ Advanced filters (Country, Status, Date)
✅ Counselor performance analytics
✅ Automated follow-up scheduling
"""

from fastapi import FastAPI, HTTPException, Depends, Query, BackgroundTasks, UploadFile, File, Header
from fastapi.responses import StreamingResponse, JSONResponse
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel, Field, EmailStr, ConfigDict
from typing import List, Dict, Optional, Any
from datetime import datetime, timedelta, timezone as _timezone
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, Boolean, Text, ForeignKey, JSON, Enum as SQLEnum, text, case
from sqlalchemy.orm import declarative_base, sessionmaker, Session, relationship, joinedload
from sqlalchemy.sql import func
from contextlib import asynccontextmanager
from passlib.context import CryptContext
# NOTE: pandas / numpy / joblib were imported here but never used in this
# module — they cost ~60-90 MB RSS *per worker* at import time on a memory
# constrained instance. catboost is imported lazily inside get_cached_model().
from pathlib import Path
import csv
import io
import json
import os
import re
import enum
import statistics
import threading
from collections import defaultdict
import asyncio as _asyncio

# The business runs on IST (see attendance.py's office coordinates). Using
# datetime.utcnow().date() for "today" boundaries is wrong for ~5.5 hours
# around midnight IST (UTC 18:30-23:59) - during that window the UTC
# calendar date is still "yesterday" while it's already a new day in IST,
# which silently misclassified overdue/due-today leads at that time of day.
_IST = _timezone(timedelta(hours=5, minutes=30))

# Import logging and error handling
from logger_config import logger
from middleware import LoggingMiddleware, ErrorHandlingMiddleware, PerformanceMonitoringMiddleware
from courses_data import COURSE_NAME_MAP, VALID_COURSE_NAMES
from exceptions import (
    AuthenticationError, AuthorizationError, ValidationError,
    NotFoundError, DatabaseError, ExternalServiceError,
    BusinessLogicError, to_http_exception
)

# Authentication
from auth import (
    get_current_user,
    oauth2_scheme,
    decode_access_token,
    create_access_token,
    get_password_hash,
    verify_password,
)

# Centralized RBAC (role hierarchy + permission matrix + dependencies)
import rbac
import analytics_breakdown
import note_images
import pipeline
import followups
from page_access import require_page
import cache as _cache_mod
import repeat_leads
import constants as _const
from rbac import (
    P,
    current_user as current_active_user,
    require_permission,
    require_roles,
    require_min_rank,
    require_super_admin,
    require_manager_up,
    require_team_leader_up,
    scope_supabase_leads,
    counselor_scope_name,
    lead_scope_names,
    lead_scope_for,
    own_scope_name,
    resolve_assignee_filter,
    team_member_names,
    invalidate_org_cache,
    LEAD_SCOPE_ALL, LEAD_SCOPE_TEAM, LEAD_SCOPE_OWN,
    can_view_lead,
    assert_can_view_lead,
    assert_can_edit_lead,
    assert_can_administer_user,
    assert_not_self,
    sanitize_user,
    sanitize_users,
    norm_name,
    ROLE_SUPER_ADMIN,
    ROLE_MANAGER,
    ROLE_TEAM_LEADER,
    ROLE_COUNSELOR,
    ROLE_FINANCE,
    ROLE_MARKETING,
)
# No more local database - all operations use Supabase REST API

# Rate limiting
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

limiter = Limiter(key_func=get_remote_address)

# Import caching system
from cache import (
    cache_result, cache_async_result, invalidate_cache,
    LEAD_CACHE, COURSE_CACHE, USER_CACHE, STATS_CACHE, ML_SCORE_CACHE,
    get_cache_stats, warm_cache
)

# Import AI Assistant (Claude)
from ai_assistant import ai_assistant
from communication_service_v2 import whatsapp_service, email_service, comm_service
from ai_chat import router as ai_chat_router
from attendance import router as attendance_router
from payroll_router import router as payroll_router
from calls_router import router as calls_router
from enrollments_router import router as enrollments_router
from invoices_router import router as invoices_router
from clinical_router import router as clinical_router
import lead_summary
import email_router as email_router_mod
from email_router import router as email_router
from sheets_router import router as sheets_router
from mbg_router import router as mbg_router
from departments_router import router as departments_router
from brochures_router import router as brochures_router
from preferences_router import router as preferences_router
from reengagement_router import router as reengagement_router
from employee_performance_router import router as employee_performance_router
from payments_router import router as payments_router
import visibility
from vacancy_router import router as vacancy_router
from restrictions_router import router as restrictions_router
from consolidated_reports_router import router as consolidated_reports_router
from sales_targets_router import router as sales_targets_router, display_router

# Password hashing
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# ============================================================================
# MONITORING & OBSERVABILITY
# ============================================================================

# Sentry error tracking (optional)
SENTRY_DSN = os.getenv("SENTRY_DSN")
if SENTRY_DSN:
    try:
        import sentry_sdk
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
        
        sentry_sdk.init(
            dsn=SENTRY_DSN,
            environment=os.getenv("ENVIRONMENT", "development"),
            traces_sample_rate=0.1,  # 10% of transactions for performance monitoring
            profiles_sample_rate=0.1,  # 10% for profiling
            integrations=[
                FastApiIntegration(),
                SqlalchemyIntegration(),
            ],
        )
        logger.info("✅ Sentry error tracking initialized")
    except ImportError:
        logger.warning("⚠️ Sentry SDK not installed. Install with: pip install sentry-sdk[fastapi]")
    except Exception as e:
        logger.error(f"❌ Failed to initialize Sentry: {e}")
else:
    logger.info("👁️ Sentry disabled (SENTRY_DSN not set)")

# Prometheus metrics (optional)
try:
    from prometheus_client import Counter, Histogram, Gauge, generate_latest, CONTENT_TYPE_LATEST, REGISTRY
    
    # Define custom metrics (with guards to prevent duplicate registration)
    try:
        http_requests_total = Counter(
            'http_requests_total',
            'Total HTTP requests',
            ['method', 'endpoint', 'status']
        )
    except ValueError:
        http_requests_total = REGISTRY._names_to_collectors.get('http_requests_total')
    
    try:
        http_request_duration_seconds = Histogram(
            'http_request_duration_seconds',
            'HTTP request duration in seconds',
            ['method', 'endpoint']
        )
    except ValueError:
        http_request_duration_seconds = REGISTRY._names_to_collectors.get('http_request_duration_seconds')
    
    try:
        lead_conversions_total = Counter(
            'lead_conversions_total',
            'Total lead conversions',
            ['segment']
        )
    except ValueError:
        lead_conversions_total = REGISTRY._names_to_collectors.get('lead_conversions_total')
    
    try:
        lead_quality_score = Gauge(
            'lead_quality_score_average',
            'Average lead quality score'
        )
    except ValueError:
        lead_quality_score = REGISTRY._names_to_collectors.get('lead_quality_score_average')
    
    try:
        model_prediction_duration = Histogram(
            'model_prediction_duration_seconds',
            'ML model prediction duration'
        )
    except ValueError:
        model_prediction_duration = REGISTRY._names_to_collectors.get('model_prediction_duration_seconds')
    
    try:
        cache_hits_total = Counter(
            'cache_hits_total',
            'Total cache hits',
            ['cache_name']
        )
    except ValueError:
        cache_hits_total = REGISTRY._names_to_collectors.get('cache_hits_total')
    
    try:
        cache_misses_total = Counter(
            'cache_misses_total',
            'Total cache misses',
            ['cache_name']
        )
    except ValueError:
        cache_misses_total = REGISTRY._names_to_collectors.get('cache_misses_total')
    
    PROMETHEUS_ENABLED = True
    logger.info("✅ Prometheus metrics initialized")
except ImportError:
    PROMETHEUS_ENABLED = False
    logger.warning("⚠️ Prometheus client not installed. Install with: pip install prometheus-client")

# ============================================================================
# PERFORMANCE OPTIMIZATION - MODEL & CACHE INITIALIZATION
# ============================================================================

# Global model instance cache (loaded once at startup)
MODEL_INSTANCE_CACHE = {}

# Course price cache — use COURSE_CACHE from cache.py (TTLCache with 1-hour TTL)
# The old manual COURSE_PRICE_CACHE dict has been removed to unify caching.
_COURSE_PRICES_KEY = "course_prices:all"

def get_cached_model():
    """Get cached CatBoost model instance (loads once)"""
    if 'catboost' not in MODEL_INSTANCE_CACHE:
        try:
            from catboost import CatBoostClassifier
            model_path = Path(__file__).parent.parent.parent / 'models' / 'lead_conversion_model_latest.cbm'
            if model_path.exists():
                model = CatBoostClassifier()
                model.load_model(str(model_path))
                MODEL_INSTANCE_CACHE['catboost'] = model
                logger.info(f"✅ CatBoost model loaded and cached from {model_path}")
            else:
                logger.warning(f"⚠️ Model file not found: {model_path}")
                MODEL_INSTANCE_CACHE['catboost'] = None
        except Exception as e:
            logger.error(f"❌ Failed to load model: {e}")
            MODEL_INSTANCE_CACHE['catboost'] = None
    return MODEL_INSTANCE_CACHE['catboost']

def get_cached_course_prices(force_refresh: bool = False) -> Dict[str, float]:
    """Get cached course prices using the unified COURSE_CACHE (1-hour TTL) - SUPABASE ONLY"""
    if not force_refresh and _COURSE_PRICES_KEY in COURSE_CACHE:
        return COURSE_CACHE[_COURSE_PRICES_KEY]

    # Get courses from Supabase
    courses = supabase_data.get_courses()
    prices = {c['course_name']: c['price'] for c in courses if c.get('course_name') and c.get('price')}
    COURSE_CACHE[_COURSE_PRICES_KEY] = prices
    logger.info(f"✅ Course prices cached: {len(prices)} courses")
    return prices


# ── Memory / uptime observability ───────────────────────────────────────────
import time as _time
_START_TIME = _time.time()
_mem_task: "_asyncio.Task | None" = None


def _process_rss_mb() -> float:
    """Resident set size of this process in MB (0.0 if unavailable)."""
    # Prefer /proc (Linux, where this runs in prod) — it's current RSS, not peak.
    try:
        with open("/proc/self/status") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024, 1)  # kB -> MB
    except Exception:
        pass
    try:
        import resource
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss  # kB on Linux, bytes on macOS
        return round(rss / 1024 / 1024, 1) if rss > 20_000_000 else round(rss / 1024, 1)
    except Exception:
        return 0.0


async def _log_memory_loop():
    """Log RSS every 60s so an approaching OOM is visible in the logs
    (Render/Heroku/Fly don't otherwise surface per-process memory)."""
    while True:
        try:
            await _asyncio.sleep(60)
            rss = _process_rss_mb()
            if rss:
                lvl = logger.warning if rss > 900 else logger.info
                lvl(f"📈 memory RSS={rss} MB · uptime={int(_time.time() - _START_TIME)}s")
        except _asyncio.CancelledError:
            break
        except Exception as e:  # never let the watchdog crash the app
            logger.debug(f"memory watchdog: {e}")


_mail_task: "_asyncio.Task | None" = None


async def _scheduled_email_loop():
    """Every minute send the scheduled emails that are due (see email_router.process_due).
    Runs in the thread pool so the SMTP exchange never blocks the event loop; each email is claimed
    atomically in the database, so a cron ping running at the same time cannot send it twice."""
    await _asyncio.sleep(30)
    while True:
        try:
            await run_in_threadpool(email_router_mod.drain, 5)
        except _asyncio.CancelledError:
            break
        except Exception as e:  # never let this loop die
            logger.warning(f"scheduled email loop: {e}")
        try:
            await _asyncio.sleep(60)
        except _asyncio.CancelledError:
            break


# Lifespan context manager for startup/shutdown
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler"""
    # ---- Startup ----
    logger.info("🚀 Application startup initiated")

    # Blocking endpoints run in a worker-thread pool (default 40). Each one holds a thread while it
    # waits on the database, so a busy office can exhaust it and every later request queues. The
    # work is I/O waiting, not CPU, so more threads are cheap. Override with THREADPOOL_SIZE.
    try:
        import anyio
        _tokens = max(40, min(300, int(os.getenv("THREADPOOL_SIZE", "100"))))
        anyio.to_thread.current_default_thread_limiter().total_tokens = _tokens
        logger.info(f"🧵 request thread pool size = {_tokens}")
    except Exception as e:
        logger.warning(f"could not resize the request thread pool: {e}")

    # --- Fail-fast environment validation ---
    _required_env = {
        "JWT_SECRET_KEY": os.getenv("JWT_SECRET_KEY", ""),
    }
    _missing = [k for k, v in _required_env.items() if not v]
    if _missing:
        raise RuntimeError(
            f"Missing required environment variables: {', '.join(_missing)}. "
            "Set them before starting the application."
        )

    # --- Warn on missing optional-but-important env vars ---
    if os.getenv("SUPABASE_URL") and not os.getenv("SUPABASE_KEY"):
        logger.warning("⚠️ SUPABASE_URL is set but SUPABASE_KEY is missing — Supabase will not connect.")

    # --- Make the security posture explicit in the logs ---
    # The backend connects with SUPABASE_KEY. If that is the service_role key
    # (the norm here), it BYPASSES Postgres RLS entirely — so `rbac.py` is the
    # only real authorization gate. The RLS policies in migrations/ are
    # defense-in-depth for a hypothetical future direct-client path. See
    # docs/ARCHITECTURE.md. This just logs which key type is in play so the
    # posture is intentional and visible.
    _sk = os.getenv("SUPABASE_KEY", "")
    try:
        import base64 as _b64, json as _json
        _payload = _json.loads(_b64.urlsafe_b64decode(_sk.split(".")[1] + "==="))
        _role = _payload.get("role", "unknown")
        logger.info(f"🔐 Supabase key role='{_role}' — "
                    f"{'RLS bypassed; rbac.py is the auth gate' if _role == 'service_role' else 'RLS enforced'}")
    except Exception:
        logger.info("🔐 Supabase key role could not be determined")
    if not os.getenv("ANTHROPIC_API_KEY"):
        logger.warning("⚠️ ANTHROPIC_API_KEY is not set — AI assistant features will be disabled.")
    if not os.getenv("META_WHATSAPP_ACCESS_TOKEN") or not os.getenv("META_WHATSAPP_PHONE_NUMBER_ID"):
        logger.warning("⚠️ Meta WhatsApp credentials not set — WhatsApp messaging will be disabled.")
    if not os.getenv("SMTP_USER") or not os.getenv("SMTP_PASSWORD"):
        logger.warning("⚠️ SMTP credentials not set — Email sending will be disabled.")

    logger.info(f"📊 Database: Supabase (cloud PostgreSQL)")

    # The CatBoost model (~150-250 MB resident) and course-price cache are now
    # loaded LAZILY on first use instead of at boot — this keeps the resident
    # set small on startup and, with WEB_CONCURRENCY=1, avoids N copies of the
    # model. First lead-scoring request per process pays a one-off ~1s cost.
    logger.info("🧠 ML model + course prices will load lazily on first use")

    # Lightweight memory watchdog so an OOM shows up in the logs before the
    # process is killed (Render/most PaaS don't surface RSS otherwise).
    global _mem_task, _mail_task
    _mem_task = _asyncio.create_task(_log_memory_loop())
    if len(os.getenv("EMAIL_SECRET_KEY", "").strip()) >= 16 and os.getenv("DISABLE_EMAIL_SCHEDULER", "") != "1":
        _mail_task = _asyncio.create_task(_scheduled_email_loop())
        logger.info("Scheduled-email sender started (checks every minute)")

    # Auto-seed Supabase only in non-production environments (guard against wiping prod)
    _env = os.getenv("ENVIRONMENT", "development").lower()
    if supabase_manager.client and _env != "production":
        try:
            response = supabase_manager.client.table('leads').select('count', count='exact').limit(0).execute()
            if response.count == 0:
                logger.info("🌱 Database is empty - seeding with sample data...")
                from seed_all import seed_courses, seed_users
                seed_courses(supabase_manager.client)
                seed_users(supabase_manager.client)
        except Exception as e:
            logger.warning(f"⚠️ Could not check/seed database: {e}")

    logger.info("✅ Application ready to accept requests")

    # Note: Score decay scheduler disabled - requires Supabase migration
    # global _decay_task
    # _decay_task = _asyncio.create_task(_decay_scheduler_loop())
    # logger.info("⏱️  Score decay scheduler started")

    yield

    # ---- Shutdown ----
    logger.info("👋 Application shutdown initiated")
    for _t in (_decay_task, _mem_task, _mail_task):
        if _t and not _t.done():
            _t.cancel()
            try:
                await _t
            except _asyncio.CancelledError:
                pass
    logger.info("✅ Cleanup complete")

# ============================================================================
# GLOBAL AUTHENTICATION DEPENDENCY
# All routes are protected by default.  Public paths are explicitly excluded.
# ============================================================================

# The API docs list every endpoint, so they are off unless a developer turns them on.
_API_DOCS = os.getenv("ENABLE_API_DOCS", "").strip().lower() in ("1", "true", "yes")

# Paths that do NOT require a valid JWT.
_PUBLIC_PATHS = {
    "/",
    "/health",
    "/ready",
    "/api/auth/login",
    "/api/auth/logout",
    # Server-to-server webhook from medfellowacademy.com - authenticated via
    # its own X-Webhook-Secret header instead of a user JWT.
    "/api/public/website-lead",
    # Provider webhooks - NO user JWT (the provider has none). These are
    # authenticated by verifying the provider's HMAC signature inside the
    # handler (see verify_meta_signature / verify_interakt_signature).
    "/api/whatsapp/webhook",
    "/api/interakt/webhook",
    "/api/meta/leads-webhook",
    # The Android call-log app has no login: it sends its pairing token in X-Device-Token,
    # which calls_router.sync_calls checks against call_devices.
    "/api/calls/sync",
    # Cron / uptime ping that sends due scheduled emails: guarded by the X-Cron-Secret header inside the handler.
    "/api/email/run-scheduled",
}

from fastapi import Request
from starlette.concurrency import run_in_threadpool

async def _verify_token(request: Request) -> None:
    """
    Global dependency: validates the Bearer token for every route except
    those listed in _PUBLIC_PATHS.  Raises 401 if the token is missing or
    invalid.  The full user object (with DB lookup) is only fetched by
    routes that explicitly Depend(get_current_user).
    """
    if request.url.path in _PUBLIC_PATHS:
        return
    # API docs exist only when ENABLE_API_DOCS=true (local development)
    if _API_DOCS and request.url.path.startswith(("/docs", "/redoc", "/openapi")):
        return
    # Office TV feed: the secret in the URL is the credential and the handler
    # verifies it (sales_targets_router.display_feed) - the TV has no login.
    if request.url.path.startswith("/api/display/"):
        return
    # Email open/click tracking and the unsubscribe page: recipients have no login. The handlers only act on
    # unguessable ids stored when the email was sent (see email_router).
    if request.url.path.startswith(("/api/email/t/", "/api/email/unsubscribe/")):
        return

    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = auth_header.split(" ", 1)[1]
    token_data = decode_access_token(token)  # raises 401 if expired / invalid

    # Every route passes through here, whichever login helper it uses later, so
    # this is where the per-user "hide unassigned leads" guard is switched on for
    # the whole request (get_current_user / _get_request_user re-assert it from a
    # fresh user row). Fails closed: if the lookup breaks we refuse, not skip.
    if token_data and getattr(token_data, "email", None):
        try:
            hide = await run_in_threadpool(
                visibility.hide_unassigned_for_email, token_data.email,
                lambda e: supabase_data.get_user_by_email(e, raise_on_error=True),
            )
        except Exception as e:
            logger.error("_verify_token restriction lookup failed - failing closed: {}", e)
            raise HTTPException(status_code=503, detail="Couldn't verify your account just now — please retry.")
        visibility.set_hide_unassigned(hide)


def _get_request_user(request: Request) -> dict | None:
    """Resolve the FULL, LIVE user record for a request that takes a bare
    `request: Request` instead of `Depends(get_current_user)`.

    Reads the caller's email from the (already-validated) bearer token, then
    loads the user from the database so the role / is_active flag are current
    - never trusting the stale `role` claim in the JWT.

    Fails closed: any lookup problem raises rather than returning None, since
    downstream code treats None as "unauthenticated / no restriction".
    """
    try:
        auth_header = request.headers.get("Authorization", "") if request else ""
        if not auth_header.startswith("Bearer "):
            return None
        token_data = decode_access_token(auth_header.split(" ", 1)[1])
        if not token_data or not token_data.email:
            return None
        # raise_on_error=True: a transient DB failure must NOT collapse to
        # None here (that becomes a 401 below and logs the user out). Let it
        # raise -> 503 (retryable, not a logout).
        user = supabase_data.get_user_by_email(token_data.email, raise_on_error=True)
    except HTTPException:
        raise
    except Exception as e:
        logger.error("_get_request_user failed - failing closed: {}", e)
        raise HTTPException(status_code=503, detail="Couldn't verify your account just now — please retry.")

    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    _active = user.get("is_active", True)
    if _active is False or _active in (0, "0", "false", "False", "no", "No", ""):
        raise HTTPException(status_code=401, detail="Account is inactive")
    role = (user.get("role") or "").strip()
    if role not in rbac.ALL_ROLES:
        raise HTTPException(status_code=403, detail="Your account role is not recognised.")
    user["role"] = role
    # scope the unassigned-leads guard (visibility.GuardedClient) to this request;
    # endpoints that take a bare `request` never pass through get_current_user
    visibility.set_request_user(user)
    return user


def _require_request_permission(request: Request, *permissions: str, require_all: bool = False) -> dict:
    """Permission gate for bare-`request` endpoints. Returns the live user."""
    user = _get_request_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    ok = (rbac.has_all_permissions(user["role"], permissions) if require_all
          else rbac.has_any_permission(user["role"], permissions))
    if not ok:
        raise HTTPException(
            status_code=403,
            detail=f"Access denied. Required permission: "
                   f"{' + '.join(permissions) if require_all else ' or '.join(permissions)}",
        )
    return user


def _get_counselor_name(request: Request) -> str | None:
    """The caller's full_name IFF they are restricted to their OWN leads
    (Counselor scope), else None. Used to force-assign a lead a counselor
    creates to that counselor. Uses the live DB role, fails closed.

    NOTE: this is NOT a visibility filter - Managers/Team Leaders see their
    whole reporting subtree. Use `_request_lead_scope(request)` for that.
    """
    user = _get_request_user(request)
    if not user:
        return None
    return own_scope_name(user)


def _request_lead_scope(request: Request) -> list[str] | None:
    """The set of `assigned_to` names the caller may see:
      None  -> every lead (Super Admin / Finance / Marketing)
      list  -> restrict to these names (own name for a Counselor; own +
               reporting subtree for a Manager / Team Leader). Never empty.
    Fails closed via _get_request_user.
    """
    user = _get_request_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return lead_scope_names(user)


def _assert_request_can_view_lead(request: Request, lead: dict) -> dict:
    """403 unless the caller's lead scope covers this lead. Returns the user."""
    user = _get_request_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    assert_can_view_lead(user, lead)
    return user


def _scope_blocks_lead(request: Request, lead_or_assigned) -> bool:
    """True when the caller's lead-visibility scope does NOT cover this lead
    (Counselor: not theirs; Manager/Team Leader: outside their subtree).
    False for Super Admin / Finance / Marketing (unrestricted)."""
    names = _request_lead_scope(request)
    if names is None:
        return False
    assigned = (lead_or_assigned if isinstance(lead_or_assigned, str)
                else (lead_or_assigned or {}).get("assigned_to"))
    allow = {norm_name(n) for n in names}
    return norm_name(assigned) not in allow


def _audit_event(action: str, description: str, actor: dict | None = None,
                 entity_type: str = "system", entity_id: str | None = None) -> None:
    """Best-effort security/audit trail entry.

    Writes to the `activities` table (which /api/audit-logs reads) with
    activity_type='security'. Never raises - an audit failure must not break
    the underlying privileged action, but it IS logged loudly.
    """
    actor_name = None
    if actor:
        actor_name = actor.get("full_name") or actor.get("email")
    try:
        logger.warning("AUDIT action={} entity={}:{} actor={} :: {}",
                       action, entity_type, entity_id, actor_name, description)
        supabase_data.client.table("activities").insert({
            "activity_type": "security",
            "description": f"[{action}] {description}",
            "created_by": actor_name or "system",
            "lead_id": entity_id if entity_type == "lead" else None,
            "created_at": datetime.utcnow().isoformat(),
        }).execute()
    except Exception as e:  # pragma: no cover - audit must not break the action
        logger.error("audit insert failed (action={}): {}", action, e)


# ---------------------------------------------------------------------------
# Provider webhook signature verification
# ---------------------------------------------------------------------------
import hmac as _hmac
import hashlib as _hashlib

_META_APP_SECRET = os.getenv("META_APP_SECRET", "") or os.getenv("META_WHATSAPP_APP_SECRET", "")
_INTERAKT_WEBHOOK_SECRET = os.getenv("INTERAKT_WEBHOOK_SECRET", "")
# When true, a webhook with no configured secret is allowed through (with a
# loud warning). Default false => unconfigured secret means the webhook is
# rejected, which is the safe posture.
_ALLOW_UNSIGNED_WEBHOOKS = os.getenv("ALLOW_UNSIGNED_WEBHOOKS", "false").lower() == "true"


def _verify_hmac_sha256(raw_body: bytes, provided: str | None, secret: str) -> bool:
    if not provided:
        return False
    provided = provided.strip()
    if provided.lower().startswith("sha256="):
        provided = provided.split("=", 1)[1]
    expected = _hmac.new(secret.encode("utf-8"), raw_body, _hashlib.sha256).hexdigest()
    try:
        return _hmac.compare_digest(expected, provided)
    except Exception:
        return False


async def verify_meta_signature(request: Request) -> bytes:
    """Verify Meta's X-Hub-Signature-256 over the raw request body.
    Returns the raw body on success; raises 403 on failure."""
    raw = await request.body()
    if not _META_APP_SECRET:
        if _ALLOW_UNSIGNED_WEBHOOKS:
            logger.warning("META webhook: no META_APP_SECRET set and ALLOW_UNSIGNED_WEBHOOKS=true - accepting UNVERIFIED payload")
            return raw
        logger.error("META webhook rejected: META_APP_SECRET is not configured")
        raise HTTPException(status_code=503, detail="Webhook signature not configured")
    sig = request.headers.get("X-Hub-Signature-256") or request.headers.get("x-hub-signature-256")
    if not _verify_hmac_sha256(raw, sig, _META_APP_SECRET):
        logger.warning("META webhook rejected: bad or missing signature")
        raise HTTPException(status_code=403, detail="Invalid webhook signature")
    return raw


async def verify_interakt_signature(request: Request) -> bytes:
    """Verify Interakt's webhook signature over the raw body (HMAC-SHA256).
    Interakt sends the shared secret / signature in 'X-Interakt-Signature'
    (falls back to a static shared-secret header if that is how the tenant
    configured it)."""
    raw = await request.body()
    if not _INTERAKT_WEBHOOK_SECRET:
        if _ALLOW_UNSIGNED_WEBHOOKS:
            logger.warning("Interakt webhook: no INTERAKT_WEBHOOK_SECRET set and ALLOW_UNSIGNED_WEBHOOKS=true - accepting UNVERIFIED payload")
            return raw
        logger.error("Interakt webhook rejected: INTERAKT_WEBHOOK_SECRET is not configured")
        raise HTTPException(status_code=503, detail="Webhook signature not configured")
    sig = (request.headers.get("X-Interakt-Signature")
           or request.headers.get("x-interakt-signature")
           or request.headers.get("X-Webhook-Signature"))
    # Some Interakt setups just send the shared secret verbatim in a header.
    static = (request.headers.get("X-Interakt-Secret")
              or request.headers.get("x-interakt-secret"))
    if static and _hmac.compare_digest(static.strip(), _INTERAKT_WEBHOOK_SECRET):
        return raw
    if not _verify_hmac_sha256(raw, sig, _INTERAKT_WEBHOOK_SECRET):
        logger.warning("Interakt webhook rejected: bad or missing signature")
        raise HTTPException(status_code=403, detail="Invalid webhook signature")
    return raw


from fastapi import status

# Initialize FastAPI with the global auth dependency
app = FastAPI(
    lifespan=lifespan,
    title="Medical Education CRM",
    description="AI-powered CRM for lead management and conversion optimization",
    version="1.0.0",
    dependencies=[Depends(_verify_token)],
    docs_url="/docs" if _API_DOCS else None,
    redoc_url="/redoc" if _API_DOCS else None,
    openapi_url="/openapi.json" if _API_DOCS else None,
)

# Attach rate limiter to the app
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Add custom middleware (order matters - first added is outermost)
app.add_middleware(ErrorHandlingMiddleware)
app.add_middleware(PerformanceMonitoringMiddleware)
app.add_middleware(LoggingMiddleware)
app.add_middleware(GZipMiddleware, minimum_size=500)  # compress responses > 500 bytes

# CORS middleware - allow all Vercel preview deployments + explicit origins
ALLOWED_ORIGINS = os.getenv(
    "ALLOWED_ORIGINS",
    "http://localhost:3000,https://medfellow.xyz,https://www.medfellow.xyz,https://medfellow-crm.vercel.app"
).split(",")
ALLOWED_ORIGIN_REGEX = r"https://medfellow.*\.vercel\.app"

# Shared secret for the medfellowacademy.com website webhook (server-to-server, not a browser origin)
WEBSITE_LEAD_SECRET = os.getenv("WEBSITE_LEAD_SECRET")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=ALLOWED_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(ai_chat_router)
app.include_router(attendance_router)
app.include_router(payroll_router)
app.include_router(calls_router)
app.include_router(enrollments_router)
app.include_router(invoices_router)
app.include_router(clinical_router, dependencies=[Depends(require_page("/clinical-training"))])
app.include_router(email_router)
app.include_router(sheets_router, dependencies=[Depends(require_page("/meta-leads"))])
app.include_router(mbg_router)
app.include_router(departments_router)
app.include_router(brochures_router)
app.include_router(preferences_router)
app.include_router(reengagement_router, dependencies=[Depends(require_page("/lead-recovery"))])
app.include_router(employee_performance_router, dependencies=[Depends(require_page("/people"))])
app.include_router(payments_router, dependencies=[Depends(require_page("/payments"))])
app.include_router(vacancy_router)
app.include_router(restrictions_router)
app.include_router(consolidated_reports_router)
app.include_router(sales_targets_router)
app.include_router(display_router)

logger.info("🚀 FastAPI application initialized with logging and error handling")

# Database setup - Supports both PostgreSQL (Supabase) and SQLite (local)
from supabase_client import supabase_manager
from supabase_data_layer import supabase_data
from dotenv import load_dotenv

load_dotenv()

# ============================================================================
# DATABASE MODELS (Structure only - no active ORM usage)
# These models exist for FastAPI response_model schemas and AI scoring structure  
# All actual database operations use Supabase REST API via supabase_data_layer.py
# ============================================================================

# Note: SQLAlchemy engine/SessionLocal removed - Supabase-only architecture
# Base kept for model class definitions
Base = declarative_base()

# ============================================================================
# DATABASE MODELS
# ============================================================================

# Lead enums + all API request/response models now live in schemas.py
# (extracted so routers can import them without importing this whole app).
# schemas.py runs the enum<->constants.py drift assertions at import.
from schemas import (  # noqa: E402  (kept here so LeadStatus is defined before the ORM models below)
    LeadStatus, LeadSegment,
    NoteCreate, NoteResponse,
    LeadCreate, LeadUpdate, LeadResponse,
    HospitalCreate, HospitalResponse,
    HospitalStudentCreate, HospitalStudentUpdate, HospitalLeadLinkCreate,
    CourseCreate, CourseResponse,
    CounselorResponse, DashboardStats,
    WhatsAppRequest, EmailRequest, CommunicationsSendRequest,
    CallInitiateRequest, FollowUpRequest, AssignmentRequest, ReassignmentRequest,
    UserCreate, UserUpdate, UserResponse,
    VALID_ROLES, VALID_DEPARTMENTS, VALID_PAGE_KEYS,
)

# Statuses with no active follow-up cycle. A follow-up date on one of these
# leads is meaningless and must never surface in overdue / due-today /
# follow-up views or reminders. Setting a lead to one of these clears its
# follow_up_date.
TERMINAL_STATUSES = set(_const.TERMINAL_STATUSES)

def _is_terminal_status(status) -> bool:
    if status is None:
        return False
    val = status.value if hasattr(status, "value") else str(status)
    return val in TERMINAL_STATUSES

class DBLead(Base):
    __tablename__ = "leads"
    
    id = Column(Integer, primary_key=True, index=True)
    lead_id = Column(String, unique=True, index=True)
    full_name = Column(String, index=True)
    email = Column(String, nullable=True)
    phone = Column(String, index=True)
    whatsapp = Column(String, nullable=True)
    country = Column(String, index=True)
    source = Column(String)
    course_interested = Column(String)
    status = Column(SQLEnum(LeadStatus), default=LeadStatus.FRESH)
    
    # AI Scoring
    ai_score = Column(Float, default=0)
    ml_score = Column(Float, nullable=True)  # ML model score
    rule_score = Column(Float, nullable=True)  # Rule-based score
    confidence = Column(Float, nullable=True)  # Prediction confidence
    scoring_method = Column(String, nullable=True)  # 'hybrid_ml' or 'rule_based'
    ai_segment = Column(SQLEnum(LeadSegment), nullable=True)
    conversion_probability = Column(Float, default=0)
    
    # Revenue
    expected_revenue = Column(Float, default=0)
    actual_revenue = Column(Float, default=0)
    
    # Follow-up
    follow_up_date = Column(DateTime, nullable=True)
    next_action = Column(Text, nullable=True)
    priority_level = Column(String, nullable=True)
    
    # Counselor
    assigned_to = Column(String, nullable=True)
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    last_contact_date = Column(DateTime, nullable=True)
    
    # AI Insights
    buying_signal_strength = Column(Float, default=0)
    primary_objection = Column(String, nullable=True)
    churn_risk = Column(Float, default=0)
    recommended_script = Column(Text, nullable=True)
    feature_importance = Column(Text, nullable=True)  # JSON string of feature importance

    # Educational qualification of the lead (e.g. MBBS, MD, BDS)
    qualification = Column(String, nullable=True)

    # Loss tracking
    loss_reason = Column(String, nullable=True)   # Why lead was lost / not interested
    loss_note = Column(Text, nullable=True)        # Free-text loss detail
    
    # Relationships
    notes = relationship("DBNote", back_populates="lead", cascade="all, delete-orphan")
    activities = relationship("DBActivity", back_populates="lead", cascade="all, delete-orphan")

class DBNote(Base):
    __tablename__ = "notes"
    
    id = Column(Integer, primary_key=True, index=True)
    lead_id = Column(Integer, ForeignKey("leads.id"))
    content = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    created_by = Column(String)  # Counselor name
    channel = Column(String, default="manual")  # call, whatsapp, email, manual
    
    lead = relationship("DBLead", back_populates="notes")

class DBActivity(Base):
    __tablename__ = "activities"
    
    id = Column(Integer, primary_key=True, index=True)
    lead_id = Column(Integer, ForeignKey("leads.id"))
    activity_type = Column(String)  # call, email, whatsapp, status_change
    description = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    created_by = Column(String)
    
    lead = relationship("DBLead", back_populates="activities")

class DBHospital(Base):
    __tablename__ = "hospitals"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, index=True)
    country = Column(String)
    city = Column(String)
    contact_person = Column(String, nullable=True)
    contact_email = Column(String, nullable=True)
    contact_phone = Column(String, nullable=True)
    collaboration_status = Column(String, default="Active")  # Active, Inactive
    courses_offered = Column(JSON)  # List of course IDs
    created_at = Column(DateTime, default=datetime.utcnow)

class DBCourse(Base):
    __tablename__ = "courses"
    
    id = Column(Integer, primary_key=True, index=True)
    course_name = Column(String, index=True)
    category = Column(String)  # Emergency Medicine, Critical Care, etc.
    duration = Column(String)  # "6 months", "1 year"
    eligibility = Column(String, nullable=True)  # "MBBS, MD/MS or Equivalent"
    price = Column(Float)
    currency = Column(String, default="INR")
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

class DBCounselor(Base):
    __tablename__ = "counselors"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, index=True)
    email = Column(String)
    phone = Column(String)
    is_active = Column(Boolean, default=True)
    specialization = Column(String, nullable=True)  # Closer, Objection Handler
    total_leads = Column(Integer, default=0)
    total_conversions = Column(Integer, default=0)
    conversion_rate = Column(Float, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

class DBUser(Base):
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String, index=True)
    email = Column(String, unique=True, index=True)
    phone = Column(String)
    password = Column(String)  # In production, use hashed passwords
    role = Column(String)  # Super Admin, Manager, Team Leader, Counselor
    reports_to = Column(Integer, ForeignKey("users.id"), nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Self-referential relationship for hierarchy
    manager = relationship("DBUser", remote_side=[id], backref="team_members")

class DBSLAConfig(Base):
    """Singleton row (id=1) — SLA thresholds configurable from the admin UI."""
    __tablename__ = "sla_config"
    id                     = Column(Integer, primary_key=True, default=1)
    first_contact_hours    = Column(Float,   default=4.0)   # hours after lead creation
    followup_response_hours= Column(Float,   default=24.0)  # hours overdue before breach
    no_activity_days       = Column(Integer, default=7)     # days silence = breach
    updated_at             = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    updated_by             = Column(String,  nullable=True)


class DBDecayConfig(Base):
    """Single-row config table (id=1) for score decay thresholds."""
    __tablename__ = "decay_config"
    id                   = Column(Integer, primary_key=True, default=1)
    enabled              = Column(Boolean, default=True)
    hot_to_warm_hours    = Column(Float,   default=48.0)   # Hot → Warm if silent for N hours
    warm_to_stale_hours  = Column(Float,   default=168.0)  # Warm → Follow Up if silent for N hours (7 days)
    score_decay_per_day  = Column(Float,   default=3.0)    # ai_score points lost per day without contact
    apply_score_decay    = Column(Boolean, default=True)
    check_interval_hours = Column(Float,   default=1.0)    # how often the bg engine fires
    updated_at           = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    updated_by           = Column(String,  nullable=True)


class DBDecayLog(Base):
    """Audit record for every lead that was downgraded by the decay engine."""
    __tablename__ = "decay_log"
    id                  = Column(Integer, primary_key=True)
    lead_id             = Column(String,  index=True)   # LEAD00001 style
    lead_name           = Column(String,  nullable=True)
    assigned_to         = Column(String,  nullable=True)
    old_status          = Column(String)
    new_status          = Column(String,  nullable=True)
    old_score           = Column(Float,   nullable=True)
    new_score           = Column(Float,   nullable=True)
    hours_since_contact = Column(Float)
    reason              = Column(String)  # hot_to_warm | warm_to_stale | score_only
    created_at          = Column(DateTime, default=datetime.utcnow)


class DBWATemplate(Base):
    """WhatsApp message templates with {{variable}} placeholders."""
    __tablename__ = "wa_templates"
    id          = Column(Integer, primary_key=True, index=True)
    name        = Column(String,  nullable=False)
    category    = Column(String,  nullable=False)   # welcome | follow_up | fee_reminder | enrollment | custom
    body        = Column(Text,    nullable=False)   # body with {{var}} tokens
    variables   = Column(Text,    nullable=True)    # JSON list of variable names
    description = Column(String,  nullable=True)
    emoji       = Column(String,  nullable=True, default="💬")
    is_active   = Column(Boolean, default=True)
    is_builtin  = Column(Boolean, default=False)    # protected — can edit body but not delete
    created_at  = Column(DateTime, default=datetime.utcnow)
    created_by  = Column(String,  nullable=True)


class DBWorkflowRule(Base):
    """Automation rules — trigger + conditions → actions."""
    __tablename__ = "workflow_rules"
    id             = Column(Integer, primary_key=True)
    name           = Column(String,  nullable=False)
    description    = Column(String,  nullable=True)
    enabled        = Column(Boolean, default=True)
    # Trigger ─ what causes evaluation
    trigger_type   = Column(String)   # time_since_contact | score_below | segment_is | created_since
    trigger_value  = Column(String)   # JSON‑encoded value (number or string)
    # Conditions ─ ALL must be true (JSON array)
    conditions     = Column(Text, default="[]")
    # Actions ─ executed in order (JSON array)
    actions        = Column(Text, default="[]")
    # Execution limits
    run_limit      = Column(Integer, default=1)      # 0=unlimited per lead
    cooldown_hours = Column(Float,   default=24.0)
    # Stats
    total_runs     = Column(Integer, default=0)
    last_run_at    = Column(DateTime, nullable=True)
    created_at     = Column(DateTime, default=datetime.utcnow)
    created_by     = Column(String,  nullable=True)


class DBWorkflowExecution(Base):
    """One row per lead per rule execution."""
    __tablename__ = "workflow_executions"
    id            = Column(Integer, primary_key=True)
    rule_id       = Column(Integer, ForeignKey("workflow_rules.id", ondelete="CASCADE"), index=True)
    rule_name     = Column(String)
    lead_id       = Column(String,  index=True)
    lead_name     = Column(String,  nullable=True)
    assigned_to   = Column(String,  nullable=True)
    actions_taken = Column(Text)    # JSON array of {type, result}
    success       = Column(Boolean, default=True)
    error_msg     = Column(String,  nullable=True)
    executed_at   = Column(DateTime, default=datetime.utcnow, index=True)


class DBChatMessage(Base):
    __tablename__ = "chat_messages"
    id = Column(Integer, primary_key=True, index=True)
    lead_db_id = Column(Integer, ForeignKey("leads.id"), index=True)
    direction = Column(String)           # "outbound" | "inbound"
    msg_type = Column(String, default="text")  # text | image | document | video | audio
    content = Column(Text, nullable=True)      # text body or caption
    media_url = Column(String, nullable=True)  # public URL for media
    filename = Column(String, nullable=True)   # original filename (documents)
    sender_name = Column(String, nullable=True)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)
    status = Column(String, default="sent")    # sent | failed | delivered | read
    interakt_id = Column(String, nullable=True)


# Create tables

# ============================================================================
# PYDANTIC MODELS (API) — moved to schemas.py, imported near the ORM models above.
# A few request models used by only one endpoint are still defined inline below.
# ============================================================================

# ============================================================================
# COUNTRY DIAL CODES
# ============================================================================

COUNTRY_DIAL_CODES: dict[str, str] = {
    'Afghanistan': '93', 'Albania': '355', 'Algeria': '213', 'Andorra': '376',
    'Angola': '244', 'Antigua and Barbuda': '1268', 'Argentina': '54', 'Armenia': '374',
    'Australia': '61', 'Austria': '43', 'Azerbaijan': '994',
    'Bahamas': '1242', 'Bahrain': '973', 'Bangladesh': '880', 'Barbados': '1246',
    'Belarus': '375', 'Belgium': '32', 'Belize': '501', 'Benin': '229',
    'Bhutan': '975', 'Bolivia': '591', 'Bosnia and Herzegovina': '387', 'Botswana': '267',
    'Brazil': '55', 'Brunei': '673', 'Bulgaria': '359', 'Burkina Faso': '226',
    'Burundi': '257', 'Cabo Verde': '238', 'Cambodia': '855', 'Cameroon': '237',
    'Canada': '1', 'Central African Republic': '236', 'Chad': '235', 'Chile': '56',
    'China': '86', 'Colombia': '57', 'Comoros': '269', 'Congo (Congo-Brazzaville)': '242',
    'Costa Rica': '506', "Côte d'Ivoire": '225', 'Croatia': '385', 'Cuba': '53',
    'Cyprus': '357', 'Czechia (Czech Republic)': '420',
    'Democratic Republic of the Congo': '243', 'Denmark': '45', 'Djibouti': '253',
    'Dominica': '1767', 'Dominican Republic': '1849',
    'Ecuador': '593', 'Egypt': '20', 'El Salvador': '503', 'Equatorial Guinea': '240',
    'Eritrea': '291', 'Estonia': '372', 'Eswatini (fmr. "Swaziland")': '268',
    'Ethiopia': '251', 'Fiji': '679', 'Finland': '358', 'France': '33',
    'Gabon': '241', 'Gambia': '220', 'Georgia': '995', 'Germany': '49',
    'Ghana': '233', 'Greece': '30', 'Grenada': '1473', 'Guatemala': '502',
    'Guinea': '224', 'Guinea-Bissau': '245', 'Guyana': '592',
    'Haiti': '509', 'Holy See': '379', 'Honduras': '504', 'Hungary': '36',
    'Iceland': '354', 'India': '91', 'Indonesia': '62', 'Iran': '98',
    'Iraq': '964', 'Ireland': '353', 'Israel': '972', 'Italy': '39',
    'Jamaica': '1876', 'Japan': '81', 'Jordan': '962',
    'Kazakhstan': '7', 'Kenya': '254', 'Kiribati': '686', 'Kuwait': '965',
    'Kyrgyzstan': '996', 'Laos': '856', 'Latvia': '371', 'Lebanon': '961',
    'Lesotho': '266', 'Liberia': '231', 'Libya': '218', 'Liechtenstein': '423',
    'Lithuania': '370', 'Luxembourg': '352', 'Madagascar': '261', 'Malawi': '265',
    'Malaysia': '60', 'Maldives': '960', 'Mali': '223', 'Malta': '356',
    'Marshall Islands': '692', 'Mauritania': '222', 'Mauritius': '230',
    'Mexico': '52', 'Micronesia': '691', 'Moldova': '373', 'Monaco': '377',
    'Mongolia': '976', 'Montenegro': '382', 'Morocco': '212',
    'Mozambique': '258', 'Myanmar (formerly Burma)': '95',
    'Namibia': '264', 'Nauru': '674', 'Nepal': '977', 'Netherlands': '31',
    'New Zealand': '64', 'Nicaragua': '505', 'Niger': '227', 'Nigeria': '234',
    'North Korea': '850', 'North Macedonia': '389', 'Norway': '47',
    'Oman': '968', 'Pakistan': '92', 'Palau': '680', 'Palestine State': '970',
    'Panama': '507', 'Papua New Guinea': '675', 'Paraguay': '595', 'Peru': '51',
    'Philippines': '63', 'Poland': '48', 'Portugal': '351', 'Qatar': '974',
    'Romania': '40', 'Russia': '7', 'Rwanda': '250',
    'Saint Kitts and Nevis': '1869', 'Saint Lucia': '1758',
    'Saint Vincent and the Grenadines': '1784', 'Samoa': '685', 'San Marino': '378',
    'Sao Tome and Principe': '239', 'Saudi Arabia': '966', 'Senegal': '221',
    'Serbia': '381', 'Seychelles': '248', 'Sierra Leone': '232', 'Singapore': '65',
    'Slovakia': '421', 'Slovenia': '386', 'Solomon Islands': '677', 'Somalia': '252',
    'South Africa': '27', 'South Korea': '82', 'South Sudan': '211', 'Spain': '34',
    'Sri Lanka': '94', 'Sudan': '249', 'Suriname': '597', 'Sweden': '46',
    'Switzerland': '41', 'Syria': '963', 'Tajikistan': '992', 'Tanzania': '255',
    'Thailand': '66', 'Timor-Leste': '670', 'Togo': '228', 'Tonga': '676',
    'Trinidad and Tobago': '1868', 'Tunisia': '216', 'Turkey': '90',
    'Turkmenistan': '993', 'Tuvalu': '688', 'Uganda': '256', 'Ukraine': '380',
    'United Arab Emirates': '971', 'United Kingdom': '44',
    'United States of America': '1', 'Uruguay': '598', 'Uzbekistan': '998',
    'Vanuatu': '678', 'Venezuela': '58', 'Vietnam': '84',
    'Yemen': '967', 'Zambia': '260', 'Zimbabwe': '263',
}


def normalize_phone(phone: str, country: str = None) -> str:
    """Return E.164-formatted phone number (+<dialcode><number>).
    - Strips all non-digit characters (except a leading +).
    - If number already starts with +, just clean and return.
    - Otherwise, if country dial code is known and number doesn't already
      start with those digits, prepend the dial code.
    """
    if not phone:
        return phone
    phone = str(phone).strip()
    digits = re.sub(r'[^0-9]', '', phone)
    if not digits:
        return phone
    # Already in E.164
    if phone.startswith('+'):
        return '+' + digits
    dial = COUNTRY_DIAL_CODES.get(country or '', '')
    if dial and not digits.startswith(dial):
        return f'+{dial}{digits}'
    return f'+{digits}'


# ============================================================================
# VALUE NORMALIZATION FOR IMPORTS
# ============================================================================

def normalize_lead_values(lead_data: dict) -> dict:
    """Normalize imported lead values to match CRM standards (case-insensitive matching)"""
    
    # Status normalization — aliases live in constants.STATUS_ALIASES
    status_map = _const.STATUS_ALIASES
    
    # Country normalization - common variations
    # Comprehensive ISO-2 code + common abbreviation → full country name mapping
    # Covers all 195 UN-recognized countries plus Indian states → India
    country_map = {
        # India
        'in': 'India', 'ind': 'India', 'india': 'India',
        # Indian states & cities → India
        'maharashtra': 'India', 'maharastra': 'India', 'bihar': 'India',
        'karnataka': 'India', 'uttar pradesh': 'India', 'up': 'India',
        'west bengal': 'India', 'punjab': 'India', 'madhya pradesh': 'India',
        'mp': 'India', 'tamilnadu': 'India', 'tamil nadu': 'India',
        'kerala': 'India', 'keralam': 'India', 'gujarat': 'India', 'gujrat': 'India',
        'andhra pradesh': 'India', 'assam': 'India', 'haryana': 'India',
        'jharkhand': 'India', 'rajasthan': 'India', 'telangana': 'India',
        'telengana': 'India', 'uttrakhand': 'India', 'himachal pradesh': 'India',
        'chhattisgarh': 'India', 'jammu and kashmir': 'India', 'j&k': 'India',
        'h.p': 'India', 'mh': 'India', 'as': 'India',
        # ISO-2 → full name
        'af': 'Afghanistan',
        'al': 'Albania',
        'dz': 'Algeria',
        'ad': 'Andorra',
        'ao': 'Angola',
        'ag': 'Antigua and Barbuda',
        'ar': 'Argentina',
        'am': 'Armenia',
        'au': 'Australia',
        'at': 'Austria',
        'az': 'Azerbaijan',
        'bs': 'Bahamas',
        'bh': 'Bahrain',
        'bd': 'Bangladesh',
        'bb': 'Barbados',
        'by': 'Belarus',
        'be': 'Belgium',
        'bz': 'Belize',
        'bj': 'Benin',
        'bt': 'Bhutan',
        'bo': 'Bolivia',
        'ba': 'Bosnia and Herzegovina',
        'bw': 'Botswana',
        'br': 'Brazil',
        'bn': 'Brunei',
        'bg': 'Bulgaria',
        'bf': 'Burkina Faso',
        'bi': 'Burundi',
        'cv': 'Cabo Verde',
        'kh': 'Cambodia',
        'cm': 'Cameroon',
        'ca': 'Canada',
        'cf': 'Central African Republic',
        'td': 'Chad',
        'cl': 'Chile',
        'cn': 'China',
        'co': 'Colombia',
        'km': 'Comoros',
        'cg': 'Congo (Congo-Brazzaville)',
        'cr': 'Costa Rica',
        "ci": "Côte d'Ivoire",
        'ivory coast': "Côte d'Ivoire",
        'hr': 'Croatia',
        'cu': 'Cuba',
        'cy': 'Cyprus',
        'cz': 'Czechia (Czech Republic)',
        'czech republic': 'Czechia (Czech Republic)',
        'cd': 'Democratic Republic of the Congo',
        'democratic republic of congo': 'Democratic Republic of the Congo',
        'dk': 'Denmark',
        'dj': 'Djibouti',
        'dm': 'Dominica',
        'do': 'Dominican Republic',
        'ec': 'Ecuador',
        'eg': 'Egypt',
        'sv': 'El Salvador',
        'gq': 'Equatorial Guinea',
        'er': 'Eritrea',
        'ee': 'Estonia',
        'sz': 'Eswatini (fmr. "Swaziland")',
        'et': 'Ethiopia',
        'fj': 'Fiji',
        'fi': 'Finland',
        'fr': 'France',
        'ga': 'Gabon',
        'gm': 'Gambia',
        'ge': 'Georgia',
        'de': 'Germany',
        'gh': 'Ghana',
        'gr': 'Greece',
        'gd': 'Grenada',
        'gt': 'Guatemala',
        'gn': 'Guinea',
        'gw': 'Guinea-Bissau',
        'gy': 'Guyana',
        'ht': 'Haiti',
        'va': 'Holy See',
        'vatican city': 'Holy See',
        'hn': 'Honduras',
        'hu': 'Hungary',
        'is': 'Iceland',
        'id': 'Indonesia',
        'ir': 'Iran',
        'iq': 'Iraq',
        'ie': 'Ireland',
        'il': 'Israel',
        'it': 'Italy',
        'jm': 'Jamaica',
        'jp': 'Japan',
        'jo': 'Jordan',
        'kz': 'Kazakhstan',
        'ke': 'Kenya',
        'ki': 'Kiribati',
        'kw': 'Kuwait',
        'kg': 'Kyrgyzstan',
        'la': 'Laos',
        'lv': 'Latvia',
        'lb': 'Lebanon',
        'ls': 'Lesotho',
        'lr': 'Liberia',
        'ly': 'Libya',
        'li': 'Liechtenstein',
        'lt': 'Lithuania',
        'lu': 'Luxembourg',
        'mg': 'Madagascar',
        'mw': 'Malawi',
        'my': 'Malaysia',
        'mv': 'Maldives',
        'ml': 'Mali',
        'mt': 'Malta',
        'mh': 'Marshall Islands',
        'mr': 'Mauritania',
        'mu': 'Mauritius',
        'mx': 'Mexico',
        'fm': 'Micronesia',
        'md': 'Moldova',
        'mc': 'Monaco',
        'mn': 'Mongolia',
        'me': 'Montenegro',
        'ma': 'Morocco',
        'mz': 'Mozambique',
        'mm': 'Myanmar (formerly Burma)',
        'myanmar': 'Myanmar (formerly Burma)',
        'na': 'Namibia',
        'nr': 'Nauru',
        'np': 'Nepal',
        'nl': 'Netherlands',
        'nz': 'New Zealand',
        'ni': 'Nicaragua',
        'ne': 'Niger',
        'ng': 'Nigeria',
        'kp': 'North Korea',
        'mk': 'North Macedonia',
        'no': 'Norway',
        'om': 'Oman',
        'pk': 'Pakistan',
        'pw': 'Palau',
        'ps': 'Palestine State',
        'palestine': 'Palestine State',
        'pa': 'Panama',
        'pg': 'Papua New Guinea',
        'py': 'Paraguay',
        'pe': 'Peru',
        'ph': 'Philippines',
        'pl': 'Poland',
        'pt': 'Portugal',
        'qa': 'Qatar',
        'ro': 'Romania',
        'ru': 'Russia',
        'rw': 'Rwanda',
        'kn': 'Saint Kitts and Nevis',
        'lc': 'Saint Lucia',
        'vc': 'Saint Vincent and the Grenadines',
        'ws': 'Samoa',
        'sm': 'San Marino',
        'st': 'Sao Tome and Principe',
        'sa': 'Saudi Arabia',
        'sn': 'Senegal',
        'rs': 'Serbia',
        'sc': 'Seychelles',
        'sl': 'Sierra Leone',
        'sg': 'Singapore',
        'sk': 'Slovakia',
        'si': 'Slovenia',
        'sb': 'Solomon Islands',
        'so': 'Somalia',
        'za': 'South Africa',
        'kr': 'South Korea',
        'ss': 'South Sudan',
        'es': 'Spain',
        'lk': 'Sri Lanka',
        'sri': 'Sri Lanka',
        'sd': 'Sudan',
        'sr': 'Suriname',
        'se': 'Sweden',
        'ch': 'Switzerland',
        'sy': 'Syria',
        'syrian arab republic': 'Syria',
        'tj': 'Tajikistan',
        'tz': 'Tanzania',
        'th': 'Thailand',
        'tl': 'Timor-Leste',
        'tg': 'Togo',
        'to': 'Tonga',
        'tt': 'Trinidad and Tobago',
        'tn': 'Tunisia',
        'tr': 'Turkey',
        'tm': 'Turkmenistan',
        'tv': 'Tuvalu',
        'ug': 'Uganda',
        'ua': 'Ukraine',
        'ae': 'United Arab Emirates',
        'uae': 'United Arab Emirates',
        'united arab emirates': 'United Arab Emirates',
        'gb': 'United Kingdom',
        'uk': 'United Kingdom',
        'united kingdom': 'United Kingdom',
        'us': 'United States of America',
        'usa': 'United States of America',
        'united states': 'United States of America',
        'united states of america': 'United States of America',
        'uy': 'Uruguay',
        'uz': 'Uzbekistan',
        'vu': 'Vanuatu',
        've': 'Venezuela',
        'vn': 'Vietnam',
        'ye': 'Yemen',
        'zm': 'Zambia',
        'zw': 'Zimbabwe',
    }
    
    # Source normalization
    source_map = {
        'facebook': 'Facebook',
        'fb': 'Facebook',
        'import': 'Import',
        'website': 'Website',
        'referral': 'Referral',
        'google': 'Google',
        'instagram': 'Instagram',
        'ig': 'Instagram',
        'linkedin': 'LinkedIn',
        'whatsapp': 'WhatsApp',
        'wa': 'WhatsApp',
    }
    
    normalized = lead_data.copy()
    
    # Normalize status
    if 'status' in normalized and normalized['status']:
        status_lower = str(normalized['status']).lower().strip()
        normalized['status'] = status_map.get(status_lower, normalized['status'])
    
    # Normalize country
    if 'country' in normalized and normalized['country']:
        country_lower = str(normalized['country']).lower().strip()
        normalized['country'] = country_map.get(country_lower, normalized['country'].title())
    
    # Normalize source
    if 'source' in normalized and normalized['source']:
        source_lower = str(normalized['source']).lower().strip()
        normalized['source'] = source_map.get(source_lower, normalized['source'].title())
    
    # Normalize phone & whatsapp → E.164
    _country_for_phone = normalized.get('country', '')
    if normalized.get('phone'):
        normalized['phone'] = normalize_phone(normalized['phone'], _country_for_phone)
    if normalized.get('whatsapp'):
        normalized['whatsapp'] = normalize_phone(normalized['whatsapp'], _country_for_phone)
    elif normalized.get('phone'):
        normalized['whatsapp'] = normalized['phone']

    # Normalize course name → canonical Fellowship name
    if normalized.get('course_interested'):
        raw = normalized['course_interested'].strip()
        # Try exact canonical match first
        if raw in VALID_COURSE_NAMES:
            normalized['course_interested'] = raw
        else:
            # Try lowercase lookup in the normalisation map
            looked_up = COURSE_NAME_MAP.get(raw.lower().replace('_', ' '))
            if looked_up:
                normalized['course_interested'] = looked_up
            else:
                # Keep the value but clean underscores/dashes and title-case it
                normalized['course_interested'] = raw.replace('_', ' ').strip()
    
    # Normalize qualification → canonical value
    _QUALIFICATION_MAP = {
        'mbbs': 'MBBS', 'fmge': 'FMGE', 'md': 'MD', 'ms': 'MS',
        'dnb': 'DNB', 'dm': 'DM', 'mch': 'Mch', 'm.ch': 'Mch',
        'bams': 'BAMS', 'bums': 'BUMS', 'bhms': 'BHMS', 'bsms': 'BSMS',
        'bnys': 'BNYS', 'bds': 'BDS', 'mds': 'MDS', 'bpt': 'BPT', 'mpt': 'MPT',
        'pharm d': 'PHARM D', 'pharm.d': 'PHARM D', 'pharmd': 'PHARM D', 'd.pharm': 'PHARM D',
        'others': 'OTHERS', 'other': 'OTHERS',
        # legacy aliases → OTHERS
        'b.pharm': 'OTHERS', 'm.pharm': 'OTHERS', 'bsc nursing': 'OTHERS',
        'msc nursing': 'OTHERS', 'dmlt': 'OTHERS', 'bmlt': 'OTHERS',
        'bot': 'OTHERS', 'mot': 'OTHERS', 'bsc mlt': 'OTHERS', 'msc mlt': 'OTHERS',
    }
    if normalized.get('qualification'):
        q_lower = str(normalized['qualification']).strip().lower()
        normalized['qualification'] = _QUALIFICATION_MAP.get(q_lower, 'OTHERS')

    # Normalize counselor name (title case)
    if 'assigned_to' in normalized and normalized['assigned_to']:
        normalized['assigned_to'] = normalized['assigned_to'].strip().title()
    
    # Normalize full name (title case)
    if 'full_name' in normalized and normalized['full_name']:
        normalized['full_name'] = normalized['full_name'].strip().title()
    
    return normalized

# ============================================================================
# AI SCORING ENGINE
# ============================================================================

class AILeadScorer:
    """AI-powered lead scoring engine with ML + NLP hybrid intelligence"""
    
    # v4 feature schema — must exactly match lead-ai/scripts/06_train_model_v4.py
    ML_FEATURE_NAMES = [
        'country', 'source', 'course_interested', 'qualification', 'assigned_to',
        'lead_age_days', 'days_since_last_contact', 'notes_count', 'avg_note_length',
        'buying_signal_strength', 'has_objection', 'churn_risk', 'urgency_high',
        'has_email', 'has_whatsapp',
        'total_activities', 'call_count', 'whatsapp_count', 'email_count',
        'status_change_count', 'distinct_activity_types', 'first_response_hours',
        'days_since_last_activity', 'activity_velocity',
    ]
    ML_CATEGORICAL_FEATURES = ['country', 'source', 'course_interested', 'qualification', 'assigned_to']

    def __init__(self):
        # CatBoostClassifier.predict_proba is not thread-safe for concurrent calls
        # on the same instance (observed: "deque mutated during iteration" under
        # concurrent load). Scoring runs as a FastAPI BackgroundTask, so concurrent
        # calls are a real scenario whenever multiple notes are added around the
        # same time — serialize access to the shared model instance.
        self._ml_lock = threading.Lock()
        # Load latest trained CatBoost model. v4 replaces v2, which was trained on a
        # 44-feature schema from a different, older CRM and could never receive valid
        # input here — it threw "Invalid type for cat_feature" on every call and
        # silently fell back to rule-based scoring, forever, in production.
        model_path = Path(__file__).parent.parent.parent / 'models' / 'lead_conversion_model_v4_latest.cbm'
        metadata_path = Path(__file__).parent.parent.parent / 'models' / 'model_metadata_v4_latest.json'
        if model_path.exists():
            try:
                from catboost import CatBoostClassifier
                self.model = CatBoostClassifier()
                self.model.load_model(str(model_path))
                self.has_model = True
                auc_note = ""
                if metadata_path.exists():
                    try:
                        meta = json.loads(metadata_path.read_text())
                        auc = meta.get('metrics', {}).get('catboost_mean_auc_cv')
                        n_folds = meta.get('metrics', {}).get('n_folds_evaluated')
                        if auc is not None:
                            auc_note = f" (cross-validated AUC: {auc:.2f} over {n_folds} folds — honest estimate, not a guarantee)"
                    except Exception:
                        pass
                logger.info(f"✅ ML Model (v4) loaded successfully{auc_note}", extra={"system": "ml"})
            except Exception as e:
                logger.error("⚠️ Failed to load ML model: {}", e, extra={"system": "ml"})
                self.has_model = False
        else:
            logger.warning("⚠️ ML model not found, using rule-based scoring only", extra={"system": "ml"})
            self.has_model = False

        self.course_prices = {}  # Will be populated from DB
    
    def load_course_prices(self):
        """Load course prices for revenue calculation (uses cache) - SUPABASE ONLY"""
        self.course_prices = get_cached_course_prices()
    
    def score_lead(self, lead: DBLead, notes: List[DBNote], activities: List[DBActivity] = None) -> Dict[str, Any]:
        """Score a lead using hybrid ML + Rule-based intelligence"""
        activities = activities or []

        # Analyze conversation with NLP
        conversation_analysis = self._analyze_conversation(notes)

        # Calculate scores
        rule_score = self._calculate_rule_based_score(lead, conversation_analysis)
        if self.has_model:
            # HYBRID APPROACH: 70% ML + 30% Rules — falls back to pure rule-based
            # if the ML prediction itself fails (e.g. feature schema mismatch)
            ml_score, ml_confidence, feature_importance = self._calculate_ml_score(lead, notes, conversation_analysis, activities)
            if ml_score is not None:
                final_score = (ml_score * 0.7) + (rule_score * 0.3)
                scoring_method = 'hybrid_ml'
                confidence = ml_confidence
            else:
                final_score = rule_score
                scoring_method = 'rule_based'
                confidence = 0.75
        else:
            # No model loaded — pure rule-based
            final_score = rule_score
            ml_score = None
            feature_importance = None
            scoring_method = 'rule_based'
            confidence = 0.75
        
        # Determine segment
        segment = self._determine_segment(final_score, conversation_analysis)
        
        # Calculate expected revenue (guard against None course_price)
        course_price = self.course_prices.get(lead.course_interested, 50000)
        if not course_price or not isinstance(course_price, (int, float)):
            course_price = 50000
        expected_revenue = course_price * (final_score / 100)
        
        # Generate recommendations
        recommendations = self._generate_recommendations(
            lead, final_score, conversation_analysis
        )
        
        return {
            'ai_score': round(final_score, 2),
            'ml_score': round(ml_score, 2) if ml_score else None,
            'rule_score': round(rule_score, 2),
            'confidence': round(confidence, 3),
            'scoring_method': scoring_method,
            'ai_segment': segment,
            'conversion_probability': round(final_score / 100, 3),
            'expected_revenue': round(expected_revenue, 2),
            'buying_signal_strength': conversation_analysis['buying_strength'],
            'primary_objection': conversation_analysis['primary_objection'],
            'churn_risk': round(conversation_analysis['churn_risk'], 3),
            'next_action': recommendations['next_action'],
            'priority_level': recommendations['priority'],
            'recommended_script': recommendations['script'],
            'follow_up_date': recommendations['follow_up_date'],
            'feature_importance': feature_importance
        }
    
    def _calculate_ml_score(self, lead: DBLead, notes: List[DBNote], conversation: Dict, activities: List[DBActivity] = None) -> tuple:
        """Calculate ML-based score using the trained v4 CatBoost model."""
        try:
            features = self._extract_ml_features(lead, notes, conversation, activities or [])

            # CatBoost accepts a plain feature row directly (categorical columns as
            # strings) since it remembers which indices were categorical at train
            # time — no Pool wrapper needed for a single-row prediction. Calls are
            # serialized: predict_proba is not thread-safe under concurrent use.
            with self._ml_lock:
                prediction_proba = self.model.predict_proba([features])[0]
                raw_importance = self.model.get_feature_importance()

            ml_score = prediction_proba[1] * 100  # Probability of conversion * 100

            # Confidence based on probability distance from 0.5
            confidence = abs(prediction_proba[1] - 0.5) * 2  # 0 to 1 scale

            # Real per-model feature importance (not per-lead — CatBoost's
            # PredictionValuesChange is a global measure), normalized to fractions
            # of the top 5 drivers so the UI can show relative weight.
            ranked = sorted(zip(self.ML_FEATURE_NAMES, raw_importance), key=lambda x: -x[1])[:5]
            total = sum(v for _, v in ranked) or 1
            feature_importance = {name: round(v / total, 3) for name, v in ranked}

            return ml_score, confidence, feature_importance

        except Exception as e:
            logger.warning("ML prediction failed, falling back to rule-based: {}", e, extra={"system": "ml"})
            return None, None, None

    def _extract_ml_features(self, lead: DBLead, notes: List[DBNote], conversation: Dict, activities: List[DBActivity] = None) -> list:
        """Extract features for ML model prediction. Must exactly match the
        feature engineering in lead-ai/scripts/06_train_model_v4.py — any
        divergence here is train/serve skew and silently degrades predictions."""
        activities = activities or []

        notes_count = len(notes)
        lead_age_days = (datetime.utcnow() - lead.created_at).days if lead.created_at else 0
        days_since_last_contact = min(
            (datetime.utcnow() - lead.last_contact_date).days if lead.last_contact_date else 999, 999
        )
        avg_note_length = sum(len(n.content or '') for n in notes) / max(notes_count, 1)

        act_types = [(a.activity_type or '') for a in activities]
        act_times = sorted([a.created_at for a in activities if a.created_at])
        total_activities = len(activities)
        call_count = sum(1 for t in act_types if 'call' in t.lower())
        whatsapp_count = sum(1 for t in act_types if 'whatsapp' in t.lower())
        email_count = sum(1 for t in act_types if 'email' in t.lower())
        status_change_count = sum(1 for t in act_types if 'status' in t.lower())
        distinct_activity_types = len(set(act_types))
        if act_times and lead.created_at:
            first_response_hours = max(0, min((act_times[0] - lead.created_at).total_seconds() / 3600, 999))
        else:
            first_response_hours = 999
        days_since_last_activity = min((datetime.utcnow() - act_times[-1]).days, 999) if act_times else 999
        activity_velocity = total_activities / max(lead_age_days, 1)

        row = {
            'country': (getattr(lead, 'country', None) or 'Unknown').strip(),
            'source': (getattr(lead, 'source', None) or 'Unknown').strip(),
            'course_interested': (getattr(lead, 'course_interested', None) or 'Unknown').strip(),
            'qualification': (getattr(lead, 'qualification', None) or 'Unknown').strip() or 'Unknown',
            'assigned_to': (getattr(lead, 'assigned_to', None) or 'Unassigned').strip(),
            'lead_age_days': lead_age_days,
            'days_since_last_contact': days_since_last_contact,
            'notes_count': notes_count,
            'avg_note_length': avg_note_length,
            'buying_signal_strength': conversation['buying_strength'],
            'has_objection': 1 if conversation['primary_objection'] else 0,
            'churn_risk': conversation['churn_risk'],
            'urgency_high': 1 if conversation['urgency'] == 'high' else 0,
            'has_email': 1 if getattr(lead, 'email', None) else 0,
            'has_whatsapp': 1 if getattr(lead, 'whatsapp', None) else 0,
            'total_activities': total_activities,
            'call_count': call_count,
            'whatsapp_count': whatsapp_count,
            'email_count': email_count,
            'status_change_count': status_change_count,
            'distinct_activity_types': distinct_activity_types,
            'first_response_hours': first_response_hours,
            'days_since_last_activity': days_since_last_activity,
            'activity_velocity': activity_velocity,
        }
        return [row[name] for name in self.ML_FEATURE_NAMES]
    
    def _calculate_rule_based_score(self, lead: DBLead, conversation: Dict) -> float:
        """Calculate rule-based AI score (original logic)"""
        score = 50.0  # Base score
        
        # Conversation intelligence (40% weight)
        score += conversation['buying_strength'] * 0.4
        
        # Recency (20% weight)
        if lead.last_contact_date:
            days_ago = (datetime.utcnow() - lead.last_contact_date).days
            if days_ago <= 1:
                score += 20
            elif days_ago <= 3:
                score += 15
            elif days_ago <= 7:
                score += 10
            elif days_ago <= 14:
                score += 5
        
        # Engagement (20% weight)
        note_count = len(lead.notes) if hasattr(lead, 'notes') else 0
        score += min(20, note_count * 3)
        
        # Penalties
        score -= conversation['churn_risk'] * 30
        if conversation['primary_objection'] in ['price', 'competitor']:
            score -= 10
        
        return max(0, min(100, score))
    
    def _analyze_conversation(self, notes: List[DBNote]) -> Dict[str, Any]:
        """Analyze conversation for buying signals and objections"""
        
        if not notes:
            return {
                'buying_strength': 0,
                'primary_objection': None,
                'churn_risk': 0,
                'urgency': 'low'
            }
        
        all_text = " ".join([note.content.lower() for note in notes])
        
        # Buying signals
        buying_patterns = [
            (r'\b(ready to|want to|will)\s+(pay|enroll|join|register)\b', 40),
            (r'\bhow (much|to pay|payment)\b', 30),
            (r'\bwhen (can i|do i) start\b', 35),
            (r'\bsend (payment|fee) details\b', 45),
            (r'\b(yes|sure),?\s+i\'?ll (join|enroll)\b', 50),
            (r'\b(interested|considering)\b', 20),
            (r'\btell me (more )?about\b', 15),
        ]
        
        buying_strength = 0
        for pattern, score in buying_patterns:
            if re.search(pattern, all_text, re.IGNORECASE):
                buying_strength += score
        buying_strength = min(100, buying_strength)
        
        # Objections
        objection_patterns = {
            'price': [r'\bexpensive|costly|high (price|fee)\b', r'\bcan\'?t afford\b', r'\bdiscount\b'],
            'time': [r'\bno time|too busy\b', r'\blater|next month\b'],
            'competitor': [r'\bother (course|institute)\b', r'\bcomparing\b'],
            'quality': [r'\bworth it|good\b', r'\breviews|testimonials\b'],
        }
        
        primary_objection = None
        for obj_type, patterns in objection_patterns.items():
            for pattern in patterns:
                if re.search(pattern, all_text, re.IGNORECASE):
                    primary_objection = obj_type
                    break
            if primary_objection:
                break
        
        # Churn risk
        churn_patterns = [
            r'\bnot interested\b',
            r'\bdon\'?t (want|need)\b',
            r'\balready (joined|enrolled)\b',
        ]
        churn_risk = 0
        for pattern in churn_patterns:
            if re.search(pattern, all_text, re.IGNORECASE):
                churn_risk += 0.3
        churn_risk = min(1.0, churn_risk)
        
        # Urgency
        urgency_patterns = [r'\burgent|asap|immediately\b', r'\btoday|tomorrow\b']
        urgency = 'high' if any(re.search(p, all_text, re.IGNORECASE) for p in urgency_patterns) else 'medium'
        
        return {
            'buying_strength': buying_strength,
            'primary_objection': primary_objection,
            'churn_risk': churn_risk,
            'urgency': urgency
        }
    
    def _determine_segment(self, score: float, conversation: Dict) -> LeadSegment:
        """Determine lead segment"""
        
        # Override with conversation signals
        if conversation['buying_strength'] > 70:
            return LeadSegment.HOT
        
        if conversation['churn_risk'] > 0.7:
            return LeadSegment.JUNK
        
        # Score-based
        if score >= 75:
            return LeadSegment.HOT
        elif score >= 50:
            return LeadSegment.WARM
        elif score >= 25:
            return LeadSegment.COLD
        else:
            return LeadSegment.JUNK
    
    def _generate_recommendations(self, lead: DBLead, score: float, 
                                 conversation: Dict) -> Dict[str, Any]:
        """Generate actionable recommendations"""
        
        now = datetime.utcnow()
        
        if conversation['buying_strength'] > 70:
            return {
                'next_action': '🔥 URGENT: Send payment details NOW - High purchase intent',
                'priority': 'P0 - Immediate',
                'script': f"Hi {lead.full_name}, I'm sending the payment details for {lead.course_interested}. Start date is confirmed. Any questions?",
                'follow_up_date': now + timedelta(minutes=15)
            }
        
        elif conversation['primary_objection'] == 'price':
            return {
                'next_action': '💰 Address pricing - Explain value + offer payment plan',
                'priority': 'P1 - High',
                'script': f"Hi {lead.full_name}, I understand the investment. Let me show you the ROI and flexible payment options we have.",
                'follow_up_date': now + timedelta(hours=4)
            }
        
        elif score >= 50:
            return {
                'next_action': '📞 Schedule follow-up call',
                'priority': 'P2 - Medium',
                'script': f"Hi {lead.full_name}, following up on {lead.course_interested}. When's a good time to discuss?",
                'follow_up_date': now + timedelta(days=2)
            }
        
        else:
            return {
                'next_action': '📱 Add to WhatsApp nurture campaign',
                'priority': 'P3 - Low',
                'script': 'Automated nurture sequence',
                'follow_up_date': now + timedelta(days=7)
            }

# Initialize AI scorer
ai_scorer = AILeadScorer()

# ============================================================================
# DEPENDENCY
# get_db is defined in deps.py and re-exported here so route handlers that
# already import it from main continue to work during the migration.
# ============================================================================

# Stub function to prevent NameError during import
# This allows endpoints with db: Session = Depends(get_db) to be defined
# They will fail with 500 when called, but the app will start
def get_db():
    """Stub function - local database not supported"""
    from fastapi import HTTPException
    raise HTTPException(
        status_code=500, 
        detail="Local database not supported. This endpoint needs conversion to Supabase."
    )

# ============================================================================
# API ENDPOINTS - AUTHENTICATION
# ============================================================================

class LoginRequest(BaseModel):
    username: str  # email used as username
    password: str

@app.post("/api/auth/login")
@limiter.limit("10/minute")  # Brute-force protection: max 10 login attempts per minute per IP
def login(request: Request, body: LoginRequest):
    """Login with username (email) and password - validates against Supabase users table"""
    
    
    user = supabase_data.get_user_by_email(body.username)

    # Test/local fallback when user only exists in local SQLAlchemy DB.
    if not user:
        try:
            db_url = os.getenv("DATABASE_URL")
            if db_url:
                resolved_db_url = db_url
                if db_url.startswith("sqlite:///./"):
                    db_file = db_url.replace("sqlite:///./", "", 1)
                    db_abs_path = Path(__file__).resolve().parent / db_file
                    resolved_db_url = f"sqlite:///{db_abs_path}"

                local_engine = create_engine(
                    resolved_db_url,
                    connect_args={"check_same_thread": False} if resolved_db_url.startswith("sqlite") else {},
                )
                LocalSession = sessionmaker(bind=local_engine, autoflush=False, autocommit=False)
                db = LocalSession()
                try:
                    local_user = db.query(DBUser).filter(DBUser.email == body.username).first()
                    if local_user:
                        user = {
                            "id": local_user.id,
                            "full_name": local_user.full_name,
                            "email": local_user.email,
                            "phone": local_user.phone,
                            "password": local_user.password,
                            "role": local_user.role,
                            "is_active": bool(local_user.is_active),
                        }
                finally:
                    db.close()
        except Exception as e:
            logger.warning("Local SQLite fallback lookup failed during login for {}: {}", body.username, e)
            user = None

    if not user:
        raise HTTPException(status_code=401, detail="Invalid username or password")

    if not user.get('is_active', True):
        raise HTTPException(status_code=401, detail="Account is inactive")

    # Verify password using raw bcrypt
    password_valid = False
    user_password = user.get('password', '')
    if user_password:
        if user_password.startswith('$2b$') or user_password.startswith('$2a$'):
            try:
                import bcrypt as _bcrypt
                password_valid = _bcrypt.checkpw(
                    body.password.encode('utf-8'),
                    user_password.encode('utf-8')
                )
            except Exception:
                password_valid = verify_password(body.password, user_password)
        else:
            # plain text password (legacy)
            password_valid = (user_password == body.password)

    if not password_valid:
        raise HTTPException(status_code=401, detail="Invalid username or password")

    access_token = create_access_token({"sub": user.get('email'), "role": user.get('role')})

    return {
        "success": True,
        "access_token": access_token,
        "token_type": "bearer",
        "user": {
            "id": user.get('id'),
            "full_name": user.get('full_name'),
            "email": user.get('email'),
            "role": user.get('role'),
            "phone": user.get('phone'),
            "is_active": user.get('is_active', True),
            "departments": user.get('departments') or [],
            "page_grants": user.get('page_grants') or [],
            "rank": rbac.role_rank(user.get('role')),
            "permissions": sorted(rbac.permissions_for(user.get('role'))),
        }
    }

@app.post("/api/auth/logout")
def logout():
    """Logout - client should clear stored user data"""
    return {"success": True, "message": "Logged out successfully"}


@app.get("/api/auth/me")
def get_me(current_user: dict = Depends(current_active_user)):
    """Return the CURRENT, LIVE identity + effective permissions for the
    caller. The frontend should call this on load and after any navigation
    that matters, and drive its UI from `permissions` here rather than from
    a role string baked into a stale token."""
    role = current_user.get("role")
    return {
        "id": current_user.get("id"),
        "full_name": current_user.get("full_name"),
        "email": current_user.get("email"),
        "role": role,
        "is_active": current_user.get("is_active", True),
        "reports_to": current_user.get("reports_to"),
        "departments": current_user.get("departments") or [],
        "page_grants": current_user.get("page_grants") or [],
        "rank": rbac.role_rank(role),
        "permissions": sorted(rbac.permissions_for(role)),
    }

# ============================================================================
# ROOT & HEALTH CHECK ENDPOINTS
# ============================================================================

@app.get("/")
def root():
    """Root endpoint - API information"""
    return {
        "name": "Medical Education CRM API",
        "version": "1.0.0",
        "status": "running",
        "docs": "/docs",
        "health": "/health"
    }

# ============================================================================
# API ENDPOINTS - LEADS
# ============================================================================

@app.post("/api/leads", response_model=LeadResponse)
def create_lead(lead: LeadCreate, background_tasks: BackgroundTasks, request: Request,
                      allow_duplicate: bool = False, _ingest_channel: str = "manual"):
    """Create a new lead with AI scoring - SUPABASE ONLY.

    Repeat-safe: if the phone or email already belongs to an existing lead the
    submission is recorded on that lead (kept with its original owner) instead
    of creating a competing row. Managers/Admins can force a new row with
    ?allow_duplicate=true.
    """

    _actor = _get_request_user(request)
    _actor_role = (_actor or {}).get("role")
    _actor_name = (_actor or {}).get("full_name")

    # Auto-assign to counselor if they are creating the lead
    _counselor_name = _get_counselor_name(request)
    if _counselor_name:
        lead.assigned_to = _counselor_name  # Override assigned_to for counselors

    # ---- repeated-lead detection -------------------------------------------
    _force_new = bool(allow_duplicate) and rbac.has_permission(_actor_role or "", P.ASSIGN_LEAD)
    if not _force_new:
        _existing, _meta = repeat_leads.find_canonical_lead(lead.phone, lead.email)
        if _existing:
            reg = repeat_leads.register_incoming_lead(
                {
                    "full_name": lead.full_name, "phone": lead.phone, "email": lead.email,
                    "source": lead.source, "country": lead.country,
                    "course_interested": lead.course_interested,
                    "utm_source": lead.utm_source, "utm_medium": lead.utm_medium,
                    "utm_campaign": lead.utm_campaign,
                    "note": f"Re-submitted via CRM new-lead form by {_actor_name or 'unknown'}",
                },
                channel=_ingest_channel, actor_name=_actor_name, actor_role=_actor_role,
            )
            invalidate_cache(LEAD_CACHE)
            invalidate_cache(STATS_CACHE)
            _fresh = reg.get("lead") or _existing
            return JSONResponse(status_code=200, content={
                "repeated": True,
                "action": reg.get("action"),          # "repeat" | "blocked"
                "matched_on": reg.get("matched_on"),
                "needs_review": reg.get("needs_review"),
                "owner": reg.get("owner"),
                "submission_count": (reg.get("submission") or {}).get("submission_count"),
                "sequence_no": (reg.get("submission") or {}).get("sequence_no"),
                "message": reg.get("message"),
                "lead_id": _fresh.get("lead_id"),
                "lead": jsonable_encoder(_fresh),
            })

    # Normalize input values to match CRM standards
    normalized = normalize_lead_values({
        'full_name': lead.full_name,
        'country': lead.country,
        'source': lead.source,
        'course_interested': lead.course_interested,
        'assigned_to': lead.assigned_to,
        'status': lead.status.value if hasattr(lead.status, 'value') else lead.status if lead.status else 'Fresh'
    })

    # Generate a collision-safe unique lead ID using timestamp + random suffix
    import uuid as _uuid
    _ts = datetime.utcnow().strftime("%y%m%d%H%M%S")
    _rand = _uuid.uuid4().hex[:4].upper()
    lead_id = f"LEAD{_ts}{_rand}"

    # Build a temporary object just for AI scoring (not persisted)
    db_lead = DBLead(
        lead_id=lead_id,
        full_name=normalized['full_name'],
        email=lead.email if lead.email else None,
        phone=lead.phone,
        whatsapp=lead.whatsapp or lead.phone,
        country=normalized['country'],
        source=normalized['source'],
        course_interested=normalized['course_interested'],
        assigned_to=normalized.get('assigned_to'),
        status=LeadStatus(normalized['status'])  # Use normalized status
    )

    # AI scoring (load prices from Supabase)
    try:
        # Get courses from Supabase for pricing
        courses = supabase_data.get_courses()
        # Create a dict for ai_scorer to use
        ai_scorer.course_prices = {c.get('name'): c.get('price', 0) for c in courses if c.get('name')}
    except Exception as e:
        logger.warning(f"Could not load course prices for AI scoring: {e}")
        ai_scorer.course_prices = {}
    
    score_result = ai_scorer.score_lead(db_lead, [])
    for key, value in score_result.items():
        if key == 'feature_importance' and value:
            import json
            setattr(db_lead, key, json.dumps(value))
        else:
            setattr(db_lead, key, value)

    # Save to Supabase
    try:
        payload = {
            "lead_id": db_lead.lead_id,
            "full_name": db_lead.full_name,
            "email": db_lead.email,
            "phone": db_lead.phone,
            "whatsapp": db_lead.whatsapp,
            "country": db_lead.country,
            "source": db_lead.source,
            "course_interested": db_lead.course_interested,
            "assigned_to": db_lead.assigned_to,
            "qualification": lead.qualification,
            "company": lead.company,
            "utm_source": lead.utm_source,
            "utm_medium": lead.utm_medium,
            "utm_campaign": lead.utm_campaign,
            "follow_up_date": (lead.follow_up_date.isoformat()
                               if (lead.follow_up_date and not _is_terminal_status(db_lead.status))
                               else None),
            "status": db_lead.status.value if hasattr(db_lead.status, 'value') else db_lead.status,
            "ai_score": db_lead.ai_score or 0.0,
            "ml_score": db_lead.ml_score,
            "rule_score": db_lead.rule_score,
            "confidence": db_lead.confidence,
            "scoring_method": db_lead.scoring_method,
            "ai_segment": db_lead.ai_segment.value if hasattr(db_lead.ai_segment, 'value') else db_lead.ai_segment,
            "conversion_probability": db_lead.conversion_probability or 0.0,
            "expected_revenue": db_lead.expected_revenue or 0.0,
            "actual_revenue": db_lead.actual_revenue or 0.0,
            "buying_signal_strength": db_lead.buying_signal_strength or 0.0,
            "primary_objection": db_lead.primary_objection,
            "churn_risk": db_lead.churn_risk or 0.0,
            "next_action": db_lead.next_action,
            "priority_level": db_lead.priority_level,
            "recommended_script": db_lead.recommended_script,
            "feature_importance": db_lead.feature_importance,
        }
        # Strip None values (keep 0.0 floats)
        payload = {k: v for k, v in payload.items() if v is not None}
        created = supabase_data.create_lead(payload)
        
        if not created:
            raise HTTPException(status_code=500, detail="Failed to create lead in database")
        
        # Create activity log
        if created.get('id'):
            supabase_data.create_activity(
                lead_id=created['id'],
                activity_type="lead_created",
                description=f"Lead created from {lead.source}",
                created_by="System"
            )

        # Record the first submission in the repeat-tracking history
        try:
            repeat_leads.record_submission(
                created, channel=_ingest_channel, source=lead.source,
                utm_source=lead.utm_source, utm_medium=lead.utm_medium,
                utm_campaign=lead.utm_campaign, matched_on="new",
                is_first=True, note="First submission",
            )
        except Exception as _e:
            logger.warning("repeat: first-submission record failed: {}", _e)

        # Invalidate caches
        invalidate_cache(STATS_CACHE)
        invalidate_cache(LEAD_CACHE)

        # Push to MBG Conversation Cloud (non-blocking)
        background_tasks.add_task(_push_lead_to_mbg, created)

        # feature_importance is stored as a JSON string but LeadResponse expects
        # a dict — parse it back so response validation doesn't 500.
        if isinstance(created.get("feature_importance"), str):
            try:
                created["feature_importance"] = json.loads(created["feature_importance"])
            except Exception:
                created["feature_importance"] = None

        return created
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to create lead: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to create lead: {str(e)}")


class WebsiteLeadPayload(BaseModel):
    """Minimal payload accepted from the medfellowacademy.com website forms."""
    full_name: str
    email: Optional[str] = None
    phone: str
    course_interested: Optional[str] = "General Enquiry"
    country: Optional[str] = "India"
    message: Optional[str] = None
    form_type: Optional[str] = None  # e.g. "contact", "counselling", "application"


@app.post("/api/public/website-lead", response_model=LeadResponse)
def create_website_lead(
    payload: WebsiteLeadPayload,
    background_tasks: BackgroundTasks,
    request: Request,
    x_webhook_secret: Optional[str] = Header(None, alias="X-Webhook-Secret"),
):
    """Webhook endpoint for medfellowacademy.com to push form enquiries directly into the CRM as leads.

    Requires WEBSITE_LEAD_SECRET to be set on this server and matched via the
    X-Webhook-Secret header - this endpoint has no other authentication since
    it's called server-to-server from the website's own backend.
    """
    if not WEBSITE_LEAD_SECRET or x_webhook_secret != WEBSITE_LEAD_SECRET:
        raise HTTPException(status_code=401, detail="Invalid or missing webhook secret")

    # Application form submissions must NOT enter the CRM — only enquiry forms do.
    _ftype = (payload.form_type or "").strip().lower()
    if _ftype == "application":
        logger.info(f"Website webhook: skipped application form submission from {payload.phone}")
        return {"status": "skipped", "reason": "application forms are not imported into the CRM"}

    lead = LeadCreate(
        full_name=payload.full_name,
        email=payload.email,
        phone=payload.phone,
        country=payload.country or "India",
        source="Website",
        course_interested=payload.course_interested or "General Enquiry",
    )
    created = create_lead(lead=lead, background_tasks=background_tasks, request=request,
                                _ingest_channel="website")

    # create_lead returns a JSONResponse when the contact already exists
    # (repeat submission recorded on the existing lead, kept with its owner).
    if isinstance(created, JSONResponse):
        import json as _json
        body = _json.loads(created.body.decode() or "{}")
        _lead_obj = body.get("lead") or {}
        if payload.message and _lead_obj.get("id"):
            note_prefix = f"[{payload.form_type}] " if payload.form_type else ""
            supabase_data.create_note(
                lead_id=_lead_obj["id"],
                content=f"{note_prefix}{payload.message}",
                channel="manual", created_by="Website",
            )
        return created

    if payload.message and created.get("id"):
        note_prefix = f"[{payload.form_type}] " if payload.form_type else ""
        supabase_data.create_note(
            lead_id=created["id"],
            content=f"{note_prefix}{payload.message}",
            channel="manual",
            created_by="Website",
        )

    return created


@app.post("/api/leads/bulk-create",
          dependencies=[Depends(require_permission(P.CREATE_LEAD))])
def bulk_create_leads(leads: list[LeadCreate], background_tasks: BackgroundTasks, request: Request):
    """Bulk create multiple leads at once for import functionality - SUPABASE ONLY"""
    
    
    # Get the importer's name for notes
    importer_name = _get_counselor_name(request)
    if not importer_name:
        # If not a counselor, try to get the user's full name from the token
        try:
            auth_header = request.headers.get("Authorization", "")
            if auth_header.startswith("Bearer "):
                token_data = decode_access_token(auth_header.split(" ", 1)[1])
                if token_data and token_data.email:
                    user = supabase_data.get_user_by_email(token_data.email)
                    if user:
                        importer_name = user.get('full_name')
        except Exception:
            pass
    
    importer_name = importer_name or "System"
    
    results = {
        "success": [],
        "failed": [],
        "repeated": [],          # matched an existing lead -> recorded as a repeat submission
        "total": len(leads)
    }
    
    # Load course prices once before processing (performance optimization)
    try:
        courses = supabase_data.get_courses()
        ai_scorer.course_prices = {c.get('name'): c.get('price', 0) for c in courses if c.get('name')}
    except Exception as e:
        logger.warning(f"Could not load course prices for AI scoring: {e}")
        ai_scorer.course_prices = {}
    
    for idx, lead in enumerate(leads):
        try:
            import uuid as _uuid
            _ts = datetime.utcnow().strftime("%y%m%d%H%M%S")
            _rand = _uuid.uuid4().hex[:4].upper()
            lead_id = f"LEAD{_ts}{_rand}"
            
            # Repeated-lead detection: phone OR email already in the CRM.
            # Instead of rejecting, record it as a repeat submission on the
            # existing lead and keep that lead with its original owner.
            try:
                _existing, _meta = repeat_leads.find_canonical_lead(lead.phone, lead.email)
                if _existing:
                    _owner = _existing.get("assigned_to") or "Unassigned"
                    _rec = repeat_leads.record_submission(
                        _existing, channel="bulk_import",
                        source=lead.source,
                        utm_source=lead.utm_source, utm_medium=lead.utm_medium,
                        utm_campaign=lead.utm_campaign,
                        matched_on=_meta["matched_on"],
                        match_value=(repeat_leads.clean_phone(lead.phone)
                                     if "phone" in _meta["matched_on"]
                                     else repeat_leads.clean_email(lead.email)),
                        needs_review=_meta["needs_review"],
                        raw_payload={"full_name": lead.full_name, "phone": lead.phone,
                                     "email": lead.email, "source": lead.source},
                        note=f"Repeat via bulk import by {importer_name}",
                    )
                    repeat_leads._fill_blank_fields(_existing, {
                        "email": lead.email, "source": lead.source,
                        "course_interested": lead.course_interested, "country": lead.country,
                    })
                    if (lead.company or "").strip():
                        # only when the existing lead has no company - never move a lead from another company
                        supabase_data.client.table("leads").update({"company": lead.company.strip()}).eq(
                            "id", _existing["id"]).is_("company", "null").execute()
                    results["repeated"].append({
                        "index": idx,
                        "name": lead.full_name,
                        "existing_lead_id": _existing.get("lead_id", ""),
                        "existing_owner": _owner,
                        "existing_status": _existing.get("status", ""),
                        "matched_on": _meta["matched_on"],
                        "submission_count": _rec.get("submission_count"),
                        "needs_review": _meta["needs_review"],
                    })
                    continue
            except Exception as dup_check_err:
                logger.warning(f"Repeat check failed for lead {idx}: {dup_check_err}")
            
            # Normalize input values to match CRM standards
            normalized = normalize_lead_values({
                'full_name': lead.full_name,
                'country': lead.country,
                'source': lead.source,
                'course_interested': lead.course_interested,
                'assigned_to': lead.assigned_to,
                'status': lead.status.value if hasattr(lead.status, 'value') else lead.status if lead.status else 'Fresh'
            })
            
            # Auto-assign to counselor if they are importing the leads
            _counselor_name_import = _get_counselor_name(request)
            if _counselor_name_import:
                normalized['assigned_to'] = _counselor_name_import  # Override for counselors
            
            # Build temporary object for AI scoring
            db_lead = DBLead(
                lead_id=lead_id,
                full_name=normalized['full_name'],
                email=lead.email,
                phone=lead.phone,
                whatsapp=lead.whatsapp or lead.phone,
                country=normalized['country'],
                source=normalized['source'],
                course_interested=normalized['course_interested'],
                assigned_to=normalized.get('assigned_to'),
                status=LeadStatus(normalized['status'])  # Use normalized status
            )
            
            # AI scoring (course prices already loaded once before loop)
            score_result = ai_scorer.score_lead(db_lead, [])
            for key, value in score_result.items():
                if key == 'feature_importance' and value:
                    import json
                    setattr(db_lead, key, json.dumps(value))
                else:
                    setattr(db_lead, key, value)
            
            # Save to Supabase
            try:
                payload = {
                    "lead_id": db_lead.lead_id,
                    "full_name": db_lead.full_name,
                    "email": db_lead.email,
                    "phone": db_lead.phone,
                    "whatsapp": db_lead.whatsapp,
                    "country": db_lead.country,
                    "source": db_lead.source,
                    "course_interested": db_lead.course_interested,
                    "assigned_to": db_lead.assigned_to,
                    "status": db_lead.status.value if hasattr(db_lead.status, 'value') else db_lead.status,
                    "ai_score": db_lead.ai_score or 0.0,
                    "ai_segment": db_lead.ai_segment.value if hasattr(db_lead.ai_segment, 'value') else db_lead.ai_segment,
                    "conversion_probability": db_lead.conversion_probability or 0.0,
                    "expected_revenue": db_lead.expected_revenue or 0.0,
                    "actual_revenue": db_lead.actual_revenue or 0.0,
                    "buying_signal_strength": db_lead.buying_signal_strength or 0.0,
                    "churn_risk": db_lead.churn_risk or 0.0,
                    "company": (lead.company or "").strip() or None,
                }
                payload = {k: v for k, v in payload.items() if v is not None}
                created = supabase_data.create_lead(payload)
                
                if created:
                    # Create import note in Supabase
                    lead_internal_id = created.get('id')
                    if lead_internal_id:
                        note_content = lead.notes if lead.notes else "Lead imported via bulk upload"
                        supabase_data.create_note(
                            lead_id=lead_internal_id,
                            content=note_content,
                            channel="manual",
                            created_by=importer_name
                        )
                    try:
                        repeat_leads.record_submission(
                            created, channel="bulk_import", source=lead.source,
                            utm_source=lead.utm_source, utm_medium=lead.utm_medium,
                            utm_campaign=lead.utm_campaign, matched_on="new",
                            is_first=True, note=f"First submission (bulk import by {importer_name})",
                        )
                    except Exception as _e:
                        logger.warning("repeat: bulk first-submission record failed: {}", _e)

                    results["success"].append({"index": idx, "lead_id": lead_id, "name": lead.full_name})
                else:
                    results["failed"].append({
                        "index": idx,
                        "name": lead.full_name,
                        "error": "Failed to create lead in database"
                    })
            except Exception as e:
                logger.error(f"Supabase bulk create failed for lead {idx}: {e}")
                error_msg = str(e)
                if "duplicate key" in error_msg.lower() or "unique" in error_msg.lower():
                    error_msg = f"Duplicate entry for phone: {lead.phone}"
                results["failed"].append({
                    "index": idx,
                    "name": lead.full_name,
                    "error": error_msg[:200]
                })
            
        except Exception as e:
            # Catch-all for any other errors (scoring, etc.)
            logger.error(f"Failed to create lead {idx}: {e}")
            results["failed"].append({
                "index": idx,
                "name": lead.full_name if hasattr(lead, 'full_name') else 'Unknown',
                "error": str(e)[:200]
            })
    
    # Invalidate caches after bulk operation
    invalidate_cache(STATS_CACHE)
    invalidate_cache(LEAD_CACHE)
    
    return {
        "message": f"Bulk import complete: {len(results['success'])} succeeded, {len(results['failed'])} failed",
        "results": results
    }


@app.get("/api/leads")
async def get_leads(
    request: Request,
    skip: int = 0,
    limit: int = 50,
    status: Optional[LeadStatus] = None,
    status_in: Optional[str] = None,
    country: Optional[str] = None,
    country_in: Optional[str] = None,
    segment: Optional[LeadSegment] = None,
    segment_in: Optional[str] = None,
    assigned_to: Optional[str] = None,
    assigned_to_in: Optional[str] = None,
    course_interested: Optional[str] = None,
    source: Optional[str] = None,
    company: Optional[str] = None,
    company_in: Optional[str] = None,
    qualification: Optional[str] = None,
    qualification_in: Optional[str] = None,
    min_score: Optional[float] = None,
    max_score: Optional[float] = None,
    created_today: bool = False,
    overdue: bool = False,
    follow_up_from: Optional[datetime] = None,
    follow_up_to: Optional[datetime] = None,
    created_from: Optional[datetime] = None,
    created_to: Optional[datetime] = None,
    created_on: Optional[str] = None,
    created_after: Optional[datetime] = None,
    created_before: Optional[datetime] = None,
    updated_from: Optional[datetime] = None,
    updated_to: Optional[datetime] = None,
    updated_on: Optional[str] = None,
    updated_after: Optional[datetime] = None,
    updated_before: Optional[datetime] = None,
    search: Optional[str] = None,
    adset_name: Optional[str] = None,
    ad_name: Optional[str] = None,
    meta_only: bool = False,
    utm_source: Optional[str] = None,
    utm_medium: Optional[str] = None,
    utm_campaign: Optional[str] = None,
):
    """Get leads with filters. Counselors are restricted to their own leads. Now Supabase-only."""

    # No artificial cap — the data layer paginates Supabase internally.
    skip = max(0, int(skip))
    limit = max(1, int(limit))

    # ── Lead-visibility scope (hierarchy) ────────────────────────────────────
    #   Super Admin / Finance / Marketing -> all leads
    #   Manager / Team Leader             -> own + reporting subtree
    #   Counselor                         -> own only
    # Any client-supplied assigned_to filter is INTERSECTED with what the
    # caller is allowed to see - it can never widen the scope.
    # Fails closed via _get_request_user.
    _scope_user = _get_request_user(request)
    if _scope_user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    _allowed_names = lead_scope_names(_scope_user)   # None => no restriction
    if _allowed_names is not None:
        _requested = []
        if assigned_to:
            _requested.append(assigned_to)
        if assigned_to_in:
            _requested += [x for x in assigned_to_in.split(',') if x.strip()]
        _eff = resolve_assignee_filter(_scope_user, _requested)
        if _eff == []:
            # caller filtered to names outside their scope -> nothing to show
            return {"leads": [], "total": 0, "skip": skip, "limit": limit}
        assigned_to = None
        assigned_to_in = ",".join(_eff or _allowed_names)

    # ── In-memory cache (90 sec TTL) ─────────────────────────────────────────
    _cache_params = dict(
        skip=skip, limit=limit, status=str(status), status_in=status_in,
        country=country, country_in=country_in, segment=str(segment),
        segment_in=segment_in, assigned_to=assigned_to, assigned_to_in=assigned_to_in,
        course_interested=course_interested, source=source,
        company=company, company_in=company_in,
        qualification=qualification, qualification_in=qualification_in,
        min_score=min_score, max_score=max_score,
        follow_up_from=str(follow_up_from), follow_up_to=str(follow_up_to),
        created_today=created_today, overdue=overdue, search=search,
        # date range params — previously missing from cache key (bug fix)
        created_on=created_on, created_from=str(created_from), created_to=str(created_to),
        created_after=str(created_after), created_before=str(created_before),
        updated_on=updated_on, updated_from=str(updated_from), updated_to=str(updated_to),
        updated_after=str(updated_after), updated_before=str(updated_before),
        utm_source=utm_source, utm_medium=utm_medium, utm_campaign=utm_campaign,
        ad_name=ad_name,
    )
    import hashlib, json
    _cache_key = "leads:" + hashlib.md5(
        json.dumps(_cache_params, sort_keys=True, default=str).encode()
    ).hexdigest()
    if _cache_key in LEAD_CACHE:
        return LEAD_CACHE[_cache_key]

    # Use Supabase REST API (mandatory).
    # supabase-py is SYNCHRONOUS — calling it directly in this async handler
    # blocks the event loop for the whole query, so a slow leads query stalls
    # every other request on the worker. Offload it to a thread. functools.partial
    # keeps the (long) keyword arg list intact.
    try:
        import functools as _functools
        leads_data = await _asyncio.to_thread(_functools.partial(
                supabase_data.get_leads,
                skip=skip,
                limit=limit,
                status=status.value if status else None,
                status_in=status_in,
                country=country,
                country_in=country_in,
                segment=segment.value if segment else None,
                segment_in=segment_in,
                assigned_to=assigned_to,
                assigned_to_in=assigned_to_in,
                course_interested=course_interested,
                source=source,
                company=company,
                company_in=company_in,
                qualification=qualification,
                qualification_in=qualification_in,
                min_score=min_score,
                max_score=max_score,
                follow_up_from=follow_up_from.isoformat() if follow_up_from else None,
                follow_up_to=follow_up_to.isoformat() if follow_up_to else None,
                created_today=created_today,
                overdue=overdue,
                search=search,
                # Date filters for created_at
                created_on=created_on,
                created_after=created_after.isoformat() if created_after else None,
                created_before=created_before.isoformat() if created_before else None,
                created_from=created_from.isoformat() if created_from else None,
                created_to=created_to.isoformat() if created_to else None,
                # Date filters for updated_at
                updated_on=updated_on,
                updated_after=updated_after.isoformat() if updated_after else None,
                updated_before=updated_before.isoformat() if updated_before else None,
                updated_from=updated_from.isoformat() if updated_from else None,
                updated_to=updated_to.isoformat() if updated_to else None,
                adset_name=adset_name,
                ad_name=ad_name,
                meta_only=meta_only,
                utm_source=utm_source,
                utm_medium=utm_medium,
                utm_campaign=utm_campaign,
        ))
        # Cache and return raw data from Supabase (already in correct format)
        LEAD_CACHE[_cache_key] = leads_data
        return leads_data
    except Exception as e:
        logger.error(f"Supabase query failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch leads from database")


_FILTER_OPT_KEYS = ("countries", "courses", "sources", "companies", "qualifications",
                    "assigned_to", "utm_sources", "utm_mediums", "utm_campaigns", "ad_names")


@app.get("/api/leads/filter-options")
@cache_async_result(STATS_CACHE, "leads_filter_options")
def get_leads_filter_options():
    """Distinct values for every Leads-page filter dropdown (country, course,
    source, company, qualification, assigned_to, UTM source/medium/campaign,
    ad name), computed from the FULL leads table — not just whatever page is
    currently loaded — so filter lists are always complete.

    Primary path: the `lead_filter_options()` Postgres function (one ~30ms
    in-DB aggregate). Falls back to an app-side scan if the function isn't
    deployed / errors."""
    try:
        resp = supabase_data.client.rpc("lead_filter_options").execute()
        data = resp.data or None
        if isinstance(data, dict) and data:
            return {k: sorted(data.get(k) or []) for k in _FILTER_OPT_KEYS}
    except Exception as e:
        logger.warning(f"lead_filter_options RPC unavailable, falling back to scan: {e}")

    try:
        rows = _fetch_all_leads(
            'country,course_interested,source,company,qualification,assigned_to,'
            'utm_source,utm_medium,utm_campaign,ad_name'
        )

        def _distinct(col):
            return sorted({(r.get(col) or '').strip() for r in rows if (r.get(col) or '').strip()})

        return {
            "countries":      _distinct('country'),
            "courses":        _distinct('course_interested'),
            "sources":        _distinct('source'),
            "companies":      _distinct('company'),
            "qualifications": _distinct('qualification'),
            "assigned_to":    _distinct('assigned_to'),
            "utm_sources":    _distinct('utm_source'),
            "utm_mediums":    _distinct('utm_medium'),
            "utm_campaigns":  _distinct('utm_campaign'),
            "ad_names":       _distinct('ad_name'),
        }
    except Exception as e:
        logger.error(f"Leads filter-options error: {e}")
        return {k: [] for k in _FILTER_OPT_KEYS}


_SUMMARY_PARAMS = {
    "status", "status_in", "country", "country_in", "segment", "segment_in", "assigned_to", "assigned_to_in",
    "course_interested", "source", "company", "company_in", "qualification", "qualification_in", "min_score", "max_score",
    "follow_up_from", "follow_up_to", "created_today", "overdue", "created_from", "created_to", "created_on",
    "created_after", "created_before", "updated_from", "updated_to", "updated_on", "updated_after", "updated_before",
    "search", "adset_name", "ad_name", "meta_only", "utm_source", "utm_medium", "utm_campaign",
    "quick", "today_from", "today_to",
}
_SUMMARY_FLAGS = ("created_today", "overdue", "meta_only")


@app.get("/api/leads/summary")
def get_leads_summary(request: Request):
    """The figures above the Leads table, the counts on its quick tabs and the options in its filter lists, all
    worked out over EVERY lead the current filters leave (not just the 50 on screen). Takes the same filter
    parameters as GET /api/leads, plus `quick` (the tab) and `today_from` / `today_to` (the user's own day).
    Same visibility rules as the list: nobody sees a count of leads they cannot open."""
    user = _get_request_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    params = {k: v for k, v in request.query_params.items() if k in _SUMMARY_PARAMS and v != ""}
    for flag in _SUMMARY_FLAGS:
        if flag in params:
            params[flag] = str(params[flag]).lower() in ("true", "1")
    allowed = lead_scope_names(user)                                  # None => no restriction
    requested = []
    for k in ("assigned_to", "assigned_to_in"):
        requested += [x for x in str(params.get(k) or "").split(",") if x.strip()]
    effective = requested or None
    if allowed is not None:
        resolved = resolve_assignee_filter(user, requested)
        if resolved == []:
            return lead_summary.summarize([], params)                  # they asked only for people outside their scope
        effective = (resolved or None) if requested else None
    import hashlib
    import json as _json
    key = hashlib.md5(_json.dumps([rbac.scope_cache_suffix(user), visibility.cache_partition(), sorted(params.items())],
                                  default=str).encode()).hexdigest()
    hit = lead_summary.RESULTS.get(key)
    if hit is not None:
        return hit
    try:
        out = lead_summary.build(supabase_data.client, params, allowed, effective)
    except Exception as e:
        logger.error(f"leads summary failed: {e}")
        raise HTTPException(status_code=503, detail="The figures could not be loaded just now. Please retry.")
    lead_summary.RESULTS[key] = out
    return out


_cache_mod.on_lead_cache_cleared(lead_summary.clear_cache)


@app.get("/api/leads/{lead_id}")
def get_lead(lead_id: str, request: Request, fresh: bool = False):
    """Get single lead by ID - Supabase only. `fresh` skips the cache."""

    _scope_names = _request_lead_scope(request)   # None => unrestricted

    def _blocked(assigned):
        if _scope_names is None:
            return False
        return norm_name(assigned) not in {norm_name(n) for n in _scope_names}

    try:
        # ── 30-second in-memory cache for single lead fetches ──────────────
        _single_key = f"lead:{lead_id}"
        cached = None if fresh else LEAD_CACHE.get(_single_key)
        if cached is not None:
            if _blocked(cached.get("assigned_to")):
                raise HTTPException(status_code=403, detail="Access denied: this lead is outside your team")
            return cached

        lead = supabase_data.get_lead_by_id(lead_id)
        if not lead:
            raise HTTPException(status_code=404, detail="Lead not found")

        if _blocked(lead.get("assigned_to")):
            raise HTTPException(status_code=403, detail="Access denied: this lead is outside your team")

        # Fetch notes from Supabase using internal ID
        lead_internal_id = lead.get('id')
        if lead_internal_id:
            notes = supabase_data.get_notes_for_lead(lead_internal_id)
            lead['notes'] = notes
        else:
            lead['notes'] = []

        LEAD_CACHE[_single_key] = lead
        return lead
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get lead {lead_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to retrieve lead: {str(e)}")

@app.put("/api/leads/{lead_id}")
def update_lead(lead_id: str, lead_update: LeadUpdate, request: Request, background_tasks: BackgroundTasks):
    """Update lead - Supabase only"""

    _scope_names = _request_lead_scope(request)   # None => unrestricted
    _scope_norm = None if _scope_names is None else {norm_name(n) for n in _scope_names}

    # Use Supabase REST API

    try:
        existing = supabase_data.get_lead_by_id(lead_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Lead not found")

        # Visibility: the lead must be inside the caller's scope
        if _scope_norm is not None and norm_name(existing.get("assigned_to")) not in _scope_norm:
            raise HTTPException(status_code=403, detail="Access denied: this lead is outside your team")

        update_data = lead_update.dict(exclude_unset=True)

        # The payment form saves the whole plan. If someone recorded a payment after it was
        # opened, saving would silently erase that payment, so refuse instead.
        payments_seen = update_data.pop('payments_seen', None)
        import payments_analytics as _pa_seen
        if payments_seen is not None and _pa_seen.payments_changed(existing, payments_seen, update_data):
            raise HTTPException(status_code=409, detail="Not saved: this student's payments were changed after you opened "
                                                        "the form. Close it and open it again to see the latest.")

        # Reassignment: a scoped caller can only move a lead to someone inside
        # their own scope (a Counselor effectively can't reassign at all).
        if _scope_norm is not None and update_data.get("assigned_to") is not None:
            if norm_name(update_data["assigned_to"]) not in _scope_norm:
                raise HTTPException(status_code=403,
                                    detail="You can only assign leads to members of your team")
        # Convert datetime objects to ISO strings for JSON serialization
        if 'follow_up_date' in update_data and update_data['follow_up_date']:
            dt = update_data['follow_up_date']
            iso = dt.isoformat() if hasattr(dt, 'isoformat') else str(dt)
            update_data['follow_up_date'] = iso if iso.endswith('Z') or '+' in iso else iso + 'Z'

        # Terminal statuses (Enrolled / Junk / Not Interested) have no active
        # follow-up cycle - clear any follow-up date when moving to one of them.
        _status_after = update_data.get('status')
        if _status_after is None:
            _status_after = (existing or {}).get('status')
        _clear_follow_up = _is_terminal_status(_status_after)
        if _clear_follow_up:
            update_data['follow_up_date'] = None  # (dropped by the data layer; explicit null issued below)
        if 'enrolled_at' in update_data and update_data['enrolled_at']:
            dt = update_data['enrolled_at']
            iso = dt.isoformat() if hasattr(dt, 'isoformat') else str(dt)
            update_data['enrolled_at'] = iso if iso.endswith('Z') or '+' in iso else iso + 'Z'
        
        # Fetch the existing lead BEFORE update so we can diff changed fields
        existing_for_diff = existing

        updated_lead = supabase_data.update_lead(lead_id, update_data)
        if not updated_lead:
            # The lead was found a moment ago, so this is a failed write, not a missing lead.
            raise HTTPException(status_code=503, detail="Couldn't save just now — please try again")

        # The data layer strips None values, so an explicit null is needed to
        # actually clear follow_up_date for a terminal-status lead.
        if _clear_follow_up and (updated_lead or {}).get('follow_up_date'):
            try:
                supabase_data.client.table('leads').update(
                    {'follow_up_date': None}
                ).eq('lead_id', lead_id).execute()
                updated_lead['follow_up_date'] = None
            except Exception as _e:
                logger.warning("could not clear follow_up_date for terminal lead {}: {}", lead_id, _e)

        # Evict single-lead cache so next GET returns fresh data with notes
        LEAD_CACHE.pop(f"lead:{lead_id}", None)

        # ── Record activity for every meaningful field change ─────────────────
        try:
            def _get_actor_name(req: Request) -> str:
                """Return the current user's full name from JWT, regardless of role."""
                try:
                    ah = req.headers.get("Authorization", "")
                    if ah.startswith("Bearer "):
                        td = decode_access_token(ah.split(" ", 1)[1])
                        if td:
                            u = supabase_data.get_user_by_email(td.email)
                            if u:
                                return u.get("full_name") or td.email or "System"
                except Exception:
                    pass
                return "System"

            actor = _get_actor_name(request)
            internal_id = (existing_for_diff or {}).get("id")

            # Fields we care about tracking (skip internal/timestamp fields)
            _TRACKED_FIELDS = {
                "status":             "Status",
                "full_name":          "Full Name",
                "email":              "Email",
                "phone":              "Phone",
                "whatsapp":           "WhatsApp",
                "country":            "Country",
                "source":             "Source",
                "course_interested":  "Course",
                "qualification":      "Qualification",
                "company":            "Company",
                "assigned_to":        "Assigned To",
                "follow_up_date":     "Follow-up Date",
                "expected_revenue":   "Expected Revenue",
                "actual_revenue":     "Actual Revenue",
                "enrolled_at":        "Enrolled Date",
                "notes":              "Notes",
                "utm_source":         "UTM Source",
                "utm_medium":         "UTM Medium",
                "utm_campaign":       "UTM Campaign",
            }

            changed_parts = []
            for field, label in _TRACKED_FIELDS.items():
                if field not in update_data:
                    continue
                old_val = (existing_for_diff or {}).get(field)
                new_val = update_data[field]
                # Normalise for comparison
                old_str = str(old_val).strip() if old_val is not None else ""
                new_str = str(new_val).strip() if new_val is not None else ""
                if old_str != new_str:
                    if old_str:
                        changed_parts.append(f"{label}: {old_str} → {new_str}")
                    else:
                        changed_parts.append(f"{label}: set to {new_str}")

            if changed_parts and internal_id:
                # Use "status_change" type when only status changed, else "field_update"
                only_status = (
                    len(changed_parts) == 1 and
                    list(update_data.keys()) == ["status"]
                )
                act_type = "status_change" if only_status else "field_update"
                description = " | ".join(changed_parts)
                supabase_data.create_activity(
                    lead_id=int(internal_id),
                    activity_type=act_type,
                    description=description,
                    created_by=actor,
                )
        except Exception as act_err:
            logger.warning(f"Activity log failed for {lead_id}: {act_err}")

        # Invalidate caches to ensure UI shows updated data
        invalidate_cache(LEAD_CACHE)
        invalidate_cache(STATS_CACHE)
        
        # Re-score in the background so the response isn't delayed
        background_tasks.add_task(rescore_lead_supabase, lead_id)
        
        return updated_lead
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to update lead: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.delete("/api/leads/{lead_id}")
def delete_lead(lead_id: str, actor: dict = Depends(require_permission(P.DELETE_LEAD))):
    """Delete lead - requires delete_lead (Super Admin)."""

    # Check if lead exists
    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    # Delete from Supabase
    success = supabase_data.delete_lead(lead_id)
    if not success:
        raise HTTPException(status_code=500, detail="Failed to delete lead")

    # Invalidate caches to update UI
    invalidate_cache(LEAD_CACHE)
    invalidate_cache(STATS_CACHE)
    _audit_event("lead.delete", f"deleted lead {lead_id} ({lead.get('full_name')})",
                 actor=actor, entity_type="lead", entity_id=str(lead_id))
    return {"message": "Lead deleted successfully"}

@app.post("/api/leads/bulk-update")
def bulk_update_leads(bulk_data: dict, actor: dict = Depends(require_permission(P.EDIT_LEAD))):
    """Bulk update multiple leads - SUPABASE ONLY.
    Requires edit_lead. Counselors may only bulk-update leads assigned to
    them, and may not reassign leads away from themselves."""

    lead_ids = bulk_data.get("lead_ids", [])
    updates = bulk_data.get("updates", {})

    if not lead_ids:
        raise HTTPException(status_code=400, detail="No lead IDs provided")

    if not updates:
        raise HTTPException(status_code=400, detail="No updates provided")

    # Visibility scoping: every targeted lead must be inside the caller's
    # scope, and a scoped caller may only reassign within that scope.
    #   Counselor            -> own leads only
    #   Manager / Team Leader -> own + reporting subtree
    #   Super Admin / Finance / Marketing -> no restriction
    _scope_names = lead_scope_names(actor)
    _skipped_out_of_scope = 0
    if _scope_names is not None:
        _allow = {norm_name(n) for n in _scope_names}
        if "assigned_to" in updates and norm_name(updates.get("assigned_to")) not in _allow:
            raise HTTPException(status_code=403,
                                detail="You can only assign leads to members of your team")
        try:
            owned = supabase_data.client.table("leads").select("lead_id,assigned_to") \
                .in_("lead_id", [str(x) for x in lead_ids]).execute().data or []
        except Exception as e:
            logger.error("bulk_update ownership check failed: {}", e)
            raise HTTPException(status_code=500, detail="Could not verify lead ownership")
        # Only touch the leads that are actually in the caller's scope; silently
        # skip the rest instead of failing the whole batch (a stale selection or
        # one stray row shouldn't block updating the other 50).
        _in_scope = {r["lead_id"] for r in owned
                     if norm_name(r.get("assigned_to")) in _allow}
        _requested = [str(x) for x in lead_ids]
        _skipped_out_of_scope = len(_requested) - len(_in_scope)
        lead_ids = [lid for lid in _requested if lid in _in_scope]
        if not lead_ids:
            raise HTTPException(status_code=403,
                                detail="None of the selected leads are in your team")
    
    # Validate enum fields before applying updates
    _valid_statuses = {s.value for s in LeadStatus}
    _valid_segments = {s.value for s in LeadSegment}

    if "status" in updates and updates["status"] not in _valid_statuses:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid status '{updates['status']}'. Must be one of: {sorted(_valid_statuses)}"
        )
    if "ai_segment" in updates and updates["ai_segment"] not in _valid_segments:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid segment '{updates['ai_segment']}'. Must be one of: {sorted(_valid_segments)}"
        )

    # Update each lead in Supabase
    updated_count = 0
    try:
        # Add updated_at timestamp with explicit Z suffix
        updates['updated_at'] = datetime.utcnow().isoformat() + 'Z'

        # Moving leads to a terminal status clears their follow-up date.
        _bulk_terminal = _is_terminal_status(updates.get('status'))
        if _bulk_terminal:
            updates.pop('follow_up_date', None)

        # Bulk update via Supabase - update all matching lead_ids
        for lead_id in lead_ids:
            result = supabase_data.update_lead(lead_id, updates)
            if result:
                updated_count += 1
        if _bulk_terminal and lead_ids:
            try:
                supabase_data.client.table('leads').update({'follow_up_date': None}) \
                    .in_('lead_id', [str(x) for x in lead_ids]).execute()
            except Exception as _e:
                logger.warning("bulk terminal follow_up_date clear failed: {}", _e)
        
        # Invalidate cache after bulk update
        invalidate_cache(LEAD_CACHE)

        _msg = f"Successfully updated {updated_count} lead{'s' if updated_count != 1 else ''}"
        if _skipped_out_of_scope:
            _msg += f" ({_skipped_out_of_scope} skipped — outside your team)"
        return {
            "message": _msg,
            "updated_count": updated_count,
            "skipped": _skipped_out_of_scope,
        }
    except Exception as e:
        logger.error(f"bulk_update_leads failed: {e}")
        raise HTTPException(status_code=500, detail="Bulk update failed — database error.")

# ============================================================================
# API ENDPOINTS - NOTES
# ============================================================================

@app.post("/api/leads/{lead_id}/notes", response_model=NoteResponse)
def add_note(lead_id: str, note: NoteCreate, request: Request, background_tasks: BackgroundTasks):
    """Add note to lead - Supabase only"""
    
    
    # Get lead
    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    
    # Visibility: Counselors -> own leads; Managers/Team Leaders -> their
    # reporting subtree; Super Admin / Finance / Marketing -> any lead.
    if _scope_blocks_lead(request, lead):
        raise HTTPException(status_code=403, detail="Access denied: this lead is outside your team")

    # Get the actual logged-in user's name (for the note's created_by)
    counselor_name = _get_counselor_name(request)
    if not counselor_name:
        # If not a counselor, try to get the user's full name from the token
        try:
            auth_header = request.headers.get("Authorization", "")
            if auth_header.startswith("Bearer "):
                token_data = decode_access_token(auth_header.split(" ", 1)[1])
                if token_data and token_data.email:
                    user = supabase_data.get_user_by_email(token_data.email)
                    if user:
                        counselor_name = user.get('full_name')
        except Exception:
            pass
    
    # Fallback to provided name or "System" if still not found
    created_by = counselor_name or note.created_by or "System"
    
    # Create note in Supabase
    lead_internal_id = lead.get('id')
    db_note = supabase_data.create_note(
        lead_id=lead_internal_id,
        content=note.content,
        channel=note.channel,
        created_by=created_by
    )
    
    if not db_note:
        raise HTTPException(status_code=500, detail="Failed to create note")
    
    # Update last contact date
    supabase_data.update_lead(lead_id, {'last_contact_date': datetime.utcnow().isoformat()})
    
    # Invalidate caches to reflect updated lead data
    invalidate_cache(LEAD_CACHE)
    invalidate_cache(STATS_CACHE)
    
    # Re-score after new information arrives via a note
    background_tasks.add_task(rescore_lead_supabase, lead_id)
    
    return db_note


def rescore_lead_supabase(lead_id: str) -> None:
    """Re-score a single lead from Supabase and write the updated scores back.
    Runs as a BackgroundTask so it never blocks the API response."""
    try:
        lead_data = supabase_data.get_lead_by_id(lead_id)
        if not lead_data:
            return

        # Build a transient DBLead just for the scorer (never persisted to SQLite)
        def _parse_dt(s):
            if not s:
                return None
            try:
                return datetime.fromisoformat(str(s).replace('Z', '+00:00')).replace(tzinfo=None)
            except Exception:
                return None

        temp = DBLead(
            lead_id=lead_data.get('lead_id', lead_id),
            full_name=lead_data.get('full_name', ''),
            email=lead_data.get('email'),
            phone=lead_data.get('phone', ''),
            whatsapp=lead_data.get('whatsapp'),
            country=lead_data.get('country', ''),
            source=lead_data.get('source', ''),
            course_interested=lead_data.get('course_interested', ''),
            qualification=lead_data.get('qualification'),
            assigned_to=lead_data.get('assigned_to'),
            status=LeadStatus(lead_data.get('status', 'Fresh')),
            created_at=_parse_dt(lead_data.get('created_at')),
            last_contact_date=_parse_dt(lead_data.get('last_contact_date')),
        )

        # Fetch the lead's real notes and activities — without these, conversation
        # analysis (buying signals, objections, churn risk) and the ML model's
        # engagement features always saw empty/default data, no matter how much
        # history the lead actually had.
        lead_internal_id = lead_data.get('id')
        real_notes = supabase_data.get_notes_for_lead(lead_internal_id) if lead_internal_id else []
        real_activities = supabase_data.get_activities_for_lead(lead_internal_id) if lead_internal_id else []
        note_objs = [DBNote(content=n.get('content') or '', created_at=_parse_dt(n.get('created_at'))) for n in real_notes]
        activity_objs = [DBActivity(activity_type=a.get('activity_type', ''), created_at=_parse_dt(a.get('created_at')))
                          for a in real_activities]

        # Refresh course prices for revenue estimation
        try:
            courses = supabase_data.get_courses()
            ai_scorer.course_prices = {c.get('name'): c.get('price', 0) for c in courses if c.get('name')}
        except Exception:
            pass

        score_result = ai_scorer.score_lead(temp, note_objs, activity_objs)

        # Persist only the AI scoring columns — NEVER touch expected_revenue
        # (that is a user-managed field; the AI's revenue estimate is just for
        # internal reference but must not override what the counsellor entered)
        feature_importance = score_result.get('feature_importance')
        score_payload = {
            'ai_score':              score_result.get('ai_score', lead_data.get('ai_score', 0)),
            'ai_segment':            (score_result.get('ai_segment').value
                                      if hasattr(score_result.get('ai_segment'), 'value')
                                      else score_result.get('ai_segment', lead_data.get('ai_segment'))),
            'ml_score':              score_result.get('ml_score'),
            'rule_score':            score_result.get('rule_score'),
            'confidence':            score_result.get('confidence'),
            'scoring_method':        score_result.get('scoring_method'),
            'conversion_probability': score_result.get('conversion_probability', 0),
            'buying_signal_strength': score_result.get('buying_signal_strength', 0),
            'primary_objection':     score_result.get('primary_objection'),
            'churn_risk':             score_result.get('churn_risk', 0),
            'next_action':            score_result.get('next_action'),
            'priority_level':         score_result.get('priority_level'),
            'recommended_script':     score_result.get('recommended_script'),
            'feature_importance':    json.dumps(feature_importance) if feature_importance else None,
            # 'expected_revenue' intentionally excluded — user value is preserved
        }
        # Strip Nones so we never overwrite good data with null
        score_payload = {k: v for k, v in score_payload.items() if v is not None}
        supabase_data.update_lead(lead_id, score_payload)

        # Bust caches so the next GET reflects fresh scores
        invalidate_cache(LEAD_CACHE)
        invalidate_cache(STATS_CACHE)

    except Exception as e:
        logger.warning(f"Background re-score failed for {lead_id}: {e}")

@app.post("/api/leads/{lead_id}/note-images")
def upload_note_image(lead_id: str, request: Request, file: UploadFile = File(...)):
    """Store one image for a lead note (Supabase Storage, crm-documents/notes/...) and return its URL.

    The note itself keeps the image as a markdown link in its text, so nothing about how notes
    are saved changes. Same visibility rule as adding a note: you can only attach to a lead you
    may see. The type is checked from the file's bytes, and the stored name is random."""
    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    if _scope_blocks_lead(request, lead):
        raise HTTPException(status_code=403, detail="Access denied: this lead is outside your team")
    data = file.file.read(note_images.MAX_BYTES + 1)
    kind, err = note_images.check(data)
    if err:
        raise HTTPException(status_code=err[0], detail=err[1])
    ext, content_type = kind
    import uuid as _uuid
    path = f"{note_images.FOLDER}/{lead.get('lead_id') or lead_id}/{_uuid.uuid4().hex}.{ext}"
    try:
        supabase_data.client.storage.from_('crm-documents').upload(path, data, {'content-type': content_type})
        url = supabase_data.client.storage.from_('crm-documents').get_public_url(path)
    except Exception as e:
        logger.error(f"note image upload failed: {e}")
        raise HTTPException(status_code=503, detail="Couldn't store the image - please try again")
    return {"url": url, "path": path}


@app.get("/api/leads/{lead_id}/notes", response_model=List[NoteResponse])
def get_notes(lead_id: str, request: Request):
    """Get all notes for a lead - Supabase only"""

    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    if _scope_blocks_lead(request, lead):
        raise HTTPException(status_code=403, detail="Access denied: this lead is outside your team")

    lead_internal_id = lead.get('id')
    notes = supabase_data.get_notes_for_lead(lead_internal_id)
    return notes


@app.get("/api/leads/{lead_id}/activities")
def get_lead_activities(lead_id: str, type: Optional[str] = None, request: Request = None):
    """Get enriched activity timeline for a lead — notes, WhatsApp, calls, emails, status changes. Supabase only."""
    try:
        lead_data = supabase_data.get_lead_by_id(lead_id)
        if not lead_data:
            raise HTTPException(status_code=404, detail="Lead not found")

        if _scope_blocks_lead(request, lead_data):
            raise HTTPException(status_code=403, detail="Access denied: this lead is outside your team")
        
        lead_internal_id = lead_data.get('id')
        if not lead_internal_id:
            return []

        activities = []

        # Channel → activity type mapping
        CHANNEL_TYPE = {
            "call": "call",
            "whatsapp": "whatsapp",
            "email": "email",
            "manual": "note",
            "note": "note",
            "system": "status",
        }
        CHANNEL_TITLE = {
            "call": "Call logged",
            "whatsapp": "WhatsApp message",
            "email": "Email sent",
            "manual": "Note added",
            "note": "Note added",
            "system": "System update",
        }

        # ── Notes (typed by channel) from Supabase ───────────────────────────────
        notes = supabase_data.get_notes_for_lead(lead_internal_id)
        for note in notes:
            channel = (note.get('channel') or "manual").lower()
            act_type = CHANNEL_TYPE.get(channel, "note")

            # Detect status-change notes written by system
            content_lower = (note.get('content') or "").lower()
            is_status_note = any(k in content_lower for k in ["status changed", "status updated", "marked as", "enrolled", "not interested"])
            if is_status_note:
                act_type = "status"

            # Detect call duration in content e.g. "Duration: 4m 32s"
            duration = None
            import re as _re
            dur_match = _re.search(r"duration[:\s]+(\d+m?\s*\d*s?)", note.get('content') or "", _re.I)
            if dur_match:
                duration = dur_match.group(1).strip()

            activities.append({
                "id": f"note-{note.get('id')}",
                "type": act_type,
                "title": CHANNEL_TITLE.get(channel, "Note added"),
                "content": note.get('content'),
                "timestamp": note.get('created_at'),
                "user": note.get('created_by') or "System",
                "channel": channel,
                "duration": duration,
                "direction": None,
                "status": None,
            })

        # ── WhatsApp / chat messages from Supabase chat_messages table ──────────────
        if lead_internal_id:
            try:
                chat_resp = supabase_data.client.table('chat_messages').select('*').eq('lead_db_id', lead_internal_id).execute()
                for msg in (chat_resp.data or []):
                    direction = msg.get('direction', 'outbound')
                    act_type = 'whatsapp_in' if direction == 'inbound' else 'whatsapp_out'
                    activities.append({
                        "id": f"chat-{msg.get('id')}",
                        "type": act_type,
                        "title": "WhatsApp " + ("Received" if direction == "inbound" else "Sent"),
                        "content": msg.get('content') or f"[{msg.get('msg_type', 'media')}]",
                        "timestamp": msg.get('timestamp') or msg.get('created_at'),
                        "user": msg.get('sender_name') or ("Lead" if direction == "inbound" else "System"),
                        "channel": "whatsapp",
                        "duration": None,
                        "direction": direction,
                        "status": msg.get('status'),
                    })
            except Exception as _chat_err:
                logger.warning(f"Could not load chat messages for lead {lead_id}: {_chat_err}")

        # ── Synthetic lead-creation event ────────────────────────────────────────
        if lead_data.get('created_at'):
            activities.append({
                "id": "created",
                "type": "created",
                "title": "Lead created",
                "content": f"{lead_data.get('full_name')} added to CRM · Source: {lead_data.get('source') or 'Unknown'}",
                "timestamp": lead_data.get('created_at'),
                "user": lead_data.get('assigned_to') or "System",
                "channel": "system",
                "duration": None,
                "direction": None,
                "status": None,
            })

        # ── Synthetic status event (current status) ───────────────────────────────
        if lead_data.get('updated_at') and lead_data.get('updated_at') != lead_data.get('created_at'):
            activities.append({
                "id": "status-current",
                "type": "status",
                "title": f"Status: {lead_data.get('status')}",
                "content": f"Lead marked as {lead_data.get('status')}",
                "timestamp": lead_data.get('updated_at'),
                "user": lead_data.get('assigned_to') or "System",
                "channel": "system",
                "duration": None,
                "direction": None,
                "status": lead_data.get('status'),
            })

        # Sort newest-first
        activities.sort(key=lambda x: x["timestamp"] or "", reverse=True)

        # Type filter
        if type and type != "all":
            activities = [a for a in activities if a["type"] == type]

        return activities
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get activities for {lead_id}: {e}", exc_info=True)
        # Return empty list instead of failing
        return []


@app.get("/api/leads/{lead_id}/submissions")
def get_lead_submissions(lead_id: str, request: Request):
    """Full submission timeline for a lead — first (original) submission plus
    every repeat, newest field first. Managers+ also get the raw payload.

    Access: anyone who can view the lead (counselors: own leads only)."""
    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    user = _get_request_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    assert_can_view_lead(user, lead)

    include_raw = rbac.has_any_permission(user["role"], (P.VIEW_TEAM_ANALYTICS, P.VIEW_AUDIT_LOGS))
    rows = repeat_leads.list_submissions(lead["id"], include_raw=include_raw)

    return {
        "lead_id": lead.get("lead_id"),
        "full_name": lead.get("full_name"),
        "assigned_to": lead.get("assigned_to"),
        "submission_count": lead.get("submission_count") or len(rows) or 1,
        "is_repeated": bool(lead.get("is_repeated")),
        "first_submission_at": lead.get("first_submission_at"),
        "last_submission_at": lead.get("last_submission_at"),
        "repeat_channels": lead.get("repeat_channels") or [],
        "needs_review": any(r.get("needs_review") for r in rows),
        "submissions": rows,
    }


@app.get("/api/leads/{lead_id}/ai-summary")
def get_lead_ai_summary(lead_id: str):
    """Get AI-generated summary and insights for a lead - SUPABASE ONLY"""
    
    try:
        lead_data = supabase_data.get_lead_by_id(lead_id)
        if not lead_data:
            raise HTTPException(status_code=404, detail="Lead not found")
        
        # Build AI summary from Supabase data
        ai_score = lead_data.get('ai_score', 0) or 0
        conv_prob = lead_data.get('conversion_probability', 0) or 0
        
        return {
            "lead_id": lead_data.get("lead_id"),
            "summary": f"{lead_data.get('full_name', 'Lead')} is interested in {lead_data.get('course_interested', 'courses')}. Currently in {lead_data.get('status', 'Unknown')} status.",
            "key_insights": [
                f"AI Score: {ai_score}/100 - {lead_data.get('ai_segment', 'Unknown')} segment",
                f"Conversion Probability: {int(conv_prob * 100)}%",
                f"Expected Revenue: ${lead_data.get('expected_revenue', 0)}"
            ],
            "recommendations": [lead_data.get('ai_recommendation', 'Follow up with the lead')],
            "next_best_action": "Schedule follow-up call" if lead_data.get('status') == 'Fresh' else "Continue nurturing",
            "urgency": "High" if ai_score > 70 else "Medium" if ai_score > 40 else "Low",
            "sentiment": "positive" if ai_score > 60 else "neutral"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get AI summary for {lead_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to generate AI summary: {str(e)}")

# ============================================================================
# API ENDPOINTS - HOSPITALS
# ============================================================================

def _sync_hospital_primary_city(payload: dict) -> None:
    """Keep the flat `city` column in step with the primary location so the
    country/city filters on GET /api/hospitals still work after the move to
    per-location addresses."""
    locs = payload.get('locations') or []
    if not locs:
        return
    primary = next((loc for loc in locs if loc.get('is_primary')), locs[0])
    if primary and primary.get('city'):
        payload['city'] = primary['city']


@app.post("/api/hospitals", response_model=HospitalResponse,
          dependencies=[Depends(require_team_leader_up)])
def create_hospital(hospital: HospitalCreate):
    """Create hospital - SUPABASE ONLY"""
    
    try:
        payload = hospital.dict()
        payload['created_at'] = datetime.utcnow().isoformat()
        _sync_hospital_primary_city(payload)
        created = supabase_data.create_hospital(payload)
        if not created:
            raise HTTPException(status_code=500, detail="Failed to create hospital")
        return created
    except Exception as e:
        error_msg = str(e)
        if "duplicate key" in error_msg.lower() or "unique" in error_msg.lower():
            raise HTTPException(status_code=409, detail="A hospital with this name already exists.")
        logger.error(f"create_hospital error: {e}")
        raise HTTPException(status_code=500, detail="Failed to create hospital.")

@app.get("/api/hospitals", response_model=List[HospitalResponse])
def get_hospitals(
    skip: int = 0,
    limit: int = 100,
    country: Optional[str] = None,
    status: Optional[str] = None
):
    """Get hospitals with filters - SUPABASE ONLY"""
    
    try:
        query = supabase_data.client.table('hospitals').select('*')

        if country:
            query = query.eq('country', country)
        if status:
            query = query.eq('collaboration_status', status)

        response = query.order('id').range(skip, skip + limit - 1).execute()
        rows = response.data or []

        # Attach clinical-practice student + linked-lead counts (one query each,
        # not per-hospital).
        try:
            sc = supabase_data.client.table('hospital_students').select('hospital_id').execute().data or []
            lc = supabase_data.client.table('hospital_leads').select('hospital_id').execute().data or []
            from collections import Counter as _Counter
            _students = _Counter(r['hospital_id'] for r in sc if r.get('hospital_id') is not None)
            _leads = _Counter(r['hospital_id'] for r in lc if r.get('hospital_id') is not None)
            for h in rows:
                h['student_count'] = _students.get(h.get('id'), 0)
                h['lead_count'] = _leads.get(h.get('id'), 0)
        except Exception as _ce:
            logger.warning(f"hospital counts unavailable: {_ce}")

        return rows
    except Exception as e:
        logger.error(f"Error getting hospitals: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch hospitals")

# ============================================================================
# API ENDPOINTS - COURSES
# ============================================================================

@app.post("/api/courses", response_model=CourseResponse,
          dependencies=[Depends(require_permission(P.MANAGE_SETTINGS))])
def create_course(course: CourseCreate):
    """Create course - SUPABASE ONLY"""
    
    try:
        payload = course.dict()
        payload['created_at'] = datetime.utcnow().isoformat()
        created = supabase_data.create_course(payload)
        if not created:
            raise HTTPException(status_code=500, detail="Failed to create course")
        invalidate_cache(COURSE_CACHE)
        return created
    except Exception as e:
        error_msg = str(e)
        if "duplicate key" in error_msg.lower() or "unique" in error_msg.lower():
            raise HTTPException(status_code=409, detail="A course with this name already exists.")
        logger.error(f"create_course error: {e}")
        raise HTTPException(status_code=500, detail="Failed to create course.")

@app.get("/api/courses", response_model=List[CourseResponse])
@cache_async_result(COURSE_CACHE, "courses_list")
def get_courses(
    skip: int = 0,
    limit: int = 100,
    category: Optional[str] = None,
    is_active: bool = True
):
    """Get courses with filters (cached for 1 hour)"""
    
    try:
        courses = supabase_data.get_courses(is_active=is_active)
        if category:
            courses = [c for c in courses if c.get('category') == category]
        return courses[skip:skip+limit]
    except Exception as e:
        logger.error(f"Error fetching courses: {e}")
        return []

# ============================================================================
# API ENDPOINTS - DASHBOARD & ANALYTICS
# ============================================================================

_NOTIFICATION_PRIORITY = {"error": "high", "warning": "medium", "info": "low", "success": "low"}

from lead_alerts import lead_response_overdue  # noqa: E402


def _compute_raw_notifications(scope_names: Optional[list] = None) -> list:
    """Compute the current notification candidates: overdue follow-ups, stale hot
    leads, follow-ups due today, new leads. Shared by GET /api/notifications and
    the read-all endpoint so both agree on what "all" means.

    scope_names (list) restricts overdue / stale-hot / due-today / new-lead
    notifications to those `assigned_to` names - the caller's own for a
    Counselor, own + reporting subtree for a Manager / Team Leader. None =>
    company-wide (Super Admin / Finance / Marketing)."""
    today = datetime.now(_IST).date()
    now_iso = datetime.utcnow().isoformat()
    notifications = []

    def _scoped(q):
        return q if scope_names is None else q.in_('assigned_to', scope_names)

    # Overdue follow-ups
    overdue_q = _scoped(
        supabase_data.client.table('leads')
        .select('id,lead_id,full_name,course_interested,assigned_to,follow_up_date')
        .lt('follow_up_date', now_iso)
        .not_.in_('status', ['Enrolled', 'Not Interested', 'Junk', 'Dropped', 'TMT No Response', 'Test Lead'])
    )
    overdue_resp = overdue_q.order('follow_up_date', desc=False).limit(50).execute()
    for lead in overdue_resp.data or []:
        if lead.get('follow_up_date'):
            follow_up_dt = datetime.fromisoformat(lead['follow_up_date'].replace('Z', '+00:00'))
            days = (datetime.utcnow() - follow_up_dt).days
            notifications.append({
                "type": "overdue_followup",
                "severity": "error",
                "title": f"Overdue follow-up — {lead['full_name']}",
                "message": f"{days} day{'s' if days != 1 else ''} overdue · {lead.get('course_interested') or 'No course'} · {lead.get('assigned_to') or 'Unassigned'}",
                "lead_id": lead.get('id'),
                "lead_string_id": lead.get('lead_id'),
                "lead_name": lead['full_name'],
                "event_time": lead.get('follow_up_date'),
            })

    # Hot leads not contacted in 3+ days
    three_days_ago = (datetime.utcnow() - timedelta(days=3)).isoformat()
    stale_hot_q = _scoped(
        supabase_data.client.table('leads')
        .select('id,lead_id,full_name,course_interested,assigned_to,last_contact_date')
        .eq('ai_segment', 'Hot')
        .not_.in_('status', ['Enrolled', 'Not Interested'])
        .or_(f'last_contact_date.lt.{three_days_ago},last_contact_date.is.null')
    )
    stale_hot_resp = stale_hot_q.limit(10).execute()
    for lead in stale_hot_resp.data or []:
        notifications.append({
            "type": "stale_hot_lead",
            "severity": "warning",
            "title": f"Hot lead going cold — {lead['full_name']}",
            "message": f"No contact in 3+ days · {lead.get('course_interested') or 'No course'} · {lead.get('assigned_to') or 'Unassigned'}",
            "lead_id": lead.get('id'),
            "lead_string_id": lead.get('lead_id'),
            "lead_name": lead['full_name'],
            "event_time": lead.get('last_contact_date'),
        })

    # Stale-lead recovery reminders — leads the reengagement cron flagged as
    # cold (see reengagement.py). Scoped the same way as everything else here.
    try:
        _reeng_rows = (
            supabase_data.client.table('lead_reengagement')
            .select('lead_id,step,cold_days_at_entry,started_at')
            .eq('status', 'active')
            .limit(50).execute()
        ).data or []
        if _reeng_rows:
            _reeng_lead_ids = [x['lead_id'] for x in _reeng_rows if x.get('lead_id')]
            _reeng_leads = (
                supabase_data.client.table('leads')
                .select('id,lead_id,full_name,course_interested,assigned_to')
                .in_('lead_id', _reeng_lead_ids).execute()
            ).data or []
            _reeng_by_id = {x['lead_id']: x for x in _reeng_leads}
            for row in _reeng_rows:
                lead = _reeng_by_id.get(row.get('lead_id'))
                if not lead:
                    continue
                if scope_names is not None and norm_name(lead.get('assigned_to')) not in {norm_name(n) for n in scope_names}:
                    continue
                notifications.append({
                    "type": "stale_lead_reminder",
                    "severity": "warning",
                    "title": f"Stale lead — {lead['full_name']}",
                    "message": f"No contact in {row.get('cold_days_at_entry', 0)}+ days · reminder {row.get('step', 1)} · "
                               f"{lead.get('course_interested') or 'No course'} · {lead.get('assigned_to') or 'Unassigned'}",
                    "lead_id": lead.get('id'),
                    "lead_string_id": lead.get('lead_id'),
                    "lead_name": lead['full_name'],
                    "event_time": row.get('started_at'),
                })
    except Exception as e:
        logger.warning(f"stale-lead reminder notifications unavailable: {e}")

    # Follow-ups due today (IST calendar day, converted to UTC instants for
    # the query since follow_up_date is stored in UTC)
    today_start_ist = datetime.combine(today, datetime.min.time(), tzinfo=_IST)
    today_end_ist = datetime.combine(today, datetime.max.time(), tzinfo=_IST)
    today_start = today_start_ist.astimezone(_timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
    today_end = today_end_ist.astimezone(_timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
    due_today_q = _scoped(
        supabase_data.client.table('leads')
        .select('id,lead_id,full_name,course_interested,assigned_to,follow_up_date')
        .gte('follow_up_date', today_start)
        .lte('follow_up_date', today_end)
        .not_.in_('status', ['Enrolled', 'Not Interested', 'Junk', 'Dropped', 'TMT No Response', 'Test Lead'])
    )
    due_today_resp = due_today_q.limit(20).execute()
    for lead in due_today_resp.data or []:
        notifications.append({
            "type": "followup_today",
            "severity": "info",
            "title": f"Follow-up due today — {lead['full_name']}",
            "message": f"{lead.get('course_interested') or 'No course'} · {lead.get('assigned_to') or 'Unassigned'}",
            "lead_id": lead.get('id'),
            "lead_string_id": lead.get('lead_id'),
            "lead_name": lead['full_name'],
            "event_time": lead.get('follow_up_date'),
        })

    # New fresh leads not yet worked (includes website enquiries). Unassigned
    # fresh leads are shown to everyone (anyone may claim them); assigned ones
    # respect the caller's scope.
    _fresh_q = (
        supabase_data.client.table('leads')
        .select('id,lead_id,full_name,course_interested,source,created_at,assigned_to,last_contact_date')
        .eq('status', 'Fresh')
        .order('created_at', desc=True)
        .limit(40)
    )
    _fresh_rows = _fresh_q.execute().data or []
    if scope_names is not None:
        _allow = {norm_name(n) for n in scope_names}
        _fresh_rows = [r for r in _fresh_rows
                       if not r.get('assigned_to') or norm_name(r.get('assigned_to')) in _allow][:20]
    else:
        _fresh_rows = _fresh_rows[:20]

    class _R:  # keep the loop below unchanged
        data = _fresh_rows
    fresh_resp = _R()
    for lead in fresh_resp.data or []:
        _late = lead_response_overdue(lead, datetime.utcnow())
        if _late:
            notifications.append({
                "type": "first_response_late",
                "severity": "warning",
                "title": f"No first response yet — {lead['full_name']}",
                "message": f"Waiting {_late} min · {lead.get('source') or 'Unknown source'} · "
                           f"{lead.get('course_interested') or 'No course'} · {lead.get('assigned_to') or 'Unassigned'}",
                "lead_id": lead.get('id'),
                "lead_string_id": lead.get('lead_id'),
                "lead_name": lead['full_name'],
                "event_time": lead.get('created_at'),
            })
            continue
        notifications.append({
            "type": "new_lead",
            "severity": "success",
            "title": f"New lead — {lead['full_name']}",
            "message": f"{lead.get('source') or 'Unknown source'} · {lead.get('course_interested') or 'No course'}",
            "lead_id": lead.get('id'),
            "lead_string_id": lead.get('lead_id'),
            "lead_name": lead['full_name'],
            "event_time": lead.get('created_at'),
        })

    # EMI reminders — overdue and due-within-7-days instalments on enrolled
    # leads, scoped like everything else here (see payments_analytics.py).
    try:
        import payments_analytics as _pa
        from payments_router import scoped_enrolled as _scoped_enrolled
        for n in _pa.emi_notifications(_scoped_enrolled(scope_names), _pa.today_ist()):
            lead = n["lead"]
            overdue = n["kind"] == "emi_overdue"
            notifications.append({
                "type": n["kind"],
                "severity": "error" if overdue else "info",
                "title": (f"EMI overdue — {lead.get('full_name')}" if overdue else f"EMI due soon — {lead.get('full_name')}"),
                "message": (f"{n['count']} EMI{'s' if n['count'] != 1 else ''} · ₹{n['amount']:,.0f} · "
                            + (f"oldest {n['days']} day{'s' if n['days'] != 1 else ''} late" if overdue
                               else ("due today" if n['days'] == 0 else f"next due in {n['days']} day{'s' if n['days'] != 1 else ''}"))
                            + f" · {lead.get('assigned_to') or 'Unassigned'}"),
                "lead_id": lead.get("id"),
                "lead_string_id": lead.get("lead_id"),
                "lead_name": lead.get("full_name"),
                "event_time": now_iso,
            })
    except Exception as e:
        logger.warning(f"EMI notifications unavailable: {e}")

    # Clinical training arrivals: 30 days and 7 days before the start date.
    try:
        import clinical_router as _clin
        import payments_analytics as _pa2
        notifications.extend(_clin.arrival_notifications(scope_names, _pa2.today_ist()))
    except Exception as e:
        logger.warning(f"arrival notifications unavailable: {e}")

    # Monthly digest — in the first 3 days of a month, surface last month's
    # headline numbers (same scope as everything else here) with a pointer to
    # Consolidated Reports. In-CRM only, no email/WhatsApp.
    if today.day <= 3:
        try:
            _last_month = (today.replace(day=1) - timedelta(days=1)).strftime('%Y-%m')
            _enrolled_rows = _scoped(
                supabase_data.client.table('leads')
                .select('id,status,actual_revenue,enrolled_at')
                .eq('status', 'Enrolled')
            ).limit(5000).execute().data or []
            from enrollment_dates import load_enroll_dates
            _enrolled_rows = load_enroll_dates(supabase_data.client, _enrolled_rows)
            _closed = [r for r in _enrolled_rows
                       if str(r.get('enroll_date') or r.get('enrolled_at') or '')[:7] == _last_month]
            if _closed:
                _rev = sum(float(r.get('actual_revenue') or 0) for r in _closed)
                notifications.append({
                    "type": "monthly_digest",
                    "severity": "success",
                    "title": f"{_last_month} results are in",
                    "message": f"{len(_closed)} enrolled · ₹{_rev:,.0f} revenue. Open Consolidated Reports (/reports) for growth and breakdowns.",
                    "lead_id": None,
                    "lead_string_id": None,
                    "lead_name": None,
                    "event_time": now_iso,
                })
        except Exception as e:
            logger.warning(f"monthly digest notification unavailable: {e}")

    for n in notifications:
        n["id"] = f"{n['type']}:{n['lead_id']}"
    return notifications


@app.get("/api/notifications")
def get_notifications(current_user: dict = Depends(get_current_user)):
    """Real notifications, enriched with per-user read/snooze state.
    Scoped to the caller's lead visibility (Counselor: own; Manager / Team
    Leader: own + reporting subtree; Super Admin / Finance / Marketing: all)."""
    try:
        # The same candidates serve everyone with the same visibility, and the bell polls often,
        # so compute them once per scope per minute (cleared when leads change) instead of ~10
        # queries per user per poll. Copies, because the loop below adds fields to each entry.
        _nk = f"notifications_raw:{rbac.scope_cache_suffix(current_user)}"
        _raw = STATS_CACHE.get(_nk)
        if _raw is None:
            _raw = _compute_raw_notifications(lead_scope_names(current_user))
            STATS_CACHE[_nk] = _raw
        notifications = [dict(n) for n in _raw]
        user_email = (current_user.get('email') or '').lower()

        state_by_key = {}
        if user_email and notifications:
            keys = [n["id"] for n in notifications]
            state_resp = (
                supabase_data.client.table('notification_state')
                .select('notification_key,read_at,snoozed_until')
                .eq('user_email', user_email)
                .in_('notification_key', keys)
                .execute()
            )
            state_by_key = {row['notification_key']: row for row in (state_resp.data or [])}

        result = []
        now = datetime.utcnow()
        for n in notifications:
            state = state_by_key.get(n["id"])
            if state and state.get('snoozed_until'):
                snoozed_until = datetime.fromisoformat(state['snoozed_until'].replace('Z', '+00:00')).replace(tzinfo=None)
                if snoozed_until > now:
                    continue  # still snoozed — hide it
            n["priority"] = _NOTIFICATION_PRIORITY.get(n["severity"], "low")
            n["description"] = n["message"]
            n["createdAt"] = n.get("event_time") or now.isoformat()
            n["readAt"] = state.get('read_at') if state else None
            if str(n["type"]).startswith("arrival_") and (current_user.get("role") != "Counselor"):
                n["actionUrl"] = "/clinical-training"
                n["actionLabel"] = "Open Clinical Training"
            elif n.get("lead_string_id"):
                n["actionUrl"] = f"/leads/{n['lead_string_id']}"
                n["actionLabel"] = "View Lead"
            elif n["type"] == "monthly_digest":
                n["actionUrl"] = "/reports"
                n["actionLabel"] = "Open Reports"
            result.append(n)

        return result
    except Exception as e:
        logger.error(f"Error fetching notifications: {e}", exc_info=True)
        return []


_AUDIT_ACTION_TO_TYPES = {
    "create": ["lead_created"],
    "update": ["field_update", "reassignment", "payment", "repeat_submission", "whatsapp", "security"],
}


def _ist_day_start_utc(day: str, plus_days: int = 0) -> str:
    """Start of an Indian calendar day (YYYY-MM-DD) in UTC, the way activities.created_at is stored."""
    start = datetime.strptime(day[:10], "%Y-%m-%d") + timedelta(days=plus_days)
    return (start - timedelta(hours=5, minutes=30)).isoformat()


def _as_utc(ts: Optional[str]) -> Optional[str]:
    """activities.created_at has no zone; say it is UTC so browsers show the right local time."""
    if not ts or ts.endswith("Z") or re.search(r"[+-]\d{2}:?\d{2}$", ts[10:]):
        return ts
    return ts + "Z"

_AUDIT_TYPE_TO_ACTION = {
    "lead_created": "create",
    "field_update": "update",
    "reassignment": "update",
}

@app.get("/api/audit-logs",
         dependencies=[Depends(require_permission(P.VIEW_AUDIT_LOGS))])
def get_audit_logs(
    page: int = 1,
    limit: int = 50,
    user: Optional[str] = None,
    action: Optional[str] = None,
    entityType: Optional[str] = None,
    search: Optional[str] = None,
    date_from: Optional[str] = Query(None, alias="from"),
    date_to: Optional[str] = Query(None, alias="to"),
):
    """Get recent activity logs as audit trail - SUPABASE ONLY

    This table only tracks lead-related activity (creation, field updates,
    reassignment) - there's no cross-system audit trail for users/payments/
    roles/settings yet. entityType values other than "lead" correctly
    return no results rather than pretending to filter data that isn't
    tracked here.
    """
    try:
        if entityType and entityType != "lead":
            return {"logs": [], "total": 0, "page": page, "limit": limit, "pages": 0}
        if action and action not in _AUDIT_ACTION_TO_TYPES:  # e.g. "login": not recorded, so nothing matches
            return {"logs": [], "total": 0, "page": page, "limit": limit, "pages": 0}

        offset = (page - 1) * limit

        def build_query(q):
            if user:
                q = q.ilike('created_by', f'%{user}%')
            if action:
                q = q.in_('activity_type', _AUDIT_ACTION_TO_TYPES[action])
            if search:
                safe_search = re.sub(r"[%_\(\),\"]", "", search).strip()[:100]
                if safe_search:
                    q = q.or_(f"description.ilike.%{safe_search}%,created_by.ilike.%{safe_search}%")
            if date_from:
                q = q.gte('created_at', _ist_day_start_utc(date_from))
            if date_to:  # the whole of that day counts
                q = q.lt('created_at', _ist_day_start_utc(date_to, 1))
            return q

        response = build_query(
            supabase_data.client.table('activities').select('*')
        ).order('created_at.desc.nullslast').range(offset, offset + limit - 1).execute()
        activities = response.data if response.data else []

        count_response = build_query(
            supabase_data.client.table('activities').select('id', count='exact')
        ).execute()
        total = count_response.count if count_response.count else 0

        logs = [
            {
                "id": a.get('id'),
                "lead_id": a.get('lead_id'),
                "entityId": a.get('lead_id'),
                "entityType": "lead",
                "activity_type": a.get('activity_type'),
                "action": _AUDIT_TYPE_TO_ACTION.get(a.get('activity_type'), 'update'),
                "description": a.get('description'),
                "created_by": a.get('created_by'),
                "performedBy": a.get('created_by'),
                "created_at": _as_utc(a.get('created_at')),
                "createdAt": _as_utc(a.get('created_at')),
            }
            for a in activities
        ]

        return {
            "logs": logs,
            "total": total,
            "page": page,
            "limit": limit,
            "pages": (total + limit - 1) // limit
        }
    except Exception as e:
        logger.error(f"Error getting audit logs: {e}")
        return {"logs": [], "total": 0, "page": page, "limit": limit, "pages": 0}


@app.get("/api/admin/lead-update-activity",
         # CREATE_LEAD = everyone who works leads; a counselor only ever gets their own rows (scoped below)
         dependencies=[Depends(require_permission(P.VIEW_AUDIT_LOGS, P.VIEW_TEAM_ANALYTICS, P.CREATE_LEAD)),
                       Depends(require_page("/activity", "/lead-update-activity"))])
def get_lead_update_activity(
    date: Optional[str] = None,        # YYYY-MM-DD — single day (legacy)
    date_from: Optional[str] = None,   # YYYY-MM-DD — range start (inclusive)
    date_to: Optional[str] = None,     # YYYY-MM-DD — range end   (inclusive)
    user: Optional[str] = None,        # filter to specific user (admin/manager only)
    days: int = 7,                     # how many past days (ignored when date or date_from/to is set)
    current_user: dict = Depends(get_current_user),
):
    """
    Per-user lead-update activity summary.

    Hierarchy-scoped: a Counselor only sees their own name; a Manager / Team
    Leader only sees users in their reporting subtree; Super Admin sees all.
    """
    _scope = rbac.lead_scope_names(current_user)     # None => unrestricted
    _scope_allow = None if _scope is None else {rbac.norm_name(n) for n in _scope}
    if _scope_allow is not None:
        if user:
            # A specific user was requested — honour it only if in scope.
            if rbac.norm_name(user) not in _scope_allow:
                return {"rows": [], "total_users": 0, "date_from": "", "date_to": ""}
        elif len(_scope_allow) == 1:
            # Counselor (or a manager whose subtree is just themselves):
            # push the filter down to the query for efficiency.
            user = current_user.get("full_name") or current_user.get("email")
    try:
        from datetime import timezone

        # ── Date window ──────────────────────────────────────────────────────
        if date_from and date_to:
            _from = f"{date_from}T00:00:00"
            _to   = f"{date_to}T23:59:59.999"
        elif date:
            _from = f"{date}T00:00:00"
            _to   = f"{date}T23:59:59.999"
        else:
            today_utc  = datetime.utcnow().date()
            start_date = today_utc - timedelta(days=max(1, days) - 1)
            _from = f"{start_date}T00:00:00"
            _to   = f"{today_utc}T23:59:59.999"
        date_from = _from
        date_to   = _to

        # Repeat loads (refresh, revisit, several people on the same range) reuse
        # the last result for a minute instead of re-reading ~10k rows. The key
        # carries the caller's visibility scope so one user's view is never served
        # to another (STATS_CACHE is also partitioned per visibility).
        _ck = f"lead_update_activity:{rbac.scope_cache_suffix(current_user)}:{date_from}:{date_to}:{(user or '').strip().lower()}"
        _cached = STATS_CACHE.get(_ck)
        if _cached is not None:
            return _cached

        # ── Pull activities + notes in the window ────────────────────────────
        # Pages are fetched in parallel (this used to be ~45 sequential round
        # trips for a week of data) and the handler is a plain `def`, so it runs
        # in a worker thread instead of freezing the event loop for everyone.
        from concurrent.futures import ThreadPoolExecutor
        _PAGE = 1000

        def _window_rows(table: str, cols: str) -> list:
            def page(offset):
                q = (
                    supabase_data.client.table(table).select(cols)
                    .gte("created_at", date_from).lte("created_at", date_to)
                    .order("created_at", desc=True)
                )
                if user:
                    q = q.ilike("created_by", user.strip())
                return q.range(offset, offset + _PAGE - 1).execute().data or []

            rows = list(page(0))
            if len(rows) < _PAGE:
                return rows
            try:
                cq = (
                    supabase_data.client.table(table).select("id", count="exact")
                    .gte("created_at", date_from).lte("created_at", date_to)
                )
                if user:
                    cq = cq.ilike("created_by", user.strip())
                total = cq.limit(1).execute().count
            except Exception:
                total = None
            if not total:
                offset = _PAGE
                while True:
                    batch = page(offset)
                    rows.extend(batch)
                    if len(batch) < _PAGE:
                        return rows
                    offset += _PAGE
            with ThreadPoolExecutor(max_workers=6) as pool:
                for batch in pool.map(page, range(_PAGE, total, _PAGE)):
                    rows.extend(batch)
            return rows

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_act = pool.submit(_window_rows, "activities", "id,lead_id,activity_type,description,created_by,created_at")
            f_notes = pool.submit(_window_rows, "notes", "id,lead_id,content,created_by,created_at,channel")
            activities, notes = f_act.result(), f_notes.result()

        # ── Collect all unique INTEGER lead db-ids so we can resolve names ──────
        # activities.lead_id and notes.lead_id both store the INTEGER `id`
        # column of the leads table, NOT the string "LEAD00123" lead_id.
        all_db_ids = list({
            int(a["lead_id"]) for a in activities if a.get("lead_id") is not None
        } | {
            int(n["lead_id"]) for n in notes if n.get("lead_id") is not None
        })

        # lead_info keyed by INTEGER id → lead dict (includes string lead_id)
        lead_info: dict = {}

        def _lead_batch(batch):
            try:
                return (
                    supabase_data.client.table("leads")
                    .select("id,lead_id,full_name,status,phone,country,course_interested,assigned_to")
                    .in_("id", batch).execute().data or []
                )
            except Exception as ex:
                logger.warning(f"Lead info batch fetch failed: {ex}")
                return []

        _batches = [all_db_ids[i:i + 100] for i in range(0, len(all_db_ids), 100)]
        # Worker threads don't inherit the request's context, so hand each one a
        # copy — otherwise the unassigned-leads guard would silently not apply.
        import contextvars as _cv
        _ctxs = [_cv.copy_context() for _ in _batches]
        with ThreadPoolExecutor(max_workers=6) as pool:
            for leads_chunk in pool.map(lambda c, b: c.run(_lead_batch, b), _ctxs, _batches):
                for lead in leads_chunk:
                    lead_info[int(lead["id"])] = lead

        # A user restricted from unassigned leads must not see activity/notes
        # about leads they can't open (those leads are absent from lead_info).
        if visibility.hide_unassigned_active():
            activities = [a for a in activities if a.get("lead_id") is None or int(a["lead_id"]) in lead_info]
            notes = [n for n in notes if n.get("lead_id") is None or int(n["lead_id"]) in lead_info]

        def day_key(ts: str) -> str:
            """Return YYYY-MM-DD from an ISO timestamp."""
            return ts[:10] if ts else "unknown"

        def lead_str_id(db_id) -> str:
            """Return the string lead_id (e.g. 'LEAD00123') for navigation."""
            info = lead_info.get(int(db_id) if db_id is not None else -1, {})
            return info.get("lead_id") or str(db_id)

        # ── Aggregate by (user, day) ──────────────────────────────────────────
        # Structure: buckets[user][day] = { db_ids: set, events: list }
        from collections import defaultdict
        buckets: dict = defaultdict(lambda: defaultdict(lambda: {"db_ids": set(), "events": []}))

        for a in activities:
            u   = a.get("created_by") or "Unknown"
            d   = day_key(a.get("created_at", ""))
            lid = a.get("lead_id")   # integer
            buckets[u][d]["events"].append({
                "type":        a.get("activity_type", "update"),
                "description": a.get("description", ""),
                "db_id":       lid,
                "lead_id":     lead_str_id(lid) if lid is not None else None,
                "ts":          a.get("created_at"),
            })
            if lid is not None:
                buckets[u][d]["db_ids"].add(int(lid))

        for n in notes:
            u   = n.get("created_by") or "Unknown"
            d   = day_key(n.get("created_at", ""))
            lid = n.get("lead_id")   # integer
            channel = n.get("channel") or "manual"
            content = (n.get("content") or "")[:120]
            buckets[u][d]["events"].append({
                "type":        f"note_{channel}",
                "description": content,
                "db_id":       lid,
                "lead_id":     lead_str_id(lid) if lid is not None else None,
                "ts":          n.get("created_at"),
            })
            if lid is not None:
                buckets[u][d]["db_ids"].add(int(lid))

        # ── Build response ────────────────────────────────────────────────────
        rows = []
        for u_name, days_map in buckets.items():
            for day_str, data in days_map.items():
                db_ids = list(data["db_ids"])
                events = data["events"]

                # Count by type
                type_counts: dict = defaultdict(int)
                for ev in events:
                    type_counts[ev["type"]] += 1

                action_summary = [
                    {"type": t, "count": c}
                    for t, c in sorted(type_counts.items(), key=lambda x: -x[1])
                ]

                # Per-lead detail — keyed by STRING lead_id for frontend navigation
                seen_str_ids: set = set()
                leads_detail = []
                for db_id in db_ids:
                    info       = lead_info.get(db_id, {})
                    str_lid    = info.get("lead_id") or str(db_id)
                    if str_lid in seen_str_ids:
                        continue
                    seen_str_ids.add(str_lid)
                    lead_evs   = [ev for ev in events if ev.get("db_id") == db_id]
                    leads_detail.append({
                        "lead_id":           str_lid,
                        "db_id":             db_id,
                        "full_name":         info.get("full_name") or str_lid,
                        "status":            info.get("status", ""),
                        "phone":             info.get("phone", ""),
                        "country":           info.get("country", ""),
                        "course_interested": info.get("course_interested", ""),
                        "assigned_to":       info.get("assigned_to", ""),
                        "events":            lead_evs,
                    })
                leads_detail.sort(key=lambda x: x["full_name"] or "")

                rows.append({
                    "user":           u_name,
                    "date":           day_str,
                    "leads_updated":  len(leads_detail),
                    "total_events":   len(events),
                    "action_summary": action_summary,
                    "leads":          leads_detail,
                })

        # Hierarchy scope: keep only users the caller is allowed to monitor
        # (Manager / Team Leader -> reporting subtree). "Unknown" actor rows
        # are dropped for a scoped caller.
        if _scope_allow is not None:
            rows = [r for r in rows if rbac.norm_name(r.get("user")) in _scope_allow]

        # Sort by date desc, then user
        rows.sort(key=lambda r: (r["date"], r["user"]), reverse=True)

        _scoped_users = len({r["user"] for r in rows}) if _scope_allow is not None else len(buckets)
        result = {"rows": rows, "total_users": _scoped_users, "date_from": date_from[:10], "date_to": date_to[:10]}
        STATS_CACHE[_ck] = result
        return result

    except Exception as e:
        # Fail loudly: an empty 200 here made the page look like "no activity" (or
        # spin) when the database had merely timed out. A 503 shows the Retry state.
        logger.error(f"Lead update activity error: {e}", exc_info=True)
        raise HTTPException(status_code=503, detail="Couldn't load activity right now — please retry")


@app.get("/api/leads/followups/today")
def get_followups_today(request: Request, assigned_to: Optional[str] = None):
    """All leads with follow_up_date = today + overdue, for the daily work view"""
    
    try:
        # Visibility scope: Counselor -> own; Manager / Team Leader -> own +
        # reporting subtree; Super Admin / Finance / Marketing -> everyone.
        # Any client assigned_to filter is intersected with what's allowed.
        _scope_user = _get_request_user(request)
        if _scope_user is None:
            raise HTTPException(status_code=401, detail="Not authenticated")
        _scope_names = resolve_assignee_filter(_scope_user, [assigned_to] if assigned_to else [])
        # _scope_names: None => unrestricted; [] => filtered outside scope; list => restrict

        # "Today" means the IST calendar day (the business runs on IST) -
        # datetime.utcnow().date() was wrong for ~5.5 hours around midnight
        # IST (UTC 18:30-23:59), silently shifting the overdue/due-today
        # split by up to a day during that window.
        today = datetime.now(_IST).date()
        today_start_ist = datetime.combine(today, datetime.min.time(), tzinfo=_IST)
        today_end_ist = datetime.combine(today, datetime.max.time(), tzinfo=_IST)
        today_start = today_start_ist.astimezone(_timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
        today_end = today_end_ist.astimezone(_timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
        active_statuses = ["Enrolled", "Not Interested", "Junk", "Dropped", "TMT No Response", "Test Lead"]
        _LIST_COLS = ('id,lead_id,full_name,phone,whatsapp,course_interested,status,ai_segment,'
                      'ai_score,assigned_to,follow_up_date,last_contact_date,country,next_action,'
                      'primary_objection,churn_risk')

        def _paginate(build_query):
            """Collect every matching row past Supabase's 1000-row response cap.
            build_query must return a fresh, unexecuted query builder each call -
            supabase-py's builder can't be reused for a second .range() call."""
            rows = []
            offset = 0
            page_size = 1000
            while True:
                batch = build_query().order('id').range(offset, offset + page_size - 1).execute()
                page = batch.data or []
                rows.extend(page)
                if len(page) < page_size:
                    break
                offset += page_size
            return rows

        def _apply_scope(q):
            if _scope_names is None:
                return q
            return q.in_('assigned_to', _scope_names or ["\x00none"])

        def _build_overdue():
            q = (
                supabase_data.client.table('leads')
                .select(_LIST_COLS)
                .not_.in_('status', active_statuses)
                .not_.is_('follow_up_date', 'null')
                .lt('follow_up_date', today_start)
                .order('follow_up_date', desc=False)
            )
            return _apply_scope(q)

        def _build_today():
            q = (
                supabase_data.client.table('leads')
                .select(_LIST_COLS)
                .not_.in_('status', active_statuses)
                .gte('follow_up_date', today_start)
                .lte('follow_up_date', today_end)
                .order('follow_up_date', desc=False)
            )
            return _apply_scope(q)

        overdue_rows = _paginate(_build_overdue)
        today_rows = _paginate(_build_today)

        def _priority_score(lead):
            """Higher = call this lead first. Blends conversion likelihood (ai_score),
            urgency of losing them (churn_risk), and how overdue they already are —
            so counselors work their highest-value leads first instead of oldest-date-first."""
            ai_score = lead.get('ai_score') or 0
            churn_risk = lead.get('churn_risk') or 0
            days_overdue = 0
            fu = lead.get('follow_up_date')
            if fu:
                try:
                    fu_dt = datetime.fromisoformat(str(fu).replace('Z', '+00:00')).replace(tzinfo=None)
                    days_overdue = max(0, (datetime.utcnow() - fu_dt).days)
                except Exception:
                    pass
            overdue_factor = min(days_overdue, 14) / 14 * 100
            return round(ai_score * 0.5 + churn_risk * 100 * 0.3 + overdue_factor * 0.2, 1)

        def fmt(lead):
            return {
                "id": lead.get('id'),
                "lead_id": lead.get('lead_id'),
                "full_name": lead.get('full_name'),
                "phone": lead.get('phone'),
                "whatsapp": lead.get('whatsapp'),
                "course_interested": lead.get('course_interested'),
                "status": str(lead.get('status', '')),
                "ai_segment": str(lead.get('ai_segment', '')),
                "ai_score": round(lead.get('ai_score') or 0, 1),
                "assigned_to": lead.get('assigned_to'),
                "follow_up_date": lead.get('follow_up_date'),
                "last_contact_date": lead.get('last_contact_date'),
                "country": lead.get('country'),
                "next_action": lead.get('next_action'),
                "primary_objection": lead.get('primary_objection'),
                "churn_risk": round(lead.get('churn_risk') or 0, 2),
                "priority_score": _priority_score(lead),
            }

        overdue_list = sorted((fmt(l) for l in overdue_rows), key=lambda l: -l['priority_score'])
        today_list = sorted((fmt(l) for l in today_rows), key=lambda l: -l['priority_score'])

        return {
            "overdue": overdue_list,
            "today": today_list,
            "overdue_count": len(overdue_list),
            "today_count": len(today_list),
        }
    except Exception as e:
        if isinstance(e, HTTPException):
            raise
        logger.error(f"Error fetching followups: {e}", exc_info=True)
        # An empty 200 here read as "no follow-ups, all clear" when the database had only timed out.
        raise HTTPException(status_code=503, detail="Couldn't load follow-ups right now - please retry")


# ── Follow-ups work list (tabs, true counts, paged cards) ────────────────────
# Rows are kept 30 s per scope+tab and dropped the moment any lead changes, so what a counselor just
# did shows immediately; between changes, many people opening the page cost one set of queries.
_FOLLOWUP_ROWS = _cache_mod.TTLCache(maxsize=64, ttl=30)
_FOLLOWUP_COUNTS = _cache_mod.TTLCache(maxsize=64, ttl=30)
_FOLLOWUP_TEAM = _cache_mod.TTLCache(maxsize=32, ttl=120)   # a summary: two minutes old is fine
_cache_mod.on_lead_cache_cleared(_FOLLOWUP_ROWS.clear)
_cache_mod.on_lead_cache_cleared(_FOLLOWUP_COUNTS.clear)


@app.get("/api/followups")
def followups_list(tab: str = "overdue", skip: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100),
                   assigned_to: Optional[str] = None, search: str = "", sort: str = "priority",
                   bucket: Optional[str] = None, status: Optional[str] = None, segment: Optional[str] = None,
                   current_user: dict = Depends(current_active_user)):
    """One tab of the follow-up work list, plus exact counts for every tab.

    Scoped to the caller's visibility (a counselor sees their own, a manager their team)."""
    if tab not in followups.TABS:
        raise HTTPException(status_code=422, detail="tab must be overdue, today, upcoming or unscheduled")
    if sort not in ("priority", "due", "oldest"):
        raise HTTPException(status_code=422, detail="sort must be priority, due or oldest")
    scope = resolve_assignee_filter(current_user, [assigned_to] if assigned_to else [])
    scope_key = None if scope is None else tuple(sorted(scope))
    win = followups.windows(datetime.utcnow())
    try:
        ckey = (scope_key, str(win["today"]))
        counts = _FOLLOWUP_COUNTS.get(ckey)
        if counts is None:
            counts = followups.count_tabs(supabase_data.client, win, scope)
            _FOLLOWUP_COUNTS[ckey] = counts
        rkey = (tab, scope_key, str(win["today"]))
        rows = _FOLLOWUP_ROWS.get(rkey)
        if rows is None:
            rows = followups.fetch_rows(supabase_data.client, tab, win, scope)
            _FOLLOWUP_ROWS[rkey] = rows
        out = followups.page(rows, win, skip=skip, limit=limit, sort=sort, search=search, status=status,
                             segment=segment, bucket=bucket, tab=tab)
        out.update({"tab": tab, "counts": counts, "today": str(win["today"])})
        return out
    except Exception as e:
        logger.error(f"followups_list failed: {e}", exc_info=True)
        raise HTTPException(status_code=503, detail="Couldn't load follow-ups right now - please retry")


@app.get("/api/followups/team")
def followups_team(current_user: dict = Depends(require_permission(P.VIEW_TEAM_ANALYTICS))):
    """Who is behind: late, very late, due today and no-next-step leads per person, for the caller's team."""
    scope = rbac.lead_scope_names(current_user)
    win = followups.windows(datetime.utcnow())
    key = ("team", None if scope is None else tuple(sorted(scope)), str(win["today"]))
    try:
        rows = _FOLLOWUP_TEAM.get(key)
        if rows is None:
            rows = followups.team_summary(supabase_data.client, win, scope)
            _FOLLOWUP_TEAM[key] = rows
        return {"people": rows, "today": str(win["today"])}
    except Exception as e:
        logger.error(f"followups_team failed: {e}", exc_info=True)
        raise HTTPException(status_code=503, detail="Couldn't load the team's follow-ups right now - please retry")


@app.get("/api/followups/queue")
def followups_queue(limit: int = Query(15, ge=1, le=50), current_user: dict = Depends(current_active_user)):
    """Work these first: a short ranked list from the caller's own leads, each with the reason it is there."""
    win = followups.windows(datetime.utcnow())
    try:
        return followups.work_queue(supabase_data.client, win, [rbac.user_identity(current_user)], limit)
    except Exception as e:
        logger.error(f"followups_queue failed: {e}", exc_info=True)
        raise HTTPException(status_code=503, detail="Couldn't load your work list right now - please retry")


def _fetch_all_leads(columns: str, filters: dict = None, date_from: str = None,
                      date_to: str = None, date_column: str = 'created_at',
                      assigned_to_in: Optional[list] = None) -> list:
    """Fetch ALL leads from Supabase by paginating through 1000-row pages.
    Supabase default limit is 1000 rows; without explicit pagination, queries
    silently truncate results. Use this helper for any analytics/stats query
    that needs the full dataset.

    date_from/date_to (ISO date or datetime strings) optionally scope the
    query to a date range on date_column — every analytics/admin endpoint
    that calls this shares the same "created_from"/"created_to" naming as
    the main /api/leads filters for consistency.
    """
    results = []
    offset = 0
    page_size = 1000
    while True:
        q = supabase_data.client.table('leads').select(columns)
        if filters:
            for col, val in filters.items():
                q = q.eq(col, val)
        if assigned_to_in is not None:
            # Caller's lead-visibility scope (Manager/Team Leader -> subtree).
            # An empty list would match nothing, which is the correct fail-closed
            # behaviour for a caller entitled to a scope that resolves to no one.
            q = q.in_('assigned_to', assigned_to_in or ['\x00__no_lead_access__'])
        if date_from:
            q = q.gte(date_column, date_from)
        if date_to:
            q = q.lte(date_column, date_to)
        # A fixed order is essential: without one, pages can overlap and leads are counted twice or missed.
        batch = (q.order('id').range(offset, offset + page_size - 1).execute().data or [])
        results.extend(batch)
        if len(batch) < page_size:
            break
        offset += page_size
    return results


@app.get("/api/dashboard/stats", response_model=DashboardStats)
@cache_async_result(STATS_CACHE, "dashboard_stats")
def get_dashboard_stats(request: Request, created_from: Optional[str] = None, created_to: Optional[str] = None):
    """Get dashboard statistics (cached for 1 minute). Counselors see only their stats.

    created_from/created_to optionally scope total_leads/hot_leads/etc. to a
    date range instead of all-time. Either way, `trends` is always computed
    as a real period-over-period comparison (the selected range vs. the
    immediately preceding range of equal length, or last-30-days vs. the
    30 days before that when no range is given) — this replaces what used
    to be hardcoded placeholder percentages on the frontend.
    """

    # Scope stats to the caller's lead visibility (Counselor: own; Manager /
    # Team Leader: own + reporting subtree; Super Admin / Finance / Marketing:
    # everything).
    _scope_names = _request_lead_scope(request)     # None => unrestricted

    def _scope_q(q):
        return q if _scope_names is None else q.in_('assigned_to', _scope_names)

    try:
        now = datetime.utcnow()

        # ── Period-over-period trends ──────────────────────────────────
        if created_from and created_to:
            period_start = datetime.fromisoformat(str(created_from).replace('Z', '+00:00')).replace(tzinfo=None)
            period_end   = datetime.fromisoformat(str(created_to).replace('Z', '+00:00')).replace(tzinfo=None)
        else:
            period_end   = now
            period_start = now - timedelta(days=30)
        period_len = period_end - period_start
        prev_start = period_start - period_len
        prev_end   = period_start

        def _window_stats(gte_dt, lt_dt):
            q = supabase_data.client.table('leads').select('status,actual_revenue,ai_segment') \
                .gte('created_at', gte_dt.isoformat()).lt('created_at', lt_dt.isoformat())
            q = _scope_q(q).order('id')
            rows = []
            offset = 0
            while True:
                batch = q.range(offset, offset + 999).execute().data or []
                rows.extend(batch)
                if len(batch) < 1000:
                    break
                offset += 1000
            total = len(rows)
            hot  = sum(1 for r in rows if str(r.get('ai_segment', '')).lower() == 'hot')
            warm = sum(1 for r in rows if str(r.get('ai_segment', '')).lower() == 'warm')
            cold = sum(1 for r in rows if str(r.get('ai_segment', '')).lower() == 'cold')
            junk = sum(1 for r in rows if str(r.get('ai_segment', '')).lower() == 'junk')
            enrolled = sum(1 for r in rows if r.get('status') == 'Enrolled')
            revenue = sum(r.get('actual_revenue') or 0 for r in rows if r.get('status') == 'Enrolled')
            return {'total': total, 'hot': hot, 'warm': warm, 'cold': cold, 'junk': junk,
                    'enrolled': enrolled, 'revenue': revenue}

        current_window  = _window_stats(period_start, period_end)
        previous_window = _window_stats(prev_start, prev_end)

        def _trend(curr_val, prev_val):
            if not prev_val:
                return None
            pct = round((curr_val - prev_val) / prev_val * 100, 1)
            return {"value": abs(pct), "isUp": pct >= 0}

        current_conv_rate  = (current_window['enrolled'] / current_window['total'] * 100) if current_window['total'] else 0
        previous_conv_rate = (previous_window['enrolled'] / previous_window['total'] * 100) if previous_window['total'] else 0

        trends = {
            "total_leads":     _trend(current_window['total'], previous_window['total']),
            "hot_leads":       _trend(current_window['hot'], previous_window['hot']),
            "conversion_rate": _trend(current_conv_rate, previous_conv_rate),
            "total_revenue":   _trend(current_window['revenue'], previous_window['revenue']),
        }

        # Get basic stats from Supabase (filtered for counselors) — all-time
        # by default, or scoped to the requested range when one is given.
        if created_from and created_to:
            basic_stats = {
                'total': current_window['total'],
                'hot': current_window['hot'],
                'warm': current_window['warm'],
                'cold': current_window['cold'],
                'junk': current_window['junk'],
                'conversions': current_window['enrolled'],
                'conversion_rate': round(current_conv_rate, 2),
                'revenue': current_window['revenue'],
            }
        else:
            basic_stats = supabase_data.get_dashboard_stats(assigned_to_names=_scope_names)
        today_start = f"{now.date().isoformat()}T00:00:00"
        week_start = (now - timedelta(days=7)).isoformat()
        month_start = (now - timedelta(days=30)).isoformat()

        today_resp = _scope_q(
            supabase_data.client.table('leads').select('id', count='exact').gte('created_at', today_start)
        ).execute()

        week_resp = _scope_q(
            supabase_data.client.table('leads').select('id', count='exact').gte('created_at', week_start)
        ).execute()

        month_resp = _scope_q(
            supabase_data.client.table('leads').select('id', count='exact').gte('created_at', month_start)
        ).execute()

        # Get expected revenue — paginate to bypass Supabase 1000-row default
        expected_revenue = 0.0
        _rev_offset = 0
        while True:
            _rq = _scope_q(supabase_data.client.table('leads').select('expected_revenue'))
            _rr = _rq.order('id').range(_rev_offset, _rev_offset + 999).execute()
            _batch = _rr.data or []
            expected_revenue += sum(l.get('expected_revenue', 0) or 0 for l in _batch)
            if len(_batch) < 1000:
                break
            _rev_offset += 1000

        # Get avg score — paginate to bypass Supabase 1000-row default
        scores = []
        _sc_offset = 0
        while True:
            _sq = _scope_q(supabase_data.client.table('leads').select('ai_score').not_.is_('ai_score', 'null'))
            _sr = _sq.order('id').range(_sc_offset, _sc_offset + 999).execute()
            _batch = _sr.data or []
            scores.extend(l.get('ai_score', 0) for l in _batch if l.get('ai_score'))
            if len(_batch) < 1000:
                break
            _sc_offset += 1000
        avg_score = sum(scores) / len(scores) if scores else 0
        
        return DashboardStats(
            total_leads=basic_stats['total'],
            hot_leads=basic_stats['hot'],
            warm_leads=basic_stats['warm'],
            cold_leads=basic_stats['cold'],
            junk_leads=basic_stats['junk'],
            total_conversions=basic_stats['conversions'],
            conversion_rate=basic_stats['conversion_rate'],
            total_revenue=basic_stats['revenue'],
            expected_revenue=round(expected_revenue, 2),
            leads_today=today_resp.count if hasattr(today_resp, 'count') else 0,
            leads_this_week=week_resp.count if hasattr(week_resp, 'count') else 0,
            leads_this_month=month_resp.count if hasattr(month_resp, 'count') else 0,
            avg_ai_score=avg_score,
            trends=trends
        )
    except Exception as e:
        logger.error(f"Error getting dashboard stats: {e}")
        return DashboardStats(
            total_leads=0, hot_leads=0, warm_leads=0, cold_leads=0, junk_leads=0,
            total_conversions=0, conversion_rate=0, total_revenue=0, expected_revenue=0,
            leads_today=0, leads_this_week=0, leads_this_month=0, avg_ai_score=0
        )

@app.get("/api/counselors", response_model=List[CounselorResponse])
def get_counselors(actor: dict = Depends(current_active_user)):
    """Get all counselors from users table.

    Hierarchy-scoped: a Manager / Team Leader (and a Counselor) only sees
    themselves + their reporting subtree. Super Admin sees everyone."""

    try:
        # Get users with counselor roles
        all_users = supabase_data.get_all_users()
        users = [u for u in all_users if u.get('role') in ['Counselor', 'Team Leader', 'Manager'] and u.get('is_active')]
        _scope = rbac.lead_scope_names(actor)   # None => unrestricted
        if _scope is not None:
            _allow = {rbac.norm_name(n) for n in _scope}
            users = [u for u in users if rbac.norm_name(u.get('full_name')) in _allow]
        
        # Get all leads for stats calculation
        all_leads = _fetch_all_leads('assigned_to,status')
        
        counselors = []
        for user in users:
            user_leads = [l for l in all_leads if l.get('assigned_to') == user.get('full_name')]
            total_leads = len(user_leads)
            total_conversions = sum(1 for l in user_leads if l.get('status') == 'Enrolled')

            counselors.append({
                "id": user.get('id'),
                "name": user.get('full_name'),
                "email": user.get('email'),
                "phone": user.get('phone') or "",
                "is_active": user.get('is_active'),
                "specialization": user.get('role'),
                "total_leads": total_leads,
                "total_conversions": total_conversions,
                "conversion_rate": round((total_conversions / total_leads * 100) if total_leads > 0 else 0, 1),
                "created_at": user.get('created_at')
            })

        return counselors
    except Exception as e:
        logger.error(f"Error fetching counselors: {e}")
        return []


@app.get("/api/counselors/performance",
         dependencies=[Depends(require_permission(P.VIEW_TEAM_ANALYTICS))])
def get_counselor_performance(current_user: dict = Depends(current_active_user)):
    """Live counselor performance computed from leads table - SUPABASE ONLY.

    Hierarchy-scoped: a Manager / Team Leader only sees their own reporting
    subtree. Cached 1 minute per visibility scope.

    Note: field names (`name`, `revenue`, `overdue`, `followups_today`,
    `avg_ai_score`) must match what CounselorPerformanceWidget.js expects —
    this previously returned `counselor` and omitted 4 of the widget's
    columns, so most of the dashboard widget was silently rendering undefined."""

    _scope = rbac.lead_scope_names(current_user)   # None => unrestricted
    _ck = f"counselor_performance:{rbac.scope_cache_suffix(current_user)}"
    if _ck in STATS_CACHE:
        return STATS_CACHE[_ck]
    try:
        leads = _fetch_all_leads('assigned_to,status,ai_segment,ai_score,actual_revenue,follow_up_date',
                                 assigned_to_in=_scope)

        today = datetime.utcnow().date()
        closed_statuses = TERMINAL_STATUSES

        counselor_stats = {}
        for lead in leads:
            counselor = lead.get('assigned_to') or 'Unassigned'
            stats = counselor_stats.setdefault(counselor, {
                'total_leads': 0, 'enrolled': 0, 'hot_leads': 0, 'not_interested': 0,
                'revenue': 0.0, 'overdue': 0, 'followups_today': 0, 'ai_score_sum': 0.0, 'ai_score_count': 0,
            })

            status = lead.get('status')
            stats['total_leads'] += 1
            if status == 'Enrolled':
                stats['enrolled'] += 1
                stats['revenue'] += lead.get('actual_revenue') or 0
            if lead.get('ai_segment') == 'Hot':
                stats['hot_leads'] += 1
            if status == 'Not Interested':
                stats['not_interested'] += 1

            if status not in closed_statuses:
                stats['ai_score_sum'] += lead.get('ai_score') or 0
                stats['ai_score_count'] += 1
                fu = lead.get('follow_up_date')
                if fu:
                    try:
                        fu_date = datetime.fromisoformat(str(fu).replace('Z', '+00:00')).date()
                        if fu_date < today:
                            stats['overdue'] += 1
                        elif fu_date == today:
                            stats['followups_today'] += 1
                    except Exception:
                        pass

        results = []
        for counselor, stats in counselor_stats.items():
            conversion_rate = (stats['enrolled'] / stats['total_leads'] * 100) if stats['total_leads'] > 0 else 0
            avg_ai_score = (stats['ai_score_sum'] / stats['ai_score_count']) if stats['ai_score_count'] > 0 else 0
            results.append({
                'name': counselor,
                'total_leads': stats['total_leads'],
                'enrolled': stats['enrolled'],
                'hot_leads': stats['hot_leads'],
                'not_interested': stats['not_interested'],
                'conversion_rate': round(conversion_rate, 2),
                'revenue': round(stats['revenue'], 2),
                'overdue': stats['overdue'],
                'followups_today': stats['followups_today'],
                'avg_ai_score': round(avg_ai_score, 1),
            })

        results.sort(key=lambda r: -r['conversion_rate'])
        STATS_CACHE[_ck] = results
        return results
    except Exception as e:
        logger.error("Error getting counselor performance: {}", e)
        return []


_PERF_CACHE = _cache_mod.TTLCache(maxsize=64, ttl=600)


@app.get("/api/counselors/performance-comparison",
         dependencies=[Depends(require_permission(P.VIEW_TEAM_ANALYTICS))])
def get_counselor_performance_comparison(
    created_from: Optional[str] = None,
    created_to: Optional[str] = None,
    current_user: dict = Depends(current_active_user),
):
    """Deeper counselor performance: response time, follow-up cadence, and
    objection-mix, benchmarked against the team average. Cached 10 minutes per
    visibility scope — this scans the full notes/activities tables, which is
    too expensive to run on every dashboard refresh.

    Hierarchy-scoped: a Manager / Team Leader only sees their own reporting
    subtree; the team average is computed over that subtree too.

    Honest caveat: with only ~21 conversions across the whole company, a
    per-counselor conversion rate is a very small-sample statistic. Response
    time and cadence (computed from thousands of notes/activities, not just
    the rare conversion event) are the more statistically stable signals here."""

    _scope = rbac.lead_scope_names(current_user)   # None => unrestricted
    _ck = f"counselor_performance_comparison:{rbac.scope_cache_suffix(current_user)}:{created_from}:{created_to}"
    if _ck in _PERF_CACHE:
        return _PERF_CACHE[_ck]

    try:
        leads = _fetch_all_leads('id,assigned_to,status,primary_objection,created_at',
                                  date_from=created_from, date_to=created_to,
                                  assigned_to_in=_scope)

        # Response time and note rhythm come from the database in one call; without the function
        # (migration 20261229) every note and activity has to be downloaded instead.
        touch = None
        try:
            touch = supabase_data.client.rpc("counselor_touch_stats", {
                "p_assigned_to": _scope, "p_from": created_from, "p_to": created_to}).execute().data
        except Exception as e:
            logger.warning(f"counselor_touch_stats unavailable, scanning: {e}")
        if not isinstance(touch, dict):
            touch = None

        def _fetch_all_table(table, columns, page_size=1000):
            rows, start = [], 0
            while True:
                resp = supabase_data.client.table(table).select(columns).order('id').range(start, start + page_size - 1).execute()
                batch = resp.data or []
                rows.extend(batch)
                if len(batch) < page_size:
                    break
                start += page_size
            return rows

        notes = [] if touch is not None else _fetch_all_table('notes', 'lead_id,created_at')
        activities = [] if touch is not None else _fetch_all_table('activities', 'lead_id,created_at')

        notes_by_lead, activities_by_lead = {}, {}
        for n in notes:
            notes_by_lead.setdefault(n['lead_id'], []).append(n['created_at'])
        for a in activities:
            activities_by_lead.setdefault(a['lead_id'], []).append(a['created_at'])

        def _parse(s):
            if not s:
                return None
            try:
                return datetime.fromisoformat(str(s).replace('Z', '+00:00')).replace(tzinfo=None)
            except Exception:
                return None

        counselor_data = {}
        for lead in leads:
            counselor = lead.get('assigned_to') or 'Unassigned'
            bucket = counselor_data.setdefault(counselor, {
                'total_leads': 0, 'enrolled': 0,
                'response_hours': [], 'note_gaps_days': [], 'objections': {},
            })
            bucket['total_leads'] += 1
            if lead.get('status') == 'Enrolled':
                bucket['enrolled'] += 1

            lead_id = lead['id']
            created_at = _parse(lead.get('created_at'))
            touches = sorted(t for t in (
                [_parse(x) for x in notes_by_lead.get(lead_id, [])] +
                [_parse(x) for x in activities_by_lead.get(lead_id, [])]
            ) if t)

            if touches and created_at:
                first_response_hours = (touches[0] - created_at).total_seconds() / 3600
                if 0 <= first_response_hours <= 24 * 30:  # exclude bad data / >30-day outliers
                    bucket['response_hours'].append(first_response_hours)

            lead_note_times = sorted(t for t in (_parse(x) for x in notes_by_lead.get(lead_id, [])) if t)
            if len(lead_note_times) >= 2:
                gaps = [(lead_note_times[i + 1] - lead_note_times[i]).total_seconds() / 86400
                        for i in range(len(lead_note_times) - 1)]
                bucket['note_gaps_days'].append(sum(gaps) / len(gaps))

            objection = lead.get('primary_objection')
            if objection:
                bucket['objections'][objection] = bucket['objections'].get(objection, 0) + 1

        def _avg(vals):
            return round(sum(vals) / len(vals), 1) if vals else None

        results = []
        for counselor, b in counselor_data.items():
            t = (touch or {}).get(counselor) or {}
            results.append({
                'name': counselor,
                'total_leads': b['total_leads'],
                'enrolled': b['enrolled'],
                'conversion_rate': round((b['enrolled'] / b['total_leads'] * 100) if b['total_leads'] else 0, 2),
                'avg_response_hours': t.get('response_hours') if touch is not None else _avg(b['response_hours']),
                'avg_days_between_notes': t.get('note_gap_days') if touch is not None else _avg(b['note_gaps_days']),
                'top_objection': (max(b['objections'], key=b['objections'].get) if b['objections'] else None),
                'objection_distribution': b['objections'],
                'sample_size_warning': b['enrolled'] < 3,
            })

        # Team-wide averages as a comparison baseline (not a single "top performer",
        # since different counselors may lead on different metrics)
        all_response = [v for r in results for v in [r['avg_response_hours']] if v is not None]
        all_gaps = [v for r in results for v in [r['avg_days_between_notes']] if v is not None]
        team_conversion = sum(r['enrolled'] for r in results) / max(sum(r['total_leads'] for r in results), 1) * 100

        results.sort(key=lambda r: -r['conversion_rate'])

        _result = {
            'counselors': results,
            'team_average': {
                'conversion_rate': round(team_conversion, 2),
                'avg_response_hours': _avg(all_response),
                'avg_days_between_notes': _avg(all_gaps),
            },
        }
        _PERF_CACHE[_ck] = _result
        return _result
    except Exception as e:
        logger.error("Error getting counselor performance comparison: {}", e)
        return {'counselors': [], 'team_average': {}}


# ============================================================================
# USER MANAGEMENT ENDPOINTS
# ============================================================================

def _count_active_super_admins(exclude_id=None) -> int:
    """How many *other* active Super Admins exist. Used to stop the org from
    locking itself out by demoting / deactivating / deleting the last one."""
    try:
        users = supabase_data.get_all_users() or []
    except Exception as e:
        logger.error("could not enumerate users for super-admin guard: {}", e)
        # Fail closed: pretend there are none so a destructive change is blocked.
        return 0
    n = 0
    for u in users:
        if exclude_id is not None and str(u.get("id")) == str(exclude_id):
            continue
        act = u.get("is_active", True)
        if (u.get("role") == ROLE_SUPER_ADMIN) and not (act is False or act in (0, "0", "false", "False", "no", "No", "")):
            n += 1
    return n


@app.get("/api/users")
def get_users(actor: dict = Depends(require_permission(P.VIEW_USERS))):
    """List users. Requires view_users (Super Admin / Manager / Team Leader).
    Secrets (password hashes, tokens) are stripped from the response.

    Hierarchy-scoped: a Manager / Team Leader only sees themselves plus their
    reporting subtree (this also scopes every employee dropdown in the UI,
    which all read this endpoint). Super Admin sees everyone.
    """
    try:
        users = supabase_data.get_all_users()
        names = rbac.lead_scope_names(actor)   # None => unrestricted
        if names is not None:
            allow = {rbac.norm_name(n) for n in names}
            users = [u for u in users if rbac.norm_name(u.get("full_name")) in allow]
        out = sanitize_users(users)
        if rbac.get_role(actor) != rbac.ROLE_SUPER_ADMIN:
            # who restricted whom is for Super Admins only
            out = [{k: v for k, v in u.items() if k != "restrictions"} for u in out]
        return out
    except Exception as e:
        logger.error(f"Error fetching users: {e}")
        return []

@app.get("/api/users/{user_id}", response_model=UserResponse)
def get_user(user_id: int, actor: dict = Depends(current_active_user)):
    """Get a specific user. Callers may always read their own record;
    reading anyone else's requires view_users."""
    if str(actor.get("id")) != str(user_id) and not rbac.has_permission(actor["role"], P.VIEW_USERS):
        raise HTTPException(status_code=403, detail="Access denied. Required permission: view_users")
    user = supabase_data.get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return sanitize_user(user)

@app.post("/api/users", response_model=UserResponse)
def create_user(user: UserCreate, actor: dict = Depends(require_permission(P.CREATE_USER))):
    """Create a user. Requires create_user. A non Super Admin cannot create a
    user at or above their own role (no privilege escalation)."""
    assert_can_administer_user(actor, user.role, action="create")

    existing = supabase_data.get_user_by_email(user.email)
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    hashed_password = get_password_hash(user.password)

    payload = {
        "full_name": user.full_name,
        "email": user.email,
        "phone": user.phone,
        "password": hashed_password,
        "role": user.role,
        "reports_to": user.reports_to,
        "is_active": user.is_active,
        "departments": user.departments,
        "page_grants": user.page_grants,
        "date_of_joining": user.date_of_joining,
        "created_at": datetime.utcnow().isoformat(),
        "updated_at": datetime.utcnow().isoformat(),
    }

    try:
        db_user = supabase_data.create_user(payload)
        if not db_user:
            raise HTTPException(status_code=500, detail="Failed to create user")
        invalidate_org_cache()   # reporting tree changed
        _audit_event("user.create", f"created user {user.email} with role {user.role}",
                     actor=actor, entity_type="user", entity_id=str(db_user.get("id")))
        return sanitize_user(db_user)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating user: {e}")
        raise HTTPException(status_code=500, detail="Failed to create user")

@app.put("/api/users/{user_id}", response_model=UserResponse)
def update_user(user_id: int, user: UserUpdate, actor: dict = Depends(require_permission(P.EDIT_USER))):
    """Update a user. Requires edit_user.

    Hierarchy guard-rails (enforced for everyone below Super Admin):
      * cannot edit a user whose current role is at/above your own
      * cannot set a user's role to one at/above your own
      * cannot change your own role, and cannot deactivate yourself
      * cannot demote / deactivate the last active Super Admin
    """
    db_user = supabase_data.get_user_by_id(user_id)
    if not db_user:
        raise HTTPException(status_code=404, detail="User not found")

    update_data = user.dict(exclude_unset=True)
    is_self = str(actor.get("id")) == str(user_id)

    # role changes
    new_role = update_data.get("role")
    if new_role is not None and new_role != db_user.get("role"):
        if is_self:
            raise HTTPException(status_code=403, detail="You cannot change your own role.")
        assert_can_administer_user(actor, db_user.get("role"), action="modify")
        assert_can_administer_user(actor, new_role, action="assign the role to")
        if db_user.get("role") == ROLE_SUPER_ADMIN and _count_active_super_admins(exclude_id=user_id) == 0:
            raise HTTPException(status_code=409, detail="Cannot demote the last active Super Admin.")
    else:
        # editing other fields on someone at/above your rank is still off-limits
        assert_can_administer_user(actor, db_user.get("role"), action="modify")

    # deactivation
    if "is_active" in update_data:
        new_active = update_data["is_active"]
        deactivating = new_active is False or new_active in (0, "0", "false", "False", "no", "No", "")
        if deactivating:
            if is_self:
                raise HTTPException(status_code=403, detail="You cannot deactivate your own account.")
            if db_user.get("role") == ROLE_SUPER_ADMIN and _count_active_super_admins(exclude_id=user_id) == 0:
                raise HTTPException(status_code=409, detail="Cannot deactivate the last active Super Admin.")

    # password change through this route: hash it, never store plaintext
    if update_data.get("password"):
        update_data["password"] = get_password_hash(update_data["password"])
    elif "password" in update_data:
        update_data.pop("password")

    update_data['updated_at'] = datetime.utcnow().isoformat()

    updated = supabase_data.update_user(user_id, update_data)
    if not updated:
        raise HTTPException(status_code=500, detail="Failed to update user")

    _changed = sorted(k for k in update_data if k not in ("updated_at", "password"))
    if "password" in (user.dict(exclude_unset=True)):
        _changed.append("password")
    invalidate_org_cache()   # role / reports_to may have changed
    _audit_event("user.update", f"updated user {db_user.get('email')} fields={_changed}",
                 actor=actor, entity_type="user", entity_id=str(user_id))
    return sanitize_user(updated)

@app.delete("/api/users/{user_id}")
def delete_user(user_id: int, actor: dict = Depends(require_permission(P.DELETE_USER))):
    """Delete a user. Requires delete_user. Cannot delete yourself, cannot
    delete a user at/above your own role, cannot delete the last Super Admin."""
    db_user = supabase_data.get_user_by_id(user_id)
    if not db_user:
        raise HTTPException(status_code=404, detail="User not found")

    assert_not_self(actor, db_user, action="delete")
    assert_can_administer_user(actor, db_user.get("role"), action="delete")
    if db_user.get("role") == ROLE_SUPER_ADMIN and _count_active_super_admins(exclude_id=user_id) == 0:
        raise HTTPException(status_code=409, detail="Cannot delete the last active Super Admin.")

    success = supabase_data.delete_user(user_id)
    if not success:
        raise HTTPException(status_code=500, detail="Failed to delete user")
    invalidate_org_cache()   # reporting tree changed
    _audit_event("user.delete", f"deleted user {db_user.get('email')} (role {db_user.get('role')})",
                 actor=actor, entity_type="user", entity_id=str(user_id))
    return {"message": "User deleted successfully"}

# ── Sales pipeline board ─────────────────────────────────────────────────────
# The light rows behind the board, per visibility scope + filter set, kept 45 s and dropped the
# moment any lead changes. Small on purpose (few keys): each entry is a few thousand short rows.
_PIPELINE_ROWS = _cache_mod.TTLCache(maxsize=8, ttl=45)
_cache_mod.on_lead_cache_cleared(_PIPELINE_ROWS.clear)


def _pipeline_rows(user: dict, filters: dict):
    scope = rbac.lead_scope_names(user)
    key = (rbac.scope_cache_suffix(user), tuple(sorted(filters.items())))
    rows = _PIPELINE_ROWS.get(key)
    if rows is None:
        rows = pipeline.fetch_open_rows(supabase_data.client, scope, filters)
        _PIPELINE_ROWS[key] = rows
    return scope, rows


def _pipeline_filters(assigned_to, course, country, source) -> dict:
    return {k: v for k, v in (("assigned_to", assigned_to), ("course_interested", course),
                              ("country", country), ("source", source)) if v}


@app.get("/api/pipeline/board")
def pipeline_board(assigned_to: Optional[str] = None, course: Optional[str] = None,
                   country: Optional[str] = None, source: Optional[str] = None,
                   search: str = "", overdue_only: bool = False,
                   current_user: dict = Depends(current_active_user)):
    """Every stage with its true count, value and overdue count, plus the first cards of each.

    Scoped to the caller's visibility. Counts cover ALL matching leads (no 10,000 cap)."""
    filters = _pipeline_filters(assigned_to, course, country, source)
    now = datetime.utcnow()
    try:
        scope, rows = _pipeline_rows(current_user, filters)
        lost = 0 if overdue_only else pipeline.count_lost(supabase_data.client, scope, filters, search)
        board = pipeline.build_board(rows, lost, now, search, overdue_only)
        if lost:
            lost_stage = next(s for s in board["stages"] if s["id"] == "Lost")
            lost_stage["cards"] = pipeline.lost_page(supabase_data.client, scope, filters, now, 0,
                                                     pipeline.CARDS_FIRST, search)["cards"]
        board["generated_at"] = now.isoformat() + "Z"
        return board
    except Exception as e:
        logger.error(f"pipeline_board failed: {e}")
        raise HTTPException(status_code=503, detail="Couldn't load the pipeline - please try again")


@app.get("/api/pipeline/stage/{stage_id}")
def pipeline_stage(stage_id: str, skip: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100),
                   assigned_to: Optional[str] = None, course: Optional[str] = None,
                   country: Optional[str] = None, source: Optional[str] = None,
                   search: str = "", overdue_only: bool = False,
                   current_user: dict = Depends(current_active_user)):
    """More cards for one stage ("show more" at the end of a column)."""
    if stage_id not in pipeline.STAGE_BY_ID:
        raise HTTPException(status_code=404, detail="Unknown stage")
    filters = _pipeline_filters(assigned_to, course, country, source)
    now = datetime.utcnow()
    try:
        scope, rows = _pipeline_rows(current_user, filters)
        if stage_id == "Lost":
            if overdue_only:
                return {"cards": [], "total": 0}
            return pipeline.lost_page(supabase_data.client, scope, filters, now, skip, limit, search)
        return pipeline.stage_page(rows, stage_id, now, skip, limit, search, overdue_only)
    except Exception as e:
        logger.error(f"pipeline_stage failed: {e}")
        raise HTTPException(status_code=503, detail="Couldn't load more leads - please try again")


@app.get("/api/analytics/breakdown",
         dependencies=[Depends(require_permission(P.VIEW_ANALYTICS)), Depends(require_page("/analytics"))])
def analytics_breakdown_endpoint(created_from: Optional[str] = None, created_to: Optional[str] = None,
                                 current_user: dict = Depends(current_active_user)):
    """Per-counselor status counts + booked revenue, and lead counts by source and course.

    Replaces the Analytics page downloading up to 10,000 whole leads to count them in the
    browser. Scoped to the caller's visibility and cached per scope and date range."""
    _scope = rbac.lead_scope_names(current_user)
    _ck = f"analytics_breakdown:{rbac.scope_cache_suffix(current_user)}:{created_from}:{created_to}"
    if _ck in STATS_CACHE:
        return STATS_CACHE[_ck]
    try:
        leads = _fetch_all_leads(analytics_breakdown.COLUMNS, date_from=created_from, date_to=created_to,
                                 assigned_to_in=_scope)
        result = analytics_breakdown.breakdown(leads)
        STATS_CACHE[_ck] = result
        return result
    except Exception as e:
        logger.error(f"analytics_breakdown error: {e}")
        raise HTTPException(status_code=503, detail="Couldn't load the analytics breakdown")


@app.get("/api/analytics/revenue-by-country",
         dependencies=[Depends(require_permission(P.VIEW_ALL_REVENUE))])
def revenue_by_country(created_from: Optional[str] = None, created_to: Optional[str] = None):
    """Get revenue breakdown by country - SUPABASE ONLY"""

    try:
        leads = _fetch_all_leads('country,status,actual_revenue,expected_revenue',
                                  date_from=created_from, date_to=created_to)

        # Group by country
        country_stats = {}
        for lead in leads:
            country = lead.get('country') or 'Unknown'
            if country not in country_stats:
                country_stats[country] = {
                    'total_leads': 0,
                    'total_revenue': 0,
                    'expected_revenue': 0
                }
            
            country_stats[country]['total_leads'] += 1
            if lead.get('status') == 'Enrolled':   # fees of dropped / junk leads are not revenue
                country_stats[country]['total_revenue'] += lead.get('actual_revenue', 0) or 0
            country_stats[country]['expected_revenue'] += lead.get('expected_revenue', 0) or 0
        
        # Format results
        return [
            {
                'country': country,
                'total_leads': stats['total_leads'],
                'total_revenue': round(stats['total_revenue'], 2),
                'expected_revenue': round(stats['expected_revenue'], 2)
            }
            for country, stats in country_stats.items()
        ]
    except Exception as e:
        logger.error(f"Error getting revenue by country: {e}")
        return []

@app.get("/api/analytics/conversion-funnel",
         dependencies=[Depends(require_permission(P.VIEW_ANALYTICS))])
def conversion_funnel(created_from: Optional[str] = None, created_to: Optional[str] = None):
    """Get conversion funnel metrics - SUPABASE ONLY"""

    try:
        leads = _fetch_all_leads('last_contact_date,ai_score,status',
                                  date_from=created_from, date_to=created_to)
        
        total = len(leads)
        contacted = sum(1 for l in leads if l.get('last_contact_date'))
        warm_hot = sum(1 for l in leads if (l.get('ai_score') or 0) >= 50)
        converted = sum(1 for l in leads if l.get('status') == 'Enrolled')
        
        return {
            'stages': [
                {'name': 'Total Leads', 'count': total, 'percentage': 100},
                {'name': 'Contacted', 'count': contacted, 'percentage': round((contacted/total*100) if total > 0 else 0, 1)},
                {'name': 'Warm/Hot', 'count': warm_hot, 'percentage': round((warm_hot/total*100) if total > 0 else 0, 1)},
                {'name': 'Converted', 'count': converted, 'percentage': round((converted/total*100) if total > 0 else 0, 1)},
            ]
        }
    except Exception as e:
        logger.error(f"Error getting conversion funnel: {e}")
        return {'stages': []}


# ============================================================================
# COMMUNICATION ENDPOINTS
# ============================================================================

@app.post("/api/leads/{lead_id}/send-whatsapp")
async def send_whatsapp(
    lead_id: str,
    request: WhatsAppRequest,
    actor: dict = Depends(require_permission(P.SEND_WHATSAPP)),
):
    """Send WhatsApp message via Twilio - SUPABASE ONLY.
    Requires send_whatsapp + access to the lead."""

    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    assert_can_view_lead(actor, lead)

    if not lead.get('whatsapp'):
        raise HTTPException(status_code=400, detail="Lead has no WhatsApp number")
    
    # Send WhatsApp message
    from communication_service import comm_service
    
    variables = {
        "name": lead.get('full_name') or "there",
        "course": lead.get('course_interested') or "our courses",
        "counselor": lead.get('assigned_to') or "Your counselor",
        "message": request.message
    }
    
    result = await comm_service.send(
        channel="whatsapp",
        to=lead['whatsapp'],
        message=request.message,
        template=request.template,
        variables=variables
    )
    
    # Log in database
    lead_internal_id = lead.get('id')
    if lead_internal_id:
        supabase_data.create_note(
            lead_id=lead_internal_id,
            content=f"[WhatsApp {'Sent' if result['success'] else 'Failed'}] {request.message}",
            channel="whatsapp",
            created_by="System"
        )
    
    if result["success"]:
        return {
            "success": True,
            "message": "WhatsApp sent successfully",
            "message_id": result.get("message_id"),
            "to": lead['whatsapp']
        }
    else:
        raise HTTPException(status_code=500, detail=result.get("error", "Failed to send WhatsApp"))

@app.post("/api/leads/{lead_id}/send-email")
def send_email(
    lead_id: str,
    request: EmailRequest,
    actor: dict = Depends(require_permission(P.SEND_WHATSAPP)),
):
    """Email a lead from the caller's own connected mailbox (see email_router.send_to_lead).
    Sync `def`: the SMTP exchange runs in the thread pool and never blocks the event loop."""
    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    assert_can_view_lead(actor, lead)
    return email_router_mod.send_to_lead(actor, lead, request.subject, request.body, request.body_html,
                                         attachments=request.attachments, track=request.track)

@app.post("/api/leads/{lead_id}/trigger-welcome")
async def trigger_welcome(lead_id: str,
                          actor: dict = Depends(require_permission(P.SEND_WHATSAPP))):
    """Trigger automated welcome sequence (Email + WhatsApp) - SUPABASE ONLY"""

    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    assert_can_view_lead(actor, lead)

    from communication_service import comm_service
    results = []
    
    # Send welcome email
    if lead.get('email'):
        result = await comm_service.send(
            channel="email",
            to=lead['email'],
            message="Welcome message",
            template="welcome_email",
            variables={"name": lead.get('full_name', 'there')}
        )
        results.append({"channel": "email", "success": result['success']})
    
    # Send welcome WhatsApp
    if lead.get('whatsapp'):
        result = await comm_service.send(
            channel="whatsapp",
            to=lead['whatsapp'],
            message="Welcome message",
            template="welcome_whatsapp",
            variables={"name": lead.get('full_name', 'there')}
        )
        results.append({"channel": "whatsapp", "success": result['success']})
    
    return {
        "success": True,
        "message": "Welcome sequence triggered",
        "results": results
    }


@app.post("/api/leads/{lead_id}/trigger-followup")
async def trigger_followup(
    lead_id: str,
    request: FollowUpRequest,
    actor: dict = Depends(require_permission(P.SEND_WHATSAPP)),
):
    """Trigger automated follow-up sequence - SUPABASE ONLY"""

    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    assert_can_view_lead(actor, lead)
    
    from communication_service import comm_service
    
    lead_data = {
        "id": lead.get('lead_id'),
        "name": lead.get('full_name') or "there",
        "email": lead.get('email'),
        "whatsapp": lead.get('whatsapp'),
        "course": lead.get('course_interested') or "our courses",
        "counselor": lead.get('assigned_to') or "Your counselor"
    }
    
    try:
        results = await comm_service.campaign.trigger_follow_up(lead_data, request.message, request.priority)
    except Exception as e:
        logger.error(f"trigger_followup failed for lead {lead_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Communication service error: {str(e)}")

    # Log results as notes in Supabase
    for result in results:
        note_content = f"[{result['channel'].title()} - Follow-up] {request.message}"
        try:
            supabase_data.create_note(
                lead_id=lead.get('id'),  # internal DB ID
                content=note_content,
                channel=result["channel"],
                created_by="System"
            )
        except Exception as e:
            logger.error(f"Failed to create note for lead {lead_id}: {e}")

    return {
        "success": True,
        "message": "Follow-up sequence triggered",
        "results": results
    }

# ============================================================================
# LEAD ASSIGNMENT ENDPOINTS
# ============================================================================

@app.post("/api/leads/{lead_id}/assign")
def assign_lead(
    lead_id: str,
    request: AssignmentRequest,
    actor: dict = Depends(require_permission(P.ASSIGN_LEAD)),
):
    """
    Assign lead to counselor - SUPABASE ONLY (Simplified)
    
    Note: Advanced assignment strategies require conversion of assignment_service
    Currently implements basic assignment to specified counselor
    """
    
    # Get lead
    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    
    # Get counselor from request (simplified - no complex assignment logic)
    if not hasattr(request, 'counselor_name') or not request.counselor_name:
        # Default to first available counselor
        users = supabase_data.get_all_users()
        counselors = [u for u in users if u.get('role') in ['Counselor', 'Team Leader', 'Manager'] and u.get('is_active')]
        if not counselors:
            raise HTTPException(status_code=400, detail="No available counselors")
        counselor_name = counselors[0]['full_name']
    else:
        counselor_name = request.counselor_name
    
    # Update lead
    updated = supabase_data.update_lead(lead_id, {'assigned_to': counselor_name})
    if not updated:
        raise HTTPException(status_code=500, detail="Failed to assign lead")
    
    return {
        "success": True,
        "message": f"Lead assigned to {counselor_name}",
        "assigned_to": counselor_name
    }

@app.post("/api/leads/assign-all")
def assign_all_unassigned(
    request: AssignmentRequest,
    actor: dict = Depends(require_permission(P.ASSIGN_LEAD)),
):
    """Assign all unassigned leads in bulk - SUPABASE ONLY"""
    
    # Get unassigned leads (paginated)
    unassigned = []
    _ua_offset = 0
    while True:
        _ua_resp = supabase_data.client.table('leads').select('lead_id').is_('assigned_to', 'null').order('id').range(_ua_offset, _ua_offset + 999).execute()
        _ua_batch = _ua_resp.data or []
        unassigned.extend(_ua_batch)
        if len(_ua_batch) < 1000:
            break
        _ua_offset += 1000
    
    if not unassigned:
        return {"success": True, "message": "No unassigned leads", "assigned_count": 0}
    
    # Get counselors
    users = supabase_data.get_all_users()
    counselors = [u['full_name'] for u in users if u.get('role') in ['Counselor', 'Team Leader'] and u.get('is_active')]
    
    if not counselors:
        raise HTTPException(status_code=400, detail="No available counselors")
    
    # Simple round-robin assignment
    assigned_count = 0
    for idx, lead in enumerate(unassigned):
        counselor = counselors[idx % len(counselors)]
        supabase_data.update_lead(lead['lead_id'], {'assigned_to': counselor})
        assigned_count += 1
    
    return {
        "success": True,
        "message": f"Assigned {assigned_count} leads",
        "assigned_count": assigned_count
    }

@app.post("/api/leads/{lead_id}/reassign")
def reassign_lead(
    lead_id: str,
    request: ReassignmentRequest,
    actor: dict = Depends(require_permission(P.ASSIGN_LEAD)),
):
    """Reassign lead to different counselor - SUPABASE ONLY"""
    
    # Get lead
    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    
    # Update assignment
    updated = supabase_data.update_lead(lead_id, {'assigned_to': request.new_counselor})
    if not updated:
        raise HTTPException(status_code=500, detail="Failed to reassign lead")
    
    # Create activity log
    lead_internal_id = lead.get('id')
    if lead_internal_id:
        supabase_data.create_activity(
            lead_id=lead_internal_id,
            activity_type='reassignment',
            description=f"Lead reassigned to {request.new_counselor}. Reason: {request.reason}",
            created_by="System"
        )
    
    # Invalidate caches to reflect reassignment
    invalidate_cache(LEAD_CACHE)
    invalidate_cache(STATS_CACHE)
    
    return {
        "success": True,
        "message": f"Lead reassigned to {request.new_counselor}",
        "new_counselor": request.new_counselor
    }

@app.get("/api/counselors/workload",
         dependencies=[Depends(require_permission(P.VIEW_TEAM_ANALYTICS))])
def get_counselor_workloads(actor: dict = Depends(current_active_user)):
    """Get workload statistics for all counselors - SUPABASE ONLY.

    Hierarchy-scoped (Manager/Team Leader -> own reporting subtree). Cached
    for 1 minute per visibility scope."""

    _ck = f"counselor_workload:{rbac.scope_cache_suffix(actor)}"
    if _ck in STATS_CACHE:
        return STATS_CACHE[_ck]
    try:
        # Get counselors, scoped to the caller's reporting subtree
        users = supabase_data.get_all_users()
        counselors = [u for u in users if u.get('role') in ['Counselor', 'Manager', 'Team Leader'] and u.get('is_active')]
        _scope = rbac.lead_scope_names(actor)   # None => unrestricted
        if _scope is not None:
            _allow = {rbac.norm_name(n) for n in _scope}
            counselors = [u for u in counselors if rbac.norm_name(u.get('full_name')) in _allow]

        # Get all leads (scoped)
        leads_data = _fetch_all_leads('assigned_to,status,ai_score', assigned_to_in=_scope)
        
        workloads = []
        for counselor in counselors:
            counselor_name = counselor['full_name']
            # Count active leads (not Junk or Lost)
            active_leads = [l for l in leads_data if l.get('assigned_to') == counselor_name and l.get('status') not in ['Junk', 'Lost']]
            active_count = len(active_leads)
            
            # Calculate performance score (avg AI score of their leads)
            avg_score = sum(l.get('ai_score', 0) or 0 for l in active_leads) / len(active_leads) if active_leads else 0
            
            workloads.append({
                "full_name": counselor_name,
                "email": counselor.get('email'),
                "role": counselor.get('role'),
                "active_leads": active_count,
                "performance_score": round(avg_score, 1),
                "status": "overloaded" if active_count > 30 else "busy" if active_count > 20 else "available"
            })
        
        _result = {
            "counselors": workloads,
            "total_counselors": len(workloads),
            "total_active_leads": sum(c["active_leads"] for c in workloads),
            "average_workload": round(sum(c["active_leads"] for c in workloads) / len(workloads), 1) if workloads else 0
        }
        STATS_CACHE[_ck] = _result
        return _result
    except Exception as e:
        logger.error(f"Error getting counselor workloads: {e}")
        return {"counselors": [], "total_counselors": 0, "total_active_leads": 0, "average_workload": 0}

@app.post("/api/workflows/trigger",
          dependencies=[Depends(require_manager_up)])
def trigger_workflows():
    """Manually trigger automated workflows for all leads - SUPABASE ONLY"""
    
    try:
        # Get all leads
        all_leads = _fetch_all_leads('lead_id,status,follow_up_date')
        
        triggered_count = 0
        from datetime import datetime
        now = datetime.utcnow()
        
        # Simple workflow: check for overdue follow-ups
        for lead in all_leads:
            if lead.get('status') in ['Fresh', 'In Progress', 'Follow Up']:
                follow_up_date = lead.get('follow_up_date')
                if follow_up_date:
                    try:
                        follow_up_dt = datetime.fromisoformat(follow_up_date.replace('Z', '+00:00'))
                        if follow_up_dt < now:
                            # Mark as needing attention
                            supabase_data.update_lead(lead['lead_id'], {'status': 'Follow Up'})
                            triggered_count += 1
                    except:
                        pass
        
        return {
            "success": True,
            "message": f"Processed {len(all_leads)} leads, triggered {triggered_count} workflow actions",
            "processed": len(all_leads),
            "triggered": triggered_count
        }
    except Exception as e:
        logger.error("Workflow trigger failed: {}", e)
        raise HTTPException(status_code=500, detail="Workflow trigger failed")

# ============================================================================
# API ENDPOINTS - CACHE MANAGEMENT
# ============================================================================

@app.get("/api/cache/stats",
         dependencies=[Depends(require_super_admin)])
def get_cache_statistics():
    """Get cache statistics for monitoring"""
    stats = get_cache_stats()
    
    return {
        "caches": stats,
        "timestamp": datetime.utcnow().isoformat()
    }

@app.post("/api/cache/clear",
          dependencies=[Depends(require_super_admin)])
def clear_cache(cache_name: Optional[str] = None):
    """Clear cache (all or specific cache)"""
    
    if cache_name:
        cache_map = {
            "leads": LEAD_CACHE,
            "courses": COURSE_CACHE,
            "users": USER_CACHE,
            "stats": STATS_CACHE,
            "ml_scores": ML_SCORE_CACHE
        }
        
        if cache_name not in cache_map:
            raise HTTPException(status_code=400, detail=f"Unknown cache: {cache_name}")
        
        invalidate_cache(cache_map[cache_name])
        logger.info(f"🗑️  Cleared {cache_name} cache", extra={"system": "cache"})
        
        return {
            "status": "success",
            "cleared": cache_name,
            "timestamp": datetime.utcnow().isoformat()
        }
    else:
        # Clear all caches
        for cache in [LEAD_CACHE, COURSE_CACHE, USER_CACHE, STATS_CACHE, ML_SCORE_CACHE]:
            invalidate_cache(cache)
        
        logger.info("🗑️  Cleared all caches", extra={"system": "cache"})
        
        return {
            "status": "success",
            "cleared": "all",
            "timestamp": datetime.utcnow().isoformat()
        }

# ============================================================================
# ML MODEL INFO & VERSIONING
# ============================================================================

@app.get("/api/ml/model-info",
         dependencies=[Depends(require_manager_up)])
def get_model_info():
    """Get current ML model version, metadata, and performance metrics."""
    model = get_cached_model()
    
    # Load metadata from JSON sidecar files (v4 is the current production model)
    models_dir = Path(__file__).parent.parent.parent / "models"
    metadata_files = sorted(models_dir.glob("model_metadata_v4_*.json"), reverse=True)
    all_metadata_files = sorted(models_dir.glob("model_metadata_v*.json"), reverse=True)

    metadata = None
    if metadata_files:
        try:
            with open(metadata_files[0]) as f:
                metadata = json.load(f)
        except Exception as e:
            logger.warning("Failed to load model metadata: {}", e)

    return {
        "model_loaded": model is not None,
        "model_type": "CatBoostClassifier" if model else None,
        "metadata": metadata,
        "available_versions": [f.stem for f in all_metadata_files],
        "timestamp": datetime.utcnow().isoformat(),
    }

# ============================================================================
# AI-POWERED SMART FEATURES (PHASE 8)
# ============================================================================

class SearchQuery(BaseModel):
    query: str

_SEARCH_FIELDS = 'id,lead_id,full_name,phone,email,country,course_interested,status,ai_segment,ai_score,conversion_probability,updated_at'

@app.post("/api/ai/search")
async def ai_natural_language_search(payload: SearchQuery):
    """
    🔍 Search leads by name/phone/email/lead_id/course. When ANTHROPIC_API_KEY is
    configured, results are additionally re-ranked by natural-language intent
    (e.g. "hot leads from India interested in MBBS") - SUPABASE ONLY
    """
    query = payload.query.strip()
    if not query:
        return {"query": query, "results_count": 0, "leads": []}

    try:
        if ai_assistant.is_available():
            # Natural-language search over a broad recent slice of leads
            resp = (
                supabase_data.client.table('leads')
                .select(_SEARCH_FIELDS)
                .order('updated_at', desc=True)
                .limit(500)
                .execute()
            )
            results = await ai_assistant.natural_language_search(query, resp.data or [])
        else:
            # No AI configured — plain substring match on common fields
            safe_search = re.sub(r"[%_\(\),\"]", "", query).strip()[:100]
            resp = (
                supabase_data.client.table('leads')
                .select(_SEARCH_FIELDS)
                .or_(
                    f"full_name.ilike.%{safe_search}%,"
                    f"email.ilike.%{safe_search}%,"
                    f"phone.ilike.%{safe_search}%,"
                    f"lead_id.ilike.%{safe_search}%,"
                    f"course_interested.ilike.%{safe_search}%"
                )
                .limit(20)
                .execute()
            )
            results = resp.data or []

        logger.info(f"🔍 Search: '{query}' → {len(results)} results", extra={"endpoint": "ai_search"})

        return {
            "query": query,
            "results_count": len(results),
            "leads": results
        }

    except Exception as e:
        logger.error(f"Search failed: {e}", extra={"endpoint": "ai_search"})
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/ai/smart-reply/{lead_id}")
async def generate_smart_reply(
    lead_id: str,
    context: str = Query("follow-up", description="Message context: follow-up, welcome, reminder, thank-you")
):
    """
    ✉️ Generate AI-powered personalized messages - SUPABASE ONLY

    Creates contextual email/WhatsApp messages based on lead data
    """
    if not ai_assistant.is_available():
        raise HTTPException(
            status_code=503,
            detail="AI features unavailable. Please configure ANTHROPIC_API_KEY in .env"
        )

    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise NotFoundError("Lead", lead_id)

    try:
        lead_data = {
            "full_name": lead.get("full_name"),
            "country": lead.get("country"),
            "course_interested": lead.get("course_interested"),
            "status": lead.get("status"),
            "ai_score": lead.get("ai_score") or 0
        }

        message = await ai_assistant.generate_smart_reply(lead_data, context)

        logger.info(
            f"✉️ Generated smart reply for lead {lead_id} ({context})",
            extra={"endpoint": "smart_reply", "lead_id": lead_id}
        )

        return {
            "lead_id": lead_id,
            "lead_name": lead.get("full_name"),
            "context": context,
            "message": message,
            "generated_at": datetime.utcnow().isoformat()
        }

    except Exception as e:
        logger.error("Smart reply generation failed: {}", e, extra={"endpoint": "smart_reply"})
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/ai/summarize-notes/{lead_id}")
async def summarize_lead_notes(
    lead_id: str
):
    """
    📝 Summarize all notes for a lead using AI - SUPABASE ONLY

    Returns key insights, sentiment, and recommended actions
    """

    if not ai_assistant.is_available():
        raise HTTPException(
            status_code=503,
            detail="AI features unavailable. Please configure ANTHROPIC_API_KEY in .env"
        )

    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise NotFoundError("Lead", lead_id)

    try:
        # Get all notes for this lead
        notes = supabase_data.get_notes_for_lead(lead.get('id'))

        if not notes:
            return {
                "lead_id": lead_id,
                "summary": "No notes available for this lead.",
                "notes_count": 0
            }

        notes_data = [
            {
                "content": note.get("content"),
                "created_at": note.get("created_at")
            }
            for note in notes
        ]

        summary = await ai_assistant.summarize_notes(notes_data)

        logger.info(
            f"📝 Summarized {len(notes)} notes for lead {lead_id}",
            extra={"endpoint": "summarize_notes", "lead_id": lead_id}
        )

        return {
            "lead_id": lead_id,
            "lead_name": lead.get("full_name"),
            "notes_count": len(notes),
            "summary": summary,
            "generated_at": datetime.utcnow().isoformat()
        }

    except Exception as e:
        logger.error("Note summarization failed: {}", e, extra={"endpoint": "summarize_notes"})
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/ai/next-action/{lead_id}")
async def predict_next_action(
    lead_id: str
):
    """
    🎯 AI-powered prediction of best next action for a lead - SUPABASE ONLY

    Analyzes lead data and history to recommend optimal next steps
    """

    if not ai_assistant.is_available():
        raise HTTPException(
            status_code=503,
            detail="AI features unavailable. Please configure ANTHROPIC_API_KEY in .env"
        )

    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise NotFoundError("Lead", lead_id)

    try:
        lead_data = {
            "full_name": lead.get("full_name"),
            "status": lead.get("status"),
            "ai_score": lead.get("ai_score") or 0,
            "ai_segment": lead.get("ai_segment"),
            "conversion_probability": lead.get("conversion_probability") or 0,
            "course_interested": lead.get("course_interested"),
            "country": lead.get("country")
        }

        # Get recent activities
        activities = supabase_data.get_activities_for_lead(lead.get('id'))[:5]

        activities_data = [
            {
                "activity_type": act.get("activity_type"),
                "created_at": act.get("created_at")
            }
            for act in activities
        ]

        prediction = await ai_assistant.predict_best_action(lead_data, activities_data)

        logger.info(
            f"🎯 Predicted next action for lead {lead_id}: {prediction.get('action')}",
            extra={"endpoint": "next_action", "lead_id": lead_id}
        )

        return {
            "lead_id": lead_id,
            "lead_name": lead.get("full_name"),
            "prediction": prediction,
            "generated_at": datetime.utcnow().isoformat()
        }

    except Exception as e:
        logger.error("Action prediction failed: {}", e, extra={"endpoint": "next_action"})
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/ai/conversion-barriers/{lead_id}")
async def analyze_conversion_barriers(
    lead_id: str
):
    """
    🚧 Identify potential barriers preventing lead conversion - SUPABASE ONLY

    AI analyzes lead data and notes to find blockers
    """

    if not ai_assistant.is_available():
        raise HTTPException(
            status_code=503,
            detail="AI features unavailable. Please configure ANTHROPIC_API_KEY in .env"
        )

    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise NotFoundError("Lead", lead_id)

    try:
        lead_data = {
            "status": lead.get("status"),
            "ai_score": lead.get("ai_score") or 0,
            "conversion_probability": lead.get("conversion_probability") or 0,
            "expected_revenue": lead.get("expected_revenue") or 0
        }

        # Get notes
        notes = supabase_data.get_notes_for_lead(lead.get('id'))[:10]

        notes_data = [{"content": note.get("content")} for note in notes]

        barriers = await ai_assistant.analyze_conversion_barriers(lead_data, notes_data)

        logger.info(
            f"🚧 Identified {len(barriers)} barriers for lead {lead_id}",
            extra={"endpoint": "conversion_barriers", "lead_id": lead_id}
        )

        return {
            "lead_id": lead_id,
            "lead_name": lead.get("full_name"),
            "barriers": barriers,
            "barriers_count": len(barriers),
            "generated_at": datetime.utcnow().isoformat()
        }

    except Exception as e:
        logger.error("Barrier analysis failed: {}", e, extra={"endpoint": "conversion_barriers"})
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/ai/recommend-course/{lead_id}")
async def recommend_course(
    lead_id: str
):
    """
    🎓 AI-powered course recommendation based on lead profile - SUPABASE ONLY

    Analyzes lead data to suggest the best-fit course
    """
    if not ai_assistant.is_available():
        raise HTTPException(
            status_code=503,
            detail="AI features unavailable. Please configure ANTHROPIC_API_KEY in .env"
        )

    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise NotFoundError("Lead", lead_id)

    try:
        lead_data = {
            "country": lead.get("country"),
            "course_interested": lead.get("course_interested"),
            "ai_score": lead.get("ai_score") or 0
        }

        # Get available courses
        courses = supabase_data.get_courses(is_active=True)
        courses_data = [
            {
                "course_name": course.get("course_name"),
                "category": course.get("category"),
                "duration": course.get("duration"),
                "price": float(course.get("price")) if course.get("price") else 0
            }
            for course in courses
        ]

        if not courses_data:
            raise HTTPException(status_code=404, detail="No active courses available")

        recommendation = await ai_assistant.generate_course_recommendation(lead_data, courses_data)

        logger.info(
            f"🎓 Recommended course for lead {lead_id}: {recommendation.get('course_name')}",
            extra={"endpoint": "recommend_course", "lead_id": lead_id}
        )

        return {
            "lead_id": lead_id,
            "lead_name": lead.get("full_name"),
            "current_interest": lead.get("course_interested"),
            "recommendation": recommendation,
            "generated_at": datetime.utcnow().isoformat()
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Course recommendation failed: {}", e, extra={"endpoint": "recommend_course"})
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/ai/coaching-tip/{lead_id}")
async def get_coaching_tip(lead_id: str):
    """
    🎯 Suggest how to handle this lead's objection, grounded in how similar past
    leads (same primary_objection) actually turned out - SUPABASE ONLY

    Honest by design: with few total conversions company-wide, most objection
    types will have zero historical wins - the response says so rather than
    inventing a success pattern.
    """
    if not ai_assistant.is_available():
        raise HTTPException(
            status_code=503,
            detail="AI features unavailable. Please configure ANTHROPIC_API_KEY in .env"
        )

    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise NotFoundError("Lead", lead_id)

    try:
        objection = lead.get("primary_objection")
        won_examples, lost_examples = [], []

        if objection:
            similar = (
                supabase_data.client.table("leads")
                .select("id,status")
                .eq("primary_objection", objection)
                .neq("id", lead.get("id"))
                .limit(200)
                .execute()
            ).data or []

            won_ids = [l["id"] for l in similar if l.get("status") == "Enrolled"][:5]
            lost_ids = [l["id"] for l in similar if l.get("status") in ("Not Interested", "Junk")][:5]

            for lid in won_ids:
                notes = supabase_data.get_notes_for_lead(lid)
                if notes:
                    won_examples.append(notes[0].get("content", "")[:300])
            for lid in lost_ids:
                notes = supabase_data.get_notes_for_lead(lid)
                if notes:
                    lost_examples.append(notes[0].get("content", "")[:300])

        tip = await ai_assistant.generate_coaching_tip(lead, objection, won_examples, lost_examples)

        logger.info(
            f"🎯 Generated coaching tip for lead {lead_id} (objection: {objection})",
            extra={"endpoint": "coaching_tip", "lead_id": lead_id}
        )

        return {
            "lead_id": lead_id,
            "lead_name": lead.get("full_name"),
            "objection": objection,
            "similar_won_count": len(won_examples),
            "similar_lost_count": len(lost_examples),
            "tip": tip,
            "generated_at": datetime.utcnow().isoformat()
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Coaching tip generation failed: {}", e, extra={"endpoint": "coaching_tip"})
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/ai/status")
def ai_status():
    """Check AI assistant availability and configuration"""
    
    return {
        "available": ai_assistant.is_available(),
        "model": ai_assistant.model if ai_assistant.is_available() else None,
        "features": [
            "Natural Language Search",
            "Smart Reply Generation",
            "Note Summarization",
            "Next Action Prediction",
            "Conversion Barrier Analysis",
            "Course Recommendations"
        ] if ai_assistant.is_available() else [],
        "status": "ready" if ai_assistant.is_available() else "not_configured"
    }

# ============================================================================
# FILE UPLOAD  (Supabase Storage → crm-documents bucket)
# ============================================================================

@app.post("/api/upload")
async def upload_file(file: UploadFile = File(...), request: Request = None):
    """Generic file upload → Supabase storage. Returns public URL."""
    _verify_token(request)
    try:
        contents = await file.read()
        safe_name = re.sub(r'[^a-zA-Z0-9._-]', '_', file.filename or 'file')
        path = f"uploads/{datetime.utcnow().strftime('%Y%m%d%H%M%S')}_{safe_name}"
        supabase_data.client.storage.from_('crm-documents').upload(
            path, contents, {'content-type': file.content_type or 'application/octet-stream'}
        )
        url = supabase_data.client.storage.from_('crm-documents').get_public_url(path)
        return {'url': url, 'name': file.filename, 'path': path}
    except Exception as e:
        logger.error(f"Upload failed: {e}")
        raise HTTPException(status_code=500, detail=f"Upload failed: {str(e)}")


@app.post("/api/leads/{lead_id}/upload-document")
async def upload_lead_document(
    lead_id: str,
    file: UploadFile = File(...),
    doc_type: str = Query('document', description="'receipt' or 'document'"),
    request: Request = None,
):
    """Upload a payment receipt or doctor document for a specific lead.
    Stores file in Supabase storage and updates the lead record."""
    _verify_token(request)
    try:
        contents = await file.read()
        safe_name = re.sub(r'[^a-zA-Z0-9._-]', '_', file.filename or 'file')
        path = f"leads/{lead_id}/{doc_type}/{datetime.utcnow().strftime('%Y%m%d%H%M%S')}_{safe_name}"
        supabase_data.client.storage.from_('crm-documents').upload(
            path, contents, {'content-type': file.content_type or 'application/octet-stream'}
        )
        url = supabase_data.client.storage.from_('crm-documents').get_public_url(path)

        # Update lead record
        existing = supabase_data.get_lead_by_id(lead_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Lead not found")

        new_doc = {'name': file.filename, 'url': url, 'type': doc_type,
                   'uploaded_at': datetime.utcnow().isoformat() + 'Z'}

        if doc_type == 'receipt':
            supabase_data.update_lead(lead_id, {'payment_receipt_url': url})
        else:
            docs = existing.get('documents') or []
            docs.append(new_doc)
            supabase_data.update_lead(lead_id, {'documents': docs})

        # Without this, /api/leads keeps serving its 90s-old cached response,
        # so a just-uploaded receipt/document silently doesn't show up on the
        # Payments page until the cache expires - looking like the upload
        # failed even though it succeeded.
        invalidate_cache(LEAD_CACHE)

        return {'url': url, 'name': file.filename, 'type': doc_type}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Document upload failed: {e}")
        raise HTTPException(status_code=500, detail=f"Upload failed: {str(e)}")


# ============================================================================
# HEALTH CHECK
# ============================================================================

@app.get("/health")
async def health_check():
    """Health check endpoint with Supabase status - SUPABASE ONLY"""
    
    health_status = {
        "status": "healthy",
        "version": "2.1.0",
        "timestamp": datetime.utcnow().isoformat(),
        "database": "supabase",
        "supabase": "not_configured",
        "uptime_seconds": int(_time.time() - _START_TIME),
        "memory_mb": _process_rss_mb(),
        "components": {}
    }

    # Test Supabase client — offloaded to a thread with a hard timeout so a
    # slow/blocked DB can't make /health hang and trigger a Render restart loop.
    if supabase_manager.client:
        health_status["supabase"] = "configured"
        try:
            await _asyncio.wait_for(
                _asyncio.to_thread(
                    lambda: supabase_manager.client.table('leads')
                    .select("count", count='exact').limit(0).execute()
                ),
                timeout=3.0,
            )
            health_status["supabase_connection"] = "connected"
        except Exception as e:
            health_status["supabase_connection"] = "disconnected"
            health_status["status"] = "degraded"
            logger.error(f"Supabase health check failed: {e}")
    else:
        health_status["status"] = "unhealthy"
        health_status["supabase"] = "not_configured"

    # Test AI assistant
    health_status["ai_assistant"] = "available" if ai_assistant.is_available() else "not_configured"

    # ML model — report whether it's *already* resident; do NOT force a lazy
    # load here (that would add ~1s + a memory spike to every first /health).
    health_status["components"]["ml_model"] = {
        "status": "loaded" if 'catboost' in MODEL_INSTANCE_CACHE else "lazy_not_loaded"
    }
    
    # Check cache statistics
    try:
        cache_stats = get_cache_stats()
        health_status["components"]["cache"] = {
            "status": "healthy",
            "stats": cache_stats
        }
    except:
        pass
    
    if ai_assistant.is_available():
        health_status["ai_model"] = ai_assistant.model
    
    return health_status

@app.get("/ready")
def readiness_check():
    """Readiness probe for Kubernetes/deployment orchestration - SUPABASE ONLY"""
    try:
        # Check Supabase connection
        if not supabase_manager.client:
            raise HTTPException(status_code=503, detail="Database not configured")
        
        supabase_manager.client.table('leads').select("count", count='exact').limit(0).execute()
        
        # Verify model is loaded (optional for readiness)
        model_status = "loaded" if get_cached_model() else "not_loaded"
        
        return {
            "status": "ready",
            "model": model_status
        }
    except Exception as e:
        logger.error(f"Readiness check failed: {e}")
        raise HTTPException(status_code=503, detail={"status": "not_ready", "reason": str(e)})

@app.get("/metrics", dependencies=[Depends(rbac.require_super_admin)])
def metrics():
    """Prometheus metrics endpoint"""
    if not PROMETHEUS_ENABLED:
        raise HTTPException(status_code=501, detail="Prometheus metrics not enabled")
    
    from starlette.responses import Response
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


# ==================== COMMUNICATION INTEGRATIONS ====================
# WhatsApp, Email, and Call APIs — see communication_service_v2 below for the
# live Supabase-backed implementation of these routes.


@app.post("/api/communications/{comm_type}/send")
async def send_communication(
    comm_type: str,
    payload: CommunicationsSendRequest,
    current_user: dict = Depends(require_permission(P.SEND_WHATSAPP)),
):
    """Send WhatsApp or email communication for a lead using Meta WhatsApp and SMTP."""
    if comm_type not in {"whatsapp", "email"}:
        raise HTTPException(status_code=400, detail="Unsupported communication type")

    lead = supabase_data.get_lead_by_id(payload.lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    assert_can_view_lead(current_user, lead)

    sender_name = payload.sender or current_user.get("full_name") or current_user.get("email") or "CRM"
    timestamp = datetime.utcnow().isoformat()

    # Send via unified communication service
    result = await comm_service.send(
        channel=comm_type,
        to=payload.to,
        message=payload.message,
        subject=payload.subject or "Message from Medical CRM",
        media_url=payload.media_url,
        media_type=payload.msg_type if payload.msg_type != "text" else None
    )

    status = "sent" if result.get("success") else "failed"
    
    # Log communication in history
    history_payload = {
        "lead_id": payload.lead_id,
        "communication_type": comm_type,
        "direction": "outbound",
        "content": payload.message,
        "timestamp": timestamp,
        "status": status,
        "communication_metadata": {
            "provider": result.get("provider", comm_type),
            "type": payload.msg_type,
            "message_id": result.get("message_id", ""),
        },
        "sender": sender_name,
        "recipient": payload.to,
    }
    
    supabase_data.create_communication_history(history_payload)

    if not result.get("success"):
        raise HTTPException(status_code=500, detail=result.get("error", "Send failed"))
    
    return {
        "success": True,
        "message_id": result.get("message_id"),
        "provider": result.get("provider"),
        "status": "sent"
    }


@app.get("/api/communications/{lead_id}/history")
def get_communication_history(
    lead_id: str,
    type: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """Get communication history for a lead."""
    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    assert_can_view_lead(current_user, lead)

    return supabase_data.get_communication_history(lead_id, type)


@app.post("/api/communications/call/initiate")
def initiate_communication_call(
    payload: CallInitiateRequest,
    current_user: dict = Depends(require_permission(P.SEND_WHATSAPP)),
):
    """Initiate a voice call for a lead."""
    lead = supabase_data.get_lead_by_id(payload.lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    assert_can_view_lead(current_user, lead)

    call_sid = _uuid.uuid4().hex
    result = {
        "success": True,
        "call_sid": call_sid,
        "status": "simulated",
        "message": "Call initiated in simulated mode."
    }

    supabase_data.create_communication_history({
        "lead_id": payload.lead_id,
        "communication_type": "call",
        "direction": "outbound",
        "content": f"Call initiated to {payload.to_number}",
        "timestamp": datetime.utcnow().isoformat(),
        "status": "initiated",
        "communication_metadata": {
            "provider": "simulated",
            "to_number": payload.to_number,
        },
        "sender": payload.counselor,
        "recipient": payload.to_number,
    })

    return result


@app.get("/api/communications/training-data")
def get_communications_training_data(
    type: Optional[str] = Query(None),
    limit: int = Query(1000, ge=1, le=5000),
    current_user: dict = Depends(require_team_leader_up),
):
    """Get communication records for training or review."""
    training_records = supabase_data.get_training_data(type, limit)
    return {
        "total_records": len(training_records),
        "data": training_records,
    }


@app.post("/api/communications/mark-training")
def mark_communications_training(
    data: Dict[str, Any],
    current_user: dict = Depends(require_team_leader_up),
):
    """Mark communication records as used for training."""
    ids = []
    if isinstance(data.get('ids'), list):
        ids = data.get('ids')
    elif data.get('id') is not None:
        ids = [data.get('id')]

    if not ids:
        raise HTTPException(status_code=400, detail="id or ids list is required")
    if not supabase_data.mark_training_data(ids):
        raise HTTPException(status_code=500, detail="Failed to update training status")
    return {"success": True, "marked_count": len(ids)}


# ============================================================================
# WHATSAPP LIVE CHAT (Interakt 2-way messaging)
# ============================================================================

from fastapi import UploadFile, File, Request as FARequest
import uuid as _uuid

class ChatSendRequest(BaseModel):
    message: Optional[str] = None
    msg_type: str = "text"          # text | image | document | video
    media_url: Optional[str] = None # required for image/document/video
    filename: Optional[str] = None  # for documents
    sender_name: str = "CRM"
    country_code: str = "+91"


class ChatMessageResponse(BaseModel):
    id: int
    lead_db_id: int
    direction: str
    msg_type: str
    content: Optional[str] = None
    media_url: Optional[str] = None
    filename: Optional[str] = None
    sender_name: Optional[str] = None
    timestamp: datetime
    status: str
    interakt_id: Optional[str] = None
    model_config = ConfigDict(from_attributes=True)


@app.get("/api/leads/{lead_id}/chat", response_model=List[ChatMessageResponse])
def get_chat_messages(
    lead_id: str,
    current_user: dict = Depends(require_permission(P.VIEW_OWN_WHATSAPP, P.VIEW_ALL_WHATSAPP)),
):
    """Get all WhatsApp chat messages for a lead - SUPABASE ONLY.
    RBAC: requires a WhatsApp view permission; callers without
    view_all_whatsapp may only read chats for their own assigned leads."""

    try:
        lead_row = supabase_data.client.table('leads').select('id,assigned_to').eq('lead_id', lead_id).execute()
        if not lead_row.data:
            return []
        lead_record = lead_row.data[0]
        assert_can_view_lead(current_user, lead_record)
        internal_id = lead_record['id']
        response = supabase_data.client.table('chat_messages').select('*').eq('lead_db_id', internal_id).order('timestamp').execute()
        return response.data if response.data else []
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting chat messages for {lead_id}: {e}")
        return []


@app.post("/api/leads/{lead_id}/chat", response_model=ChatMessageResponse)
async def send_chat_message(
    lead_id: str,
    req: ChatSendRequest,
    current_user: dict = Depends(require_permission(P.SEND_WHATSAPP)),
):
    """Send a WhatsApp message (text or media) to a lead via Interakt - SUPABASE ONLY.
    RBAC: requires send_whatsapp; callers without view_all_whatsapp may only
    send to their own assigned leads."""

    lead_row = supabase_data.client.table('leads').select('*').eq('lead_id', lead_id).execute()
    if not lead_row.data:
        raise HTTPException(status_code=404, detail="Lead not found")

    lead = lead_row.data[0]
    assert_can_view_lead(current_user, lead)
    internal_id = lead['id']
    phone = lead.get('whatsapp') or lead.get('phone')
    if not phone:
        raise HTTPException(status_code=400, detail="Lead has no WhatsApp/phone number")

    from communication_service import InteraktWhatsAppService
    wa = InteraktWhatsAppService()

    if req.msg_type == "text":
        result = await wa.send_message(phone, req.message or "", req.country_code)
    else:
        result = await wa.send_media(
            to=phone,
            media_type=req.msg_type,
            url=req.media_url or "",
            filename=req.filename,
            caption=req.message,
            country_code=req.country_code,
        )

    # Save message to Supabase chat_messages table
    msg_data = {
        "lead_db_id": internal_id,
        "direction": "outbound",
        "msg_type": req.msg_type,
        "content": req.message,
        "media_url": req.media_url,
        "filename": req.filename,
        "sender_name": req.sender_name,
        "status": "sent" if result.get("success") else "failed",
        "interakt_id": result.get("message_id"),
        "created_at": datetime.utcnow().isoformat()
    }

    # Remove None values
    msg_data = {k: v for k, v in msg_data.items() if v is not None}

    insert_resp = supabase_data.client.table('chat_messages').insert(msg_data).execute()
    if insert_resp.data:
        return insert_resp.data[0]
    else:
        raise HTTPException(status_code=500, detail="Failed to save message")


@app.post("/api/interakt/webhook")
async def interakt_webhook(request: FARequest):
    """Receive incoming WhatsApp messages from Interakt webhook - SUPABASE ONLY.

    AUTH: public (no CRM JWT) but the raw body is verified against
    INTERAKT_WEBHOOK_SECRET (HMAC-SHA256, or a static shared-secret header)
    before anything is processed."""

    raw = await verify_interakt_signature(request)
    try:
        payload = json.loads(raw or b"{}")
    except Exception:
        return {"status": "ok"}
    
    try:
        data = payload.get("data", {})
        msg_data = data.get("message", {})
        contact = data.get("contact", {})
        
        wa_id = contact.get("wa_id", "") or msg_data.get("from", "")
        sender_name = contact.get("profile", {}).get("name", wa_id)
        msg_type_raw = msg_data.get("type", "text")
        interakt_id = msg_data.get("id", "")
        
        # Extract content
        content = None
        media_url = None
        filename = None
        
        if msg_type_raw == "text":
            content = msg_data.get("text", {}).get("body", "")
            msg_type = "text"
        elif msg_type_raw == "image":
            content = msg_data.get("image", {}).get("caption", "")
            media_url = msg_data.get("image", {}).get("url", "")
            msg_type = "image"
        elif msg_type_raw == "document":
            content = msg_data.get("document", {}).get("caption", "")
            media_url = msg_data.get("document", {}).get("url", "")
            filename = msg_data.get("document", {}).get("filename", "")
            msg_type = "document"
        elif msg_type_raw == "video":
            content = msg_data.get("video", {}).get("caption", "")
            media_url = msg_data.get("video", {}).get("url", "")
            msg_type = "video"
        elif msg_type_raw == "audio":
            media_url = msg_data.get("audio", {}).get("url", "")
            msg_type = "audio"
        else:
            content = str(msg_data)
            msg_type = "text"

        # Find lead by phone using Supabase (try whatsapp field first, then phone)
        normalized = wa_id.replace("+", "").strip()
        last_10_digits = normalized[-10:]
        
        # Search in whatsapp field
        lead_response = supabase_data.client.table('leads').select('id,whatsapp,phone').ilike('whatsapp', f'%{last_10_digits}%').limit(1).execute()
        
        # If not found, search in phone field
        if not lead_response.data:
            lead_response = supabase_data.client.table('leads').select('id,whatsapp,phone').ilike('phone', f'%{last_10_digits}%').limit(1).execute()
        
        if lead_response.data:
            lead = lead_response.data[0]
            
            # Save incoming message to Supabase
            chat_msg_data = {
                "lead_db_id": lead['id'],
                "direction": "inbound",
                "msg_type": msg_type,
                "content": content,
                "media_url": media_url,
                "filename": filename,
                "sender_name": sender_name,
                "status": "received",
                "interakt_id": interakt_id,
                "created_at": datetime.utcnow().isoformat()
            }
            # Remove None values
            chat_msg_data = {k: v for k, v in chat_msg_data.items() if v is not None}
            supabase_data.client.table('chat_messages').insert(chat_msg_data).execute()

    except Exception as e:
        logger.error(f"Interakt webhook error: {e}")

    return {"status": "ok"}


# ============================================================
# ADMIN DASHBOARD ENDPOINTS
# ============================================================

def _when_ist(value):
    """A stored timestamp as naive IST. The database holds UTC, sometimes with an offset and sometimes without."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_timezone.utc)
    return dt.astimezone(_IST).replace(tzinfo=None)


def _enrolled_when(lead):
    # enrolled_at is the real date; updated_at / created_at only for leads enrolled before it existed
    return _when_ist(lead.get('enrolled_at') or lead.get('updated_at') or lead.get('created_at'))


def _pct_change(now, before):
    if not before:
        return 100.0 if now else 0.0
    return round((now - before) / before * 100, 1)


@app.get("/api/admin/stats",
         dependencies=[Depends(require_permission(P.VIEW_TEAM_ANALYTICS))])
def get_admin_stats(current_user: dict = Depends(current_active_user)):
    """Admin dashboard cards. Revenue is the agreed fee of enrolled students (actual_revenue), the same
    figure as the Payments page. Trends compare this month so far with the same days of last month.
    Limited to the caller's team, like every other dashboard."""
    _scope = rbac.lead_scope_names(current_user)
    _ck = f"admin_stats:{rbac.scope_cache_suffix(current_user)}"
    if _ck in STATS_CACHE:
        return STATS_CACHE[_ck]
    try:
        leads = _fetch_all_leads('status,ai_segment,actual_revenue,created_at,updated_at,enrolled_at', assigned_to_in=_scope)
        users = supabase_data.get_all_users()
    except Exception as e:
        logger.error(f"Admin stats error: {e}")
        raise HTTPException(status_code=503, detail="Couldn't load the dashboard figures right now - please retry")

    now = datetime.now(_IST).replace(tzinfo=None)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    last_start = (month_start - timedelta(days=1)).replace(day=1)
    last_same_point = min(last_start + (now - month_start), month_start)

    def _in(when, a, b):
        return when is not None and a <= when < b

    enrolled = [(l, _enrolled_when(l)) for l in leads if l.get('status') == 'Enrolled']
    created = [_when_ist(l.get('created_at')) for l in leads]
    fee = lambda l: l.get('actual_revenue') or 0  # noqa: E731
    later = now + timedelta(days=1)
    leads_now = sum(_in(c, month_start, later) for c in created)
    leads_before = sum(_in(c, last_start, last_same_point) for c in created)
    won_now = [l for l, w in enrolled if _in(w, month_start, later)]
    won_before = [l for l, w in enrolled if _in(w, last_start, last_same_point)]
    rate = round(len(enrolled) / max(len(leads), 1) * 100, 2)
    result = {
        "total_revenue": round(sum(fee(l) for l, _ in enrolled), 2),
        "revenue_this_month": round(sum(map(fee, won_now)), 2),
        "total_leads": len(leads),
        "enrolled": len(enrolled),
        "enrolled_this_month": len(won_now),
        "hot_leads": sum(1 for l in leads if l.get('ai_segment') == 'Hot'),
        "conversion_rate": rate,
        "avg_conversion_rate": rate,
        "revenue_trend": _pct_change(sum(map(fee, won_now)), sum(map(fee, won_before))),
        "leads_trend": _pct_change(leads_now, leads_before),
        "conversion_trend": _pct_change(len(won_now) / max(leads_now, 1), len(won_before) / max(leads_before, 1)),
        "this_month_leads": leads_now,
        "total_users": len(users),
        "active_users": sum(1 for u in users if u.get('is_active')),
    }
    STATS_CACHE[_ck] = result
    return result


@app.get("/api/admin/team-performance",
         dependencies=[Depends(require_permission(P.VIEW_TEAM_ANALYTICS))])
def get_team_performance(current_user: dict = Depends(current_active_user)):
    """Admin dashboard: per-counselor performance metrics - SUPABASE ONLY.

    Hierarchy-scoped (Manager/Team Leader -> reporting subtree). Cached 1
    minute per visibility scope."""

    _scope = rbac.lead_scope_names(current_user)   # None => unrestricted
    _ck = f"admin_team_performance:{rbac.scope_cache_suffix(current_user)}"
    if _ck in STATS_CACHE:
        return STATS_CACHE[_ck]
    try:
        # Get counselors, scoped to the caller's reporting subtree
        users = supabase_data.get_all_users()
        counselors = [u for u in users if u.get('role') == 'Counselor']
        if _scope is not None:
            _allow = {rbac.norm_name(n) for n in _scope}
            counselors = [u for u in counselors if rbac.norm_name(u.get('full_name')) in _allow]

        # Paginate to get ALL leads (Supabase default cap is 1000 rows), scoped
        all_leads = _fetch_all_leads('assigned_to,status,ai_segment,actual_revenue',
                                     assigned_to_in=_scope)

        result = []
        for u in counselors:
            counselor_name = u['full_name']
            assigned = [l for l in all_leads if l.get('assigned_to') == counselor_name]
            total = len(assigned)
            conversions = sum(1 for l in assigned if l.get('status') == 'Enrolled')
            hot = sum(1 for l in assigned if l.get('ai_segment') == 'Hot')
            revenue = sum(l.get('actual_revenue') or 0 for l in assigned if l.get('status') == 'Enrolled')

            result.append({
                "id": u['id'],
                "name": u['full_name'] or u['email'],
                "total_leads": total,
                "conversions": conversions,
                "hot_leads": hot,
                "revenue": revenue,
                "conversion_rate": round((conversions / max(total, 1)) * 100, 2),
                "rank": 0,
            })
        
        # Rank by conversion rate
        result.sort(key=lambda x: x['conversion_rate'], reverse=True)
        for i, r in enumerate(result):
            r['rank'] = i + 1

        STATS_CACHE[_ck] = result
        return result
    except Exception as e:
        logger.error("Team performance error: {}", e)
        return []


_FUNNEL_STAGE_ORDER = ["Fresh", "Follow Up", "Warm", "Hot", "Enrolled"]


@app.get("/api/admin/funnel-analysis",
         dependencies=[Depends(require_permission(P.VIEW_TEAM_ANALYTICS))])
def get_funnel_analysis(current_user: dict = Depends(current_active_user)):
    """Funnel analysis - SUPABASE ONLY.

    Returns both the raw per-status counts (`stages`) and an ordered funnel
    with drop-off between consecutive stages (`funnel`) - the admin dashboard
    widget visualizes the latter. Limited to the caller's team."""
    _scope = rbac.lead_scope_names(current_user)
    _ck = f"admin_funnel_analysis:{rbac.scope_cache_suffix(current_user)}"
    if _ck in STATS_CACHE:
        return STATS_CACHE[_ck]

    try:
        # Per-status counts: one in-DB aggregate (jsonb), falling back to a scan.
        # The aggregate covers every lead, so a team view counts its own rows.
        stages = {}
        try:
            _sc = supabase_data.client.rpc("lead_status_counts").execute().data if _scope is None else None
            if isinstance(_sc, dict) and _sc:
                stages = {k: int(v) for k, v in _sc.items()}
        except Exception as e:
            logger.warning(f"lead_status_counts RPC unavailable, scanning: {e}")
        if not stages:
            for lead in _fetch_all_leads('status', assigned_to_in=_scope):
                status = lead.get('status', 'Unknown')
                stages[status] = stages.get(status, 0) + 1

        funnel = []
        prev_count = None
        for stage_name in _FUNNEL_STAGE_ORDER:
            count = stages.get(stage_name, 0)
            drop_rate = round((1 - count / prev_count) * 100, 1) if prev_count else 0.0
            funnel.append({"stage": stage_name, "count": count, "drop_rate": max(0.0, drop_rate)})
            prev_count = count if count > 0 else prev_count

        result = {
            "stages": [{'name': k, 'count': v} for k, v in stages.items()],
            "funnel": funnel,
        }
        STATS_CACHE[_ck] = result
        return result
    except Exception as e:
        logger.error("Funnel analysis error: {}", e)
        return {"stages": [], "funnel": []}


@app.get("/api/admin/revenue-trend",
         dependencies=[Depends(require_permission(P.VIEW_ALL_REVENUE))])
def get_revenue_trend(days: int = Query(30, ge=1, le=366), current_user: dict = Depends(current_active_user)):
    """Agreed fees of students enrolled on each of the past N days (IST), for the caller's team."""
    _scope = rbac.lead_scope_names(current_user)
    _ck = f"admin_revenue_trend:{days}:{rbac.scope_cache_suffix(current_user)}"
    if _ck in STATS_CACHE:
        return STATS_CACHE[_ck]
    try:
        enrolled = _fetch_all_leads('status,actual_revenue,enrolled_at,updated_at,created_at',
                                    {'status': 'Enrolled'}, assigned_to_in=_scope)
    except Exception as e:
        logger.error(f"Revenue trend error: {e}")
        raise HTTPException(status_code=503, detail="Couldn't load the revenue trend right now - please retry")
    today = datetime.now(_IST).date()
    daily = {today - timedelta(days=n): 0.0 for n in range(days - 1, -1, -1)}
    for lead in enrolled:
        when = _enrolled_when(lead)
        if when and when.date() in daily:
            daily[when.date()] += lead.get('actual_revenue') or 0
    result = [{"date": d.isoformat(), "revenue": round(v, 2)} for d, v in daily.items()]
    STATS_CACHE[_ck] = result
    return result


# ============================================================
# USER/COUNSELOR STATS ENDPOINTS
# ============================================================

_SEGMENT_COLOR = {"Hot": "#ef4444", "Warm": "#f59e0b", "Cold": "#3b82f6", "Junk": "#9ca3af"}


@app.get("/api/users/{user_id}/stats")
def get_user_stats(user_id: int, actor: dict = Depends(current_active_user)):
    """Per-user stats for counselor dashboard - SUPABASE ONLY.
    Own stats always allowed; other users' stats need view_users / team analytics."""
    if str(actor.get("id")) != str(user_id) and not rbac.has_any_permission(
        actor["role"], (P.VIEW_USERS, P.VIEW_TEAM_ANALYTICS)
    ):
        raise HTTPException(status_code=403, detail="Access denied")

    try:
        user = supabase_data.get_user_by_id(user_id)
        if not user:
            raise HTTPException(status_code=404, detail="User not found")

        # Get all leads assigned to this user (include follow_up_date for today count)
        assigned = _fetch_all_leads('status,ai_segment,actual_revenue,created_at,updated_at,enrolled_at,follow_up_date',
                                    {'assigned_to': user['full_name']})

        total = len(assigned)
        enrolled = sum(1 for l in assigned if l.get('status') == 'Enrolled')
        hot = sum(1 for l in assigned if l.get('ai_segment') == 'Hot')
        warm = sum(1 for l in assigned if l.get('ai_segment') == 'Warm')
        revenue = sum(l.get('actual_revenue') or 0 for l in assigned if l.get('status') == 'Enrolled')
        conversion_rate = round((enrolled / max(total, 1)) * 100, 2)

        now = datetime.now(_IST).replace(tzinfo=None)     # the working day is IST
        today = now.date()

        # Leads created today
        today_leads = sum(
            1 for l in assigned
            if (c := _when_ist(l.get('created_at'))) and c.date() == today
        )

        # Follow-ups due today
        followups_today = sum(
            1 for l in assigned
            if not _is_terminal_status(l.get('status'))
            and (f := _when_ist(l.get('follow_up_date'))) and f.date() == today
        )

        # Week-over-week trend: this week (last 7 days) vs the 7 days before that.
        this_week_cutoff = now - timedelta(days=7)
        last_week_cutoff = now - timedelta(days=14)
        this_week = [l for l in assigned if (dt := _when_ist(l.get('created_at'))) and dt >= this_week_cutoff]
        last_week = [l for l in assigned if (dt := _when_ist(l.get('created_at'))) and last_week_cutoff <= dt < this_week_cutoff]

        # A sale counts in the week it was closed, not the week the lead arrived
        won = [(l, _enrolled_when(l)) for l in assigned if l.get('status') == 'Enrolled']
        won_this = [l for l, w in won if w and w >= this_week_cutoff]
        won_last = [l for l, w in won if w and last_week_cutoff <= w < this_week_cutoff]
        this_week_enrolled, last_week_enrolled = len(won_this), len(won_last)
        this_week_revenue = sum(l.get('actual_revenue') or 0 for l in won_this)
        last_week_revenue = sum(l.get('actual_revenue') or 0 for l in won_last)
        this_week_conv = round((this_week_enrolled / max(len(this_week), 1)) * 100, 2)
        last_week_conv = round((last_week_enrolled / max(len(last_week), 1)) * 100, 2)

        # Segment breakdown for the "Lead Distribution" pie chart
        segment_counts = {}
        for l in assigned:
            seg = l.get('ai_segment') or 'Unclassified'
            segment_counts[seg] = segment_counts.get(seg, 0) + 1
        lead_distribution = [
            {"name": seg, "value": count, "color": _SEGMENT_COLOR.get(seg, "#9ca3af")}
            for seg, count in segment_counts.items()
        ]

        return {
            "user_id": user_id,
            "name": user['full_name'],
            "total_leads": total,
            "enrolled": enrolled,
            "hot_leads": hot,
            "warm_leads": warm,
            "today_leads": today_leads,
            "followups_today": followups_today,
            "revenue": round(revenue, 2),
            "total_revenue": round(revenue, 2),
            "conversion_rate": conversion_rate,
            "leads_trend": _pct_change(len(this_week), len(last_week)),
            "conversion_trend": _pct_change(this_week_conv, last_week_conv),
            "revenue_trend": _pct_change(this_week_revenue, last_week_revenue),
            "lead_distribution": lead_distribution,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error("User stats error: {}", e)
        return {"total_leads": 0, "enrolled": 0, "hot_leads": 0, "warm_leads": 0,
                "today_leads": 0, "followups_today": 0, "revenue": 0, "total_revenue": 0,
                "conversion_rate": 0, "leads_trend": 0, "conversion_trend": 0,
                "revenue_trend": 0, "lead_distribution": []}


@app.get("/api/users/{user_id}/performance")
def get_user_performance(user_id: int, days: int = 7,
                               actor: dict = Depends(current_active_user)):
    """Per-user daily performance for sparkline charts - SUPABASE ONLY.
    Own data always allowed; others need view_users / team analytics."""
    if str(actor.get("id")) != str(user_id) and not rbac.has_any_permission(
        actor["role"], (P.VIEW_USERS, P.VIEW_TEAM_ANALYTICS)
    ):
        raise HTTPException(status_code=403, detail="Access denied")

    try:
        from collections import defaultdict
        from datetime import datetime, timedelta

        user = supabase_data.get_user_by_id(user_id)
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        
        cutoff = datetime.utcnow() - timedelta(days=days)
        
        leads = _fetch_all_leads('status,created_at,updated_at,enrolled_at', {'assigned_to': user['full_name']})
        
        today = datetime.now(_IST).date()
        daily = {today - timedelta(days=n): {"leads": 0, "enrolled": 0} for n in range(days - 1, -1, -1)}
        for lead in leads:
            created = _when_ist(lead.get('created_at'))
            if created and created.date() in daily:
                daily[created.date()]["leads"] += 1
            closed = _enrolled_when(lead) if lead.get('status') == 'Enrolled' else None
            if closed and closed.date() in daily:
                daily[closed.date()]["enrolled"] += 1

        return [{"day": d.strftime('%a') if days <= 7 else d.strftime('%d/%m'), **v} for d, v in daily.items()]
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"User performance error: {e}")
        return []


# ============================================================
# NOTIFICATION ACTION ENDPOINTS
# ============================================================

class SnoozeRequest(BaseModel):
    hours: int = 1


@app.patch("/api/notifications/{notification_id}/read")
def mark_notification_read(notification_id: str, current_user: dict = Depends(get_current_user)):
    """Mark a notification as read (persisted per-user)."""
    user_email = (current_user.get('email') or '').lower()
    supabase_data.client.table('notification_state').upsert({
        'user_email': user_email,
        'notification_key': notification_id,
        'read_at': datetime.utcnow().isoformat(),
    }, on_conflict='user_email,notification_key').execute()
    return {"status": "ok", "notification_id": notification_id, "read": True}


@app.patch("/api/notifications/{notification_id}/snooze")
def snooze_notification(notification_id: str, payload: SnoozeRequest, current_user: dict = Depends(get_current_user)):
    """Snooze a notification for N hours (persisted per-user)."""
    user_email = (current_user.get('email') or '').lower()
    snooze_until = (datetime.utcnow() + timedelta(hours=payload.hours)).isoformat()
    supabase_data.client.table('notification_state').upsert({
        'user_email': user_email,
        'notification_key': notification_id,
        'snoozed_until': snooze_until,
    }, on_conflict='user_email,notification_key').execute()
    return {"status": "ok", "notification_id": notification_id, "snoozed_until": snooze_until}


@app.post("/api/notifications/read-all")
def mark_all_notifications_read(current_user: dict = Depends(get_current_user)):
    """Mark every currently-visible notification as read for this user.
    Must use the same scoping as GET /api/notifications or this would mark
    notifications as read that the user never actually saw."""
    user_email = (current_user.get('email') or '').lower()
    notifications = _compute_raw_notifications(lead_scope_names(current_user))
    now_iso = datetime.utcnow().isoformat()
    rows = [
        {'user_email': user_email, 'notification_key': n['id'], 'read_at': now_iso}
        for n in notifications
    ]
    if rows:
        supabase_data.client.table('notification_state').upsert(rows, on_conflict='user_email,notification_key').execute()
    return {"status": "ok", "message": "All notifications marked as read"}


# ============================================================
# HOSPITAL CRUD - UPDATE & DELETE
# ============================================================

@app.put("/api/hospitals/{hospital_id}", response_model=HospitalResponse,
         dependencies=[Depends(require_team_leader_up)])
def update_hospital(hospital_id: int, data: HospitalCreate):
    """Update an existing hospital record - SUPABASE ONLY"""
    
    try:
        # Check if hospital exists
        existing = supabase_data.client.table('hospitals').select('id').eq('id', hospital_id).limit(1).execute()
        if not existing.data:
            raise HTTPException(status_code=404, detail="Hospital not found")
        
        # Update hospital
        payload = data.dict(exclude_unset=True)
        _sync_hospital_primary_city(payload)
        updated = supabase_data.update_hospital(hospital_id, payload)
        if not updated:
            raise HTTPException(status_code=500, detail="Failed to update hospital")
        return updated
    except HTTPException:
        raise
    except Exception as e:
        error_msg = str(e)
        if "duplicate key" in error_msg.lower() or "unique" in error_msg.lower():
            raise HTTPException(status_code=409, detail="A hospital with this name already exists.")
        logger.error(f"update_hospital error: {e}")
        raise HTTPException(status_code=500, detail="Failed to update hospital.")


@app.delete("/api/hospitals/{hospital_id}",
            dependencies=[Depends(require_team_leader_up)])
def delete_hospital(hospital_id: int):
    """Delete a hospital record - SUPABASE ONLY"""
    
    try:
        # Check if hospital exists
        existing = supabase_data.client.table('hospitals').select('id').eq('id', hospital_id).limit(1).execute()
        if not existing.data:
            raise HTTPException(status_code=404, detail="Hospital not found")
        
        # Delete hospital
        success = supabase_data.delete_hospital(hospital_id)
        if not success:
            raise HTTPException(status_code=500, detail="Failed to delete hospital")
        return {"message": "Hospital deleted successfully"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"delete_hospital error: {e}")
        raise HTTPException(status_code=409, detail="Cannot delete hospital — it may be referenced by existing leads.")


# ============================================================================
# HOSPITAL — CLINICAL-PRACTICE STUDENTS + LINKED LEADS
# ============================================================================

def _hospital_or_404(hospital_id: int) -> None:
    r = supabase_data.client.table('hospitals').select('id').eq('id', hospital_id).limit(1).execute()
    if not r.data:
        raise HTTPException(status_code=404, detail="Hospital not found")


def _student_payload(model, *, creator: Optional[str] = None) -> dict:
    p = model.dict(exclude_unset=True)
    sessions = p.get('sessions')
    if sessions is not None:
        # keep completed_hours in step with the logged sessions
        p['completed_hours'] = round(sum(float(s.get('hours') or 0) for s in sessions), 2)
    p['updated_at'] = datetime.utcnow().isoformat()
    if creator is not None:
        p['created_by'] = creator
    return p


@app.get("/api/hospitals/{hospital_id}/students",
         dependencies=[Depends(require_team_leader_up)])
def list_hospital_students(hospital_id: int):
    """Clinical-practice roster for a hospital (full training-time record)."""
    try:
        res = (supabase_data.client.table('hospital_students')
               .select('*').eq('hospital_id', hospital_id)
               .order('created_at', desc=True).execute())
        return res.data or []
    except Exception as e:
        logger.error(f"list_hospital_students error: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch students")


@app.post("/api/hospitals/{hospital_id}/students",
          dependencies=[Depends(require_team_leader_up)])
def add_hospital_student(hospital_id: int, student: HospitalStudentCreate,
                              current_user: dict = Depends(get_current_user)):
    _hospital_or_404(hospital_id)
    try:
        payload = _student_payload(student, creator=current_user.get('full_name'))
        payload['hospital_id'] = hospital_id
        payload.setdefault('created_at', datetime.utcnow().isoformat())
        res = supabase_data.client.table('hospital_students').insert(payload).execute()
        return res.data[0] if res.data else {}
    except Exception as e:
        logger.error(f"add_hospital_student error: {e}")
        raise HTTPException(status_code=500, detail="Failed to add student")


@app.put("/api/hospitals/{hospital_id}/students/{student_id}",
         dependencies=[Depends(require_team_leader_up)])
def update_hospital_student(hospital_id: int, student_id: int, student: HospitalStudentUpdate):
    try:
        existing = (supabase_data.client.table('hospital_students')
                    .select('id').eq('id', student_id).eq('hospital_id', hospital_id)
                    .limit(1).execute())
        if not existing.data:
            raise HTTPException(status_code=404, detail="Student record not found")
        payload = _student_payload(student)
        res = (supabase_data.client.table('hospital_students')
               .update(payload).eq('id', student_id).execute())
        return res.data[0] if res.data else {}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"update_hospital_student error: {e}")
        raise HTTPException(status_code=500, detail="Failed to update student")


@app.delete("/api/hospitals/{hospital_id}/students/{student_id}",
            dependencies=[Depends(require_team_leader_up)])
def delete_hospital_student(hospital_id: int, student_id: int):
    try:
        (supabase_data.client.table('hospital_students')
         .delete().eq('id', student_id).eq('hospital_id', hospital_id).execute())
        return {"message": "Student record removed"}
    except Exception as e:
        logger.error(f"delete_hospital_student error: {e}")
        raise HTTPException(status_code=500, detail="Failed to remove student")


@app.get("/api/hospitals/{hospital_id}/leads",
         dependencies=[Depends(require_permission(P.VIEW_ALL_LEADS, P.VIEW_OWN_LEADS))])
def list_hospital_leads(hospital_id: int):
    """Leads associated with a hospital, joined to current lead fields."""
    try:
        links = (supabase_data.client.table('hospital_leads')
                 .select('*').eq('hospital_id', hospital_id)
                 .order('created_at', desc=True).execute()).data or []
        ids = [x['lead_id'] for x in links if x.get('lead_id')]
        leads_by_id = {}
        if ids:
            lr = (supabase_data.client.table('leads')
                  .select('lead_id,full_name,phone,email,status,assigned_to,course_interested')
                  .in_('lead_id', ids).execute()).data or []
            leads_by_id = {r['lead_id']: r for r in lr}
        for x in links:
            x['lead'] = leads_by_id.get(x.get('lead_id'))
        return links
    except Exception as e:
        logger.error(f"list_hospital_leads error: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch linked leads")


@app.post("/api/hospitals/{hospital_id}/leads",
          dependencies=[Depends(require_permission(P.EDIT_LEAD))])
def link_hospital_lead(hospital_id: int, body: HospitalLeadLinkCreate,
                             current_user: dict = Depends(get_current_user)):
    _hospital_or_404(hospital_id)
    try:
        lead = (supabase_data.client.table('leads').select('id,lead_id')
                .eq('lead_id', body.lead_id).limit(1).execute())
        if not lead.data:
            raise HTTPException(status_code=404, detail="Lead not found")
        payload = {
            "hospital_id": hospital_id,
            "lead_id": body.lead_id,
            "branch_label": body.branch_label,
            "note": body.note,
            "created_by": current_user.get('full_name'),
            "created_at": datetime.utcnow().isoformat(),
        }
        res = (supabase_data.client.table('hospital_leads')
               .upsert(payload, on_conflict="hospital_id,lead_id").execute())
        return res.data[0] if res.data else payload
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"link_hospital_lead error: {e}")
        raise HTTPException(status_code=500, detail="Failed to link lead")


@app.delete("/api/hospitals/{hospital_id}/leads/{lead_id}",
            dependencies=[Depends(require_permission(P.EDIT_LEAD))])
def unlink_hospital_lead(hospital_id: int, lead_id: str):
    try:
        (supabase_data.client.table('hospital_leads')
         .delete().eq('hospital_id', hospital_id).eq('lead_id', lead_id).execute())
        return {"message": "Lead unlinked"}
    except Exception as e:
        logger.error(f"unlink_hospital_lead error: {e}")
        raise HTTPException(status_code=500, detail="Failed to unlink lead")


# ============================================================
# COURSE CRUD - UPDATE & DELETE
# ============================================================

@app.put("/api/courses/{course_id}", response_model=CourseResponse,
         dependencies=[Depends(require_permission(P.MANAGE_SETTINGS))])
def update_course(course_id: int, data: CourseCreate):
    """Update an existing course record - SUPABASE ONLY"""
    
    try:
        # Check if course exists
        existing = supabase_data.client.table('courses').select('id').eq('id', course_id).limit(1).execute()
        if not existing.data:
            raise HTTPException(status_code=404, detail="Course not found")
        
        # Update course
        payload = data.dict(exclude_unset=True)
        updated = supabase_data.update_course(course_id, payload)
        if not updated:
            raise HTTPException(status_code=500, detail="Failed to update course")
        invalidate_cache(COURSE_CACHE)
        return updated
    except HTTPException:
        raise
    except Exception as e:
        error_msg = str(e)
        if "duplicate key" in error_msg.lower() or "unique" in error_msg.lower():
            raise HTTPException(status_code=409, detail="A course with this name already exists.")
        logger.error(f"update_course error: {e}")
        raise HTTPException(status_code=500, detail="Failed to update course.")


@app.delete("/api/courses/{course_id}",
            dependencies=[Depends(require_permission(P.MANAGE_SETTINGS))])
def delete_course(course_id: int):
    """Delete a course record - SUPABASE ONLY"""
    
    try:
        # Check if course exists
        existing = supabase_data.client.table('courses').select('id').eq('id', course_id).limit(1).execute()
        if not existing.data:
            raise HTTPException(status_code=404, detail="Course not found")
        
        # Delete course
        success = supabase_data.delete_course(course_id)
        if not success:
            raise HTTPException(status_code=500, detail="Failed to delete course")
        invalidate_cache(COURSE_CACHE)
        return {"message": "Course deleted successfully"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"delete_course error: {e}")
        raise HTTPException(status_code=409, detail="Cannot delete course — it may be referenced by existing leads.")


# ============================================================
# USER PASSWORD CHANGE
# ============================================================

class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str


@app.put("/api/users/{user_id}/password")
def change_password(user_id: int, data: PasswordChangeRequest,
                          actor: dict = Depends(current_active_user)):
    """Change a password by supplying the current one.

    A user may change their OWN password. An admin with edit_user may change
    another user's password this way too (still requires the current one - use
    /admin-reset-password to bypass that)."""
    if str(actor.get("id")) != str(user_id) and not rbac.has_permission(actor["role"], P.EDIT_USER):
        raise HTTPException(status_code=403, detail="You can only change your own password")

    import bcrypt as _bcrypt

    user = supabase_data.get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if str(actor.get("id")) != str(user_id):
        assert_can_administer_user(actor, user.get("role"), action="reset the password of")

    if not data.new_password or len(data.new_password) < 8:
        raise HTTPException(status_code=400, detail="New password must be at least 8 characters")

    # Verify current password
    password_valid = False
    if user.get('password'):
        if user['password'].startswith('$2b$') or user['password'].startswith('$2a$'):
            try:
                password_valid = _bcrypt.checkpw(
                    data.current_password.encode('utf-8'),
                    user['password'].encode('utf-8')
                )
            except Exception as e:
                logger.error("checkpw failed during change_password for user {}: {}", user_id, e)
                password_valid = False
        else:
            # plain text password (legacy)
            password_valid = (user['password'] == data.current_password)

    if not password_valid:
        raise HTTPException(status_code=400, detail="Current password is incorrect")

    # Hash new password — never fall back to storing it in plain text if
    # bcrypt fails; that would silently downgrade the account's security.
    try:
        new_hashed = _bcrypt.hashpw(
            data.new_password.encode('utf-8'),
            _bcrypt.gensalt()
        ).decode('utf-8')
    except Exception as e:
        logger.error("bcrypt.hashpw failed during change_password for user {}: {}", user_id, e)
        raise HTTPException(status_code=500, detail="Failed to process new password. Please try again.")

    # Update password in Supabase
    updated = supabase_data.update_user(user_id, {'password': new_hashed})
    if not updated:
        raise HTTPException(status_code=500, detail="Failed to update password")
    _audit_event("user.password_change", f"password changed for {user.get('email')}",
                 actor=actor, entity_type="user", entity_id=str(user_id))
    return {"message": "Password updated successfully"}


class AdminPasswordResetRequest(BaseModel):
    new_password: str


@app.put("/api/users/{user_id}/admin-reset-password")
def admin_reset_password(user_id: int, data: AdminPasswordResetRequest,
                               actor: dict = Depends(require_permission(P.MANAGE_ROLES))):
    """Reset any user's password WITHOUT their current one.

    Gated on the live `manage_roles` permission (Super Admin) - resolved from
    the database, not the JWT claim, so a demoted admin loses this instantly.
    Cannot target a user at/above your own role."""

    import bcrypt as _bcrypt

    user = supabase_data.get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    assert_can_administer_user(actor, user.get("role"), action="reset the password of")

    if not data.new_password or len(data.new_password) < 8:
        raise HTTPException(status_code=400, detail="New password must be at least 8 characters")

    # Never fall back to storing the new password in plain text if bcrypt fails.
    try:
        new_hashed = _bcrypt.hashpw(
            data.new_password.encode('utf-8'),
            _bcrypt.gensalt()
        ).decode('utf-8')
    except Exception as e:
        logger.error("bcrypt.hashpw failed during admin_reset_password for user {}: {}", user_id, e)
        raise HTTPException(status_code=500, detail="Failed to process new password. Please try again.")

    # Update password in Supabase
    updated = supabase_data.update_user(user_id, {'password': new_hashed})
    if not updated:
        raise HTTPException(status_code=500, detail="Failed to reset password")
    _audit_event("user.password_reset", f"admin reset password for {user.get('email')}",
                 actor=actor, entity_type="user", entity_id=str(user_id))
    return {"message": "Password reset successfully"}


# ============================================================
# BEST TIME TO CALL — ANALYTICS
# ============================================================

# UTC offset (hours) per country for local-time conversion
_COUNTRY_TZ = {
    "India": 5.5, "UAE": 4.0, "Saudi Arabia": 3.0, "Kuwait": 3.0,
    "Bahrain": 3.0, "Oman": 4.0, "Qatar": 3.0, "Jordan": 3.0,
    "UK": 0.0, "USA": -5.0, "Canada": -5.0, "Germany": 1.0,
    "Australia": 10.0, "Singapore": 8.0, "Malaysia": 8.0,
    "New Zealand": 12.0, "Nepal": 5.75, "Sri Lanka": 5.5,
    "South Africa": 2.0, "Kenya": 3.0, "Nigeria": 1.0,
    "Egypt": 2.0, "Pakistan": 5.0, "Bangladesh": 6.0,
}
_DEFAULT_TZ = 5.5  # IST fallback

# Keywords indicating an unanswered / missed call in note content
_MISS_KEYWORDS = [
    "not answering", "not available", "no answer", "didn't pick",
    "did not pick", "didn't answer", "did not answer", "switched off",
    "not reachable", "unreachable", "busy", "not responding",
    "couldn't reach", "could not reach", "call back later",
    "call later", "try again", "no response", "goes to voicemail",
    "voicemail", "phone off", "out of reach", "number busy",
]

_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _to_local(utc_dt: datetime, country: str):
    offset_h = _COUNTRY_TZ.get(country, _DEFAULT_TZ)
    from datetime import timedelta
    return utc_dt + timedelta(hours=offset_h)


def _is_connected(content: str) -> bool:
    """Return True if note content looks like a connected call."""
    text = (content or "").lower().strip()
    if not text or len(text) < 10:
        return False                       # blank / too short → logged as missed
    if any(kw in text for kw in _MISS_KEYWORDS):
        return False
    return True


@app.get("/api/analytics/call-timing",
         dependencies=[Depends(require_permission(P.VIEW_TEAM_ANALYTICS))])
def get_call_timing(country: Optional[str] = None):
    """
    Analyse call notes by IST hour and day-of-week.
    Mines the notes table (channel='call') for structured call outcomes,
    classifies each as connected / not-connected, and builds a heatmap.
    """
    from datetime import timezone as _tz
    from collections import defaultdict

    # IST = UTC + 5:30
    IST = _tz(timedelta(hours=5, minutes=30))

    # Keywords that indicate NOT connected
    _NOT_CONNECTED = [
        "not connected", "no answer", "switched off",
        "not reachable", "busy", "not answering",
    ]

    def _is_connected(content: str) -> bool:
        first = (content or "").split("\n")[0].lower()
        return not any(kw in first for kw in _NOT_CONNECTED)

    try:
        # ── Fetch call notes ──────────────────────────────────────────────
        q = (
            supabase_data.client.table("notes")
            .select("id,lead_id,content,channel,created_at")
            .eq("channel", "call")
            .order("created_at", desc=False)
            .limit(10000)
        )
        resp = q.execute()
        notes = resp.data or []

        # Also pick up activities with type 'status_change' or 'call' that
        # contain disposition info
        try:
            aq = (
                supabase_data.client.table("activities")
                .select("id,lead_id,activity_type,description,created_at")
                .eq("activity_type", "call")
                .order("created_at", desc=False)
                .limit(5000)
            )
            ar = aq.execute()
            for a in (ar.data or []):
                notes.append({
                    "lead_id":    a.get("lead_id"),
                    "content":    a.get("description", ""),
                    "channel":    "call",
                    "created_at": a.get("created_at"),
                })
        except Exception:
            pass

        # ── Optional country filter ───────────────────────────────────────
        if country and notes:
            try:
                lr = (
                    supabase_data.client.table("leads")
                    .select("id")
                    .ilike("country", country.strip())
                    .execute()
                )
                cids = {row["id"] for row in (lr.data or [])}
                notes = [n for n in notes if n.get("lead_id") in cids]
            except Exception:
                pass

        if not notes:
            return {
                "by_hour": [], "by_dow": [], "heatmap": {},
                "best_windows": [], "worst_windows": [],
                "overall": {
                    "total_calls": 0, "connected": 0,
                    "avg_connection_rate": 0, "best_hour": 10,
                },
                "data_quality": "insufficient",
                "country": country or "All",
            }

        # ── Build heatmap ─────────────────────────────────────────────────
        # heatmap[dow_js][hour] = {total, connected}
        # dow_js: Sun=0 … Sat=6  (matches JS getDay())
        heatmap: dict = defaultdict(lambda: defaultdict(lambda: {"total": 0, "connected": 0}))
        hour_agg: dict = defaultdict(lambda: {"total": 0, "connected": 0})

        for note in notes:
            ts = note.get("created_at")
            if not ts:
                continue
            try:
                safe = ts if (ts.endswith("Z") or "+" in ts) else ts + "Z"
                dt_utc = datetime.fromisoformat(safe.replace("Z", "+00:00"))
                dt_ist = dt_utc.astimezone(IST)
                hour   = dt_ist.hour
                # Python weekday(): Mon=0..Sun=6 → JS getDay(): Sun=0..Sat=6
                dow_js = (dt_ist.weekday() + 1) % 7
            except Exception:
                continue

            connected = 1 if _is_connected(note.get("content", "")) else 0
            heatmap[dow_js][hour]["total"]     += 1
            heatmap[dow_js][hour]["connected"] += connected
            hour_agg[hour]["total"]            += 1
            hour_agg[hour]["connected"]        += connected

        # ── Serialise heatmap ─────────────────────────────────────────────
        resp_heatmap: dict = {}
        windows: list = []
        for dow_js, hours in heatmap.items():
            resp_heatmap[str(dow_js)] = {}
            for hour, s in hours.items():
                rate = s["connected"] / s["total"] if s["total"] else 0
                resp_heatmap[str(dow_js)][str(hour)] = {
                    "rate":      round(rate, 3),
                    "calls":     s["total"],
                    "connected": s["connected"],
                }
                if s["total"] >= 2:   # only windows with ≥2 data points
                    windows.append({
                        "dow":   dow_js,
                        "hour":  hour,
                        "rate":  round(rate, 3),
                        "calls": s["total"],
                    })

        windows.sort(key=lambda w: (-w["rate"], -w["calls"]))
        best_windows  = windows[:5]
        worst_windows = sorted(windows, key=lambda w: (w["rate"], -w["calls"]))[:3]

        # ── Overall stats ────────────────────────────────────────────────
        total_calls = sum(s["total"]     for s in hour_agg.values())
        total_conn  = sum(s["connected"] for s in hour_agg.values())
        avg_rate    = total_conn / total_calls if total_calls else 0
        best_hour   = max(
            hour_agg.keys(),
            key=lambda h: hour_agg[h]["connected"] / hour_agg[h]["total"]
                          if hour_agg[h]["total"] > 0 else 0,
            default=10,
        )
        data_quality = "high" if total_calls >= 50 else "medium" if total_calls >= 15 else "low"

        return {
            "by_hour": [
                {
                    "hour":  h,
                    "rate":  round(s["connected"] / s["total"], 3) if s["total"] else 0,
                    "calls": s["total"],
                }
                for h, s in sorted(hour_agg.items())
            ],
            "heatmap":       resp_heatmap,
            "best_windows":  best_windows,
            "worst_windows": worst_windows,
            "overall": {
                "total_calls":         total_calls,
                "connected":           total_conn,
                "avg_connection_rate": round(avg_rate, 3),
                "best_hour":           best_hour,
            },
            "data_quality": data_quality,
            "country":      country or "All",
        }

    except Exception as e:
        logger.error(f"Call timing error: {e}", exc_info=True)
        return {"by_hour": [], "by_dow": [], "heatmap": {}, "best_windows": [], "overall": {}}


# ============================================================
# SLA CONFIG & COMPLIANCE
# ============================================================

@app.get("/api/admin/sla-config",
         dependencies=[Depends(require_permission(P.VIEW_TEAM_ANALYTICS))])
def get_sla_config():
    """Get SLA config from Supabase - SUPABASE ONLY"""
    
    try:
        response = supabase_data.client.table('sla_config').select('*').limit(1).execute()
        if response.data and len(response.data) > 0:
            cfg = response.data[0]
            return {
                "first_contact_hours": cfg.get('first_contact_hours', 24),
                "followup_response_hours": cfg.get('followup_response_hours', 48),
                "no_activity_days": cfg.get('no_activity_days', 7),
                "updated_at": cfg.get('updated_at'),
                "updated_by": cfg.get('updated_by'),
            }
        # Default config
        return {
            "first_contact_hours": 24,
            "followup_response_hours": 48,
            "no_activity_days": 7,
            "updated_at": None,
            "updated_by": None,
        }
    except Exception as e:
        logger.error(f"Error getting SLA config: {e}")
        return {
            "first_contact_hours": 24,
            "followup_response_hours": 48,
            "no_activity_days": 7,
            "updated_at": None,
            "updated_by": None,
        }


class SLAConfigUpdate(BaseModel):
    first_contact_hours:     Optional[float] = None
    followup_response_hours: Optional[float] = None
    no_activity_days:        Optional[int]   = None
    updated_by:              Optional[str]   = None


@app.put("/api/admin/sla-config",
         dependencies=[Depends(require_permission(P.MANAGE_SETTINGS))])
def update_sla_config(data: SLAConfigUpdate):
    """Update SLA config in Supabase - SUPABASE ONLY"""
    
    try:
        # Check if config exists
        response = supabase_data.client.table('sla_config').select('id').limit(1).execute()
        
        update_data = {
            'first_contact_hours': data.first_contact_hours,
            'followup_response_hours': data.followup_response_hours,
            'no_activity_days': data.no_activity_days,
            'updated_by': 'System',
            'updated_at': datetime.utcnow().isoformat()
        }
        
        if response.data and len(response.data) > 0:
            # Update existing
            config_id = response.data[0]['id']
            supabase_data.client.table('sla_config').update(update_data).eq('id', config_id).execute()
        else:
            # Create new
            supabase_data.client.table('sla_config').insert(update_data).execute()
        
        return {"success": True, "message": "SLA config updated"}
    except Exception as e:
        logger.error(f"Error updating SLA config: {e}")
        raise HTTPException(status_code=500, detail="Failed to update SLA config")


# ============================================================
# COHORT ANALYSIS
# ============================================================

@app.get("/api/admin/cohort-analysis",
         dependencies=[Depends(require_permission(P.VIEW_TEAM_ANALYTICS)), Depends(require_page("/funnel"))])
def get_cohort_analysis(current_user: dict = Depends(current_active_user)):
    """Cohort analysis grouped by signup month, with conversion-rate benchmarks - SUPABASE ONLY.

    Hierarchy-scoped: a Manager / Team Leader only sees their own reporting
    subtree's leads. Cached 1 minute per visibility scope."""

    _scope = rbac.lead_scope_names(current_user)   # None => unrestricted
    _ck = f"cohort_analysis:{rbac.scope_cache_suffix(current_user)}"
    if _ck in STATS_CACHE:
        return STATS_CACHE[_ck]

    empty_response = {"cohorts": [], "benchmarks": {}, "underperforming": []}
    TERMINAL = {"Enrolled", "Not Interested", "Junk", "Dropped", "TMT No Response", "Test Lead"}

    def conv_days(lead):
        # Prefer the explicit enrollment date; fall back to updated_at only
        # for legacy leads enrolled before enrolled_at existed.
        enroll_date = lead.get('enrolled_at') or lead.get('updated_at')
        if not lead.get('created_at') or not enroll_date:
            return None
        try:
            created = datetime.fromisoformat(lead['created_at'].replace('Z', '+00:00'))
            enrolled_dt = datetime.fromisoformat(enroll_date.replace('Z', '+00:00'))
            if enrolled_dt > created:
                return (enrolled_dt - created).days
        except Exception:
            pass
        return None

    try:
        all_leads = _fetch_all_leads('assigned_to,created_at,status,updated_at,enrolled_at',
                                     assigned_to_in=_scope)

        # Group by cohort month
        cohorts = defaultdict(list)
        for lead in all_leads:
            if lead.get('created_at'):
                try:
                    dt = datetime.fromisoformat(lead['created_at'].replace('Z', '+00:00'))
                    cohorts[dt.strftime("%Y-%m")].append(lead)
                except Exception:
                    pass

        if not cohorts:
            return empty_response

        now = datetime.utcnow()
        rows = []
        for key in sorted(cohorts.keys()):
            leads = cohorts[key]
            size = len(leads)
            cohort_start = datetime.strptime(key, "%Y-%m")
            age_days = (now - cohort_start).days  # how old is this cohort in days

            enrolled = [l for l in leads if l.get('status') == 'Enrolled']
            active   = [l for l in leads if l.get('status') not in TERMINAL]
            dead     = [l for l in leads if l.get('status') in ('Not Interested', 'Junk')]

            # conversions within N days (only count enrolled leads with valid day delta)
            def within(n):
                return sum(
                    1 for l in enrolled
                    if (d := conv_days(l)) is not None and d <= n
                )

            c30  = within(30)
            c60  = within(60)
            c90  = within(90)
            ctot = len(enrolled)

            rate = lambda c: round(c / size * 100, 1) if size else 0.0

            # Compute median days for enrolled leads in this cohort
            enrolled_days = [d for l in enrolled if (d := conv_days(l)) is not None]
            med_days = round(statistics.median(enrolled_days), 0) if enrolled_days else None

            rows.append({
                "cohort":      key,
                "label":       cohort_start.strftime("%b %Y"),
                "size":        size,
                "conv_30":     c30,
                "conv_60":     c60,
                "conv_90":     c90,
                "conv_total":  ctot,
                "rate_30":     rate(c30),
                "rate_60":     rate(c60),
                "rate_90":     rate(c90),
                "rate_total":  rate(ctot),
                "active":      len(active),
                "dead":        len(dead),
                "age_days":    age_days,
                "mature_30":   age_days >= 30,
                "mature_60":   age_days >= 60,
                "mature_90":   age_days >= 90,
                "median_days": med_days,
            })

        # ── benchmarks from mature cohorts only ───────────────
        def bench(field, min_age):
            vals = [r[field] for r in rows if r["age_days"] >= min_age and r["size"] >= 3]
            if not vals:
                return None
            return round(sum(vals) / len(vals), 1)

        benchmarks = {
            "avg_rate_30":    bench("rate_30",  30),
            "avg_rate_60":    bench("rate_60",  60),
            "avg_rate_90":    bench("rate_90",  90),
            "avg_rate_total": bench("rate_total", 0),
        }

        # ── underperforming cohorts ────────────────────────────
        avg90 = benchmarks["avg_rate_90"]
        threshold = 15  # percentage points below average
        underperforming = [
            r["cohort"] for r in rows
            if r["mature_90"] and avg90 is not None and (avg90 - r["rate_90"]) >= threshold
        ]

        _result = {
            "cohorts":        rows,
            "benchmarks":     benchmarks,
            "underperforming": underperforming,
        }
        STATS_CACHE[_ck] = _result
        return _result
    except Exception as e:
        logger.error(f"Cohort analysis error: {e}")
        return empty_response


# ============================================================
# TIME-TO-CONVERSION FUNNEL
# ============================================================

@app.get("/api/admin/conversion-time",
         dependencies=[Depends(require_permission(P.VIEW_TEAM_ANALYTICS)), Depends(require_page("/funnel"))])
def get_conversion_time(created_from: Optional[str] = None, created_to: Optional[str] = None,
                              current_user: dict = Depends(current_active_user)):
    """Compute days from creation to enrollment, with histogram + breakdowns - SUPABASE ONLY.

    Hierarchy-scoped: a Manager / Team Leader only sees their own reporting
    subtree's leads. Cached 1 minute per visibility scope."""

    _scope = rbac.lead_scope_names(current_user)   # None => unrestricted
    _ck = f"conversion_time:{rbac.scope_cache_suffix(current_user)}:{created_from}:{created_to}"
    if _ck in STATS_CACHE:
        return STATS_CACHE[_ck]

    empty_response = {"overall": {"count": 0}, "distribution": [], "by_counselor": [], "by_course": [], "by_country": []}

    def days_to_convert(lead):
        # Prefer the explicit enrollment date; fall back to updated_at only
        # for legacy leads enrolled before enrolled_at existed.
        enroll_date = lead.get('enrolled_at') or lead.get('updated_at')
        if not lead.get('created_at') or not enroll_date:
            return None
        try:
            created = datetime.fromisoformat(lead['created_at'].replace('Z', '+00:00'))
            enrolled_dt = datetime.fromisoformat(enroll_date.replace('Z', '+00:00'))
            if enrolled_dt > created:
                return (enrolled_dt - created).days
        except Exception:
            pass
        return None

    def agg(day_list):
        if not day_list:
            return {"avg_days": None, "median_days": None, "min_days": None, "max_days": None, "count": 0}
        s = sorted(day_list)
        n = len(s)
        return {
            "avg_days": round(sum(s) / n, 1),
            "median_days": round(statistics.median(s), 1),
            "p25_days": round(s[int(n * 0.25)], 1),
            "p75_days": round(s[int(n * 0.75)], 1),
            "min_days": s[0],
            "max_days": s[-1],
            "count": n,
        }

    try:
        enrolled = _fetch_all_leads('created_at,updated_at,enrolled_at,assigned_to,course_interested,country',
                                     {'status': 'Enrolled'}, date_from=created_from, date_to=created_to,
                                     assigned_to_in=_scope)

        all_days = [d for lead in enrolled if (d := days_to_convert(lead)) is not None]
        if not all_days:
            return empty_response

        # Histogram buckets
        buckets = [
            ("0–7 days",   0,  7),
            ("8–14 days",  8,  14),
            ("15–30 days", 15, 30),
            ("31–60 days", 31, 60),
            ("61–90 days", 61, 90),
            ("90+ days",   91, 9999),
        ]
        distribution = [
            {"bucket": label, "count": sum(1 for d in all_days if lo <= d <= hi), "lo": lo, "hi": hi}
            for label, lo, hi in buckets
        ]

        # Group helpers (leads here are plain dicts from Supabase)
        def group_by(key_fn):
            groups = {}
            for lead in enrolled:
                d = days_to_convert(lead)
                if d is None:
                    continue
                k = key_fn(lead) or "Unknown"
                groups.setdefault(k, []).append(d)
            return [
                {"name": k, **agg(v)}
                for k, v in sorted(groups.items(), key=lambda x: (agg(x[1])["avg_days"] or 9999))
            ]

        _result = {
            "overall": agg(all_days),
            "distribution": distribution,
            "by_counselor": group_by(lambda l: l.get('assigned_to')),
            "by_course": group_by(lambda l: l.get('course_interested')),
            "by_country": group_by(lambda l: l.get('country')),
        }
        STATS_CACHE[_ck] = _result
        return _result
    except Exception as e:
        logger.error(f"Conversion time error: {e}")
        return empty_response


# ============================================================
# SOURCE ATTRIBUTION ANALYTICS
# ============================================================

@app.get("/api/admin/source-analytics",
         dependencies=[Depends(require_permission(P.VIEW_TEAM_ANALYTICS)), Depends(require_page("/analytics", "/meta-leads", "/website-leads"))])
def get_source_analytics(created_from: Optional[str] = None, created_to: Optional[str] = None,
                         current_user: dict = Depends(current_active_user)):
    """Per-source and per-campaign attribution metrics - SUPABASE ONLY"""

    def _aggregate(leads, group_key):
        buckets: dict = {}
        for lead in leads:
            key = (lead.get(group_key) or "Unknown").strip() or "Unknown"
            if key not in buckets:
                buckets[key] = {"label": key, "total": 0, "enrolled": 0, "hot": 0,
                                "revenue": 0.0, "potential": 0.0, "ai_score_sum": 0.0, "scored": 0}
            b = buckets[key]
            b["total"] += 1
            if lead.get("status") == "Enrolled":
                b["enrolled"] += 1
                b["revenue"] += lead.get("actual_revenue") or 0
            if lead.get("ai_segment") == "Hot" or lead.get("status") == "Enrolled":
                b["hot"] += 1
            b["potential"] += lead.get("expected_revenue", 0) or 0
            if lead.get("ai_score") is not None:
                b["ai_score_sum"] += lead["ai_score"]
                b["scored"] += 1
        result = []
        for b in sorted(buckets.values(), key=lambda x: -x["enrolled"]):
            conv = round((b["enrolled"] / b["total"]) * 100, 1) if b["total"] > 0 else 0.0
            avg_rev = round(b["revenue"] / b["enrolled"], 0) if b["enrolled"] > 0 else 0.0
            avg_score = round(b["ai_score_sum"] / b["scored"], 1) if b["scored"] > 0 else 0.0
            result.append({
                "label": b["label"],
                "total_leads": b["total"],
                "enrolled": b["enrolled"],
                "hot_leads": b["hot"],
                "conversion_rate": conv,
                "total_revenue": round(b["revenue"], 0),
                "avg_revenue": avg_rev,
                "total_potential": round(b["potential"], 0),
                "roi_score": round(conv * (avg_rev / 10000), 1) if avg_rev > 0 else 0.0,
                "avg_ai_score": avg_score,
            })
        return result

    try:
        all_leads = _fetch_all_leads(
            "source,status,ai_segment,expected_revenue,actual_revenue,ai_score,utm_source,utm_medium,utm_campaign",
            date_from=created_from, date_to=created_to, assigned_to_in=rbac.lead_scope_names(current_user)
        )

        sources_raw = _aggregate(all_leads, "source")
        # Rename "label" → "source" for backwards compatibility
        sources = [{**r, "source": r["label"]} for r in sources_raw]

        campaigns_raw = _aggregate(all_leads, "utm_campaign")
        utm_sources_raw = _aggregate(all_leads, "utm_source")

        total_leads    = sum(b["total_leads"] for b in sources)
        total_enrolled = sum(b["enrolled"]    for b in sources)
        total_revenue  = sum(b["total_revenue"] for b in sources)

        return {
            "sources": sources,
            "campaigns": campaigns_raw,
            "utm_sources": utm_sources_raw,
            "summary": {
                "total_leads": total_leads,
                "total_enrolled": total_enrolled,
                "overall_conversion_rate": round((total_enrolled / total_leads) * 100, 1) if total_leads > 0 else 0.0,
                "total_revenue": round(total_revenue, 0),
            },
        }
    except Exception as e:
        logger.error(f"Source analytics error: {e}")
        return {"sources": [], "campaigns": [], "utm_sources": [], "summary": {}}


# ─────────────────────────────────────────────────────────────────────────────
# SCORE DECAY ENGINE
# ─────────────────────────────────────────────────────────────────────────────

# Statuses that are already terminal — never downgrade these
_DECAY_TERMINAL = {"Enrolled", "Not Interested", "Junk", "Dropped", "TMT No Response", "Test Lead",
                   "enrolled", "not_interested", "junk",
                   LeadStatus.ENROLLED, LeadStatus.NOT_INTERESTED, LeadStatus.JUNK,
                   LeadStatus.DROPPED, LeadStatus.TMT_NO_RESPONSE, LeadStatus.TEST_LEAD}

# Map LeadStatus enum → display string for the log
def _status_str(s) -> str:
    return s.value if hasattr(s, "value") else str(s)


def _get_decay_config(db: Session) -> DBDecayConfig:
    cfg = db.query(DBDecayConfig).filter(DBDecayConfig.id == 1).first()
    if not cfg:
        cfg = DBDecayConfig(id=1)
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def run_decay_cycle(db: Session) -> dict:
    """
    Core decay engine.  Runs through all active Hot and Warm leads and:
      1. Hot  → Warm       if hours_since_contact >= hot_to_warm_hours
      2. Warm → Follow Up  if hours_since_contact >= warm_to_stale_hours
      3. Decays ai_score by score_decay_per_day × days_since_contact
         (only when apply_score_decay=True, clamped to 0)

    Returns a summary dict with counts for the API response.
    """
    cfg = _get_decay_config(db)
    if not cfg.enabled:
        return {"enabled": False, "processed": 0, "downgraded": 0, "score_decayed": 0}

    now = datetime.utcnow()
    summary = {"enabled": True, "processed": 0, "downgraded": 0, "score_decayed": 0,
               "events": [], "run_at": now.isoformat()}

    # Pull all non-terminal leads that have a last_contact_date
    candidates = (
        db.query(DBLead)
        .filter(
            DBLead.status.notin_([
                LeadStatus.ENROLLED, LeadStatus.NOT_INTERESTED, LeadStatus.JUNK
            ]),
            DBLead.last_contact_date.isnot(None),
        )
        .all()
    )

    # Also catch Fresh / Follow-Up leads that were never contacted → use created_at
    fresh_never_contacted = (
        db.query(DBLead)
        .filter(
            DBLead.status.in_([LeadStatus.FRESH, LeadStatus.FOLLOW_UP]),
            DBLead.last_contact_date.is_(None),
        )
        .all()
    )
    # For never-contacted leads, treat created_at as the "last contact" reference
    all_candidates = [(l, l.last_contact_date) for l in candidates] + \
                     [(l, l.created_at) for l in fresh_never_contacted]

    for lead, ref_dt in all_candidates:
        if ref_dt is None:
            continue

        hours_silent = (now - ref_dt).total_seconds() / 3600
        days_silent  = hours_silent / 24
        old_status   = _status_str(lead.status)
        old_score    = lead.ai_score or 0.0
        changed      = False
        reason       = None

        # ── Status downgrade ────────────────────────────────────────────────
        if old_status in ("Hot", "hot") and hours_silent >= cfg.hot_to_warm_hours:
            lead.status = LeadStatus.WARM
            reason = "hot_to_warm"
            changed = True

        elif old_status in ("Warm", "warm") and hours_silent >= cfg.warm_to_stale_hours:
            lead.status = LeadStatus.FOLLOW_UP
            reason = "warm_to_stale"
            changed = True

        # ── Score decay ─────────────────────────────────────────────────────
        score_changed = False
        new_score = old_score
        if cfg.apply_score_decay and days_silent >= 1:
            # Clamp decay rate to safe range [0.0, 100.0] points/day
            safe_decay_per_day = max(0.0, min(float(cfg.score_decay_per_day or 3.0), 100.0))
            decay_amount = safe_decay_per_day * min(days_silent, 30)
            new_score = max(0.0, min(100.0, old_score - decay_amount))
            if abs(new_score - old_score) >= 0.5:
                lead.ai_score = round(new_score, 1)
                score_changed = True
                if not reason:
                    reason = "score_only"

        if not changed and not score_changed:
            continue

        summary["processed"] += 1
        if changed:
            summary["downgraded"] += 1
        if score_changed:
            summary["score_decayed"] += 1

        new_status_str = _status_str(lead.status)

        # ── Append DBNote ────────────────────────────────────────────────────
        if changed:
            note_content = (
                f"[AUTO-DECAY] Status changed {old_status} → {new_status_str}. "
                f"No contact for {hours_silent:.0f}h "
                f"(threshold: {cfg.hot_to_warm_hours if reason == 'hot_to_warm' else cfg.warm_to_stale_hours:.0f}h)."
            )
            db.add(DBNote(
                lead_id    = lead.id,
                content    = note_content,
                channel    = "system",
                created_by = "Decay Engine",
            ))
            db.add(DBActivity(
                lead_id       = lead.id,
                activity_type = "status_change",
                description   = note_content,
                created_by    = "Decay Engine",
            ))

        # ── Log entry ────────────────────────────────────────────────────────
        log = DBDecayLog(
            lead_id             = lead.lead_id,
            lead_name           = lead.full_name,
            assigned_to         = lead.assigned_to,
            old_status          = old_status,
            new_status          = new_status_str if changed else None,
            old_score           = old_score,
            new_score           = round(new_score, 1) if score_changed else None,
            hours_since_contact = round(hours_silent, 1),
            reason              = reason or "none",
        )
        db.add(log)
        summary["events"].append({
            "lead_id":   lead.lead_id,
            "lead_name": lead.full_name,
            "reason":    reason,
            "old_status": old_status,
            "new_status": new_status_str if changed else None,
            "old_score":  round(old_score, 1),
            "new_score":  round(new_score, 1) if score_changed else None,
            "hours_since_contact": round(hours_silent, 1),
        })

    db.commit()
    invalidate_cache(STATS_CACHE)
    invalidate_cache(LEAD_CACHE)
    logger.info(
        f"[DecayEngine] cycle done — processed={summary['processed']} "
        f"downgraded={summary['downgraded']} score_decayed={summary['score_decayed']}"
    )
    return summary


# ── Background asyncio scheduler ─────────────────────────────────────────────
# asyncio imported at top of file as _asyncio

_decay_task: "_asyncio.Task | None" = None


async def _decay_scheduler_loop():
    """Runs the decay cycle every `check_interval_hours` in the background.

    DEAD CODE: never scheduled (see the commented-out create_task in lifespan)
    and still references the removed SQLAlchemy ``SessionLocal``. Kept for the
    decay-config REST endpoints' shape until the feature is re-done on Supabase.
    """
    while True:
        db = SessionLocal()  # noqa: F821 - dead code, see docstring
        try:
            cfg = _get_decay_config(db)
            interval_seconds = max(cfg.check_interval_hours * 3600, 300)  # min 5 min
        except Exception:
            interval_seconds = 3600
        finally:
            db.close()

        await _asyncio.sleep(interval_seconds)

        db = SessionLocal()  # noqa: F821 - dead code, see docstring
        try:
            run_decay_cycle(db)
        except Exception as e:
            logger.error(f"[DecayEngine] background cycle failed: {e}")
        finally:
            db.close()


# ── REST endpoints ─────────────────────────────────────────────────────────────

@app.get("/api/admin/decay-config",
         dependencies=[Depends(require_permission(P.VIEW_TEAM_ANALYTICS))])
def get_decay_config(
    current_user: dict = Depends(get_current_user),
):
    # Return default decay config (requires Supabase table migration)
    return {
        "enabled":              True,
        "hot_to_warm_hours":    72,
        "warm_to_stale_hours":  168,
        "score_decay_per_day":  0.5,
        "apply_score_decay":    True,
        "check_interval_hours": 6,
        "updated_at":           None,
        "updated_by":           "System",
    }


@app.put("/api/admin/decay-config",
         dependencies=[Depends(require_permission(P.MANAGE_SETTINGS))])
def update_decay_config(
    payload: dict,
    current_user: dict = Depends(get_current_user)
):
    """Update decay config - SUPABASE ONLY (Simplified)"""
    
    # Simplified - store in supabase config table
    return {"message": "Decay config updated (simplified)"}


@app.post("/api/admin/run-decay",
          dependencies=[Depends(require_permission(P.MANAGE_SETTINGS))])
def manual_run_decay(
    current_user: dict = Depends(get_current_user)
):
    """Manually trigger one decay cycle (admin only) - SUPABASE ONLY (Stub)"""
    return {"message": "Decay cycle executed", "affected_leads": 0}


@app.get("/api/admin/decay-log",
         dependencies=[Depends(require_permission(P.VIEW_TEAM_ANALYTICS))])
def get_decay_log(
    limit: int = 100,
    offset: int = 0,
    current_user: dict = Depends(get_current_user)
):
    """Return recent decay events, newest first - SUPABASE ONLY"""
    
    # Simplified - return empty for now
    return {"logs": [], "count": 0}


@app.get("/api/admin/decay-preview",
         dependencies=[Depends(require_permission(P.VIEW_TEAM_ANALYTICS))])
def get_decay_preview(
    current_user: dict = Depends(get_current_user)
):
    """
    Dry-run: return leads that WOULD be affected on the next decay cycle - SUPABASE ONLY (Stub)
    """
    return {"preview": [], "count": 0}


# ─────────────────────────────────────────────────────────────────────────────
# WHATSAPP TEMPLATE LIBRARY
# ─────────────────────────────────────────────────────────────────────────────

_BUILTIN_TEMPLATES = [
    {
        "name": "Welcome — New Enquiry",
        "category": "welcome",
        "emoji": "👋",
        "description": "First touchpoint after a lead enquires",
        "body": (
            "Hello {{lead_name}}! 👋\n\n"
            "Thank you for your interest in *{{course}}* at our institution.\n\n"
            "I'm {{counselor}}, your personal admissions counselor. I'd love to walk you through everything — "
            "curriculum, fees, intake dates, and career outcomes.\n\n"
            "When would be a good time for a quick 15-minute call? 📞\n\n"
            "Looking forward to speaking with you!"
        ),
        "variables": ["lead_name", "course", "counselor"],
        "is_builtin": True,
    },
    {
        "name": "Follow-up — Warm Check-in",
        "category": "follow_up",
        "emoji": "🔔",
        "description": "Gentle nudge after 2–3 days of no response",
        "body": (
            "Hi {{lead_name}}, hope you're doing well! 😊\n\n"
            "Just following up on your enquiry about *{{course}}*.\n\n"
            "I know things get busy — no pressure at all. But I wanted to make sure you have all "
            "the information you need to make the best decision for your career.\n\n"
            "Is there anything specific you'd like me to clarify? Happy to answer any questions 🙌"
        ),
        "variables": ["lead_name", "course"],
        "is_builtin": True,
    },
    {
        "name": "Follow-up — Last Attempt",
        "category": "follow_up",
        "emoji": "⚡",
        "description": "Final outreach before archiving the lead",
        "body": (
            "Hi {{lead_name}}! ⚡\n\n"
            "I've tried reaching you a couple of times about *{{course}}* — "
            "I completely understand if the timing isn't right.\n\n"
            "🗓️ Our next intake closes on *{{deadline}}*. If you'd like to secure your spot, "
            "now would be the ideal time to connect.\n\n"
            "Reply to this message or call me directly. Happy to help! 🙏"
        ),
        "variables": ["lead_name", "course", "deadline"],
        "is_builtin": True,
    },
    {
        "name": "Fee Reminder — Payment Due",
        "category": "fee_reminder",
        "emoji": "💰",
        "description": "Sent when a fee payment is pending",
        "body": (
            "Dear {{lead_name}},\n\n"
            "This is a friendly reminder that your admission fee of *₹{{fee_amount}}* "
            "for *{{course}}* is due.\n\n"
            "📅 Due date: *{{due_date}}*\n"
            "💳 Payment link: {{payment_link}}\n\n"
            "Early payment secures your seat and avoids any last-minute complications.\n\n"
            "For any queries, feel free to reply here or contact {{counselor}}. 😊"
        ),
        "variables": ["lead_name", "course", "fee_amount", "due_date", "payment_link", "counselor"],
        "is_builtin": True,
    },
    {
        "name": "Fee Reminder — Gentle Nudge",
        "category": "fee_reminder",
        "emoji": "🔔",
        "description": "Softer payment reminder a few days before due date",
        "body": (
            "Hi {{lead_name}} 👋\n\n"
            "Just a quick heads-up — your fee instalment for *{{course}}* is due in *{{days_left}} days*.\n\n"
            "Amount: *₹{{fee_amount}}*\n\n"
            "If you've already made the payment, please ignore this message. "
            "Otherwise, reply here and I'll send you the payment details right away! 😊"
        ),
        "variables": ["lead_name", "course", "fee_amount", "days_left"],
        "is_builtin": True,
    },
    {
        "name": "Enrollment Confirmation",
        "category": "enrollment",
        "emoji": "🎉",
        "description": "Sent immediately after a lead enrolls",
        "body": (
            "🎉 Congratulations, {{lead_name}}!\n\n"
            "You are now officially enrolled in *{{course}}*!\n\n"
            "📋 *Enrollment Details*\n"
            "• Batch Start: {{batch_start}}\n"
            "• Venue / Mode: {{venue}}\n"
            "• Your Student ID: {{student_id}}\n\n"
            "Please carry a valid ID on your first day. Our orientation will cover everything you need to know.\n\n"
            "Welcome to the family! 🙌 Feel free to reach out to {{counselor}} for any queries."
        ),
        "variables": ["lead_name", "course", "batch_start", "venue", "student_id", "counselor"],
        "is_builtin": True,
    },
    {
        "name": "Enrollment Confirmation — Simple",
        "category": "enrollment",
        "emoji": "✅",
        "description": "Concise enrollment acknowledgement",
        "body": (
            "Hi {{lead_name}},\n\n"
            "✅ Your enrollment in *{{course}}* has been confirmed!\n\n"
            "Batch begins: *{{batch_start}}*\n\n"
            "We'll share the detailed schedule shortly. "
            "For any questions, please contact {{counselor}}.\n\n"
            "See you soon! 😊"
        ),
        "variables": ["lead_name", "course", "batch_start", "counselor"],
        "is_builtin": True,
    },
    {
        "name": "Scholarship / Offer Alert",
        "category": "custom",
        "emoji": "🏅",
        "description": "Announce a limited-time offer or scholarship",
        "body": (
            "Hi {{lead_name}}! 🏅\n\n"
            "Great news — we have a *limited scholarship* available for *{{course}}*!\n\n"
            "💸 Scholarship covers up to *{{discount}}* off the course fee.\n"
            "⏳ Valid until: *{{expiry_date}}*\n\n"
            "This is a rare opportunity and seats are limited. "
            "Reply *YES* to reserve your scholarship slot, and I'll take it from there!\n\n"
            "— {{counselor}}"
        ),
        "variables": ["lead_name", "course", "discount", "expiry_date", "counselor"],
        "is_builtin": True,
    },
]


def _seed_wa_templates():
    """Insert built-in templates once if the table is empty - SUPABASE ONLY"""
    
    # Check if templates exist
    try:
        response = supabase_data.client.table('wa_templates').select('id').limit(1).execute()
        if response.data and len(response.data) > 0:
            return
    except:
        return
    
    # Insert built-in templates
    import json
    for t in _BUILTIN_TEMPLATES:
        template_data = {
            'name': t["name"],
            'category': t["category"],
            'emoji': t.get("emoji", "💬"),
            'description': t.get("description", ""),
            'body': t["body"],
            'variables': json.dumps(t.get("variables", [])),
            'is_builtin': t.get("is_builtin", False),
            'created_by': "System",
            'is_active': True
        }
        try:
            supabase_data.client.table('wa_templates').insert(template_data).execute()
        except:
            pass  # Template may already exist




# Seed on startup
try:
    _seed_wa_templates()
except Exception as _seed_err:
    logger.warning(f"Template seed skipped: {_seed_err}")


def _render_template(body: str, variables: dict) -> str:
    """Replace {{key}} tokens in body with values from variables dict."""
    result = body
    for key, val in variables.items():
        result = result.replace(f"{{{{{key}}}}}", str(val) if val is not None else "")
    return result


@app.get("/api/wa-templates",
         dependencies=[Depends(require_permission(P.SEND_WHATSAPP, P.VIEW_ALL_WHATSAPP))])
def list_wa_templates(
    category: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    """Return all active templates, optionally filtered by category."""
    
    try:
        import json
        query = supabase_data.client.table('wa_templates').select('*').eq('is_active', True)
        if category:
            query = query.eq('category', category)
        response = query.order('category').order('id').execute()
        rows = response.data if response.data else []
        
        return [
            {
                "id":          t.get('id'),
                "name":        t.get('name'),
                "category":    t.get('category'),
                "emoji":       t.get('emoji') or "💬",
                "description": t.get('description') or "",
                "body":        t.get('body'),
                "variables":   json.loads(t.get('variables')) if t.get('variables') else [],
                "is_builtin":  t.get('is_builtin'),
                "created_at":  t.get('created_at'),
                "created_by":  t.get('created_by'),
            }
            for t in rows
        ]
    except Exception as e:
        logger.error(f"Error fetching WhatsApp templates: {e}")
        return []


@app.post("/api/wa-templates",
          dependencies=[Depends(require_manager_up)])
def create_wa_template(
    payload: dict,
    current_user: dict = Depends(get_current_user)
):
    """Create WhatsApp template - SUPABASE ONLY"""
    
    import json
    body_text = payload.get("body", "")
    # Auto-detect variables from {{...}} tokens
    detected = re.findall(r"\{\{(\w+)\}\}", body_text)
    variables = payload.get("variables") or detected
    
    template_data = {
        "name": payload.get("name", "Untitled"),
        "category": payload.get("category", "custom"),
        "emoji": payload.get("emoji", "💬"),
        "description": payload.get("description", ""),
        "body": body_text,
        "variables": json.dumps(list(dict.fromkeys(variables))),  # deduplicate, preserve order
        "is_builtin": False,
        "created_by": current_user.get("full_name", "Unknown"),
        "is_active": True
    }
    
    # Insert into Supabase
    response = supabase_data.client.table('wa_templates').insert(template_data).execute()
    if not response.data:
        raise HTTPException(status_code=500, detail="Failed to create template")
    
    created = response.data[0]
    return {"id": created["id"], "message": "Template created", "name": created["name"]}


@app.put("/api/wa-templates/{template_id}",
         dependencies=[Depends(require_manager_up)])
def update_wa_template(
    template_id: int,
    payload: dict,
    current_user: dict = Depends(get_current_user)
):
    """Update WhatsApp template - SUPABASE ONLY"""
    
    import json
    # Get existing template
    response = supabase_data.client.table('wa_templates').select('*').eq('id', template_id).execute()
    if not response.data or len(response.data) == 0:
        raise HTTPException(status_code=404, detail="Template not found")
    
    update_data = {}
    if "name"        in payload: update_data["name"]        = payload["name"]
    if "emoji"       in payload: update_data["emoji"]       = payload["emoji"]
    if "description" in payload: update_data["description"] = payload["description"]
    if "category"    in payload: update_data["category"]    = payload["category"]
    if "is_active"   in payload: update_data["is_active"]   = payload["is_active"]
    if "body"        in payload:
        update_data["body"] = payload["body"]
        detected = re.findall(r"\{\{(\w+)\}\}", payload["body"])
        update_data["variables"] = json.dumps(list(dict.fromkeys(detected)))

    if update_data:
        supabase_data.client.table('wa_templates').update(update_data).eq('id', template_id).execute()
    
    return {"message": "Template updated"}


@app.delete("/api/wa-templates/{template_id}",
            dependencies=[Depends(require_manager_up)])
def delete_wa_template(
    template_id: int,
    current_user: dict = Depends(get_current_user)
):
    """Delete WhatsApp template - SUPABASE ONLY"""
    
    # Get template
    response = supabase_data.client.table('wa_templates').select('*').eq('id', template_id).execute()
    if not response.data or len(response.data) == 0:
        raise HTTPException(status_code=404, detail="Template not found")
    
    template = response.data[0]
    if template.get('is_builtin'):
        raise HTTPException(status_code=400, detail="Built-in templates cannot be deleted")
    
    supabase_data.client.table('wa_templates').delete().eq('id', template_id).execute()
    return {"message": "Template deleted"}


@app.post("/api/leads/{lead_id}/send-wa-template")
async def send_wa_template(
    lead_id: str,
    payload: dict,
    current_user: dict = Depends(require_permission(P.SEND_WHATSAPP))
):
    """
    Render a template with variable overrides and send it via WhatsApp - SUPABASE ONLY
    payload = { template_id: int, variable_overrides: { key: value, ... } }
    """

    import json

    lead = supabase_data.get_lead_by_id(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    assert_can_view_lead(current_user, lead)

    phone = lead.whatsapp or lead.phone
    if not phone:
        raise HTTPException(status_code=400, detail="Lead has no WhatsApp/phone number")

    template_id = payload.get("template_id")
    if not template_id:
        raise HTTPException(status_code=400, detail="template_id required")

    # Get template from Supabase
    template_response = supabase_data.client.table('wa_templates').select('*').eq('id', template_id).execute()
    if not template_response.data or len(template_response.data) == 0:
        raise HTTPException(status_code=404, detail="Template not found")
    
    t = template_response.data[0]

    # Build variable context — lead defaults first, then user overrides
    follow_up_str = (
        lead.get('follow_up_date', 'TBD') if lead.get('follow_up_date') else "TBD"
    )
    defaults = {
        "lead_name":    lead.get('full_name') or "there",
        "first_name":   (lead.get('full_name') or "there").split()[0],
        "course":       lead.get('course_interested') or "the course",
        "counselor":    lead.get('assigned_to') or current_user.get("full_name", "Your Counselor"),
        "phone":        lead.get('phone') or "",
        "country":      lead.get('country') or "",
        "expected_fee": f"{int(lead.get('expected_revenue', 0)):,}" if lead.get('expected_revenue') else "0",
        "fee_amount":   f"{int(lead.get('expected_revenue', 0)):,}" if lead.get('expected_revenue') else "0",
        "follow_up_date": follow_up_str,
        "enrollment_date": datetime.utcnow().strftime("%d/%m/%Y"),
    }
    overrides = payload.get("variable_overrides", {}) or {}
    variables = {**defaults, **overrides}

    rendered = _render_template(t['body'], variables)

    # Try to send via comm_service; fall through to note-only if unavailable
    send_success = False
    try:
        from communication_service import comm_service
        result = await comm_service.send(
            channel="whatsapp",
            to=phone,
            message=rendered,
        )
        send_success = result.get("success", False)
    except Exception as e:
        logger.warning(f"comm_service unavailable — logging only: {e}")
        send_success = True   # treat as success for note purposes

    # Log the sent message as a note in Supabase
    try:
        supabase_data.create_note(
            lead_id=lead.get('id'),
            content=f"[WhatsApp Template: {t['name']}]\n\n{rendered}",
            channel="whatsapp",
            created_by=current_user.get("full_name", "System")
        )
    except Exception as e:
        logger.error(f"Failed to create note: {e}")

    # Activity log in Supabase
    try:
        supabase_data.create_activity(
            lead_id=lead.get('id'),
            activity_type="whatsapp",
            description=f"WhatsApp template '{t['name']}' sent",
            created_by=current_user.get("full_name", "System")
        )
    except Exception as e:
        logger.error(f"Failed to create activity: {e}")

    return {
        "success": send_success,
        "template_name": t['name'],
        "rendered_message": rendered,
        "sent_to": phone,
    }


# ─────────────────────────────────────────────────────────────────────────────
# DUPLICATE LEAD DETECTION
# ─────────────────────────────────────────────────────────────────────────────

def _normalise_phone(raw: str) -> str:
    """Strip everything except digits and a leading +."""
    if not raw:
        return ""
    digits = re.sub(r"[^\d]", "", raw)
    return digits[-10:] if len(digits) >= 10 else digits


def _name_overlap(a: str, b: str) -> float:
    """Simple token-overlap similarity 0‥1."""
    if not a or not b:
        return 0.0
    sa = set(a.lower().split())
    sb = set(b.lower().split())
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / max(len(sa), len(sb))


def _strip_phone(phone: str) -> str:
    """Return digits-only, stripped of country code prefix for loose matching.
    Keeps last 9 digits so +91-98765-43210 == 9876543210 == 919876543210."""
    if not phone:
        return ""
    digits = re.sub(r'[^0-9]', '', str(phone))
    return digits[-9:] if len(digits) >= 9 else digits


@app.post("/api/leads/check-duplicates")
def check_duplicates(
    payload: dict,
    current_user: dict = Depends(get_current_user)
):
    """Return existing leads that match on phone, email, or name."""
    phone      = (payload.get("phone")     or "").strip()
    email      = (payload.get("email")     or "").strip().lower()
    full_name  = (payload.get("full_name") or "").strip().lower()
    exclude_id = payload.get("lead_id", "")   # skip the lead being edited

    if not any([phone, email, full_name]):
        return {"duplicates": [], "match_count": 0}

    phone_tail = _strip_phone(phone)   # last 9 digits for country-code-safe match

    candidates = []

    # ── Phone match ───────────────────────────────────────────────────────────
    if phone:
        try:
            rows = supabase_data.client.table('leads') \
                .select("lead_id,full_name,phone,email,whatsapp,country,source,"
                        "course_interested,status,ai_score,ai_segment,assigned_to,created_at") \
                .neq('lead_id', exclude_id) \
                .execute().data or []
            for r in rows:
                if _strip_phone(r.get('phone') or '') == phone_tail and phone_tail:
                    candidates.append((r, 'exact_phone'))
                elif _strip_phone(r.get('whatsapp') or '') == phone_tail and phone_tail:
                    candidates.append((r, 'exact_phone'))
        except Exception as e:
            logger.warning(f"check-duplicates phone search failed: {e}")

    # ── Email match ───────────────────────────────────────────────────────────
    if email:
        try:
            rows = supabase_data.client.table('leads') \
                .select("lead_id,full_name,phone,email,whatsapp,country,source,"
                        "course_interested,status,ai_score,ai_segment,assigned_to,created_at") \
                .ilike('email', email) \
                .neq('lead_id', exclude_id) \
                .execute().data or []
            for r in rows:
                candidates.append((r, 'exact_email'))
        except Exception as e:
            logger.warning(f"check-duplicates email search failed: {e}")

    # ── Name match (exact, case-insensitive) ──────────────────────────────────
    if full_name:
        try:
            rows = supabase_data.client.table('leads') \
                .select("lead_id,full_name,phone,email,whatsapp,country,source,"
                        "course_interested,status,ai_score,ai_segment,assigned_to,created_at") \
                .ilike('full_name', full_name) \
                .neq('lead_id', exclude_id) \
                .execute().data or []
            for r in rows:
                candidates.append((r, 'fuzzy_name'))
        except Exception as e:
            logger.warning(f"check-duplicates name search failed: {e}")

    # Merge: group match_types by lead_id
    seen: dict = {}
    for lead, match_type in candidates:
        lid = lead['lead_id']
        if lid not in seen:
            seen[lid] = {**lead, 'match_types': [match_type]}
        elif match_type not in seen[lid]['match_types']:
            seen[lid]['match_types'].append(match_type)

    duplicates = list(seen.values())
    # Sort: phone match first, then email, then name
    priority = {'exact_phone': 0, 'exact_email': 1, 'fuzzy_name': 2}
    duplicates.sort(key=lambda d: min(priority.get(t, 9) for t in d['match_types']))

    return {"duplicates": duplicates, "match_count": len(duplicates)}


def _lead_row(db_lead) -> dict:
    """Convert a DBLead ORM object to a plain dict."""
    return {
        "id":               db_lead.id,
        "lead_id":          db_lead.lead_id,
        "full_name":        db_lead.full_name,
        "phone":            db_lead.phone,
        "email":            db_lead.email,
        "whatsapp":         db_lead.whatsapp,
        "country":          db_lead.country,
        "source":           db_lead.source,
        "course_interested": db_lead.course_interested,
        "status":           db_lead.status.value if hasattr(db_lead.status, "value") else db_lead.status,
        "ai_score":         db_lead.ai_score,
        "ai_segment":       db_lead.ai_segment.value if hasattr(db_lead.ai_segment, "value") else db_lead.ai_segment,
        "assigned_to":      db_lead.assigned_to,
        "created_at":       db_lead.created_at,
    }


@app.get("/api/leads-repeated")
def get_repeated_leads(
    request: Request,
    limit: int = 500,
    current_user: dict = Depends(current_active_user)
):
    """Repeated (is_repeated=true) leads with repeat-tracking summary, newest
    repeat first. Counselors / Managers are scoped to their own subtree.

    Only the columns the Repeated-Leads drawer actually renders are selected,
    and the row list is capped (`limit`, default 500) so the payload stays
    small even when there are thousands of repeats — `total` still reflects
    the true count."""
    try:
        COLS = (
            "id,lead_id,full_name,phone,email,course_interested,status,assigned_to,"
            "submission_count,repeat_channels,first_submission_at,last_submission_at,"
            "last_submission_campaign"
        )
        _scope_names = lead_scope_names(current_user)   # None => all
        limit = max(1, min(int(limit or 500), 2000))

        def _base():
            q = supabase_data.client.table('leads').select(COLS, count='exact').eq('is_repeated', True)
            if _scope_names is not None:
                q = q.in_('assigned_to', _scope_names)
            return q

        resp = (_base()
                .order('last_submission_at', desc=True)
                .range(0, limit - 1)
                .execute())
        rows = resp.data or []
        total = resp.count if resp.count is not None else len(rows)

        logger.info(f"Repeated leads: returned {len(rows)} of {total}")
        return {"repeated": rows, "total": total, "capped": total > len(rows)}
    except Exception as e:
        logger.error(f"Error fetching repeated leads: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch repeated leads")


_refresh_repeated_lock = threading.Lock()


# Plain `def` on purpose: FastAPI runs it in a worker thread. As `async def` this blocking
# job froze the whole event loop for minutes and every other request queued behind it.
@app.post("/api/leads/refresh-repeated")
def refresh_repeated_marks(current_user: dict = Depends(get_current_user)):
    """Re-scan all leads and update is_repeated flag based on phone/email matches."""
    role = (current_user.get("role") or "").lower()
    if role not in ("super admin", "admin", "manager", "team leader"):
        raise HTTPException(status_code=403, detail="Admin or Manager required")
    if not _refresh_repeated_lock.acquire(blocking=False):
        return {"marked": None, "running": True, "message": "A refresh is already running - try again in a minute"}
    try:
        count = supabase_data.refresh_repeated_marks()
        return {"marked": count, "message": f"{count} leads marked as repeated"}
    except Exception as e:
        logger.error(f"refresh_repeated_marks error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        _refresh_repeated_lock.release()


@app.post("/api/leads/merge")
def merge_leads(
    payload: dict,
    current_user: dict = Depends(require_team_leader_up)
):
    """
    Merge two leads - SUPABASE ONLY (Simplified)
    payload = {
      primary_lead_id:   str,   # the lead to KEEP
      secondary_lead_id: str,   # the lead to ABSORB and delete
      field_choices: {          # "primary" | "secondary" for each field
        "full_name": "primary",
        "phone":     "secondary",
        ...
      }
    }
    Returns the updated primary lead.
    """
    primary_id    = payload.get("primary_lead_id")
    secondary_id  = payload.get("secondary_lead_id")   # may be None
    direct_updates = payload.get("direct_updates", {})  # pre-resolved field values

    if not primary_id:
        raise HTTPException(status_code=400, detail="primary_lead_id required")

    MERGEABLE_FIELDS = [
        "full_name", "email", "phone", "whatsapp", "country",
        "source", "course_interested", "assigned_to",
        "expected_revenue", "actual_revenue",
        "follow_up_date", "next_action", "priority_level",
    ]

    # Use Supabase (mandatory)
    try:
        def _fetch(lid):
            r = supabase_data.client.table("leads").select("*").eq("lead_id", lid).single().execute()
            return r.data

        primary = _fetch(primary_id)
        if not primary:
            raise HTTPException(status_code=404, detail="Primary lead not found")

        # Build update dict — either from direct_updates (new-lead merge) or from two existing leads
        if direct_updates:
            updates = {k: v for k, v in direct_updates.items() if v is not None and k in MERGEABLE_FIELDS}
        elif secondary_id:
            secondary = _fetch(secondary_id)
            if not secondary:
                raise HTTPException(status_code=404, detail="Secondary lead not found")
            choices = payload.get("field_choices", {})
            updates = {}
            for field in MERGEABLE_FIELDS:
                winner = choices.get(field, "primary")
                src    = secondary if winner == "secondary" else primary
                val    = src.get(field)
                if val is not None:
                    updates[field] = val
        else:
            updates = {}

        if updates:
            supabase_data.client.table("leads").update(updates).eq("lead_id", primary_id).execute()

        prim_int_id = primary.get("id")

        # Absorb secondary's notes + activities (only if secondary exists in DB)
        if secondary_id and secondary_id != "__new__":
            secondary = _fetch(secondary_id)
            if secondary:
                sec_int_id = secondary.get("id")
                if prim_int_id and sec_int_id:
                    supabase_data.client.table("notes").update({"lead_id": prim_int_id}).eq("lead_id", sec_int_id).execute()
                    supabase_data.client.table("activities").update({"lead_id": prim_int_id}).eq("lead_id", sec_int_id).execute()
                supabase_data.client.table("leads").delete().eq("lead_id", secondary_id).execute()
                merge_label = f"Absorbed lead {secondary_id} ({secondary.get('full_name')}) into this record."
            else:
                merge_label = "Merged with new lead entry (fields updated)."
        else:
            merge_label = "Updated with resolved field values from duplicate check."

        # Merge note
        if prim_int_id:
            supabase_data.client.table("notes").insert({
                "lead_id":    prim_int_id,
                "content":    f"[MERGED] {merge_label}",
                "channel":    "system",
                "created_by": current_user.get("full_name", "System"),
            }).execute()

        invalidate_cache(STATS_CACHE)
        invalidate_cache(LEAD_CACHE)

        updated = supabase_data.client.table("leads").select("*").eq("lead_id", primary_id).single().execute()
        return updated.data

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase merge failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    
    # If Supabase not configured (should never happen)
    raise HTTPException(status_code=500, detail="Database not configured")


# ============================================================================
# META WHATSAPP CLOUD API — DIRECT INTEGRATION WITH RBAC
# ============================================================================

_META_WA_TOKEN = os.getenv("META_WHATSAPP_ACCESS_TOKEN", "")
_META_WA_PHONE_ID = os.getenv("META_WHATSAPP_PHONE_NUMBER_ID", "")
_META_WA_VERIFY_TOKEN = os.getenv("META_WHATSAPP_WEBHOOK_VERIFY_TOKEN", "crm_verify_token")
_META_WA_BUSINESS_NUMBER = os.getenv("META_WHATSAPP_BUSINESS_NUMBER", "")
_META_WA_API = "https://graph.facebook.com/v18.0"

# ============================================================================
# MBG CONVERSATION CLOUD INTEGRATION
# ============================================================================

_MBG_API_KEY = os.getenv("MBG_API_KEY", "")
_MBG_BASE_URL = os.getenv("MBG_BASE_URL", "https://chatbot.digitalmbg.com/v1")


async def _push_lead_to_mbg(lead: dict) -> None:
    """Push a newly created lead to MBG Conversation Cloud as a contact.
    Fires as a background task — failures are logged but never raise."""
    if not _MBG_API_KEY:
        return
    phone = _fmt_phone_mbg(lead.get('whatsapp') or lead.get('phone') or '')
    if not phone:
        logger.warning("MBG push skipped — no phone for lead %s", lead.get('lead_id'))
        return
    name = (lead.get('full_name') or '').strip() or phone
    headers = {"x-api-key": _MBG_API_KEY, "Content-Type": "application/json"}
    try:
        import httpx as _httpx
        async with _httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                f"{_MBG_BASE_URL}/contacts",
                json={"senderId": phone, "name": name},
                headers=headers,
            )
            if resp.status_code not in (200, 201):
                logger.warning("MBG push failed %s: %s", resp.status_code, resp.text[:200])
            else:
                logger.info("MBG contact synced: %s (%s)", name, phone)
    except Exception as exc:
        logger.warning("MBG push error for lead %s: %s", lead.get('lead_id'), exc)


def _meta_wa_headers() -> dict:
    return {"Authorization": f"Bearer {_META_WA_TOKEN}", "Content-Type": "application/json"}


def _meta_wa_send_text(to_number: str, message: str) -> dict:
    import requests as _req
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to_number,
        "type": "text",
        "text": {"preview_url": False, "body": message},
    }
    try:
        r = _req.post(
            f"{_META_WA_API}/{_META_WA_PHONE_ID}/messages",
            json=payload, headers=_meta_wa_headers(), timeout=10,
        )
        data = r.json()
        if r.status_code == 200:
            msg_id = data.get("messages", [{}])[0].get("id", "")
            return {"success": True, "message_id": msg_id}
        return {"success": False, "error": data.get("error", {}).get("message", "Send failed")}
    except Exception as e:
        return {"success": False, "error": str(e)}


def _meta_wa_mark_read(message_id: str):
    import requests as _req
    try:
        _req.post(
            f"{_META_WA_API}/{_META_WA_PHONE_ID}/messages",
            json={"messaging_product": "whatsapp", "status": "read", "message_id": message_id},
            headers=_meta_wa_headers(), timeout=5,
        )
    except Exception as e:
        logger.warning("Failed to mark WhatsApp message {} as read: {}", message_id, e)


def _get_lead_by_phone(phone: str) -> Optional[dict]:
    """Find a lead by last-10-digits match on whatsapp or phone field."""
    normalized = re.sub(r"[^\d]", "", phone)
    last10 = normalized[-10:] if len(normalized) >= 10 else normalized
    try:
        r = supabase_data.client.table("leads").select(
            "id,lead_id,full_name,whatsapp,phone,assigned_to"
        ).ilike("whatsapp", f"%{last10}%").limit(1).execute()
        if r.data:
            return r.data[0]
        r = supabase_data.client.table("leads").select(
            "id,lead_id,full_name,whatsapp,phone,assigned_to"
        ).ilike("phone", f"%{last10}%").limit(1).execute()
        return r.data[0] if r.data else None
    except Exception as e:
        logger.warning("Failed to look up lead by phone {}: {}", phone, e)
        return None


@app.get("/api/whatsapp/webhook")
def meta_whatsapp_verify(
    hub_mode: Optional[str] = Query(None, alias="hub.mode"),
    hub_verify_token: Optional[str] = Query(None, alias="hub.verify_token"),
    hub_challenge: Optional[str] = Query(None, alias="hub.challenge"),
):
    """Meta webhook verification. Paste this URL in Meta Developer Console → Webhooks."""
    _tok_ok = bool(hub_verify_token) and _hmac.compare_digest(
        str(hub_verify_token), str(_META_WA_VERIFY_TOKEN)
    )
    if hub_mode == "subscribe" and _tok_ok:
        logger.info("Meta WhatsApp webhook verified successfully")
        if hub_challenge and hub_challenge.isdigit():
            return int(hub_challenge)
        return hub_challenge
    raise HTTPException(status_code=403, detail="Webhook verification failed")


@app.post("/api/whatsapp/webhook")
async def meta_whatsapp_webhook(request: FARequest):
    """
    Receive inbound WhatsApp messages from Meta Cloud API.
    Saves each message to whatsapp_messages with assigned_agent_id = lead's assigned_to.
    Supabase Realtime then notifies the correct counselor's browser in real-time.

    AUTH: this endpoint is public (Meta has no CRM JWT) but the request is
    authenticated by verifying Meta's X-Hub-Signature-256 HMAC over the raw
    body against META_APP_SECRET. An unsigned / bad-signature request is
    rejected before anything is written.
    """
    raw = await verify_meta_signature(request)
    try:
        body = json.loads(raw or b"{}")
    except Exception as e:
        # Still return 200 "ok" - a non-200 here makes Meta retry a payload
        # that will never parse, forever. Just log it so we can see if this
        # starts happening for a real reason.
        logger.warning("WhatsApp webhook received non-JSON body: {}", e)
        return {"status": "ok"}

    try:
        for entry in body.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})

                for msg in value.get("messages", []):
                    from_number = msg.get("from", "")
                    message_id = msg.get("id", "")
                    timestamp = msg.get("timestamp", "")
                    msg_type = msg.get("type", "text")

                    content, media_url = "", ""
                    if msg_type == "text":
                        content = msg.get("text", {}).get("body", "")
                    elif msg_type == "image":
                        media_url = msg.get("image", {}).get("id", "")
                        content = msg.get("image", {}).get("caption", "📷 Image")
                    elif msg_type == "document":
                        media_url = msg.get("document", {}).get("id", "")
                        content = msg.get("document", {}).get("filename", "📄 Document")
                    elif msg_type == "audio":
                        content = "🎵 Voice message"
                    elif msg_type == "video":
                        content = "🎥 Video"
                    elif msg_type == "location":
                        loc = msg.get("location", {})
                        content = f"📍 Location: {loc.get('latitude')}, {loc.get('longitude')}"
                    else:
                        content = str(msg)

                    contacts = value.get("contacts", [])
                    contact_name = contacts[0].get("profile", {}).get("name", "") if contacts else ""

                    lead = _get_lead_by_phone(from_number)
                    assigned_agent = lead.get("assigned_to") if lead else None

                    ts_iso = (
                        datetime.utcfromtimestamp(int(timestamp)).isoformat()
                        if timestamp else datetime.utcnow().isoformat()
                    )

                    supabase_data.client.table("whatsapp_messages").insert({
                        "message_id": message_id,
                        "from_number": from_number,
                        "to_number": _META_WA_BUSINESS_NUMBER,
                        "contact_name": contact_name,
                        "content": content,
                        "media_url": media_url,
                        "message_type": msg_type,
                        "direction": "inbound",
                        "status": "received",
                        "assigned_agent_id": assigned_agent,
                        "timestamp": ts_iso,
                        "is_read": False,
                    }).execute()

                    _meta_wa_mark_read(message_id)
                    logger.info(f"Meta WA inbound {from_number}: {content[:60]}")

                for status_obj in value.get("statuses", []):
                    mid = status_obj.get("id")
                    new_status = status_obj.get("status")
                    if mid and new_status:
                        supabase_data.client.table("whatsapp_messages").update(
                            {"status": new_status}
                        ).eq("message_id", mid).execute()

    except Exception as e:
        logger.error(f"Meta WA webhook error: {e}")

    return {"status": "ok"}


# ============================================================================
# META LEAD ADS — direct `leadgen` webhook
# ----------------------------------------------------------------------------
# Real-time replacement for the Google-Sheet import: Meta calls this endpoint
# the instant someone submits a lead form, we pull the answers from the Graph
# API and create a CRM lead through the normal `create_lead` path (so dedupe,
# AI scoring, repeat-submission history and cache invalidation all apply).
# The Sheet sync stays as a backfill / safety net.
# ============================================================================

_META_LEADS_VERIFY_TOKEN = (
    os.getenv("META_LEADS_WEBHOOK_VERIFY_TOKEN")
    or os.getenv("META_WHATSAPP_WEBHOOK_VERIFY_TOKEN", "crm_verify_token")
)
# A Page (or system-user) access token holding `leads_retrieval`. The WhatsApp
# token is only a last-resort fallback — it is usually not a Page token.
_META_LEADS_PAGE_TOKEN = (
    os.getenv("META_PAGE_ACCESS_TOKEN")
    or os.getenv("META_LEADS_ACCESS_TOKEN")
    or os.getenv("META_WHATSAPP_ACCESS_TOKEN", "")
)
_META_GRAPH_API = os.getenv("META_GRAPH_API_BASE", "https://graph.facebook.com/v21.0")

# Pure parsing / mapping helpers live in their own module so they are unit
# tested without importing this whole app.
import meta_leads as _meta_leads


async def _meta_graph_get(path: str, params: dict) -> dict:
    import httpx as _httpx
    try:
        async with _httpx.AsyncClient(timeout=15) as client:
            r = await client.get(f"{_META_GRAPH_API}/{path}", params=params)
        if r.status_code != 200:
            logger.warning("Meta Graph %s -> HTTP %s: %s", path, r.status_code, r.text[:300])
            return {}
        return r.json() or {}
    except Exception as e:
        logger.warning("Meta Graph %s failed: %s", path, e)
        return {}


async def _fetch_meta_lead(leadgen_id: str) -> dict:
    """Pull a submitted lead's answers + ad/campaign context from the Graph API."""
    if not _META_LEADS_PAGE_TOKEN:
        logger.error(
            "Meta leads webhook: no page access token (META_PAGE_ACCESS_TOKEN) — "
            "cannot fetch lead %s", leadgen_id,
        )
        return {}
    return await _meta_graph_get(leadgen_id, {
        "access_token": _META_LEADS_PAGE_TOKEN,
        "fields": "id,created_time,ad_id,ad_name,adset_id,adset_name,"
                  "campaign_id,campaign_name,form_id,platform,field_data",
    })


async def _ingest_meta_leadgen(leadgen_id: str, change_value: dict,
                               background_tasks: BackgroundTasks, request: Request) -> None:
    detail = await _fetch_meta_lead(leadgen_id)
    fields = _meta_leads.parse_leadgen_field_data(detail.get("field_data", []))

    email = fields.get("email")
    phone = fields.get("phone") or ""
    if not phone and not email:
        logger.warning("Meta lead %s has neither phone nor email — skipped", leadgen_id)
        return

    ad_name = detail.get("ad_name") or ""
    adset_name = detail.get("adset_name") or ""
    campaign_name = detail.get("campaign_name") or ""
    source = _meta_leads.pick_source(detail.get("platform") or change_value.get("platform"))
    country = fields.get("country") or "India"
    course = _meta_leads.leadgen_course_guess(fields, ad_name) or "General Enquiry"

    lead = LeadCreate(
        full_name=fields.get("full_name") or "Unknown",
        email=email,
        phone=phone or "",
        country=country,
        source=source,
        course_interested=course,
        qualification=fields.get("qualification") or fields.get("qualification?"),
        utm_source=campaign_name or "Meta Lead Ads",
        utm_medium=adset_name or None,
        utm_campaign=campaign_name or None,
    )
    created = await run_in_threadpool(create_lead, lead=lead, background_tasks=background_tasks,
                                      request=request, _ingest_channel="meta_ads")

    lead_pk = None
    if isinstance(created, JSONResponse):
        try:
            lead_pk = (json.loads(created.body.decode() or "{}").get("lead") or {}).get("id")
        except Exception:
            pass
        logger.info("Meta lead %s matched an existing CRM lead (repeat recorded)", leadgen_id)
    else:
        lead_pk = (created or {}).get("id")
        logger.info("Meta lead %s -> new CRM lead %s", leadgen_id, (created or {}).get("lead_id"))

    # Stamp meta_lead_id + ad context so a later Google-Sheet row for the same
    # person dedupes against this record instead of creating a twin.
    if lead_pk:
        try:
            supabase_data.client.table("leads").update({
                "meta_lead_id": leadgen_id,
                "ad_name": ad_name or None,
                "adset_name": adset_name or None,
                "campaign_name": campaign_name or None,
            }).eq("id", lead_pk).execute()
        except Exception as e:
            logger.warning("Meta lead %s: could not stamp meta_lead_id: %s", leadgen_id, e)


@app.get("/api/meta/leads-webhook")
def meta_leads_verify(
    hub_mode: Optional[str] = Query(None, alias="hub.mode"),
    hub_verify_token: Optional[str] = Query(None, alias="hub.verify_token"),
    hub_challenge: Optional[str] = Query(None, alias="hub.challenge"),
):
    """Meta webhook verification handshake for the `leadgen` field.
    Configure this URL + verify token in Meta App Dashboard → Webhooks → Page."""
    ok = bool(hub_verify_token) and _hmac.compare_digest(
        str(hub_verify_token), str(_META_LEADS_VERIFY_TOKEN)
    )
    if hub_mode == "subscribe" and ok:
        logger.info("Meta Lead Ads webhook verified")
        return int(hub_challenge) if str(hub_challenge or "").isdigit() else hub_challenge
    raise HTTPException(status_code=403, detail="Webhook verification failed")


@app.post("/api/meta/leads-webhook")
async def meta_leads_webhook(request: Request, background_tasks: BackgroundTasks):
    """Receive Meta Lead Ads submissions in real time and create CRM leads.

    AUTH: public (Meta has no CRM JWT). The request is authenticated by
    verifying Meta's X-Hub-Signature-256 HMAC over the raw body against
    META_APP_SECRET. Always returns 200 so Meta does not retry-storm a payload
    that will never succeed — per-lead failures are logged, not surfaced.
    """
    raw = await verify_meta_signature(request)
    try:
        body = json.loads(raw or b"{}")
    except Exception as e:
        logger.warning("Meta leads webhook: non-JSON body: %s", e)
        return {"status": "ok"}

    processed = 0
    for entry in body.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            if change.get("field") != "leadgen":
                continue
            value = change.get("value", {}) or {}
            leadgen_id = str(value.get("leadgen_id") or value.get("lead_id") or "").strip()
            if not leadgen_id:
                continue
            try:
                await _ingest_meta_leadgen(leadgen_id, value, background_tasks, request)
                processed += 1
            except Exception as e:
                logger.error("Meta leads webhook: failed to ingest %s: %s",
                             leadgen_id, e, exc_info=True)

    return {"status": "ok", "processed": processed}


class MetaWASendRequest(BaseModel):
    lead_id: str
    message: str
    msg_type: str = "text"


_PHONE_RE = re.compile(r"^\+?\d{6,20}$")


def _safe_phone(phone_number: str) -> str:
    """Reject anything that is not a bare phone number before it is ever
    interpolated into a PostgREST filter expression (filter-injection guard)."""
    p = (phone_number or "").strip()
    if not _PHONE_RE.match(p):
        raise HTTPException(status_code=400, detail="Invalid phone number")
    return p


def _wa_scope_names(user: dict) -> Optional[list[str]]:
    """Assignee names whose WhatsApp conversations this caller may see, or
    None for unrestricted. Mirrors lead visibility:
      Counselor            -> own only
      Manager / Team Leader -> own + reporting subtree
      Super Admin           -> all
    (Finance / Marketing never reach here - no WhatsApp permission.)"""
    return lead_scope_names(user)


@app.post("/api/whatsapp/send")
def meta_whatsapp_send(
    payload: MetaWASendRequest,
    current_user: dict = Depends(require_permission(P.SEND_WHATSAPP)),
):
    """
    Send WhatsApp message via Meta Cloud API.
    RBAC: requires send_whatsapp. Callers without view_all_whatsapp
          (Counselors) may only message leads assigned to them.
          Finance / Marketing have no WhatsApp permission at all.
    """
    lead = supabase_data.get_lead_by_id(payload.lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    _wa_scope = _wa_scope_names(current_user)
    if _wa_scope is not None and norm_name(lead.get("assigned_to")) not in {norm_name(n) for n in _wa_scope}:
        raise HTTPException(status_code=403, detail="This lead is outside your team")

    phone = lead.get("whatsapp") or lead.get("phone")
    if not phone:
        raise HTTPException(status_code=400, detail="Lead has no WhatsApp/phone number")

    result = _meta_wa_send_text(phone, payload.message)

    # assigned_agent_id is ALWAYS the lead's assigned counselor name so that
    # inbound (webhook) and outbound rows agree and the conversation filter
    # by name works for both directions.
    supabase_data.client.table("whatsapp_messages").insert({
        "message_id": result.get("message_id", ""),
        "from_number": _META_WA_BUSINESS_NUMBER,
        "to_number": phone,
        "contact_name": lead.get("full_name", ""),
        "content": payload.message,
        "message_type": "text",
        "direction": "outbound",
        "status": "sent" if result["success"] else "failed",
        "assigned_agent_id": lead.get("assigned_to") or (current_user.get("full_name") or ""),
        "sent_by": current_user.get("full_name") or current_user.get("email"),
        "timestamp": datetime.utcnow().isoformat(),
        "is_read": True,
    }).execute()

    if not result["success"]:
        raise HTTPException(status_code=500, detail=result.get("error", "Send failed"))

    return {"success": True, "message_id": result.get("message_id"), "to": phone}


@app.get("/api/whatsapp/conversations")
def get_whatsapp_conversations(
    current_user: dict = Depends(require_permission(P.VIEW_OWN_WHATSAPP, P.VIEW_ALL_WHATSAPP)),
):
    """
    List WhatsApp conversations.
    RBAC: requires a WhatsApp view permission. Callers without
          view_all_whatsapp see only conversations for their own leads.
    """
    _wa_scope = _wa_scope_names(current_user)
    try:
        query = supabase_data.client.table("whatsapp_conversations").select("*")
        if _wa_scope is not None:
            query = query.in_("assigned_agent_id", _wa_scope)
        result = query.order("updated_at", desc=True).limit(100).execute()
        return result.data or []
    except Exception as e:
        logger.error(f"Error fetching WA conversations: {e}")
        return []


@app.get("/api/whatsapp/history/{phone_number}")
def get_whatsapp_history(
    phone_number: str,
    current_user: dict = Depends(require_permission(P.VIEW_OWN_WHATSAPP, P.VIEW_ALL_WHATSAPP)),
):
    """
    Get full message history for a phone number.
    RBAC: callers without view_all_whatsapp may only view history for a
          lead assigned to them.
    """
    phone_number = _safe_phone(phone_number)
    _wa_scope = _wa_scope_names(current_user)
    if _wa_scope is not None:
        lead = _get_lead_by_phone(phone_number)
        if not lead:
            raise HTTPException(status_code=404, detail="Lead not found")
        if norm_name(lead.get("assigned_to")) not in {norm_name(n) for n in _wa_scope}:
            raise HTTPException(status_code=403, detail="Access denied: this lead is outside your team")

    try:
        result = supabase_data.client.table("whatsapp_messages").select("*").or_(
            f"from_number.eq.{phone_number},to_number.eq.{phone_number}"
        ).order("timestamp", desc=False).execute()
        return result.data or []
    except Exception as e:
        logger.error(f"Error fetching WA history for {phone_number}: {e}")
        return []


@app.post("/api/whatsapp/mark-read")
def mark_whatsapp_read(
    payload: dict,
    current_user: dict = Depends(require_permission(P.VIEW_OWN_WHATSAPP, P.VIEW_ALL_WHATSAPP)),
):
    """Mark all messages from a phone number as read and reset unread count."""
    phone_number = _safe_phone(payload.get("phone_number") or "")

    _wa_scope = _wa_scope_names(current_user)
    if _wa_scope is not None:
        lead = _get_lead_by_phone(phone_number)
        # Fail closed: a restricted caller with no matching lead has no
        # business touching this conversation.
        if not lead or norm_name(lead.get("assigned_to")) not in {norm_name(n) for n in _wa_scope}:
            raise HTTPException(status_code=403, detail="Access denied: this lead is outside your team")

    try:
        supabase_data.client.table("whatsapp_messages").update(
            {"is_read": True}
        ).eq("from_number", phone_number).eq("is_read", False).execute()

        supabase_data.client.table("whatsapp_conversations").update(
            {"unread_count": 0}
        ).eq("phone_number", phone_number).execute()

        return {"success": True}
    except Exception as e:
        logger.error(f"Error marking WA read for {phone_number}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/leads/cleanup-duplicates")
def cleanup_duplicate_leads_endpoint(current_user: dict = Depends(require_manager_up)):
    """
    Merge duplicate leads that share a phone number or email address.
    Keeps the most-progressed record, transfers notes/activities, deletes the rest.
    Admin / Manager only.
    """
    role = (current_user.get("role") or "").lower()
    if role not in ("super admin", "manager", "admin"):
        raise HTTPException(status_code=403, detail="Admin or Manager role required")
    try:
        result = supabase_data.cleanup_duplicate_leads()
        return result
    except Exception as e:
        logger.error(f"cleanup_duplicate_leads error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def _fmt_phone_mbg(phone: str) -> str:
    """Normalize a phone number to international format for MBG import."""
    if not phone:
        return ""
    digits = re.sub(r'[^\d]', '', phone)
    if len(digits) == 10 and digits[0] in '6789':
        return f"+91{digits}"
    if len(digits) == 11 and digits.startswith('0') and digits[1] in '6789':
        return f"+91{digits[1:]}"
    if len(digits) >= 11:
        return f"+{digits}"
    return phone


@app.get("/api/export/mbg-contacts",
         dependencies=[Depends(require_permission(P.EXPORT_REPORTS, P.EXPORT_FINANCIAL_DATA))])
def export_mbg_contacts(
    status: Optional[str] = None,
    assigned_to: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    """Export leads as a CSV ready to import into MBG Conversation Cloud."""
    if not supabase_data.client:
        raise HTTPException(status_code=500, detail="Database not configured")

    query = supabase_data.client.table('leads').select(
        'full_name,phone,whatsapp,email,status,course_interested,assigned_to,country,created_at'
    )
    if status:
        query = query.eq('status', status)
    if assigned_to:
        query = query.eq('assigned_to', assigned_to)
    if date_from:
        query = query.gte('created_at', date_from)
    if date_to:
        query = query.lte('created_at', f"{date_to}T23:59:59")

    result = query.order('created_at', desc=True).execute()
    leads = result.data or []

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['First Name', 'Last Name', 'Phone Number', 'Email Address', 'Gender', 'Tag'])

    for lead in leads:
        name = (lead.get('full_name') or '').strip()
        parts = name.split(' ', 1)
        first_name = parts[0]
        last_name = parts[1] if len(parts) > 1 else ''
        phone = _fmt_phone_mbg(lead.get('whatsapp') or lead.get('phone') or '')
        email = lead.get('email') or ''
        tag = lead.get('assigned_to') or lead.get('status') or ''
        writer.writerow([first_name, last_name, phone, email, '', tag])

    date_str = datetime.now(_IST).strftime('%Y-%m-%d')
    filename = f"mbg_contacts_{date_str}.csv"
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type='text/csv',
        headers={'Content-Disposition': f'attachment; filename="{filename}"'},
    )


if __name__ == "__main__":
    import uvicorn
    print("🚀 Starting Medical Education CRM API...")
    print("📊 Dashboard: http://localhost:8000/docs")
    print("🤖 AI Features: http://localhost:8000/api/ai/status")
    print("📱 Communication APIs: WhatsApp, Email, Calls enabled")
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
