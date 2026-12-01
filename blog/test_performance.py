from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.template import Context, Template
from django.test import RequestFactory, override_settings
from django.utils import timezone

from blog.models import Article, Category, PublicTrafficDailyStat, Tag
from blog.traffic import flush_pending_public_visits, record_public_visit
from djangoblog.cache_headers import PublicCacheControlMiddleware
from djangoblog.test_base import BaseTestCase
from plugins.view_count.plugin import ViewCountPlugin, flush_pending_view_counts


class PerformanceOptimizationsTest(BaseTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.user = get_user_model().objects.create_user(
            username='perf_author',
            email='perf@example.com',
            password='password123',
        )
        self.category = Category.objects.create(name='后端架构')
        self.article = Article.objects.create(
            title='高并发性能优化实战',
            body='## 第一节\n\n这里是技术正文内容，涵盖数据库连接池与微缓存策略。',
            author=self.user,
            category=self.category,
            status='p',
            type='a',
            views=10,
        )

    @override_settings(VIEW_COUNT_FLUSH_THRESHOLD=3)
    def test_view_count_buffers_and_flushes_at_threshold(self):
        plugin = ViewCountPlugin()
        plugin.record_view(self.article)
        plugin.record_view(self.article)
        self.article.refresh_from_db()
        self.assertEqual(self.article.views, 10)

        plugin.record_view(self.article)
        self.article.refresh_from_db()
        self.assertEqual(self.article.views, 13)

    @override_settings(VIEW_COUNT_FLUSH_THRESHOLD=5)
    def test_flush_pending_view_counts_persists_buffered_delta(self):
        plugin = ViewCountPlugin()
        plugin.record_view(self.article)
        plugin.record_view(self.article)
        self.article.refresh_from_db()
        self.assertEqual(self.article.views, 10)

        flushed = flush_pending_view_counts()
        self.assertEqual(flushed, 2)
        self.article.refresh_from_db()
        self.assertEqual(self.article.views, 12)

    def test_article_summary_text_and_content_cache_markdown_parsing(self):
        tpl = Template('{% load blog_tags %}{% article_summary_text article %}|{% render_article_content article False %}')
        first = tpl.render(Context({'article': self.article}))
        self.assertIn('这里是技术正文内容', first)

        with patch('djangoblog.utils.CommonMarkdown.get_markdown', side_effect=AssertionError('should hit cache')):
            second = tpl.render(Context({'article': self.article}))
        self.assertEqual(first, second)

    def test_load_sidebar_avoids_n_plus_one_tag_queries(self):
        from djangoblog.utils import get_blog_setting

        get_blog_setting()
        tags = [Tag.objects.create(name=f'标签{i}') for i in range(6)]
        self.article.tags.add(*tags)
        cache.delete('sidebari')

        tpl = Template('{% load blog_tags %}{% load_sidebar user "i" %}')
        with self.assertNumQueries(8):
            output = tpl.render(Context({'user': self.user}))
        self.assertIn('标签0', output)

    @override_settings(PUBLIC_READ_ONLY_MODE=True, PUBLIC_PAGE_CACHE_MAX_AGE=30, PUBLIC_PAGE_CACHE_SWR=300)
    def test_public_cache_control_middleware_sets_headers_for_anonymous_public_get(self):
        from django.http import HttpResponse

        rf = RequestFactory()
        middleware = PublicCacheControlMiddleware(lambda req: HttpResponse('ok'))

        anon_req = rf.get('/')
        anon_res = middleware(anon_req)
        self.assertEqual(anon_res['Cache-Control'], 'public, max-age=30, stale-while-revalidate=300')

        def with_csrftoken(req):
            resp = HttpResponse('ok')
            resp.set_cookie('csrftoken', 'dummy')
            return resp

        csrf_res = PublicCacheControlMiddleware(with_csrftoken)(rf.get('/news/'))
        self.assertEqual(csrf_res['Cache-Control'], 'public, max-age=30, stale-while-revalidate=300')

        def with_session(req):
            resp = HttpResponse('ok')
            resp.set_cookie('sessionid', 'secret')
            return resp

        session_res = PublicCacheControlMiddleware(with_session)(rf.get('/'))
        self.assertFalse(session_res.has_header('Cache-Control'))

        admin_req = rf.get('/admin/')
        admin_res = middleware(admin_req)
        self.assertFalse(admin_res.has_header('Cache-Control'))

    def test_buffered_public_visit_flushes_to_database(self):
        rf = RequestFactory()
        req = rf.get(
            '/',
            HTTP_USER_AGENT='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/125.0 Safari/537.36',
            HTTP_ACCEPT='text/html',
            REMOTE_ADDR='203.0.113.55',
        )
        self.assertTrue(record_public_visit(req, sync=False))
        self.assertTrue(record_public_visit(req, sync=False))
        self.assertEqual(PublicTrafficDailyStat.objects.count(), 0)

        flushed = flush_pending_public_visits()
        self.assertGreaterEqual(flushed, 2)
        stat = PublicTrafficDailyStat.objects.get(
            date=timezone.now().date(),
            route_name='index',
            ip_address='203.0.113.55',
        )
        self.assertEqual(stat.visit_count, 2)

    def test_video_embed_enhances_direct_iframe_thumb_and_fallback_links(self):
        from blog.services.video_embed import enhance_video_links_html

        mp4_html = enhance_video_links_html(
            '<p><a href="https://cdn.example.com/demo.mp4">视频</a></p>',
            fallback_title='推理加速演示',
        )
        self.assertIn('<video ', mp4_html)
        self.assertIn('controls=', mp4_html)
        self.assertIn('相关视频：推理加速演示', mp4_html)

        yt_html = enhance_video_links_html(
            '<p><a href="https://www.youtube.com/watch?v=dQw4w9WgXcQ">视频</a></p>',
            fallback_title='架构分享',
        )
        self.assertIn('youtube-nocookie.com/embed/dQw4w9WgXcQ', yt_html)

        thumb_html = enhance_video_links_html(
            '<p><a href="https://pbs.twimg.com/amplify_video_thumb/123/img/abc.jpg">视频</a></p>',
            fallback_title='Gemini 4 证明演示',
        )
        self.assertIn('editorial-video-thumb-card', thumb_html)
        self.assertIn('<img', thumb_html)
        self.assertIn('相关视频：Gemini 4 证明演示', thumb_html)

        ext_html = enhance_video_links_html(
            '<p><a href="https://x.com/demo/status/12345">视频</a></p>',
            fallback_title='发布会片段',
        )
        self.assertIn('editorial-video-link-card', ext_html)
        self.assertIn('相关视频：发布会片段', ext_html)

    def test_index_list_caches_only_current_page_slice(self):
        from django.utils.translation import get_language
        from djangoblog.utils import get_blog_setting

        get_blog_setting()
        for i in range(15):
            Article.objects.create(
                title=f'分页测试文章 {i}',
                body=f'正文内容 {i}',
                author=self.user,
                category=self.category,
                status='p',
                type='a',
            )
        cache.clear()
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        lang = get_language() or 'default'
        cached_page = cache.get(f'index_1_{lang}_p10_v2')
        self.assertIsNotNone(cached_page)
        self.assertEqual(len(cached_page), 10)
        self.assertEqual(cache.get(f'index_{lang}_count_v2'), Article.objects.filter(type='a', status='p').count())
