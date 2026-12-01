from django.core.management.base import BaseCommand

from blog.models import Article
from blog.services.bilingual import (
    clean_english_body_leakage,
    split_stacked_bilingual_markdown,
)
from blog.services.collectors import append_source_link, extract_source_url
from djangoblog.utils import cache


class Command(BaseCommand):
    help = '检测并修复正文中中英文上下拼接展示的历史文章'

    def add_arguments(self, parser):
        parser.add_argument('--article-id', type=int)
        parser.add_argument('--limit', type=int, default=0)
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **options):
        queryset = Article.objects.filter(type='a').order_by('id')
        if options.get('article_id'):
            queryset = queryset.filter(pk=options['article_id'])

        limit = options.get('limit') or 0
        if limit > 0:
            queryset = queryset[:limit]

        dry_run = bool(options.get('dry_run'))
        repaired = 0
        scanned = 0

        for article in queryset:
            scanned += 1
            update_fields = []
            source_url = extract_source_url(article.body)

            split_result = split_stacked_bilingual_markdown(article.body)
            if split_result.was_stacked:
                cleaned_zh = append_source_link(split_result.zh_body, source_url)
                if cleaned_zh != article.body:
                    article.body = cleaned_zh
                    update_fields.append('body')
                if not (article.body_en or '').strip() and split_result.en_body:
                    article.body_en = split_result.en_body
                    update_fields.append('body_en')
                if not (article.title_en or '').strip() and split_result.en_title:
                    article.title_en = split_result.en_title[:200]
                    update_fields.append('title_en')

            if article.body_en:
                cleaned_en = clean_english_body_leakage(article.body_en)
                if cleaned_en != article.body_en:
                    article.body_en = cleaned_en
                    if 'body_en' not in update_fields:
                        update_fields.append('body_en')

            if not update_fields:
                continue

            repaired += 1
            if dry_run:
                self.stdout.write(
                    f'[DRY-RUN] Would repair article {article.pk} ({article.title}): {", ".join(update_fields)}'
                )
            else:
                article.save(update_fields=[*update_fields, 'last_modify_time'])
                self.stdout.write(
                    f'Repaired article {article.pk} ({article.title}): {", ".join(update_fields)}'
                )

        if repaired and not dry_run:
            cache.clear()

        action_label = 'Would repair' if dry_run else 'Repaired'
        self.stdout.write(self.style.SUCCESS(
            f'Scanned {scanned} article(s); {action_label} {repaired} article(s).'
        ))
