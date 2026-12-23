"""
URL configuration for tenantplus project.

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
from django.urls import include, path

from accounts.views import ProfileView, admin_dashboard, user_directory, test_email_view
from core.health import readiness

urlpatterns = [
    path('api/health/', readiness),
    path('admin/', admin.site.urls),
    path('admin/dashboard', admin_dashboard),
    path('api/test-email/', test_email_view),
    path('api/users', user_directory),
    path('api/profile', ProfileView.as_view()),
    path('api/accounts/', include('accounts.urls')),
    path('api/properties/', include('properties.urls')),
    path('api/applications/', include('applications.urls')),
    path('api/agreements/', include('agreements.urls')),
    path('api/notices/', include('notices.urls')),
    path('api/disputes/', include('disputes.urls')),
    path('api/rent-payments/', include('rent_payments.urls')),
    path('api/maintenance/', include('maintenance.urls')),
    path('api/inspections/', include('inspections.urls')),
    path('api/utilities/', include('utilities.urls')),
    path('api/chat/', include('chat.urls')),
]

# Repair and meter photos are private. Serve them through the permission-checked
# API endpoints above, even in local development.
