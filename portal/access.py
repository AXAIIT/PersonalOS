from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.contrib.auth import SESSION_KEY, logout
from django.contrib.auth.signals import user_logged_in
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.dispatch import receiver
from django.http import JsonResponse
from django.utils import timezone
from django.utils.cache import add_never_cache_headers


SESSION_DEADLINE = "personalos_login_expires_at"
PUBLIC_ADMIN_ROUTES = {"desk-login", "desk-logout", "wagtailadmin_sprite", "wagtailadmin_javascript_catalog"}


@receiver(user_logged_in, dispatch_uid="personalos.set_login_deadline")
def set_login_deadline(sender, request, **kwargs):
    deadline = timezone.now() + timedelta(seconds=settings.SESSION_COOKIE_AGE)
    request.session[SESSION_DEADLINE] = deadline.timestamp()
    request.session.set_expiry(deadline)


def is_owner(user):
    return user.is_active and user.is_superuser


def require_owner(request):
    if is_owner(request.user):
        return None
    if request.user.is_authenticated:
        raise PermissionDenied
    redirect = redirect_to_login(request.get_full_path(), settings.LOGIN_URL)
    if request.headers.get("Accept") == "application/json":
        response = JsonResponse({"error": "请重新登录后再操作。", "login_url": redirect.url}, status=401)
    else:
        response = redirect
    add_never_cache_headers(response)
    return response


def owner_required(view):
    @wraps(view)
    def protected(request, *args, **kwargs):
        denied = require_owner(request)
        return denied if denied is not None else view(request, *args, **kwargs)

    return protected


class OwnerSessionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if settings.SESSION_COOKIE_NAME in request.COOKIES and SESSION_KEY in request.session:
            # Sessions issued before the fixed-deadline policy must sign in again.
            if request.session.get(SESSION_DEADLINE, 0) <= timezone.now().timestamp():
                logout(request)
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.path_info.startswith("/admin/") and request.resolver_match.url_name not in PUBLIC_ADMIN_ROUTES:
            return require_owner(request)
        return None
