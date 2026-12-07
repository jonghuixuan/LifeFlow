from django.conf import settings
from django.conf.urls.static import static
from django.conf.urls import static
from django.contrib import admin
from django.urls import path, include
from django.shortcuts import redirect
import debug_toolbar
from myproject import settings
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    path('admin/', admin.site.urls),
    path('accounts/', include('allauth.urls')),
    path('dashboard/', include('dashboard.urls')),
    path('', lambda request: redirect('login_view', permanent=False)),
    path('login/', lambda request: redirect('login_view', permanent=False)),
    path('logout/', lambda request: redirect('logout_view', permanent=False)),
    path('__debug__/', include('debug_toolbar.urls')),
    path("__reload__/", include("django_browser_reload.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)