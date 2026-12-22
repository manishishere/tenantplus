from django.urls import path

from .views import MaintenanceDetailView, MaintenanceImageView, MaintenanceListCreateView

urlpatterns = [
    path('', MaintenanceListCreateView.as_view()),
    path('images/<uuid:id>/', MaintenanceImageView.as_view(), name='maintenance-image'),
    path('<uuid:id>/', MaintenanceDetailView.as_view()),
]
