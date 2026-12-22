from django.urls import path

from .views import ChecklistView, InspectionDetailView, InspectionListCreateView

urlpatterns = [
    path('checklists/<uuid:agreement_id>/<str:phase>/', ChecklistView.as_view()),
    path('', InspectionListCreateView.as_view()),
    path('<uuid:id>/', InspectionDetailView.as_view()),
]
