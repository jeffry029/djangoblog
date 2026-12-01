import re
from blog.services.bilingual import compute_reading_minutes
from djangoblog.plugin_manage.base_plugin import BasePlugin
from djangoblog.plugin_manage import hooks
from djangoblog.plugin_manage.hook_constants import ARTICLE_CONTENT_HOOK_NAME


class ReadingTimePlugin(BasePlugin):
    PLUGIN_NAME = '阅读时间预测'
    PLUGIN_DESCRIPTION = '估算文章阅读时间并显示在文章开头。'
    PLUGIN_VERSION = '0.1.0'
    PLUGIN_AUTHOR = 'liangliangyy'

    def register_hooks(self):
        hooks.register(ARTICLE_CONTENT_HOOK_NAME, self.add_reading_time)

    def add_reading_time(self, content, *args, **kwargs):
        """
        计算阅读时间并添加到内容开头。
        只在文章详情页显示，首页（文章列表页）不显示。
        """
        is_summary = kwargs.get('is_summary', False)
        if is_summary:
            return content

        clean_content = re.sub(r'<[^>]*>', '', content).strip()
        reading_minutes = compute_reading_minutes(clean_content)
        label = f'预计阅读时间：{reading_minutes} 分钟'

        reading_time_html = (
            f'<div class="reading-time-estimate flex items-center gap-1.5 text-sm text-muted-foreground mb-6">'
            f'<svg class="size-3.5 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">'
            f'<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" '
            f'd="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z"/>'
            f'</svg>'
            f'{label}'
            f'</div>'
        )

        return reading_time_html + content


plugin = ReadingTimePlugin()