import json
from datetime import timedelta

from allauth.socialaccount.models import SocialAccount
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import User
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .forms import TaskForm
from .models import Task, UserProfile, UserSettings


# ==========================================
# AUTHENTICATION VIEWS
# ==========================================
def login_view(request):
    if request.user.is_authenticated:
        return redirect('workspace_hub')

    if request.method == 'POST':
        action = request.POST.get('action')

        # Handle Sign In
        if action == 'login':
            raw_input = request.POST.get('email', '').strip()
            password = request.POST.get('password')

            # 1. Search by BOTH email AND username simultaneously
            user_obj = (
                User.objects.filter(email__iexact=raw_input).first()
                or User.objects.filter(username__iexact=raw_input).first()
            )

            if user_obj:
                # 2. Check if linked to Google OR missing a usable password
                is_google = SocialAccount.objects.filter(user=user_obj, provider='google').exists()
                has_no_pass = not user_obj.has_usable_password()

                if is_google or has_no_pass:
                    messages.error(
                        request,
                        "This account was created with Google. Please click 'Continue with Google' to sign in.",
                    )
                    return render(request, 'dashboard/auth.html')

                # 3. Standard local user login check
                user = authenticate(request, username=user_obj.username, password=password)
                if user is not None:
                    login(request, user)
                    return redirect('workspace_hub')

            messages.error(request, 'Invalid email/username or password.')
            return render(request, 'dashboard/auth.html')

        # Handle Sign Up
        elif action == 'register':
            username = request.POST.get('username', '').strip()
            email = request.POST.get('email', '').strip()
            password = request.POST.get('password')

            if User.objects.filter(username__iexact=username).exists():
                messages.error(request, 'Username already taken.')
            else:
                existing_email_user = User.objects.filter(email__iexact=email).first()
                if existing_email_user:
                    is_google = SocialAccount.objects.filter(user=existing_email_user, provider='google').exists()

                    if is_google or not existing_email_user.has_usable_password():
                        messages.error(
                            request,
                            "An account with this email exists via Google. Please sign in with Google.",
                        )
                    else:
                        messages.error(request, 'Email already registered.')
                else:
                    user = User.objects.create_user(username=username, email=email, password=password)
                    user.backend = 'django.contrib.auth.backends.ModelBackend'

                    login(request, user)
                    return redirect('workspace_hub')

            return render(request, 'dashboard/auth.html')

    return render(request, 'dashboard/auth.html')


def logout_view(request):
    logout(request)
    return redirect('login_view')


# ==========================================
# QUICK STARTUP PAGE, MAIN DASHBOARD & ACCOUNT
# ==========================================
@login_required
def workspace_hub(request):
    return render(request, 'dashboard/workspace.html')


@login_required
def dashboard_home(request):
    return render(request, 'dashboard/index.html')


@login_required
def notifications_page(request):
    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    user_settings, _ = UserSettings.objects.get_or_create(user=request.user)

    today = timezone.localdate()
    reminder_cutoff = today + timedelta(days=user_settings.task_reminder_days)
    alerts = []

    if profile.push_notifications:
        due_tasks = (
            Task.objects.filter(
                user=request.user,
                deadline__isnull=False,
            )
            .exclude(status__iexact='Completed')
            .exclude(status__iexact='Done')
            .order_by('deadline')
        )

        for task in due_tasks:
            task_date = task.deadline.date() if hasattr(task.deadline, 'date') else task.deadline
            if task_date <= reminder_cutoff:
                days_left = (task_date - today).days
                if days_left < 0:
                    due_text = f"Overdue by {abs(days_left)} day(s)"
                    priority = "urgent"
                elif days_left == 0:
                    due_text = "Due today"
                    priority = "urgent"
                else:
                    due_text = f"Due in {days_left} day(s)"
                    priority = "warning"

                subject_prefix = f"[{task.subject}] " if task.subject else ""
                alerts.append({
                    "id": f"task-{task.pk}",
                    "category": "tasks",
                    "priority": priority,
                    "icon": "fa-solid fa-list-check",
                    "badge": f"{task.priority} Priority Task" if task.priority else "Task Deadline",
                    "title": f"{subject_prefix}{task.title}",
                    "message": f"{due_text} ({task_date.strftime('%d %b %Y')}) • Status: {task.status}.",
                    "action_url": "task_list",
                    "action_label": "View Tasks",
                })

    context = {
        "alerts": alerts,
        "push_enabled": profile.push_notifications,
        "total_count": len(alerts),
        "urgent_count": sum(1 for a in alerts if a["priority"] == "urgent"),
        "warning_count": sum(1 for a in alerts if a["priority"] == "warning"),
        "info_count": sum(1 for a in alerts if a["priority"] == "info"),
    }
    return render(request, 'dashboard/notifications.html', context)


@login_required
def profile_page(request):
    profile, _ = UserProfile.objects.get_or_create(
        user=request.user,
        defaults={
            'full_name': request.user.get_full_name() or request.user.username.title()
        },
    )

    if request.method == 'POST':
        action = request.POST.get('action')

        # 1. Update Personal Info + Sync Django User Name
        if action == 'update_info':
            full_name = request.POST.get('full_name', '').strip()
            dob = request.POST.get('date_of_birth', '').strip()
            about_me = request.POST.get('about_me', '').strip()

            profile.full_name = full_name
            profile.date_of_birth = dob if dob else None
            profile.about_me = about_me
            profile.save()

            if full_name:
                parts = full_name.split(' ', 1)
                request.user.first_name = parts[0]
                request.user.last_name = parts[1] if len(parts) > 1 else ''
                request.user.save(update_fields=['first_name', 'last_name'])

            messages.success(request, 'Profile updated successfully!')
            return redirect('profile_page')

        # 2. Update Avatar Photo
        elif action == 'update_avatar' and request.FILES.get('avatar'):
            profile.avatar = request.FILES['avatar']
            profile.save()
            messages.success(request, 'Profile picture updated!')
            return redirect('profile_page')

        # 3. Instant AJAX Toggle for Theme & Notifications
        elif action == 'update_preferences':
            if 'theme' in request.POST and request.POST.get('theme') in ('light', 'dark'):
                profile.theme_preference = request.POST.get('theme')
            if 'email_notifications' in request.POST:
                profile.email_notifications = request.POST.get('email_notifications') == 'true'
            if 'push_notifications' in request.POST:
                profile.push_notifications = request.POST.get('push_notifications') == 'true'
            profile.save()
            return JsonResponse({'status': 'ok', 'theme': profile.theme_preference})

    return render(request, 'dashboard/profile.html', {'profile': profile})


