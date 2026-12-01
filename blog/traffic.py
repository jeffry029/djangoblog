import hashlib
import ipaddress
import logging
import threading

from django.conf import settings
from django.db import IntegrityError, close_old_connections
from django.db.models import F
from django.utils import timezone

from blog.models import PublicTrafficDailyStat

logger = logging.getLogger(__name__)

WATCHED_ROUTE_PREFIXES = (
    ('news', '/news/'),
    ('search', '/search'),
    ('index_page', '/page/'),
)

BROWSER_MARKERS = (
    'mozilla/',
    'chrome/',
    'safari/',
    'firefox/',
    'edg/',
)

SCRIPT_MARKERS = (
    'bot',
    'spider',
    'crawler',
    'curl',
    'python-requests',
    'wget',
    'httpclient',
    'scrapy',
    'headless',
)

_PENDING_VISITS_LOCK = threading.Lock()
_PENDING_VISITS = {}
_FLUSH_EVENT = threading.Event()
_FLUSH_THREAD = None
_MAX_PENDING_BUCKETS = 2000


def get_client_ip(request):
    forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if forwarded_for:
        ip = forwarded_for.split(',')[0].strip()
    else:
        ip = request.META.get('REMOTE_ADDR', '') or '0.0.0.0'

    try:
        return str(ipaddress.ip_address(ip))
    except ValueError:
        return '0.0.0.0'


def route_name_for_path(path):
    if path == '/':
        return 'index'

    normalized_path = path if path.endswith('/') else f'{path}/'
    for route_name, prefix in WATCHED_ROUTE_PREFIXES:
        if normalized_path.startswith(prefix):
            return route_name
    return ''


def is_watched_public_route(request):
    return bool(route_name_for_path(request.path_info))


def request_fingerprint(request):
    raw = '|'.join([
        request.path_info,
        request.META.get('QUERY_STRING', ''),
        request.META.get('HTTP_USER_AGENT', ''),
    ])
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def looks_like_browser(request):
    if request.method.upper() not in {'GET', 'HEAD'}:
        return False

    if not is_watched_public_route(request):
        return False

    accept = request.META.get('HTTP_ACCEPT', '').lower()
    if 'text/html' not in accept and '*/*' not in accept:
        return False

    user_agent = request.META.get('HTTP_USER_AGENT', '').lower()
    if not user_agent:
        return False
    if any(marker in user_agent for marker in SCRIPT_MARKERS):
        return False
    return any(marker in user_agent for marker in BROWSER_MARKERS)


def _write_visit_to_db(identity, user_agent, first_seen, last_seen, count=1):
    defaults = {
        'user_agent': user_agent,
        'visit_count': count,
        'first_seen': first_seen,
        'last_seen': last_seen,
    }
    try:
        stat, created = PublicTrafficDailyStat.objects.get_or_create(
            **identity,
            defaults=defaults,
        )
        if created:
            return True
        PublicTrafficDailyStat.objects.filter(pk=stat.pk).update(
            visit_count=F('visit_count') + count,
            user_agent=user_agent,
            last_seen=last_seen,
        )
        return True
    except IntegrityError:
        PublicTrafficDailyStat.objects.filter(**identity).update(
            visit_count=F('visit_count') + count,
            user_agent=user_agent,
            last_seen=last_seen,
        )
        return True
    except Exception as error:
        logger.warning(
            'Failed to record public traffic: %s',
            error,
            exc_info=getattr(settings, 'DEBUG', False),
        )
        return False


def flush_pending_public_visits():
    with _PENDING_VISITS_LOCK:
        if not _PENDING_VISITS:
            return 0
        batch = list(_PENDING_VISITS.values())
        _PENDING_VISITS.clear()

    close_old_connections()
    flushed = 0
    try:
        for entry in batch:
            if _write_visit_to_db(
                entry['identity'],
                entry['user_agent'],
                entry['first_seen'],
                entry['last_seen'],
                count=entry['count'],
            ):
                flushed += entry['count']
    finally:
        close_old_connections()
    return flushed


def _traffic_flush_loop():
    while True:
        _FLUSH_EVENT.wait(timeout=2.0)
        _FLUSH_EVENT.clear()
        flush_pending_public_visits()


def _ensure_flush_worker():
    global _FLUSH_THREAD
    if _FLUSH_THREAD is not None and _FLUSH_THREAD.is_alive():
        return
    with _PENDING_VISITS_LOCK:
        if _FLUSH_THREAD is not None and _FLUSH_THREAD.is_alive():
            return
        thread = threading.Thread(
            target=_traffic_flush_loop,
            name='public-traffic-flusher',
            daemon=True,
        )
        thread.start()
        _FLUSH_THREAD = thread


def _enqueue_public_visit(identity, user_agent, now):
    bucket_key = (
        identity['date'],
        identity['route_name'],
        identity['path'],
        identity['ip_address'],
        identity['fingerprint'],
    )
    should_flush = False
    with _PENDING_VISITS_LOCK:
        existing = _PENDING_VISITS.get(bucket_key)
        if existing is not None:
            existing['count'] += 1
            existing['user_agent'] = user_agent
            existing['last_seen'] = now
        elif len(_PENDING_VISITS) < _MAX_PENDING_BUCKETS:
            _PENDING_VISITS[bucket_key] = {
                'identity': identity,
                'user_agent': user_agent,
                'first_seen': now,
                'last_seen': now,
                'count': 1,
            }
        else:
            should_flush = True
        if len(_PENDING_VISITS) >= 100:
            should_flush = True

    _ensure_flush_worker()
    if should_flush:
        _FLUSH_EVENT.set()
    return True


def record_public_visit(request, sync=None):
    if not looks_like_browser(request):
        return False

    now = timezone.now()
    user_agent = request.META.get('HTTP_USER_AGENT', '')[:500]
    identity = {
        'date': now.date(),
        'route_name': route_name_for_path(request.path_info),
        'path': request.path_info[:255],
        'ip_address': get_client_ip(request),
        'fingerprint': request_fingerprint(request),
    }

    if sync is None:
        sync = getattr(settings, 'TESTING', False) or getattr(settings, 'PUBLIC_TRAFFIC_SYNC_WRITE', False)

    if sync:
        return _write_visit_to_db(identity, user_agent, now, now, count=1)
    return _enqueue_public_visit(identity, user_agent, now)
