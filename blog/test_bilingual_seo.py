from types import SimpleNamespace

from django.test import TestCase
from django.utils import translation

from accounts.models import BlogUser
from blog.models import Article, Category
from djangoblog.feeds import DjangoBlogFeed
from djangoblog.sitemap import ArticleSiteMap


class ChineseSeoDiscoveryTest(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name='SEO Category')
        self.author = BlogUser.objects.create_user(
            username='seo-author',
            email='seo@example.com',
            password='password',
        )

    def create_article(self, **kwargs):
        defaults = {
            'title': '中文 SEO 标题',
            'body': '中文 SEO 正文',
            'author': self.author,
            'category': self.category,
            'status': 'p',
            'type': 'a',
        }
        defaults.update(kwargs)
        return Article.objects.create(**defaults)

    def test_sitemap_only_emits_chinese_urls(self):
        article = self.create_article(
            title='中文正文标题',
            body='中文正文',
            title_en='English Sitemap Title',
            body_en='English sitemap body',
        )
        sitemap = ArticleSiteMap()

        urls = sitemap.get_urls(site=SimpleNamespace(domain='example.com'), protocol='https')
        locations = [item['location'] for item in urls]

        self.assertTrue(any(location.endswith(f'/{article.pk}.html') for location in locations))
        self.assertFalse(any('/en/article/' in location for location in locations))

    def test_feed_always_uses_chinese_content(self):
        article = self.create_article(
            title='中文 Feed 标题',
            body='中文 Feed 正文',
            title_en='English Feed Title',
            body_en='English feed body',
        )
        feed = DjangoBlogFeed()

        with translation.override('en'):
            self.assertEqual(feed.title(), '开发者雷达')
            self.assertIn('AI 精选', feed.description())
            self.assertEqual(feed.item_title(article), '中文 Feed 标题')
            self.assertIn('中文 Feed 正文', feed.item_description(article))
