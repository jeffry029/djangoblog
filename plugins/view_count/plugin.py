import threading

from django.conf import settings
from django.db.models import F

from djangoblog.plugin_manage.base_plugin import BasePlugin
from djangoblog.plugin_manage import hooks
from djangoblog.utils import cache

_VIEW_COUNT_LOCK = threading.Lock()
_PENDING_IDS_KEY = 'view_count_pending_article_ids'
_PENDING_KEY_PREFIX = 'view_count_pending:'


def get_view_count_flush_threshold():
    configured = getattr(settings, 'VIEW_COUNT_FLUSH_THRESHOLD', None)
    if configured is not None:
        return max(1, int(configured))
    return 1 if getattr(settings, 'TESTING', False) else 20


def flush_pending_view_counts():
    from blog.models import Article

    with _VIEW_COUNT_LOCK:
        pending_ids = cache.get(_PENDING_IDS_KEY) or set()
        if not pending_ids:
            return 0
        flushed = 0
        for article_id in list(pending_ids):
            key = f'{_PENDING_KEY_PREFIX}{article_id}'
            delta = cache.get(key) or 0
            if delta > 0:
                Article.objects.filter(pk=article_id).update(views=F('views') + delta)
                flushed += delta
            cache.delete(key)
        cache.delete(_PENDING_IDS_KEY)
        return flushed


class ViewCountPlugin(BasePlugin):
    PLUGIN_NAME = '文章浏览次数统计'
    PLUGIN_DESCRIPTION = '统计文章的浏览次数'
    PLUGIN_VERSION = '0.2.0'
    PLUGIN_AUTHOR = 'liangliangyy'

    def register_hooks(self):
        hooks.register('after_article_body_get', self.record_view)

    def record_view(self, article, *args, **kwargs):
        if not article or not getattr(article, 'pk', None):
            return
        threshold = get_view_count_flush_threshold()
        if threshold <= 1:
            article.viewed(increment=1)
            return

        key = f'{_PENDING_KEY_PREFIX}{article.pk}'
        with _VIEW_COUNT_LOCK:
            current = (cache.get(key) or 0) + 1
            if current >= threshold:
                cache.delete(key)
                pending_ids = cache.get(_PENDING_IDS_KEY) or set()
                if article.pk in pending_ids:
                    pending_ids = set(pending_ids)
                    pending_ids.discard(article.pk)
                    cache.set(_PENDING_IDS_KEY, pending_ids, 3600)
                article.viewed(increment=current)
                return

            cache.set(key, current, 3600)
            pending_ids = set(cache.get(_PENDING_IDS_KEY) or set())
            if article.pk not in pending_ids:
                pending_ids.add(article.pk)
                cache.set(_PENDING_IDS_KEY, pending_ids, 3600)
            article.views = (article.views or 0) + 1


plugin = ViewCountPlugin()
