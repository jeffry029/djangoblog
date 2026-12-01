from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from accounts.models import BlogUser
from blog.models import Article, Category
from blog.services.bilingual import (
    clean_english_body_leakage,
    split_stacked_bilingual_markdown,
)
from blog.services.collectors import (
    is_publishable_rewrite,
    normalize_rewritten_article,
    parse_rewritten_article,
    publish_rewritten_article,
)


class ChineseCollectorParsingTest(TestCase):
    def setUp(self):
        self.category, _ = Category.objects.get_or_create(name='文章')
        self.author = BlogUser.objects.create_superuser(
            username='collector-admin',
            email='collector@example.com',
            password='password',
        )

    def test_parse_rewritten_article_accepts_json_object(self):
        rewritten = parse_rewritten_article(
            '{"title_zh":"中文标题","body_zh":"中文正文"}'
        )

        self.assertEqual(rewritten['title_zh'], '中文标题')
        self.assertEqual(rewritten['body_zh'], '中文正文')

    def test_parse_rewritten_article_extracts_json_with_preamble(self):
        rewritten = parse_rewritten_article(
            '以下是为您生成的文章：\n```json\n'
            '{"title_zh":"中文标题","body_zh":"中文正文"}\n'
            '```'
        )

        self.assertEqual(rewritten['title_zh'], '中文标题')
        self.assertEqual(rewritten['body_zh'], '中文正文')

    def test_parse_rewritten_article_rejects_preamble_with_broken_json(self):
        malformed = 'Here is the result:\n{"title_zh":"中文标题","body_zh":"unterminated'
        self.assertEqual(parse_rewritten_article(malformed), {})

    def test_normalize_rewritten_article_accepts_legacy_markdown(self):
        rewritten = normalize_rewritten_article('# 中文标题\n\n中文正文')

        self.assertEqual(rewritten['title_zh'], '中文标题')
        self.assertEqual(rewritten['body_zh'], '中文正文')

    def test_normalize_rewritten_article_strips_stacked_english_section(self):
        stacked = (
            '# 中文架构实践\n\n'
            '这是一篇关于容器调优和分布式缓存实战的中文技术文章，详细讨论连接池隔离与超时预算。\n\n'
            '```python\n'
            'def connect_pool():\n'
            '    return True\n'
            '```\n\n'
            '---\n\n'
            '# Container Tuning in Practice\n\n'
            'This English translation covers connection pool isolation, timeout budgets, and practical production patterns '
            'for distributed services running under sustained request load across multiple availability zones.'
        )

        rewritten = parse_rewritten_article(stacked)

        self.assertEqual(rewritten['title_zh'], '中文架构实践')
        self.assertIn('这是一篇关于容器调优', rewritten['body_zh'])
        self.assertNotIn('Container Tuning in Practice', rewritten['body_zh'])

    def test_split_stacked_bilingual_does_not_strip_english_code_blocks(self):
        zh_with_code = (
            '本文介绍如何使用 Kubernetes 配置健康检查探针，避免滚动发布期间出现流量丢失。\n\n'
            '## Deployment Example\n\n'
            '```yaml\n'
            'apiVersion: apps/v1\n'
            'kind: Deployment\n'
            'metadata:\n'
            '  name: demo-service-with-long-english-identifiers-and-comments\n'
            'spec:\n'
            '  template:\n'
            '    spec:\n'
            '      containers:\n'
            '        - name: web\n'
            '          readinessProbe:\n'
            '            httpGet:\n'
            '              path: /healthz\n'
            '              port: 8000\n'
            '```'
        )

        result = split_stacked_bilingual_markdown(zh_with_code)

        self.assertFalse(result.was_stacked)
        self.assertEqual(result.zh_body, zh_with_code)

    def test_clean_english_body_leakage_strips_stacked_chinese_section(self):
        en_with_zh = (
            'This guide explains how connection pooling reduces tail latency in high-concurrency web services '
            'and provides production defaults for worker processes.\n\n'
            '## 中文版\n\n'
            '本文介绍连接池如何降低高并发 Web 服务的尾延迟，并给出工作进程的生产环境默认配置与压测建议。'
        )

        cleaned = clean_english_body_leakage(en_with_zh)

        self.assertIn('This guide explains', cleaned)
        self.assertNotIn('本文介绍连接池', cleaned)

    def test_is_publishable_rewrite_rejects_raw_json_body(self):
        self.assertFalse(is_publishable_rewrite({
            'title_zh': '中文标题',
            'body_zh': '{"title_zh":"中文标题","body_zh":"## Section\\n```python\\npass\\n```","body_en":"English"}' + 'x' * 300,
        }))

    def test_publish_rewritten_article_stores_chinese_only(self):
        article = publish_rewritten_article(
            {
                'title': 'Source title',
                'summary': 'Source summary',
                'url': 'https://example.com/source',
                'published_at': timezone.now(),
                'feed_category': '后端开发',
                'feed_tags': ('Python',),
            },
            {
                'title_zh': '中文标题',
                'body_zh': '中文正文',
                'title_en': 'Ignored English Title',
                'body_en': 'Ignored English body',
                'seo_description_en': 'Ignored summary',
            },
        )

        self.assertEqual(article.title, '中文标题')
        self.assertIn('中文正文', article.body)
        self.assertEqual(article.title_en, '')
        self.assertEqual(article.body_en, '')
        self.assertEqual(article.seo_description_en, '')


class RepairBilingualArticlesCommandTest(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name='Repair')
        self.author = BlogUser.objects.create_user(
            username='repair-author',
            email='repair@example.com',
            password='password',
        )

    def test_backfill_command_reports_disabled(self):
        out = StringIO()
        call_command('backfill_article_english', stdout=out)
        self.assertIn('disabled', out.getvalue())

    def test_repair_bilingual_articles_separates_stacked_content(self):
        stacked_article = Article.objects.create(
            title='拼接测试文章',
            body=(
                '这是一篇完整的中文技术文章，说明异步队列在生产环境中的重试策略和幂等键设计。\n\n'
                '## English Version\n\n'
                'This full English version explains retry strategies, backoff jitter, and idempotency keys '
                'for asynchronous task queues operating under high concurrency.\n\n'
                '---\n[原文链接](https://example.com/post)'
            ),
            author=self.author,
            category=self.category,
            status='p',
            type='a',
        )

        self.assertNotIn('This full English version', stacked_article.get_body())

        call_command('repair_bilingual_articles', article_id=stacked_article.pk)
        stacked_article.refresh_from_db()

        self.assertIn('这是一篇完整的中文技术文章', stacked_article.body)
        self.assertIn('[原文链接](https://example.com/post)', stacked_article.body)
        self.assertNotIn('This full English version', stacked_article.body)
        self.assertIn('This full English version', stacked_article.body_en)
