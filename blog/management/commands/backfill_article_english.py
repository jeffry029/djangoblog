from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = '英文翻译逻辑已下线，站点统一保持纯中文展示'

    def add_arguments(self, parser):
        parser.add_argument('--article-id', type=int)
        parser.add_argument('--limit', type=int, default=5)
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **options):
        self.stdout.write(
            'English translation is disabled; the site now serves Chinese-only content. '
            'Use "python manage.py repair_bilingual_articles" to clean legacy mixed articles.'
        )
