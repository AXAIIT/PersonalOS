from django.conf import settings
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import include, path, re_path
from django.views.static import serve
from wagtail.admin import urls as wagtail_urls

from portal import desk, finance, paper_views, public, recipe_views, recipe_workbench, sync
from portal.forms import AdminLoginForm


def static_asset(request, path):
    return serve(request, path, document_root=settings.STATIC_ROOT)


urlpatterns = [
    path("", public.home, name="home"), path("health/", public.health),
    path("papers/", paper_views.index, name="papers"),
    path("papers/diagram/", public.paper_diagram, name="paper-diagram"),
    path("papers/<uuid:key>/", paper_views.detail, name="paper-detail"),
    path("recipes/", recipe_views.listing, name="recipes"),
    path("recipes/plan/", recipe_workbench.plan, name="recipe-front-plan"),
    path("recipes/shopping/", recipe_workbench.shopping, name="recipe-front-shopping"),
    path("recipes/<uuid:key>/", recipe_views.detail, name="recipe-detail"),
    path("finance/", finance.overview, name="finance"),
    path("finance/market/", finance.market_home, name="finance-market-home"),
    path("finance/strategy/", finance.strategy, name="finance-strategy"),
    path("finance/strategy/<slug:slug>/", finance.strategy_detail, name="finance-strategy-detail"),
    path("finance/paper-trading/", finance.paper_trading, name="finance-paper-trading"),
    path("finance/my/", finance.my_account, name="finance-my-account"),
    path("finance/my/binance/", finance.binance_account, name="finance-my-binance"),
    path("finance/market/<slug:market>/<str:symbol>/", finance.detail, name="finance-market"),
    path("finance/assets/tradfi/<str:symbol>/", finance.tradfi_logo, name="finance-tradfi-logo"),
    path("finance/api/v1/markets/", finance.markets_api, name="finance-api-markets"),
    path("finance/api/v1/square/", finance.square_api, name="finance-api-square"),
    path("finance/api/v1/depth/<str:symbol>/", finance.depth_api, name="finance-api-depth"),
    path("finance/api/v1/market/<slug:market>/<str:symbol>/", finance.detail_api, name="finance-api-market"),
    path("finance/api/v1/history/<slug:market>/<str:symbol>/", finance.history_api, name="finance-api-history"),
    path("files/<uuid:key>/", public.file_view, name="public-file"),
    path("admin/", desk.index, name="desk-index"),
    path("admin/content/<slug:kind>/", desk.index, name="desk-content"),
    path("admin/new/<slug:kind>/", desk.edit, name="desk-new"),
    path("admin/edit/<uuid:key>/", desk.edit, name="desk-edit"),
    path("admin/action/<uuid:key>/<slug:action>/", desk.action, name="desk-action"),
    path("admin/preview/<uuid:key>/", desk.preview, name="desk-preview"),
    path("admin/strategy-components/<slug:slug>/", desk.strategy_components_preview, name="desk-strategy-components"),
    path("admin/papers/metadata/", desk.paper_metadata, name="desk-paper-metadata"),
    path("admin/recipes/import/", recipe_views.import_recipe, name="recipe-import"),
    path("admin/recipes/import-text/", recipe_views.import_recipe_text, name="recipe-import-text"),
    path("admin/recipes/images/", recipe_views.upload_recipe_image, name="recipe-upload-image"),
    path("admin/assets/", desk.assets, name="desk-assets"),
    path("admin/assets/<uuid:key>/delete/", desk.delete_asset),
    path("admin/modules/", desk.navigation, name="desk-modules"),
    path("admin/sync/", sync.dashboard, name="desk-sync"),
    path("admin/login/", LoginView.as_view(template_name="desk/login.html",
                                          authentication_form=AdminLoginForm,
                                          extra_context={"session_hours": settings.SESSION_COOKIE_AGE // 3600}), name="desk-login"),
    path("admin/logout/", LogoutView.as_view(next_page="/"), name="desk-logout"),
    path("admin/", include(wagtail_urls)),
    path("sync/v1/info/", sync.info), path("sync/v1/changes/", sync.changes),
    path("sync/v1/inventory/", sync.inventory), path("sync/v1/push/", sync.push),
    path("sync/v1/blobs/<slug:digest>/", sync.blob),
    re_path(r"^static/(?P<path>.+)$", static_asset),
    path("<slug:kind>/", public.listing), path("<slug:kind>/<uuid:key>/", public.detail),
]
