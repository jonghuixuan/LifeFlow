from django.urls import path
from . import views

urlpatterns = [
    # Main Dashboard & Authentication Routes
    path('search/', views.global_search, name='global_search'),
    path('', views.workspace_hub, name='workspace_hub'),
    path('home/', views.dashboard_home, name='dashboard_home'),
    path('login/', views.login_view, name='login_view'),
    path('notifications/', views.notifications_page, name='notifications_page'),
    path('profile/', views.profile_page, name='profile_page'),
    path('settings/', views.settings_page, name='settings_page'),
    path('settings/export/', views.export_user_data, name='export_user_data'),
    path('logout/', views.logout_view, name='logout_view'),

    # Module Pages Routes
    path('finance/', views.finance_page, name='finance_page'),

    path('mood/', views.mood_page, name='mood_page'),
    path('mood/<int:pk>/edit/', views.edit_mood_entry, name='edit_mood_entry'),
    path('mood/<int:pk>/delete/', views.delete_mood_entry, name='delete_mood_entry'),

    path('habits/', views.habit_page, name='habit_page'),
    path('habits/add/', views.add_habit, name='add_habit'),
    path('habits/<int:pk>/toggle/', views.toggle_habit_checkin, name='toggle_habit_checkin'),
    path('habits/<int:pk>/edit/', views.edit_habit, name='edit_habit'),
    path('habits/<int:pk>/delete/', views.delete_habit, name='delete_habit'),

    # Module 3: Tasks Kanban & Sync API
    path('tasks/', views.task_page, name='task_page'),
    path('tasks/sync/', views.sync_tasks_api, name='sync_tasks_api'),
    path('tasks/<int:pk>/toggle/', views.toggle_task_status, name='toggle_task_status'),

    # Module 2: Health & Fitness Routes
    path('fitness/', views.fitness_page, name='fitness_page'),
    path('fitness/add-log/', views.add_fitness_log, name='add_fitness_log'),
    path('fitness/<int:pk>/edit/', views.edit_fitness_log, name='edit_fitness_log'),
    path('fitness/<int:pk>/delete/', views.delete_fitness_log, name='delete_fitness_log'),
    path('fitness/water/add/', views.add_water_intake, name='add_water_intake'),
    path('fitness/metrics/update/', views.update_health_metrics, name='update_health_metrics'),

    # Module 6: Subscription Manager Routes
    path('subscriptions/', views.subscription_page, name='subscription_page'),
    path('subscriptions/add/', views.add_subscription, name='add_subscription'),
    path('subscriptions/<int:pk>/edit/', views.edit_subscription, name='edit_subscription'),
    path('subscriptions/<int:pk>/delete/', views.delete_subscription, name='delete_subscription'),
]