@login_required
def settings_page(request):
    user_settings, _ = UserSettings.objects.get_or_create(user=request.user)
    password_form = PasswordChangeForm(request.user)

    if request.method == 'POST':
        action = request.POST.get('action')

        # 1. Save Workspace & Module Rules
        if action == 'update_workspace':
            user_settings.currency = request.POST.get('currency', 'MYR')
            budget = request.POST.get('monthly_budget_limit', '1500').strip()
            user_settings.monthly_budget_limit = float(budget) if budget else 1500.00
            user_settings.task_reminder_days = int(request.POST.get('task_reminder_days', 3))
            user_settings.sub_reminder_days = int(request.POST.get('sub_reminder_days', 5))
            user_settings.auto_archive_tasks = request.POST.get('auto_archive_tasks') == 'on'
            user_settings.use_24h_time = request.POST.get('use_24h_time') == 'on'
            user_settings.save()
            messages.success(request, 'Workspace settings saved.')
            return redirect('settings_page')

        # 2. Change Password (for non-Google accounts)
        elif action == 'change_password':
            password_form = PasswordChangeForm(request.user, request.POST)
            if password_form.is_valid():
                user = password_form.save()
                update_session_auth_hash(request, user)
                messages.success(request, 'Password updated successfully!')
                return redirect('settings_page')
            else:
                for field_errors in password_form.errors.values():
                    for error in field_errors:
                        messages.error(request, error)

        # 3. Delete Account Permanently
        elif action == 'delete_account':
            confirm_username = request.POST.get('confirm_username', '').strip()
            if confirm_username == request.user.username:
                user = request.user
                logout(request)
                user.delete()
                return redirect('login_view')
            else:
                messages.error(request, 'Username did not match. Account was not deleted.')
                return redirect('settings_page')

    google_connected = request.user.socialaccount_set.filter(provider='google').exists()

    return render(request, 'dashboard/settings.html', {
        'user_settings': user_settings,
        'password_form': password_form,
        'google_connected': google_connected,
        'has_usable_password': request.user.has_usable_password(),
    })


@login_required
def export_user_data(request):
    tasks = list(
        Task.objects.filter(user=request.user).values(
            'title', 'subject', 'priority', 'status', 'deadline', 'estimated_hours'
        )
    )
    payload = {
        'account': {
            'username': request.user.username,
            'email': request.user.email,
            'date_joined': request.user.date_joined.isoformat(),
        },
        'tasks': tasks,
    }
    response = HttpResponse(
        json.dumps(payload, indent=2, default=str),
        content_type='application/json',
    )
    response['Content-Disposition'] = f'attachment; filename="lifeflow_backup_{request.user.username}.json"'
    return response

# ==========================================
# 6 MODULE PAGES
# ==========================================
@login_required
def finance_page(request):
    return render(request, 'dashboard/finance.html', {'module_title': 'Module 1: Finance'})


@login_required
def fitness_page(request):
    return render(request, 'dashboard/fitness.html', {'module_title': 'Module 2: Fitness'})


@login_required
def task_page(request):
    return render(request, 'dashboard/tasks.html', {'module_title': 'Module 3: Tasks'})


@login_required
def mood_page(request):
    return render(request, 'dashboard/mood.html', {'module_title': 'Module 4: Mood'})


@login_required
def habit_page(request):
    return render(request, 'dashboard/habits.html', {'module_title': 'Module 5: Habits'})


@login_required
def subscription_page(request):
    return render(request, 'dashboard/subscriptions.html', {'module_title': 'Module 6: Subscriptions'})


# ==========================================
# MODULE 3: TASK MANAGEMENT CRUD VIEWS
# ==========================================
@login_required
def task_list(request):
    tasks = Task.objects.filter(user=request.user)
    return render(request, 'dashboard/task_list.html', {'tasks': tasks})


@login_required
def task_create(request):
    if request.method == 'POST':
        form = TaskForm(request.POST)
        if form.is_valid():
            task = form.save(commit=False)
            task.user = request.user
            task.save()
            return redirect('task_list')
    else:
        form = TaskForm()
    return render(request, 'dashboard/task_form.html', {'form': form, 'title': 'New Task'})


@login_required
def task_update(request, pk):
    task = get_object_or_404(Task, pk=pk, user=request.user)
    if request.method == 'POST':
        form = TaskForm(request.POST, instance=task)
        if form.is_valid():
            form.save()
            return redirect('task_list')
    else:
        form = TaskForm(instance=task)
    return render(request, 'dashboard/task_form.html', {'form': form, 'title': 'Edit Task'})


@login_required
def task_delete(request, pk):
    task = get_object_or_404(Task, pk=pk, user=request.user)
    if request.method == 'POST':
        task.delete()
        return redirect('task_list')
    return render(request, 'dashboard/task_confirm_delete.html', {'task': task})