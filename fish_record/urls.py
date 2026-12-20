"""Root URL configuration."""

from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.billing.log_views import SubscriptionLogView
from apps.billing.views import GatewayWebhookView

urlpatterns = [
    path("admin/", admin.site.urls),
    # OpenAPI schema
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    # API v1
    path("api/v1/", include("apps.accounts.urls", namespace="accounts")),
    path("api/v1/", include("apps.tenants.urls", namespace="tenants")),
    path("api/v1/", include("apps.trading.urls", namespace="trading")),
    path("api/v1/billing/", include("apps.billing.urls", namespace="billing")),
    path("api/v1/", include("apps.notifications.urls", namespace="notifications")),
    # Gateway callbacks (mock now; sslcommerz later) – signature verified in the task
    path("api/v1/webhooks/<slug:provider>/", GatewayWebhookView.as_view(), name="gateway-webhook"),
    # Staff-only HTML audit page: which subscription locked / activated
    path("billing/logs/", SubscriptionLogView.as_view(), name="subscription-logs"),
]

if settings.DEBUG:
    import debug_toolbar

    urlpatterns = [
        path("__debug__/", include(debug_toolbar.urls)),
        path("silk/", include("silk.urls", namespace="silk")),
    ] + urlpatterns
