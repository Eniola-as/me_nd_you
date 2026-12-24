"""
URL configuration for me_nd_you project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.contrib import admin
from django.urls import include, path, re_path
from django.conf import settings
from django.conf.urls.static import static

import couples.urls
import game.urls
import notifications.urls
from insights.views import insights_no_slash, insights_page
from accounts.views import daily_trigger, privacy_notice, purge_trigger, rate_limited, settings_page, space_settings_page, terms_of_use

# Everything that acts on a space names it: /s/<id>/… pages and
# /api/s/<id>/… APIs (the sockets: /ws/s/<id>/…). Each view checks the
# visitor is a member of that space (couples.access.space_for).
space_urlpatterns = [
    *couples.urls.space_urlpatterns,
    *game.urls.space_urlpatterns,
    *notifications.urls.space_urlpatterns,
    path("settings/", space_settings_page, name="space_settings"),
]
space_api_urlpatterns = [
    *couples.urls.space_api_urlpatterns,
    *game.urls.space_api_urlpatterns,
    *notifications.urls.space_api_urlpatterns,
]

# The admin's own sign-in form has the same limits as the app's.
admin.site.login = rate_limited("account_login")(admin.site.login)

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path("accounts/", include("accounts.urls")),
    path("privacy/", privacy_notice, name="privacy"),
    path("terms/", terms_of_use, name="terms"),
    path("settings/", settings_page, name="settings"),
    path("internal/purge/", purge_trigger, name="purge_trigger"),
    path("internal/daily/", daily_trigger, name="daily_trigger"),
    path("insights/", insights_page, name="insights"),
    path("insights", insights_no_slash),
    re_path(r"^insights/(?P<page>people|growth|play)/$", insights_page),
    re_path(r"^insights/(?P<page>people|growth|play)$", insights_no_slash),
    path("s/<uuid:space_id>/", include(space_urlpatterns)),
    path("api/s/<uuid:space_id>/", include(space_api_urlpatterns)),
    path("", include("couples.urls")),
    path("", include("notifications.urls")),
    path("", include("game.urls")),
]

urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
