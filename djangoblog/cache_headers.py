from django.conf import settings


class PublicCacheControlMiddleware:
    """Attach short public Cache-Control headers for anonymous read-only pages."""

    cacheable_prefixes = (
        '/page/',
        '/article/',
        '/news',
        '/category/',
        '/tag/',
        '/archives',
        '/links',
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not getattr(settings, 'PUBLIC_READ_ONLY_MODE', True):
            return response
        if request.method.upper() not in {'GET', 'HEAD'}:
            return response
        if response.status_code != 200 or getattr(response, 'streaming', False):
            return response
        unsafe_cookies = {k for k in response.cookies.keys() if k != 'csrftoken'}
        if response.has_header('Cache-Control') or unsafe_cookies:
            return response

        user = getattr(request, 'user', None)
        if user is not None and getattr(user, 'is_authenticated', False):
            return response

        path = request.path_info
        if path != '/' and not any(path.startswith(prefix) for prefix in self.cacheable_prefixes):
            return response

        max_age = int(getattr(settings, 'PUBLIC_PAGE_CACHE_MAX_AGE', 30))
        swr = int(getattr(settings, 'PUBLIC_PAGE_CACHE_SWR', 300))
        response['Cache-Control'] = f'public, max-age={max_age}, stale-while-revalidate={swr}'
        return response
