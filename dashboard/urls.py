from django.urls import path
from . import views

urlpatterns = [
    # Main Dashboard & Authentication Routes
    path('', views.dashboard_home, name='dashboard_home'),
    path('login/', views.login_view, name='login_view'),
    path('logout/', views.logout_view, name='logout_view'),
    
    # Module 3: Task Management CRUD Routes
    path('tasks/', views.task_list, name='task_list'),
    path('tasks/create/', views.task_create, name='task_create'),
    path('tasks/<int:pk>/update/', views.task_update, name='task_update'),
    path('tasks/<int:pk>/delete/', views.task_delete, name='task_delete'),
]