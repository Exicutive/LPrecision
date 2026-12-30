from urllib.parse import urlsplit

from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import resolve_url


class PrivateApiCacheControlMiddleware:
    """Keep API responses private and keep expired API sessions in JSON form."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith('/api/'):
            if response.status_code in {301, 302, 303, 307, 308}:
                login_path = urlsplit(resolve_url(settings.LOGIN_URL)).path.rstrip('/') or '/'
                redirect_path = urlsplit(response.get('Location', '')).path.rstrip('/') or '/'
                if redirect_path == login_path:
                    response = JsonResponse(
                        {'detail': 'Sign in is required.'},
                        status=401,
                    )
            response['Cache-Control'] = 'no-store, max-age=0, private'
            response['Pragma'] = 'no-cache'
        return response
