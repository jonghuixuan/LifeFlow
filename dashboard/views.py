import calendar
import json
import os
import re
from decimal import Decimal, InvalidOperation

from allauth.socialaccount.models import SocialAccount
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import User
from django.db.models import Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from google import genai
from google.genai import types
from PIL import Image, ImageOps
from .models import *
from datetime import date, datetime, time, timedelta
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

# ==========================================
# HABIT HELPER FUNCTIONS
# ==========================================
FREQUENCY_LABELS = {
    'daily': 'Daily',
    'mon': 'Every Mon',
    'tue': 'Every Tue',
    'wed': 'Every Wed',
    'thu': 'Every Thu',
    'fri': 'Every Fri',
    'sat': 'Every Sat',
    'sun': 'Every Sun',
}
WEEKDAY_CODES = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']


def is_habit_active_on(habit, target_date):
    """
    Ensures habits are only counted on or after their start_date (or created_at)
    and on their scheduled frequency day (Daily or Every Mon-Sun).
    """
    effective_start = getattr(habit, 'start_date', None)
    if not effective_start and habit.created_at:
        effective_start = (
            habit.created_at.date() if hasattr(habit.created_at, 'date') else habit.created_at
        )

    if effective_start and target_date < effective_start:
        return False

    freq = getattr(habit, 'frequency', 'daily') or 'daily'
    if freq == 'daily':
        return True

    return WEEKDAY_CODES[target_date.weekday()] == freq


def format_habit_frequency(habit):
    """
    Formats frequency for display badges (e.g., 'Daily', 'Every Mon').
    """
    freq = getattr(habit, 'frequency', None)
    if freq in FREQUENCY_LABELS:
        return FREQUENCY_LABELS[freq]
    target_days = getattr(habit, 'target_days_per_week', 7)
    return 'Daily' if target_days >= 7 else f'{target_days}x / week'


def get_habit_weekly_target(habit):
    """
    Returns scheduled check-ins per week (7 for Daily, 1 for a specific weekday).
    """
    freq = getattr(habit, 'frequency', None)
    if freq == 'daily':
        return 7
    if freq in FREQUENCY_LABELS:
        return 1
    return getattr(habit, 'target_days_per_week', 7)


def get_streak_tier(streak_days):
    """
    5-tier streak flame logic: 0, 1-6, 7-29, 30-45, 45+ days.
    """
    if streak_days <= 0:
        return {'tier': 'tier-0', 'label': 'No Streak', 'icon_name': 'flame-0.svg'}
    elif streak_days <= 6:
        return {'tier': 'tier-1-6', 'label': '1–6 Days', 'icon_name': 'flame-1-6.svg'}
    elif streak_days <= 29:
        return {'tier': 'tier-7-29', 'label': '7–29 Days', 'icon_name': 'flame-7-29.svg'}
    elif streak_days <= 45:
        return {'tier': 'tier-30-45', 'label': '30–45 Days', 'icon_name': 'flame-30-45.svg'}
    else:
        return {'tier': 'tier-45-plus', 'label': '45+ Days', 'icon_name': 'flame-45-plus.svg'}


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

            user_obj = (
                User.objects.filter(email__iexact=raw_input).first()
                or User.objects.filter(username__iexact=raw_input).first()
            )

            if user_obj:
                is_google = SocialAccount.objects.filter(user=user_obj, provider='google').exists()
                has_no_pass = not user_obj.has_usable_password()

                if is_google or has_no_pass:
                    messages.error(
                        request,
                        "This account was created with Google. Please click 'Continue with Google' to sign in.",
                    )
                    return render(request, 'dashboard/auth.html')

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
    list(messages.get_messages(request))
    logout(request)
    return redirect('login_view')


# ==========================================
# QUICK STARTUP PAGE, MAIN DASHBOARD & ACCOUNT
# ==========================================
@login_required
def workspace_hub(request):
    return render(request, 'dashboard/workspace.html')


@never_cache
@login_required
def dashboard_home(request):
    today = timezone.localdate()
    user_settings, _ = UserSettings.objects.get_or_create(user=request.user)
    default_currency = (getattr(user_settings, 'currency', 'MYR') or 'MYR').upper()
    currency_symbol = CURRENCY_SYMBOLS.get(default_currency, default_currency)

    # 1. Finance: Total Balance & Current Month Weekly Series
    transactions = list(Transaction.objects.filter(user=request.user))
    total_income = Decimal('0.00')
    total_expense = Decimal('0.00')

    month_start = today.replace(day=1)
    month_net = Decimal('0.00')
    monthly_income_series = [0.0, 0.0, 0.0, 0.0]
    monthly_expense_series = [0.0, 0.0, 0.0, 0.0]

    for tx in transactions:
        amt = Decimal(str(tx.amount))
        tx_date = tx.date.date() if hasattr(tx.date, 'date') else tx.date
        week_idx = min((tx_date.day - 1) // 7, 3)

        if tx.transaction_type == 'income':
            total_income += amt
            if tx_date >= month_start:
                month_net += amt
                monthly_income_series[week_idx] += float(amt)
        else:
            total_expense += amt
            if tx_date >= month_start:
                month_net -= amt
                monthly_expense_series[week_idx] += float(amt)

    net_balance = total_income - total_expense
    total_balance_str = (
        f"-{currency_symbol} {abs(net_balance):,.2f}"
        if net_balance < 0
        else f"{currency_symbol} {net_balance:,.2f}"
    )
    balance_trend = (
        f"{'+' if month_net >= 0 else '-'}{currency_symbol} {abs(month_net):,.2f} this month"
        if transactions
        else None
    )

    # 2. Habits: Today's Active Habits & Full-Completion Streak
    user_habits = list(Habit.objects.filter(user=request.user).order_by('created_at', 'id'))
    done_today_ids = set(
        HabitCheckin.objects.filter(
            habit__user=request.user,
            date=today,
            completed=True,
        ).values_list('habit_id', flat=True)
    )

    todays_habits = []
    for h in user_habits:
        if is_habit_active_on(h, today):
            h.is_completed_today = h.pk in done_today_ids
            todays_habits.append(h)

    today_habit_total = len(todays_habits)
    today_habit_done = sum(1 for h in todays_habits if h.is_completed_today)

    all_checkins = HabitCheckin.objects.filter(
        habit__user=request.user,
        completed=True,
        date__lte=today,
    ).values_list('habit_id', 'date')

    checkins_by_date = {}
    for h_id, c_date in all_checkins:
        checkins_by_date.setdefault(c_date, set()).add(h_id)

    habit_streak = 0
    if user_habits:
        earliest_start = min(h.start_date for h in user_habits)
        check_day = today
        while check_day >= earliest_start:
            active_on_day = [h for h in user_habits if is_habit_active_on(h, check_day)]
            if not active_on_day:
                check_day -= timedelta(days=1)
                continue
            done_ids = checkins_by_date.get(check_day, set())
            if all(h.pk in done_ids for h in active_on_day):
                habit_streak += 1
                check_day -= timedelta(days=1)
            elif check_day == today:
                check_day -= timedelta(days=1)
            else:
                break

    # 3. Tasks: KPI Counts & Upcoming Tasks Widget
    all_tasks = list(Task.objects.filter(user=request.user).order_by('deadline', '-pk'))
    open_tasks = [t for t in all_tasks if t.status != 'DONE']
    done_tasks_count = len(all_tasks) - len(open_tasks)

    # Sort open tasks by earliest deadline (tasks without deadlines go last)
    open_tasks.sort(
        key=lambda t: (
            t.deadline is None,
            timezone.localtime(t.deadline).date() if t.deadline else date.max,
            -t.pk,
        )
    )
    upcoming_tasks = open_tasks[:3]
    urgent_task_count = sum(1 for t in open_tasks if (t.priority or '').upper() == 'HIGH')

    task_count = f"{len(open_tasks)} Active" if all_tasks else None
    task_trend = f"{done_tasks_count} completed" if all_tasks else None

    # 4. Mood: Weekly Average & Mon-Sun Trend Series
    week_monday = today - timedelta(days=today.weekday())
    week_sunday = week_monday + timedelta(days=6)
    weekly_mood_entries = list(
        MoodEntry.objects.filter(
            user=request.user,
            date__gte=week_monday,
            date__lte=week_sunday,
        )
    )

    mood_by_weekday = {e.date.weekday(): e.mood_rating for e in weekly_mood_entries}
    weekly_mood_series = [mood_by_weekday.get(i, None) for i in range(7)]

    if weekly_mood_entries:
        avg_mood = round(
            sum(e.mood_rating for e in weekly_mood_entries) / len(weekly_mood_entries), 1
        )
        latest_week_entry = max(weekly_mood_entries, key=lambda e: e.date)
        mood_trend = f"{latest_week_entry.sentiment_label} tone"
    else:
        avg_mood = None
        mood_trend = None

    context = {
        'total_balance': total_balance_str if transactions else None,
        'balance_trend': balance_trend,
        'balance_negative': net_balance < 0,
        'monthly_income_series': json.dumps([round(v, 2) for v in monthly_income_series]),
        'monthly_expense_series': json.dumps([round(v, 2) for v in monthly_expense_series]),
        'task_count': task_count,
        'task_trend': task_trend,
        'upcoming_tasks': upcoming_tasks,
        'urgent_task_count': urgent_task_count,
        'todays_habits': todays_habits,
        'today_habit_done': today_habit_done,
        'today_habit_total': today_habit_total,
        'habit_streak': habit_streak,
        'avg_mood': avg_mood,
        'mood_trend': mood_trend,
        'weekly_mood_series': json.dumps(weekly_mood_series),
    }
    return render(request, 'dashboard/index.html', context)


@login_required
def global_search(request):
    q = (request.GET.get('q') or '').strip()
    if not q:
        return JsonResponse({'query': q, 'results': []})

    results = []

    for t in (
        Task.objects.filter(user=request.user, title__icontains=q)[:4]
        | Task.objects.filter(user=request.user, subject__icontains=q)[:4]
    ):
        results.append({
            'module': 'Tasks',
            'title': t.title,
            'subtitle': t.subject or t.get_status_display(),
            'url': reverse('task_page'),
        })

    for h in Habit.objects.filter(user=request.user, name__icontains=q)[:4]:
        results.append({
            'module': 'Habits',
            'title': h.name,
            'subtitle': format_habit_frequency(h),
            'url': reverse('habit_page'),
        })

    for m in (
        MoodEntry.objects.filter(user=request.user, journal_text__icontains=q)
        .order_by('-date')[:4]
    ):
        results.append({
            'module': 'Mood',
            'title': m.date.strftime('%b %d, %Y'),
            'subtitle': m.journal_text[:70],
            'url': f"{reverse('mood_page')}?date={m.date.isoformat()}",
        })

    for tx in (
        Transaction.objects.filter(user=request.user, title__icontains=q).order_by('-date')[:4]
        | Transaction.objects.filter(user=request.user, category__icontains=q).order_by('-date')[:4]
    ):
        results.append({
            'module': 'Finance',
            'title': tx.title,
            'subtitle': f"{tx.category} • {tx.amount}",
            'url': reverse('finance_page'),
        })

    for f in (
        FitnessLog.objects.filter(user=request.user, activity_name__icontains=q)
        .order_by('-date')[:4]
    ):
        results.append({
            'module': 'Fitness',
            'title': f.activity_name,
            'subtitle': f"{f.duration_minutes} mins • {f.calories_burned} kcal",
            'url': reverse('fitness_page'),
        })

    for s in Subscription.objects.filter(
        user=request.user, is_active=True, service_name__icontains=q
    )[:4]:
        results.append({
            'module': 'Subscriptions',
            'title': s.service_name,
            'subtitle': f"{s.currency} {s.cost} / {s.billing_cycle.lower()}",
            'url': reverse('subscription_page'),
        })

    seen = set()
    unique_results = []
    for item in results:
        key = (item['module'], item['title'], item['url'])
        if key not in seen:
            seen.add(key)
            unique_results.append(item)

    return JsonResponse({'query': q, 'results': unique_results[:12]})


@login_required
def notifications_page(request):
    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    user_settings, _ = UserSettings.objects.get_or_create(user=request.user)

    today = timezone.localdate()
    reminder_cutoff = today + timedelta(days=user_settings.task_reminder_days)
    alerts = []

    if profile.push_notifications:
        # 1. Task Deadline Alerts
        due_tasks = (
            Task.objects.filter(
                user=request.user,
                deadline__isnull=False,
            )
            .exclude(status='DONE')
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
                    "action_url": "task_page",
                    "action_label": "View Tasks",
                })

        # 2. Scheduled Habit Reminders
        habits = list(Habit.objects.filter(user=request.user))
        for habit in habits:
            if getattr(habit, 'reminder_enabled', False):
                time_label = (
                    habit.reminder_time.strftime('%I:%M %p')
                    if getattr(habit, 'reminder_time', None)
                    else 'Scheduled'
                )
                freq_label = format_habit_frequency(habit)
                alerts.append({
                    "id": f"habit-reminder-{habit.pk}",
                    "category": "habits",
                    "priority": "info",
                    "icon": "fa-solid fa-bell",
                    "badge": f"Habit Reminder • {freq_label}",
                    "title": habit.name,
                    "message": f"Scheduled reminder at {time_label} ({freq_label}).",
                    "action_url": "habit_page",
                    "action_label": "Go to Habits",
                })

        # 3. Proactive Habit Streak-at-Risk Alerts
        todays_habits = [h for h in habits if is_habit_active_on(h, today)]
        if todays_habits:
            completed_today_ids = set(
                HabitCheckin.objects.filter(
                    habit__user=request.user,
                    date=today,
                    completed=True,
                ).values_list('habit_id', flat=True)
            )
            uncompleted = [h for h in todays_habits if h.pk not in completed_today_ids]
            if uncompleted:
                alerts.append({
                    "id": "habits-today",
                    "category": "habits",
                    "priority": "warning",
                    "icon": "fa-solid fa-fire",
                    "badge": "Habit Streak Reminder",
                    "title": f"{len(uncompleted)} habit(s) remaining today",
                    "message": "Complete today's habits before midnight to keep your streak alive.",
                    "action_url": "habit_page",
                    "action_label": "Go to Habits",
                })

        # 4. Upcoming & Overdue Subscription Alerts
        sub_window = getattr(user_settings, 'sub_reminder_days', 5) or 5
        active_subs = Subscription.objects.filter(
            user=request.user,
            is_active=True,
        ).order_by('next_billing_date')

        for sub in active_subs:
            days_left = (sub.next_billing_date - today).days
            if days_left <= sub_window:
                sub_curr = (getattr(sub, 'currency', '') or user_settings.currency or 'MYR').upper()
                sym = CURRENCY_SYMBOLS.get(sub_curr, sub_curr)
                if days_left < 0:
                    due_text = f"Overdue by {abs(days_left)} day(s)"
                    priority = "urgent"
                elif days_left == 0:
                    due_text = "Due today"
                    priority = "urgent"
                else:
                    due_text = f"Due in {days_left} day(s)"
                    priority = "warning"

                alerts.append({
                    "id": f"sub-{sub.pk}",
                    "category": "subscriptions",
                    "priority": priority,
                    "icon": "fa-solid fa-credit-card",
                    "badge": f"Subscription • {sub.get_billing_cycle_display()}",
                    "title": f"{sub.service_name} ({sym} {sub.cost:.2f})",
                    "message": f"{due_text} ({sub.next_billing_date.strftime('%d %b %Y')}).",
                    "action_url": "subscription_page",
                    "action_label": "View Subscriptions",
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


@never_cache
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

        elif action == 'update_avatar' and request.FILES.get('avatar'):
            profile.avatar = request.FILES['avatar']
            profile.save()
            messages.success(request, 'Profile picture updated!')
            return redirect('profile_page')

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
    profile = UserProfile.objects.filter(user=request.user).first()
    user_settings = UserSettings.objects.filter(user=request.user).first()

    # Module 1: Finance
    transactions = list(
        Transaction.objects.filter(user=request.user)
        .order_by('-date', '-pk')
        .values('transaction_type', 'title', 'category', 'amount', 'date')
    )

    # Module 2: Health & Fitness
    health_metrics = list(
        HealthMetric.objects.filter(user=request.user)
        .order_by('-date')
        .values('date', 'weight_kg', 'water_intake_ml', 'target_water_ml')
    )
    fitness_logs = list(
        FitnessLog.objects.filter(user=request.user)
        .order_by('-date', '-pk')
        .values('activity_name', 'duration_minutes', 'calories_burned', 'date')
    )

    # Module 3: Tasks
    tasks = list(
        Task.objects.filter(user=request.user)
        .order_by('deadline', '-pk')
        .values('title', 'subject', 'description', 'priority', 'status', 'deadline', 'total_focus_seconds')
    )

    # Module 4: Mood & Sentiment
    mood_entries = list(
        MoodEntry.objects.filter(user=request.user)
        .order_by('-date')
        .values(
            'date',
            'mood_rating',
            'stress_level',
            'anxiety_level',
            'journal_text',
            'sentiment_polarity',
            'sentiment_label',
        )
    )

    # Module 5: Habits & Check-ins
    habits = list(
        Habit.objects.filter(user=request.user)
        .order_by('pk')
        .values('id', 'name', 'frequency', 'start_date', 'reminder_enabled', 'reminder_time', 'created_at')
    )
    habit_checkins = list(
        HabitCheckin.objects.filter(habit__user=request.user, completed=True)
        .order_by('-date')
        .values('habit__name', 'date', 'completed')
    )

    # Module 6: Subscriptions
    subscriptions = list(
        Subscription.objects.filter(user=request.user)
        .order_by('next_billing_date', 'pk')
        .values('service_name', 'cost', 'currency', 'billing_cycle', 'next_billing_date', 'is_active')
    )

    payload = {
        'exported_at': timezone.now().isoformat(),
        'account': {
            'username': request.user.username,
            'email': request.user.email,
            'full_name': profile.full_name if profile else request.user.get_full_name(),
            'date_of_birth': profile.date_of_birth if profile else None,
            'about_me': profile.about_me if profile else '',
            'date_joined': request.user.date_joined.isoformat(),
        },
        'settings': {
            'currency': user_settings.currency if user_settings else 'MYR',
            'monthly_budget_limit': user_settings.monthly_budget_limit if user_settings else 1500.00,
            'task_reminder_days': user_settings.task_reminder_days if user_settings else 3,
            'sub_reminder_days': user_settings.sub_reminder_days if user_settings else 5,
            'auto_archive_tasks': user_settings.auto_archive_tasks if user_settings else False,
            'use_24h_time': user_settings.use_24h_time if user_settings else False,
        },
        'finance_transactions': transactions,
        'health_metrics': health_metrics,
        'fitness_logs': fitness_logs,
        'tasks': tasks,
        'mood_entries': mood_entries,
        'habits': habits,
        'habit_checkins': habit_checkins,
        'subscriptions': subscriptions,
    }

    response = HttpResponse(
        json.dumps(payload, indent=2, default=str),
        content_type='application/json',
    )
    response['Content-Disposition'] = f'attachment; filename="lifeflow_backup_{request.user.username}.json"'
    return response


# ==========================================
# MODULE 1: FINANCE
# ==========================================
FINANCE_EXPENSE_CATEGORIES = [
    'Daily Uses',
    'Food & Beverage',
    'Entertainment',
    'Bills & Utilities',
    'Subscription',
    'Health',
    'Vehicle Expense',
    'Others',
]

RECEIPT_ERROR_MESSAGES = {
    'blurry': 'Receipt image is too blurry to read. Please upload a clearer, sharper photo.',
    'destroyed': 'Receipt appears torn, crumpled, faded, or damaged. Please enter details manually.',
    'cropped': 'Part of the receipt (merchant or total) is cut off. Please capture the full receipt.',
    'low_light': 'Receipt photo is too dark or washed out by glare. Please retake in better lighting.',
    'not_receipt': 'No receipt detected in this image. Please upload a valid receipt photo.',
    'unreadable': 'Could not read receipt details (blurry, damaged, or faded). Please fill in manually.',
}

_EASYOCR_READER = None


def get_easyocr_reader():
    global _EASYOCR_READER
    if _EASYOCR_READER is None:
        import easyocr
        _EASYOCR_READER = easyocr.Reader(['en'], gpu=False, verbose=False)
    return _EASYOCR_READER


def _prepare_receipt_image(uploaded_file, max_dim=1800):
    img = ImageOps.exif_transpose(Image.open(uploaded_file)).convert('RGB')
    if max(img.size) > max_dim:
        img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    return img


def _check_image_quality(img):
    """Basic brightness & sharpness check before running local OCR."""
    try:
        import numpy as np
        gray = np.asarray(img.convert('L'), dtype=np.float32)
        mean_brightness = float(gray.mean())
        if mean_brightness < 35 or mean_brightness > 248:
            return 'low_light'

        laplacian = (
            gray[:-2, 1:-1]
            + gray[2:, 1:-1]
            + gray[1:-1, :-2]
            + gray[1:-1, 2:]
            - 4.0 * gray[1:-1, 1:-1]
        )
        if float(laplacian.var()) < 18.0:
            return 'blurry'
    except Exception:
        pass
    return None


def parse_receipt_with_gemini(uploaded_file, fallback_date):
    api_key = os.environ.get('GEMINI_API_KEY')
    if not api_key:
        return None

    client = genai.Client(api_key=api_key)
    img = _prepare_receipt_image(uploaded_file, max_dim=1800)

    prompt = f"""
    Inspect this image and extract receipt details if it is a readable receipt.
    Do NOT use any filename—extract strictly from the image itself.

    First check if the image can be read reliably:
    - If the text is out of focus or motion-blurred, set "readable": false and "reason": "blurry".
    - If the receipt paper is torn, shredded, crumpled, stained, ink-faded, or physically destroyed so key text is missing, set "readable": false and "reason": "destroyed".
    - If the merchant header or total amount is cut off outside the frame, set "readable": false and "reason": "cropped".
    - If the image is too dark, shadowed, or overexposed/glaring to read, set "readable": false and "reason": "low_light".
    - If the image is NOT a receipt or invoice (e.g., selfie, scenery, random object, blank screen), set "readable": false and "reason": "not_receipt".

    Return ONLY valid JSON with these exact keys:
    - "readable": boolean (true if at least the merchant name OR total amount can be read, false otherwise)
    - "reason": string ("ok" if readable, otherwise one of: "blurry", "destroyed", "cropped", "low_light", "not_receipt", "unreadable")
    - "title": Merchant, restaurant, or store name shown on the receipt (string, e.g., "McDonald's", "Lotus's", "99 Speedmart", or "" if unreadable)
    - "amount": Final total paid as a number (e.g., 24.50, or 0 if unreadable)
    - "category": Closest match from {json.dumps(FINANCE_EXPENSE_CATEGORIES)}
    - "date": Receipt date in YYYY-MM-DD format (use "{fallback_date.isoformat()}" if unreadable)
    """

    response = client.models.generate_content(
        model='gemini-2.5-flash',
        contents=[img, prompt],
        config=types.GenerateContentConfig(
            response_mime_type='application/json',
            temperature=0.1,
            thinking_config=types.ThinkingConfig(thinking_budget=0),
        ),
    )
    return json.loads(response.text)


def _extract_merchant_from_ocr(ocr_results):
    """
    Sorts EasyOCR (bbox, text, conf) detections top-to-bottom and picks
    the merchant/store header while ignoring receipt metadata and addresses.
    """
    if not ocr_results:
        return ''

    sorted_boxes = sorted(ocr_results, key=lambda item: min(pt[1] for pt in item[0]))

    for _, text, _ in sorted_boxes:
        m = re.search(r'(?:store\s*name|merchant|outlet)\s*[:\-]\s*(.+)', text, re.IGNORECASE)
        if m and len(m.group(1).strip()) >= 2:
            return m.group(1).strip()

    skip_pattern = re.compile(
        r'^(tax\s*invoice|official\s*receipt|receipt|invoice|cash\s*bill|welcome|thank\s*you|'
        r'gst|sst|reg\s*no|co\s*no|company\s*no|tel|fax|date|time|cashier|table|order|no\.?|'
        r'lot\s*\d+|jalan|jln|lorong|taman|bandar|persiaran|lebuh|level|floor|blok|block|'
        r'kuala\s*lumpur|selangor|penang|johor|malaysia|\d{5})\b',
        re.IGNORECASE,
    )

    for _, text, conf in sorted_boxes[:10]:
        clean = re.sub(r'\s+', ' ', text).strip(" :;-_*#")
        if len(clean) < 2 or conf < 0.25:
            continue
        if re.fullmatch(r'[\d\s\-/+.:RMrm$]+', clean):
            continue
        if skip_pattern.search(clean):
            continue
        clean = re.sub(r'\s*\(?\d{5,}-[A-Za-z0-9]+\)?$', '', clean).strip()
        if len(clean) >= 2:
            return clean

    return ''


def parse_receipt_locally(uploaded_file, fallback_date):
    """Fallback local OCR parser when GEMINI_API_KEY is not configured or unavailable."""
    try:
        import numpy as np

        img = _prepare_receipt_image(uploaded_file, max_dim=1800)
        quality_issue = _check_image_quality(img)
        if quality_issue:
            return {'readable': False, 'reason': quality_issue}

        reader = get_easyocr_reader()
        ocr_results = reader.readtext(np.array(img), detail=1, paragraph=False)
        if not ocr_results:
            return {'readable': False, 'reason': 'not_receipt'}

        avg_conf = sum(item[2] for item in ocr_results) / len(ocr_results)
        lines = [item[1] for item in ocr_results]
        full_text = '\n'.join(lines)
    except Exception:
        return {'readable': False, 'reason': 'unreadable'}

    # 1. Merchant Name scanned strictly from receipt text
    title = _extract_merchant_from_ocr(ocr_results)

    # 2. Total Amount (prioritize lines near TOTAL, fallback to largest RM/MYR figure)
    amount = ''
    total_line_match = re.search(
        r'(?:grand\s*total|net\s*total|total\s*payable|total\s*incl|total)\s*[:\-]?\s*(?:RM|MYR)?\s*(\d+\.\d{2})',
        full_text,
        re.IGNORECASE,
    )
    if total_line_match and Decimal(total_line_match.group(1)) > 0:
        amount = f"{Decimal(total_line_match.group(1)):.2f}"
    else:
        amounts = [
            Decimal(m)
            for m in re.findall(r'(?:RM|MYR)\s*(\d+\.\d{2})', full_text, re.IGNORECASE)
            if Decimal(m) > 0
        ]
        if amounts:
            amount = f"{max(amounts):.2f}"

    if not title and not amount:
        reason = 'blurry' if avg_conf < 0.35 else 'destroyed'
        return {'readable': False, 'reason': reason}

    # 3. Date (YYYY-MM-DD, YYYY/MM/DD, or DD/MM/YYYY)
    tx_date = fallback_date.isoformat()
    date_match = re.search(r'(20\d{2})[-/:](\d{2})[-/:](\d{2})', full_text)
    if date_match:
        tx_date = f"{date_match.group(1)}-{date_match.group(2)}-{date_match.group(3)}"
    else:
        dmy_match = re.search(r'(\d{2})[/-](\d{2})[/-](20\d{2})', full_text)
        if dmy_match:
            tx_date = f"{dmy_match.group(3)}-{dmy_match.group(2)}-{dmy_match.group(1)}"

    # 4. Category guess
    lower_txt = full_text.lower()
    if any(k in lower_txt for k in ['mcdonald', 'kfc', 'starbucks', 'cafe', 'restaurant', 'food', 'coffee', 'tea', 'kopitiam', 'mamak', 'bakery', 'sushi']):
        category = 'Food & Beverage'
    elif any(k in lower_txt for k in ['pharmacy', 'clinic', 'hospital', 'watson', 'guardian', 'dental']):
        category = 'Health'
    elif any(k in lower_txt for k in ['petronas', 'shell', 'petron', 'caltex', 'parking', 'tng', 'touch n go']):
        category = 'Vehicle Expense'
    elif any(k in lower_txt for k in ['cinema', 'gsc', 'tgv', 'plush', 'toy', 'game', 'karaoke']):
        category = 'Entertainment'
    elif any(k in lower_txt for k in ['tnb', 'tenaga', 'syabas', 'air selangor', 'unifi', 'maxis', 'celcom', 'digi']):
        category = 'Bills & Utilities'
    else:
        category = 'Daily Uses'

    return {
        'readable': True,
        'reason': 'ok',
        'title': title[:150],
        'amount': amount,
        'category': category,
        'date': tx_date,
    }


@login_required
def finance_page(request):
    today = timezone.localdate()
    user_settings, _ = UserSettings.objects.get_or_create(user=request.user)

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'set_budget':
            raw_limit = request.POST.get('budget_limit', '0').strip()
            try:
                limit_val = Decimal(raw_limit)
                if limit_val >= 0:
                    user_settings.monthly_budget_limit = limit_val
                    user_settings.save(update_fields=['monthly_budget_limit'])
                    messages.success(request, 'Monthly budget limit updated.')
            except (InvalidOperation, ValueError):
                messages.error(request, 'Invalid budget limit amount.')
            return redirect('finance_page')

        elif action == 'add_record':
            tx_type = request.POST.get('type', 'expense').strip()
            if tx_type not in ('expense', 'income'):
                tx_type = 'expense'

            raw_amount = request.POST.get('amount', '').strip()
            title = request.POST.get('title', '').strip()
            category = request.POST.get('category', 'Daily Uses').strip() or 'Daily Uses'
            date_str = request.POST.get('date', '').strip()

            try:
                amount_val = Decimal(raw_amount)
            except (InvalidOperation, ValueError):
                amount_val = Decimal('0.00')

            tx_date = today
            if date_str:
                for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d %b %Y', '%d %B %Y'):
                    try:
                        tx_date = datetime.strptime(date_str, fmt).date()
                        break
                    except ValueError:
                        continue

            if title and amount_val > 0:
                Transaction.objects.create(
                    user=request.user,
                    transaction_type=tx_type,
                    amount=amount_val,
                    title=title,
                    category=category,
                    date=tx_date,
                )
                messages.success(request, f'Added {tx_type} "{title}" ({amount_val:.2f}).')
            elif amount_val <= 0:
                messages.error(request, 'Invalid amount. Please enter an amount greater than 0.')
            return redirect('finance_page')

        elif action == 'edit_record':
            tx_id = request.POST.get('tx_id', '').strip()
            tx = get_object_or_404(Transaction, pk=tx_id, user=request.user)

            tx_type = request.POST.get('type', tx.transaction_type).strip()
            if tx_type not in ('expense', 'income'):
                tx_type = 'expense'

            raw_amount = request.POST.get('amount', '').strip()
            title = request.POST.get('title', '').strip()
            category = request.POST.get('category', tx.category).strip() or 'Daily Uses'
            date_str = request.POST.get('date', '').strip()

            try:
                amount_val = Decimal(raw_amount)
            except (InvalidOperation, ValueError):
                amount_val = Decimal('0.00')

            tx_date = tx.date.date() if hasattr(tx.date, 'date') else tx.date
            if date_str:
                for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d %b %Y', '%d %B %Y'):
                    try:
                        tx_date = datetime.strptime(date_str, fmt).date()
                        break
                    except ValueError:
                        continue

            if title and amount_val > 0:
                tx.transaction_type = tx_type
                tx.amount = amount_val
                tx.title = title
                tx.category = category
                tx.date = tx_date
                tx.save()
                messages.success(request, f'Updated "{tx.title}".')
            elif amount_val <= 0:
                messages.error(request, 'Invalid amount. Please enter an amount greater than 0.')
            return redirect('finance_page') 

        elif action == 'delete_record':
            tx_id = request.POST.get('tx_id', '').strip()
            tx = get_object_or_404(Transaction, pk=tx_id, user=request.user)
            tx.delete()
            messages.success(request, 'Transaction record deleted.')
            return redirect('finance_page')

        elif action == 'upload_receipt':
            receipt_file = request.FILES.get('receipt')
            if not receipt_file:
                return JsonResponse({
                    'ok': False,
                    'reason': 'no_file',
                    'error': 'No receipt file uploaded.',
                })

            result = {
                'title': '',
                'amount': '',
                'category': 'Daily Uses',
                'date': today.isoformat(),
            }

            try:
                parsed = None
                try:
                    parsed = parse_receipt_with_gemini(receipt_file, today)
                except Exception as gemini_exc:
                    print(f"[Gemini Receipt Scan Error] {gemini_exc}")
                    parsed = None

                if not parsed:
                    receipt_file.seek(0)
                    parsed = parse_receipt_locally(receipt_file, today)

                if not parsed or parsed.get('readable') is False:
                    reason = (parsed or {}).get('reason', 'unreadable')
                    if reason not in RECEIPT_ERROR_MESSAGES:
                        reason = 'unreadable'
                    return JsonResponse({
                        'ok': False,
                        'reason': reason,
                        'error': RECEIPT_ERROR_MESSAGES[reason],
                    })

                if parsed.get('title'):
                    result['title'] = str(parsed['title']).strip()[:150]
                if parsed.get('amount') not in (None, '', 0, '0', '0.00'):
                    try:
                        amt_dec = Decimal(str(parsed['amount']))
                        if amt_dec > 0:
                            result['amount'] = f"{amt_dec:.2f}"
                    except (InvalidOperation, ValueError):
                        pass
                if parsed.get('category') in FINANCE_EXPENSE_CATEGORIES:
                    result['category'] = parsed['category']
                if parsed.get('date'):
                    result['date'] = str(parsed['date'])[:10]

                if not result['title'] and not result['amount']:
                    return JsonResponse({
                        'ok': False,
                        'reason': 'unreadable',
                        'error': RECEIPT_ERROR_MESSAGES['unreadable'],
                    })

            except Exception as exc:
                print(f"[Receipt Scan Error] {exc}")
                return JsonResponse({
                    'ok': False,
                    'reason': 'unreadable',
                    'error': RECEIPT_ERROR_MESSAGES['unreadable'],
                })

            return JsonResponse({'ok': True, 'data': result})

    # Query saved records for the bottom-left list, KPIs, donut chart, and monthly popup
    transactions = list(Transaction.objects.filter(user=request.user).order_by('-date', '-pk'))

    month_start = today.replace(day=1)
    prev_month_end = month_start - timedelta(days=1)
    prev_month_start = prev_month_end.replace(day=1)

    monthly_income = Decimal('0.00')
    monthly_spending = Decimal('0.00')
    prev_month_spending = Decimal('0.00')
    category_totals = {}

    for tx in transactions:
        tx_date = tx.date.date() if hasattr(tx.date, 'date') else tx.date
        if tx.transaction_type == 'income':
            if tx_date >= month_start:
                monthly_income += Decimal(str(tx.amount))
        elif tx.transaction_type == 'expense':
            if tx_date >= month_start:
                monthly_spending += Decimal(str(tx.amount))
                category_totals[tx.category] = (
                    category_totals.get(tx.category, Decimal('0.00')) + Decimal(str(tx.amount))
                )
            elif prev_month_start <= tx_date <= prev_month_end:
                prev_month_spending += Decimal(str(tx.amount))

    spending_change = None
    if prev_month_spending > 0:
        spending_change = round(
            ((float(monthly_spending) - float(prev_month_spending)) / float(prev_month_spending)) * 100
        )

    budget_limit_val = Decimal(str(user_settings.monthly_budget_limit or 0))
    budget_spent_val = monthly_spending
    budget_percent = (
        min(100, round((float(budget_spent_val) / float(budget_limit_val)) * 100))
        if budget_limit_val > 0
        else 0
    )

    palette = ['#38bdf8', '#2563eb', '#60a5fa', '#64748b', '#475569']
    circumference = 263.89
    category_segments = []

    if monthly_spending > 0 and category_totals:
        sorted_cats = sorted(category_totals.items(), key=lambda x: x[1], reverse=True)
        if len(sorted_cats) > 5:
            top_cats = sorted_cats[:4]
            others_sum = sum((amt for _, amt in sorted_cats[4:]), Decimal('0.00'))
            top_cats.append(('Others', others_sum))
        else:
            top_cats = sorted_cats

        current_offset = 0.0
        for idx, (cat_name, cat_total) in enumerate(top_cats):
            pct = round((float(cat_total) / float(monthly_spending)) * 100)
            dash = round((float(cat_total) / float(monthly_spending)) * circumference, 2)
            category_segments.append({
                'name': cat_name,
                'percent': pct,
                'color': palette[idx % len(palette)],
                'dash': dash,
                'offset': round(-current_offset, 2),
            })
            current_offset += dash

    monthly_map = {}
    for tx in transactions:
        tx_date = tx.date.date() if hasattr(tx.date, 'date') else tx.date
        month_key = (tx_date.year, tx_date.month)
        if month_key not in monthly_map:
            monthly_map[month_key] = {
                'year': tx_date.year,
                'month': tx_date.month,
                'label': tx_date.strftime('%B %Y'),
                'short_label': tx_date.strftime('%B'),
                'income': Decimal('0.00'),
                'expense': Decimal('0.00'),
                'items': [],
            }

        amt = Decimal(str(tx.amount))
        if tx.transaction_type == 'income':
            monthly_map[month_key]['income'] += amt
        else:
            monthly_map[month_key]['expense'] += amt

        monthly_map[month_key]['items'].append({
            'title': tx.title,
            'category': tx.category,
            'type': tx.transaction_type,
            'amount': f"{amt:.2f}",
            'date_str': tx_date.strftime('%b %d'),
        })

    for m in range(1, 13):
        key = (today.year, m)
        if key not in monthly_map:
            d_obj = date(today.year, m, 1)
            monthly_map[key] = {
                'year': today.year,
                'month': m,
                'label': d_obj.strftime('%B %Y'),
                'short_label': d_obj.strftime('%B'),
                'income': Decimal('0.00'),
                'expense': Decimal('0.00'),
                'items': [],
            }

    monthly_history = []
    for key in sorted(monthly_map.keys()):
        entry = monthly_map[key]
        net_val = entry['income'] - entry['expense']
        monthly_history.append({
            'label': entry['label'],
            'short_label': entry['short_label'],
            'is_current': (entry['year'] == today.year and entry['month'] == today.month),
            'income': f"{entry['income']:.2f}",
            'expense': f"{entry['expense']:.2f}",
            'net': f"{abs(net_val):.2f}",
            'net_positive': net_val >= 0,
            'count': len(entry['items']),
            'items': entry['items'],
        })

    default_currency = (getattr(user_settings, 'currency', 'MYR') or 'MYR').upper()
    currency_symbol = CURRENCY_SYMBOLS.get(default_currency, default_currency)

    context = {
        'module_title': 'Finance',
        'currency_code': default_currency,
        'currency_symbol': currency_symbol,
        'transactions': transactions,
        'monthly_income': f"{monthly_income:.2f}",
        'monthly_spending': f"{monthly_spending:.2f}",
        'spending_exceeds_income': monthly_spending > monthly_income,
        'monthly_deficit': f"{(monthly_spending - monthly_income):.2f}",
        'spending_change': spending_change,
        'budget_spent': f"{budget_spent_val:.0f}" if budget_spent_val == int(budget_spent_val) else f"{budget_spent_val:.2f}",
        'budget_limit': f"{budget_limit_val:.0f}" if budget_limit_val == int(budget_limit_val) else f"{budget_limit_val:.2f}",
        'budget_limit_raw': float(budget_limit_val),
        'budget_percent': budget_percent,
        'category_segments': category_segments,
        'monthly_history': monthly_history,
    }
    return render(request, 'dashboard/finance.html', context)


# ==========================================
# MODULE 2: HEALTH & FITNESS HELPERS & VIEWS
# ==========================================
CATEGORY_STYLES = {
    "cardio":    {"icon": "fa-solid fa-person-running",           "bg": "rgba(251, 146, 60, 0.18)", "color": "#fb923c"},
    "strength":  {"icon": "fa-solid fa-dumbbell",                 "bg": "rgba(248, 113, 113, 0.18)", "color": "#f87171"},
    "mindbody":  {"icon": "fa-solid fa-spa",                      "bg": "rgba(192, 132, 252, 0.18)", "color": "#c084fc"},
    "cycling":   {"icon": "fa-solid fa-person-biking",            "bg": "rgba(56, 189, 248, 0.18)",  "color": "#38bdf8"},
    "water":     {"icon": "fa-solid fa-person-swimming",          "bg": "rgba(34, 211, 238, 0.18)",  "color": "#22d3ee"},
    "skating":   {"icon": "fa-solid fa-person-skating",           "bg": "rgba(56, 189, 248, 0.18)",  "color": "#38bdf8"},
    "pingpong":  {"icon": "fa-solid fa-table-tennis-paddle-ball", "bg": "rgba(244, 63, 94, 0.18)",   "color": "#fb7185"},
    "badminton": {"icon": "fa-solid fa-feather-pointed",          "bg": "rgba(52, 211, 153, 0.18)",  "color": "#34d399"},
    "racket":    {"icon": "fa-solid fa-baseball",                 "bg": "rgba(163, 230, 53, 0.18)",  "color": "#a3e635"},
    "ball":      {"icon": "fa-solid fa-futbol",                   "bg": "rgba(74, 222, 128, 0.18)",  "color": "#4ade80"},
    "golf":      {"icon": "fa-solid fa-golf-ball-tee",            "bg": "rgba(45, 212, 191, 0.18)",  "color": "#2dd4bf"},
    "hiit":      {"icon": "fa-solid fa-bolt",                     "bg": "rgba(244, 114, 182, 0.18)", "color": "#f472b6"},
    "default":   {"icon": "fa-solid fa-heart-pulse",              "bg": "rgba(52, 211, 153, 0.18)",  "color": "#34d399"},
}

# Single source of truth: activity -> (base_met, category_key)
ACTIVITIES = {
    "walking": (3.5, "cardio"),
    "brisk walking": (4.3, "cardio"),
    "treadmill": (5.0, "cardio"),
    "hiking": (6.0, "cardio"),
    "stair climbing": (8.0, "cardio"),
    "jogging": (7.5, "cardio"),
    "running": (9.0, "cardio"),
    "sprinting": (11.5, "cardio"),
    "cycling": (7.5, "cycling"),
    "spinning": (8.5, "cycling"),
    "mountain biking": (8.5, "cycling"),
    "swimming": (7.0, "water"),
    "kayaking": (5.0, "water"),
    "surfing": (3.0, "water"),
    "strength training": (5.0, "strength"),
    "weightlifting": (5.0, "strength"),
    "gym": (5.0, "strength"),
    "crossfit": (8.0, "strength"),
    "calisthenics": (4.5, "strength"),
    "rock climbing": (7.5, "strength"),
    "yoga": (3.0, "mindbody"),
    "power yoga": (4.0, "mindbody"),
    "pilates": (3.5, "mindbody"),
    "stretching": (2.5, "mindbody"),
    "badminton": (5.5, "badminton"),
    "pickleball": (6.0, "racket"),
    "tennis": (7.3, "racket"),
    "squash": (9.0, "racket"),
    "table tennis": (4.0, "pingpong"),
    "ping pong": (4.0, "pingpong"),
    "basketball": (6.5, "ball"),
    "football": (7.0, "ball"),
    "soccer": (7.0, "ball"),
    "futsal": (8.0, "ball"),
    "volleyball": (4.0, "ball"),
    "golf": (4.3, "golf"),
    "skating": (7.0, "skating"),
    "ice skating": (7.0, "skating"),
    "roller skating": (7.0, "skating"),
    "hiit": (9.5, "hiit"),
    "jump rope": (11.0, "hiit"),
    "boxing": (7.8, "hiit"),
    "kickboxing": (7.5, "hiit"),
    "muay thai": (8.5, "hiit"),
    "zumba": (6.5, "hiit"),
    "dancing": (5.0, "hiit"),
    "rowing": (7.0, "hiit"),
}

INTENSITY_MULTIPLIERS = {
    'low': 0.80,
    'moderate': 1.00,
    'high': 1.22,
    'vigorous': 1.40,
}


def lookup_activity(activity_name):
    clean = (activity_name or "").strip().lower()
    for key in sorted(ACTIVITIES, key=len, reverse=True):
        if key in clean:
            return ACTIVITIES[key]
    return (5.0, "default")


def get_user_latest_weight(user, fallback=65.0):
    latest = (
        HealthMetric.objects.filter(user=user, weight_kg__isnull=False)
        .order_by('-date')
        .first()
    )
    return float(latest.weight_kg) if latest else fallback


def calculate_calories_burned(activity_name, duration_minutes, weight_kg, intensity='moderate'):
    base_met, _ = lookup_activity(activity_name)
    multiplier = INTENSITY_MULTIPLIERS.get((intensity or 'moderate').lower(), 1.0)
    effective_met = base_met * multiplier
    hours = max(1, int(duration_minutes)) / 60.0
    return max(1, round(effective_met * float(weight_kg) * hours))


def format_workout_duration(minutes):
    if not minutes:
        return "0 mins"
    hours, mins = divmod(int(minutes), 60)
    if hours and mins:
        return f"{hours}h {mins}m"
    if hours:
        return f"{hours} hour" if hours == 1 else f"{hours} hours"
    return f"{mins} minute" if mins == 1 else f"{mins} minutes"


def get_activity_visual(activity_name):
    _, category = lookup_activity(activity_name)
    return CATEGORY_STYLES[category]


def format_liters(ml):
    val = round((ml or 0) / 1000, 2)
    s = f"{val:.2f}"
    return s[:-1] if s.endswith("0") else s


def compute_water_delta_liters(user, today_water_ml, yesterday):
    yesterday_metric = HealthMetric.objects.filter(user=user, date=yesterday).first()
    if yesterday_metric and (yesterday_metric.water_intake_ml or 0) > 0:
        yesterday_water_ml = yesterday_metric.water_intake_ml or 0
        return round((today_water_ml - yesterday_water_ml) / 1000, 2)
    return None


@never_cache
@login_required
def fitness_page(request):
    today = timezone.localdate()
    yesterday = today - timedelta(days=1)

    latest_metric = (
        HealthMetric.objects.filter(user=request.user)
        .order_by('-date')
        .first()
    )
    default_water_target = latest_metric.target_water_ml if latest_metric else 2000

    today_metric, _ = HealthMetric.objects.get_or_create(
        user=request.user,
        date=today,
        defaults={'target_water_ml': default_water_target},
    )

    # 1. Current Weight & Delta vs Previous Weight Log
    weight_entries = list(
        HealthMetric.objects.filter(user=request.user, weight_kg__isnull=False)
        .order_by('-date')[:2]
    )
    current_weight = None
    weight_delta = None
    weight_updated_label = "No weight logged yet"

    if weight_entries:
        latest_w = weight_entries[0]
        current_weight = float(latest_w.weight_kg)
        days_ago = (today - latest_w.date).days
        if days_ago == 0:
            weight_updated_label = "Last Updated today"
        elif days_ago == 1:
            weight_updated_label = "Last Updated 1d ago"
        else:
            weight_updated_label = f"Last Updated {days_ago}d ago"

        if len(weight_entries) > 1:
            prev_w = float(weight_entries[1].weight_kg)
            weight_delta = round(current_weight - prev_w, 1)

    # 2. Water Today & Delta vs Yesterday
    water_ml = today_metric.water_intake_ml or 0
    water_target_ml = today_metric.target_water_ml or 2000
    water_liters = format_liters(water_ml)
    water_target_liters = format_liters(water_target_ml)
    water_pct = min(100, round((water_ml / water_target_ml) * 100)) if water_target_ml > 0 else 0
    water_delta_liters = compute_water_delta_liters(request.user, water_ml, yesterday)
    water_delta_str = None
    if water_delta_liters is not None:
        s = f"{abs(water_delta_liters):.2f}"
        water_delta_str = s[:-1] if s.endswith("0") else s

    # 3. Calories Burned Today vs Yesterday
    today_logs = list(
        FitnessLog.objects.filter(user=request.user, date=today).order_by('-pk')
    )
    calories_today = sum(log.calories_burned for log in today_logs)
    calories_yesterday = (
        FitnessLog.objects.filter(user=request.user, date=yesterday)
        .aggregate(total=Sum('calories_burned'))['total']
        or 0
    )

    calories_diff_pct = None
    if calories_yesterday > 0:
        calories_diff_pct = round(((calories_today - calories_yesterday) / calories_yesterday) * 100)
    elif calories_today > 0:
        calories_diff_pct = 100

    latest_today_activity = None
    if today_logs:
        top = today_logs[0]
        hours_short = (
            f"{top.duration_minutes // 60}h"
            if top.duration_minutes % 60 == 0 and top.duration_minutes >= 60
            else f"{top.duration_minutes}m"
        )
        latest_today_activity = f"{top.activity_name} for {hours_short}"

    # 4. Activity Trend Chart Data (7D, 30D, 90D)
    start_90d = today - timedelta(days=89)
    duration_by_date = dict(
        FitnessLog.objects.filter(user=request.user, date__gte=start_90d, date__lte=today)
        .values('date')
        .annotate(total_mins=Sum('duration_minutes'))
        .values_list('date', 'total_mins')
    )

    def build_trend_series(days_count):
        labels, values = [], []
        for offset in range(days_count - 1, -1, -1):
            d = today - timedelta(days=offset)
            labels.append(d.strftime('%b %d'))
            values.append(int(duration_by_date.get(d, 0) or 0))
        return {'labels': labels, 'values': values}

    trend_data = {
        '7D': build_trend_series(7),
        '30D': build_trend_series(30),
        '90D': build_trend_series(90),
    }

    # 5. Recent Workouts List
    all_workouts = list(
        FitnessLog.objects.filter(user=request.user).order_by('-date', '-pk')
    )
    for w in all_workouts:
        w.duration_display = format_workout_duration(w.duration_minutes)
        w.visual = get_activity_visual(w.activity_name)

    recent_workouts = all_workouts[:15]

    context = {
        'module_title': 'Health & Fitness',
        'today_iso': today.isoformat(),
        'current_weight': current_weight,
        'effective_weight': current_weight if current_weight is not None else 65.0,
        'has_logged_weight': current_weight is not None,
        'weight_delta': weight_delta,
        'weight_updated_label': weight_updated_label,
        'water_ml': water_ml,
        'water_target_ml': water_target_ml,
        'water_liters': water_liters,
        'water_target_liters': water_target_liters,
        'water_pct': water_pct,
        'water_delta_liters': water_delta_liters,
        'water_delta_str': water_delta_str,
        'calories_today': calories_today,
        'calories_diff_pct': calories_diff_pct,
        'latest_today_activity': latest_today_activity,
        'trend_data_json': json.dumps(trend_data),
        'recent_workouts': recent_workouts,
        'all_workouts': all_workouts,
        'activity_options': sorted(a.title() for a in ACTIVITIES),
        'activity_mets_json': json.dumps({k: v[0] for k, v in ACTIVITIES.items()}),
    }
    return render(request, 'dashboard/fitness.html', context)


@login_required
@require_POST
def add_fitness_log(request):
    today = timezone.localdate()
    activity_name = request.POST.get('activity_name', '').strip()
    duration_raw = request.POST.get('duration_minutes', '30').strip()
    intensity = request.POST.get('intensity', 'moderate').strip().lower()
    date_str = request.POST.get('date', '').strip()
    weight_raw = request.POST.get('weight_kg', '').strip()

    try:
        log_date = date.fromisoformat(date_str) if date_str else today
        if log_date > today:
            messages.error(request, 'Log date cannot be in the future.')
            return redirect('fitness_page')
    except ValueError:
        log_date = today

    duration_minutes = max(1, int(duration_raw)) if duration_raw.isdigit() else 30

    active_weight = get_user_latest_weight(request.user, fallback=65.0)
    if weight_raw:
        try:
            weight_val = round(float(weight_raw), 2)
            if not (20 <= weight_val <= 350):
                messages.error(request, 'Weight must be between 20 and 350 kg.')
                return redirect('fitness_page')
            metric, _ = HealthMetric.objects.get_or_create(user=request.user, date=log_date)
            metric.weight_kg = weight_val
            metric.save(update_fields=['weight_kg'])
            active_weight = weight_val
        except ValueError:
            messages.error(request, 'Please enter a valid number for weight.')
            return redirect('fitness_page')

    calories_burned = calculate_calories_burned(
        activity_name=activity_name,
        duration_minutes=duration_minutes,
        weight_kg=active_weight,
        intensity=intensity,
    )

    if activity_name:
        FitnessLog.objects.create(
            user=request.user,
            activity_name=activity_name,
            duration_minutes=duration_minutes,
            calories_burned=calories_burned,
            date=log_date,
        )
        messages.success(request, f'Workout "{activity_name}" ({calories_burned} kcal) logged successfully!')

    return redirect('fitness_page')


@login_required
@require_POST
def edit_fitness_log(request, pk):
    today = timezone.localdate()
    log = get_object_or_404(FitnessLog, pk=pk, user=request.user)
    activity_name = request.POST.get('activity_name', '').strip()
    duration_raw = request.POST.get('duration_minutes', '').strip()
    intensity = request.POST.get('intensity', 'moderate').strip().lower()
    date_str = request.POST.get('date', '').strip()

    try:
        parsed_date = date.fromisoformat(date_str) if date_str else log.date
        if parsed_date > today:
            messages.error(request, 'Log date cannot be in the future.')
            return redirect('fitness_page')
    except ValueError:
        parsed_date = log.date

    if activity_name:
        log.activity_name = activity_name
    if duration_raw.isdigit() and int(duration_raw) > 0:
        log.duration_minutes = int(duration_raw)
    log.date = parsed_date

    active_weight = get_user_latest_weight(request.user, fallback=65.0)
    log.calories_burned = calculate_calories_burned(
        activity_name=log.activity_name,
        duration_minutes=log.duration_minutes,
        weight_kg=active_weight,
        intensity=intensity,
    )

    log.save()
    messages.success(request, f'Workout "{log.activity_name}" updated successfully!')
    return redirect('fitness_page')

@login_required
@require_POST
def delete_fitness_log(request, pk):
    log = get_object_or_404(FitnessLog, pk=pk, user=request.user)
    name = log.activity_name
    log.delete()
    messages.success(request, f'Workout "{name}" deleted successfully.')
    return redirect('fitness_page')


@login_required
@require_POST
def add_water_intake(request):
    today = timezone.localdate()
    yesterday = today - timedelta(days=1)
    try:
        amount_ml = int(request.POST.get('amount_ml', 250))
    except (TypeError, ValueError):
        amount_ml = 250

    metric, _ = HealthMetric.objects.get_or_create(user=request.user, date=today)
    metric.water_intake_ml = max(0, (metric.water_intake_ml or 0) + amount_ml)
    metric.save(update_fields=['water_intake_ml'])

    target_ml = metric.target_water_ml or 2000
    water_pct = min(100, round((metric.water_intake_ml / target_ml) * 100)) if target_ml > 0 else 0
    water_delta_liters = compute_water_delta_liters(request.user, metric.water_intake_ml, yesterday)

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({
            'water_ml': metric.water_intake_ml,
            'water_liters': format_liters(metric.water_intake_ml),
            'target_liters': format_liters(target_ml),
            'water_pct': water_pct,
            'water_delta_liters': water_delta_liters,
        })
    return redirect('fitness_page')


@login_required
@require_POST
def update_health_metrics(request):
    today = timezone.localdate()
    metric, _ = HealthMetric.objects.get_or_create(user=request.user, date=today)

    weight_raw = request.POST.get('weight_kg', '').strip()
    target_water_raw = request.POST.get('target_water_ml', '').strip()
    water_intake_raw = request.POST.get('water_intake_ml', '').strip()

    if weight_raw:
        try:
            weight_val = round(float(weight_raw), 2)
            if 20 <= weight_val <= 350:
                metric.weight_kg = weight_val
        except ValueError:
            pass

    if target_water_raw:
        try:
            target_val = round(float(target_water_raw))
            if target_val > 0:
                metric.target_water_ml = target_val
        except ValueError:
            pass

    if water_intake_raw:
        try:
            intake_val = round(float(water_intake_raw))
            if intake_val >= 0:
                metric.water_intake_ml = intake_val
        except ValueError:
            pass

    metric.save()
    return redirect('fitness_page')


# ==========================================
# MODULE 3: TASK KANBAN VIEWS
# ==========================================
@never_cache
@login_required
def task_page(request):
    today = timezone.localdate()
    tasks = list(Task.objects.filter(user=request.user).order_by('deadline', '-pk'))

    todo_tasks = []
    in_progress_tasks = []
    done_tasks = []
    serialized_tasks = []

    prio_ranks = {'HIGH': 1, 'MEDIUM': 2, 'LOW': 3}

    for t in tasks:
        prio_code = (t.priority or 'MEDIUM').upper()
        t.prio_rank = prio_ranks.get(prio_code, 2)
        t.dot_class = 'dot-high' if prio_code == 'HIGH' else ('dot-low' if prio_code == 'LOW' else 'dot-medium')

        dl_date = timezone.localtime(t.deadline).date() if t.deadline else None
        t.deadline_iso = dl_date.isoformat() if dl_date else '9999-12-31'

        serialized_tasks.append({
            'id': str(t.pk),
            'title': t.title,
            'subject': t.subject or '',
            'description': t.description or '',
            'priority': prio_code if prio_code in ('LOW', 'MEDIUM', 'HIGH') else 'MEDIUM',
            'status': t.status if t.status in ('TODO', 'IN_PROGRESS', 'DONE') else 'TODO',
            'deadline': dl_date.isoformat() if dl_date else today.isoformat(),
            'seconds': int(getattr(t, 'total_focus_seconds', 0) or 0),
            'startTime': '',
            'endTime': '',
        })

        if t.status == 'DONE':
            done_tasks.append(t)
        elif t.status == 'IN_PROGRESS':
            in_progress_tasks.append(t)
        else:
            todo_tasks.append(t)

    return render(request, 'dashboard/tasks.html', {
        'module_title': 'Module 3: Tasks',
        'today_iso': today.isoformat(),
        'todo_tasks': todo_tasks,
        'in_progress_tasks': in_progress_tasks,
        'done_tasks': done_tasks,
        'tasks_json': json.dumps(serialized_tasks),
    })


def _parse_deadline_dt(deadline_str):
    tz = timezone.get_current_timezone()
    if deadline_str:
        try:
            d = date.fromisoformat(deadline_str)
            return timezone.make_aware(datetime.combine(d, time(23, 59)), tz)
        except ValueError:
            pass
    return timezone.make_aware(datetime.combine(timezone.localdate(), time(23, 59)), tz)


@login_required
@require_POST
def sync_tasks_api(request):
    try:
        payload = json.loads(request.body.decode('utf-8'))
        incoming = payload.get('tasks', [])
    except (ValueError, TypeError):
        return JsonResponse({'ok': False}, status=400)

    existing_map = {str(t.pk): t for t in Task.objects.filter(user=request.user)}
    kept_pks = set()
    id_map = {}

    for item in incoming:
        raw_id = str(item.get('id', '')).strip()
        title = (item.get('title') or '').strip()
        if not title:
            continue

        subject = (item.get('subject') or '').strip()
        description = (item.get('description') or '').strip()
        priority = (item.get('priority') or 'MEDIUM').upper()
        if priority not in ('LOW', 'MEDIUM', 'HIGH'):
            priority = 'MEDIUM'

        status = (item.get('status') or 'TODO').upper()
        if status not in ('TODO', 'IN_PROGRESS', 'DONE'):
            status = 'TODO'

        deadline_dt = _parse_deadline_dt((item.get('deadline') or '').strip())
        seconds = max(0, int(item.get('seconds') or 0))

        task_obj = existing_map.get(raw_id)
        if task_obj:
            task_obj.title = title
            task_obj.subject = subject
            task_obj.description = description
            task_obj.priority = priority
            task_obj.status = status
            task_obj.deadline = deadline_dt
            if hasattr(task_obj, 'total_focus_seconds'):
                task_obj.total_focus_seconds = seconds
            task_obj.save()
        else:
            create_kwargs = {
                'user': request.user,
                'title': title,
                'subject': subject,
                'description': description,
                'priority': priority,
                'status': status,
                'deadline': deadline_dt,
            }
            if hasattr(Task, 'total_focus_seconds'):
                create_kwargs['total_focus_seconds'] = seconds
            task_obj = Task.objects.create(**create_kwargs)

        new_pk_str = str(task_obj.pk)
        kept_pks.add(task_obj.pk)
        if raw_id != new_pk_str:
            id_map[raw_id] = new_pk_str

    for pk_str, task_obj in existing_map.items():
        if task_obj.pk not in kept_pks:
            task_obj.delete()

    return JsonResponse({'ok': True, 'id_map': id_map})


@login_required
@require_POST
def add_task(request):
    title = request.POST.get('title', '').strip()
    subject = request.POST.get('subject', '').strip()
    description = request.POST.get('description', '').strip()
    priority = request.POST.get('priority', 'MEDIUM').upper()
    status = request.POST.get('status', 'TODO').upper()
    deadline_dt = _parse_deadline_dt(request.POST.get('deadline', '').strip())

    if title:
        Task.objects.create(
            user=request.user,
            title=title,
            subject=subject,
            description=description,
            priority=priority if priority in ('LOW', 'MEDIUM', 'HIGH') else 'MEDIUM',
            status=status if status in ('TODO', 'IN_PROGRESS', 'DONE') else 'TODO',
            deadline=deadline_dt,
        )
        messages.success(request, f'Added "{title}".')
    return redirect('task_page')


@login_required
@require_POST
def edit_task(request, pk):
    task = get_object_or_404(Task, pk=pk, user=request.user)
    title = request.POST.get('title', '').strip()
    if title:
        task.title = title
    task.subject = request.POST.get('subject', '').strip()
    task.description = request.POST.get('description', '').strip()

    priority = request.POST.get('priority', task.priority).upper()
    if priority in ('LOW', 'MEDIUM', 'HIGH'):
        task.priority = priority

    status = request.POST.get('status', task.status).upper()
    if status in ('TODO', 'IN_PROGRESS', 'DONE'):
        task.status = status

    deadline_str = request.POST.get('deadline', '').strip()
    if deadline_str:
        task.deadline = _parse_deadline_dt(deadline_str)

    task.save()
    messages.success(request, f'Updated "{task.title}".')
    return redirect('task_page')


@login_required
@require_POST
def toggle_task_status(request, pk):
    task = get_object_or_404(Task, pk=pk, user=request.user)
    task.status = 'TODO' if task.status == 'DONE' else 'DONE'
    task.save(update_fields=['status'])

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        all_tasks = list(Task.objects.filter(user=request.user))
        open_tasks = [t for t in all_tasks if t.status != 'DONE']
        done_count = len(all_tasks) - len(open_tasks)
        urgent_count = sum(1 for t in open_tasks if (t.priority or '').upper() == 'HIGH')
        return JsonResponse({
            'ok': True,
            'status': task.status,
            'active_count': len(open_tasks),
            'done_count': done_count,
            'total_count': len(all_tasks),
            'urgent_count': urgent_count,
        })

    return redirect('task_page')


@login_required
@require_POST
def move_task_status(request, pk):
    task = get_object_or_404(Task, pk=pk, user=request.user)
    new_status = request.POST.get('status', '').strip().upper()
    if new_status in ('TODO', 'IN_PROGRESS', 'DONE'):
        task.status = new_status
        task.save(update_fields=['status'])
        return JsonResponse({'ok': True, 'status': task.status})
    return JsonResponse({'ok': False}, status=400)


@login_required
@require_POST
def delete_task(request, pk):
    task = get_object_or_404(Task, pk=pk, user=request.user)
    task.delete()
    messages.success(request, 'Task deleted.')
    return redirect('task_page')


# ==========================================
# MODULE 4: MOOD & SENTIMENT NLP VIEWS
# ==========================================
_vader_analyzer = SentimentIntensityAnalyzer()


def analyze_mood_sentiment(journal_text, mood_rating=3, stress_level=0, anxiety_level=0):
    """
    Multimodal sentiment analysis combining VADER journal text polarity
    with self-reported mood rating (1-5), stress (0-5), and anxiety (0-5)
    to catch sarcasm / emotional masking.
    Returns (polarity: float, label: str).
    """
    cleaned = (journal_text or '').strip()
    mood = max(1, min(5, int(mood_rating or 3)))
    stress = max(0, min(5, int(stress_level or 0)))
    anxiety = max(0, min(5, int(anxiety_level or 0)))

    # Normalize self-reported signals to [-1.0, +1.0]
    mood_score = (mood - 3) / 2.0               # 1 -> -1.0, 3 -> 0.0, 5 -> +1.0
    stress_score = 1.0 - (stress / 2.5)         # 0 -> +1.0, 2.5 -> 0.0, 5 -> -1.0
    anxiety_score = 1.0 - (anxiety / 2.5)       # 0 -> +1.0, 2.5 -> 0.0, 5 -> -1.0
    state_score = (mood_score * 0.50) + (stress_score * 0.25) + (anxiety_score * 0.25)

    if not cleaned:
        polarity = round(state_score, 3)
        if polarity >= 0.05:
            label = 'Positive'
        elif polarity <= -0.05:
            label = 'Negative'
        else:
            label = 'Neutral'
        return polarity, label

    text_score = _vader_analyzer.polarity_scores(cleaned)['compound']

    # Detect sarcasm / emotional masking:
    # 1. Positive text while mood is low (<= 2) or stress/anxiety is high (>= 4)
    # 2. Clearly negative text while mood is very high (5) and stress/anxiety are low (<= 1)
    is_sarcastic_or_masked = (
        (text_score >= 0.25 and (mood <= 2 or stress >= 4 or anxiety >= 4))
        or (text_score <= -0.35 and mood == 5 and stress <= 1 and anxiety <= 1)
    )

    if is_sarcastic_or_masked:
        # Weight actual emotional state heavily (80%) and invert/cap misleading text
        adjusted_text = min(text_score, -0.20) if text_score >= 0.25 else text_score
        polarity = round((state_score * 0.80) + (adjusted_text * 0.20), 3)
        return polarity, 'Sarcastic / Masked'

    # Standard multimodal blend: 45% journal text + 55% mood/stress/anxiety state
    polarity = round((text_score * 0.45) + (state_score * 0.55), 3)
    if polarity >= 0.05:
        label = 'Positive'
    elif polarity <= -0.05:
        label = 'Negative'
    else:
        label = 'Neutral'
    return polarity, label


@never_cache
@login_required
def mood_page(request):
    today = timezone.localdate()

    if request.method == 'POST':
        date_str = request.POST.get('date', '').strip()
        try:
            entry_date = date.fromisoformat(date_str) if date_str else today
            if entry_date > today:
                messages.error(request, 'Cannot log mood for a future date.')
                return redirect('mood_page')
        except ValueError:
            entry_date = today

        try:
            mood_rating = max(1, min(5, int(request.POST.get('mood_rating', 3))))
        except (TypeError, ValueError):
            mood_rating = 3

        try:
            stress_level = max(0, min(5, int(request.POST.get('stress_level', 0))))
        except (TypeError, ValueError):
            stress_level = 0

        try:
            anxiety_level = max(0, min(5, int(request.POST.get('anxiety_level', 0))))
        except (TypeError, ValueError):
            anxiety_level = 0

        journal_text = request.POST.get('journal_text', '').strip()
        polarity, label = analyze_mood_sentiment(
            journal_text,
            mood_rating=mood_rating,
            stress_level=stress_level,
            anxiety_level=anxiety_level,
        )

        MoodEntry.objects.update_or_create(
            user=request.user,
            date=entry_date,
            defaults={
                'mood_rating': mood_rating,
                'stress_level': stress_level,
                'anxiety_level': anxiety_level,
                'journal_text': journal_text,
                'sentiment_polarity': polarity,
                'sentiment_label': label,
            },
        )
        when_label = "Today's mood" if entry_date == today else f"Mood for {entry_date.strftime('%b %d, %Y')}"
        messages.success(request, f"{when_label} saved ({label}, polarity {polarity:+.2f}).")
        return redirect(f"{request.path}?date={entry_date.isoformat()}")

    selected_date_str = request.GET.get('date', '').strip()
    try:
        selected_date = date.fromisoformat(selected_date_str) if selected_date_str else today
        if selected_date > today:
            selected_date = today
    except ValueError:
        selected_date = today

    entries = list(MoodEntry.objects.filter(user=request.user).order_by('-date', '-pk'))
    entries_by_date = {e.date.isoformat(): e for e in entries}
    selected_entry = entries_by_date.get(selected_date.isoformat())

    # Strictly current calendar month average for the Mood Insight ring
    month_start = today.replace(day=1)
    recent_entries = [e for e in entries if e.date >= month_start]
    if recent_entries:
        avg_mood = round(sum(e.mood_rating for e in recent_entries) / len(recent_entries), 1)
        avg_stress = round(sum(e.stress_level for e in recent_entries) / len(recent_entries), 1)
        avg_polarity = round(sum(e.sentiment_polarity for e in recent_entries) / len(recent_entries), 2)
    else:
        avg_mood = 0.0
        avg_stress = 0.0
        avg_polarity = 0.0

    mood_entries_json = {
        iso: {
            'id': e.pk,
            'mood_rating': e.mood_rating,
            'stress_level': e.stress_level,
            'anxiety_level': e.anxiety_level,
            'journal_text': e.journal_text or '',
            'sentiment_label': e.sentiment_label,
            'sentiment_polarity': e.sentiment_polarity,
        }
        for iso, e in entries_by_date.items()
    }

    context = {
        'module_title': 'Module 4: Mood',
        'today_iso': today.isoformat(),
        'selected_date': selected_date.isoformat(),
        'selected_entry': selected_entry,
        'entries': recent_entries,
        'latest_entry': entries[0] if entries else None,
        'avg_mood': avg_mood,
        'avg_stress': avg_stress,
        'avg_polarity': avg_polarity,
        'positive_count': sum(1 for e in recent_entries if e.sentiment_label == 'Positive'),
        'neutral_count': sum(1 for e in recent_entries if e.sentiment_label == 'Neutral'),
        'negative_count': sum(1 for e in recent_entries if e.sentiment_label in ('Negative', 'Sarcastic / Masked')),
        'mood_entries_json': mood_entries_json,
    }
    return render(request, 'dashboard/mood.html', context)


@login_required
@require_POST
def edit_mood_entry(request, pk):
    today = timezone.localdate()
    entry = get_object_or_404(MoodEntry, pk=pk, user=request.user)

    try:
        entry.mood_rating = max(1, min(5, int(request.POST.get('mood_rating', entry.mood_rating))))
    except (TypeError, ValueError):
        pass

    try:
        entry.stress_level = max(0, min(5, int(request.POST.get('stress_level', entry.stress_level))))
    except (TypeError, ValueError):
        pass

    try:
        entry.anxiety_level = max(0, min(5, int(request.POST.get('anxiety_level', entry.anxiety_level))))
    except (TypeError, ValueError):
        pass

    date_str = request.POST.get('date', '').strip()
    if date_str:
        try:
            parsed_date = date.fromisoformat(date_str)
            if parsed_date <= today:
                entry.date = parsed_date
        except ValueError:
            pass

    journal_text = request.POST.get('journal_text', '').strip()
    entry.journal_text = journal_text
    entry.sentiment_polarity, entry.sentiment_label = analyze_mood_sentiment(
        journal_text,
        mood_rating=entry.mood_rating,
        stress_level=entry.stress_level,
        anxiety_level=entry.anxiety_level,
    )
    entry.save()

    messages.success(request, 'Mood entry updated.')
    return redirect(f"{reverse('mood_page')}?date={entry.date.isoformat()}")


@login_required
@require_POST
def delete_mood_entry(request, pk):
    entry = get_object_or_404(MoodEntry, pk=pk, user=request.user)
    deleted_date = entry.date.isoformat()
    entry.delete()
    messages.success(request, 'Mood entry deleted.')
    return redirect(f"{reverse('mood_page')}?date={deleted_date}")


# ==========================================
# MODULE 5: HABIT TRACKER VIEWS
# ==========================================
@never_cache
@login_required
def habit_page(request):
    today = timezone.localdate()

    try:
        year = int(request.GET.get('year', today.year))
        month = int(request.GET.get('month', today.month))
        current_month_first = date(year, month, 1)
    except ValueError:
        year, month = today.year, today.month
        current_month_first = date(year, month, 1)

    prev_month_date = current_month_first - timedelta(days=1)
    next_month_date = (current_month_first.replace(day=28) + timedelta(days=4)).replace(day=1)

    habits = list(Habit.objects.filter(user=request.user).order_by('pk'))

    lookback_start = min(current_month_first, today - timedelta(days=365))
    checkins = HabitCheckin.objects.filter(
        habit__user=request.user,
        date__gte=lookback_start,
        date__lte=today,
        completed=True,
    ).values_list('habit_id', 'date')

    completed_map = {}
    for h_id, c_date in checkins:
        completed_map.setdefault(c_date, set()).add(h_id)

    todays_habits = [h for h in habits if is_habit_active_on(h, today)]
    todays_completed_ids = completed_map.get(today, set())

    for h in habits:
        h.is_scheduled_today = is_habit_active_on(h, today)
        h.is_completed_today = h.pk in todays_completed_ids

    today_total = len(todays_habits)
    today_done = sum(1 for h in todays_habits if h.is_completed_today)
    today_remaining = max(0, today_total - today_done)
    today_pct = round((today_done / today_total) * 100) if today_total > 0 else 0

    days_since_sunday = (today.weekday() + 1) % 7
    week_start = today - timedelta(days=days_since_sunday)
    week_scheduled = sum(get_habit_weekly_target(h) for h in habits)
    week_completed = 0
    for i in range(7):
        d = week_start + timedelta(days=i)
        if d <= today:
            done_ids = completed_map.get(d, set())
            week_completed += sum(
                1 for h in habits if is_habit_active_on(h, d) and h.pk in done_ids
            )

    weekly_pct = min(100, round((week_completed / week_scheduled) * 100)) if week_scheduled > 0 else 0

    full_streak = 0
    check_day = today
    if today_total > 0 and today_done < today_total:
        check_day = today - timedelta(days=1)

    for _ in range(365):
        active = [h for h in habits if is_habit_active_on(h, check_day)]
        if not active:
            break
        done_ids = completed_map.get(check_day, set())
        if all(h.pk in done_ids for h in active):
            full_streak += 1
            check_day -= timedelta(days=1)
        else:
            break

    personal_best = max(
        compute_longest_full_streak(habits, completed_map, today),
        full_streak,
    )
    streak_flame = get_streak_tier(full_streak)

    cal = calendar.Calendar(firstweekday=6)
    month_weeks = []

    for week in cal.monthdatescalendar(year, month):
        row = []
        for d in week:
            is_other_month = d.month != month
            is_future = d > today
            if is_other_month or is_future:
                status = ""
            else:
                active = [h for h in habits if is_habit_active_on(h, d)]
                if not active:
                    status = ""
                else:
                    done_ids = completed_map.get(d, set())
                    done_count = sum(1 for h in active if h.pk in done_ids)
                    if done_count == len(active):
                        status = "all-done"
                    elif done_count > 0:
                        status = "partial"
                    elif d < today:
                        status = "none-done"
                    else:
                        status = ""

            row.append({
                "day": d.day,
                "is_other_month": is_other_month,
                "is_today": d == today,
                "is_future": is_future,
                "status": status,
            })
        month_weeks.append(row)

    context = {
        'module_title': 'Module 5: Habits',
        'habits': habits,
        'weekly_pct': weekly_pct,
        'week_completed': week_completed,
        'week_scheduled': week_scheduled,
        'full_streak': full_streak,
        'personal_best': personal_best,
        'streak_flame': streak_flame,
        'today_done': today_done,
        'today_total': today_total,
        'today_remaining': today_remaining,
        'today_pct': today_pct,
        'month_label': current_month_first.strftime('%B %Y'),
        'prev_year': prev_month_date.year,
        'prev_month': prev_month_date.month,
        'next_year': next_month_date.year,
        'next_month': next_month_date.month,
        'month_weeks': month_weeks,
        'today_iso': today.isoformat(),
    }
    return render(request, 'dashboard/habits.html', context)


@login_required
@require_POST
def toggle_habit_checkin(request, pk):
    habit = get_object_or_404(Habit, pk=pk, user=request.user)
    today = timezone.localdate()

    if not is_habit_active_on(habit, today):
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse(
                {'error': 'This habit is not scheduled for today.'},
                status=400,
            )
        return redirect('habit_page')

    existing_qs = HabitCheckin.objects.filter(habit=habit, date=today).order_by('pk')
    if existing_qs.exists():
        checkin = existing_qs.first()
        new_state = not checkin.completed
        existing_qs.update(completed=new_state)
        is_completed = new_state
    else:
        HabitCheckin.objects.create(habit=habit, date=today, completed=True)
        is_completed = True

    completed_dates = list(
        HabitCheckin.objects.filter(habit=habit, completed=True)
        .values_list('date', flat=True)
        .distinct()
        .order_by('-date')
    )
    streak = 0
    check_date = today if (today in completed_dates) else (today - timedelta(days=1))
    for d in completed_dates:
        if d == check_date:
            streak += 1
            check_date -= timedelta(days=1)
        elif d < check_date:
            break

    if hasattr(habit, 'current_streak') and hasattr(habit, 'longest_streak'):
        habit.current_streak = streak
        if streak > habit.longest_streak:
            habit.longest_streak = streak
        habit.save(update_fields=['current_streak', 'longest_streak'])

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        habits = list(Habit.objects.filter(user=request.user).order_by('pk'))
        days_since_sunday = (today.weekday() + 1) % 7
        week_start = today - timedelta(days=days_since_sunday)
        lookback_start = today - timedelta(days=365)

        checkins = HabitCheckin.objects.filter(
            habit__user=request.user,
            date__gte=lookback_start,
            date__lte=today,
            completed=True,
        ).values_list('habit_id', 'date')

        completed_map = {}
        for h_id, c_date in checkins:
            completed_map.setdefault(c_date, set()).add(h_id)

        todays_habits = [h for h in habits if is_habit_active_on(h, today)]
        todays_completed_ids = completed_map.get(today, set())
        today_total = len(todays_habits)
        today_done = sum(1 for h in todays_habits if h.pk in todays_completed_ids)
        today_remaining = max(0, today_total - today_done)
        today_pct = round((today_done / today_total) * 100) if today_total > 0 else 0

        week_scheduled = sum(get_habit_weekly_target(h) for h in habits)
        week_completed = 0
        for i in range(7):
            d = week_start + timedelta(days=i)
            if d <= today:
                done_ids = completed_map.get(d, set())
                week_completed += sum(
                    1 for h in habits if is_habit_active_on(h, d) and h.pk in done_ids
                )
        weekly_pct = min(100, round((week_completed / week_scheduled) * 100)) if week_scheduled > 0 else 0

        full_streak = 0
        check_day = today if (today_total == 0 or today_done == today_total) else (today - timedelta(days=1))
        for _ in range(365):
            active = [h for h in habits if is_habit_active_on(h, check_day)]
            if not active:
                break
            if all(h.pk in completed_map.get(check_day, set()) for h in active):
                full_streak += 1
                check_day -= timedelta(days=1)
            else:
                break

        personal_best = max(
            compute_longest_full_streak(habits, completed_map, today),
            full_streak,
        )

        if today_total == 0:
            today_cal_status = 'no-habits'
        elif today_done == today_total:
            today_cal_status = 'all-done'
        elif today_done > 0:
            today_cal_status = 'partial'
        else:
            today_cal_status = 'in-progress-zero'

        return JsonResponse({
            'completed': is_completed,
            'today_done': today_done,
            'today_total': today_total,
            'today_remaining': today_remaining,
            'today_pct': today_pct,
            'week_completed': week_completed,
            'week_scheduled': week_scheduled,
            'weekly_pct': weekly_pct,
            'full_streak': full_streak,
            'personal_best': personal_best,
            'today_cal_status': today_cal_status,
        })

    return redirect('habit_page')


def compute_longest_full_streak(habits, completed_map, today):
    if not habits:
        return 0

    start_dates = []
    for h in habits:
        s = getattr(h, 'start_date', None)
        if not s and h.created_at:
            s = h.created_at.date() if hasattr(h.created_at, 'date') else h.created_at
        if s:
            start_dates.append(s)

    if not start_dates:
        return 0

    best_streak = 0
    running_streak = 0
    cursor = min(start_dates)

    while cursor <= today:
        active = [h for h in habits if is_habit_active_on(h, cursor)]
        if active:
            done_ids = completed_map.get(cursor, set())
            if all(h.pk in done_ids for h in active):
                running_streak += 1
                if running_streak > best_streak:
                    best_streak = running_streak
            elif cursor < today:
                running_streak = 0
        cursor += timedelta(days=1)

    return best_streak


@login_required
def add_habit(request):
    if request.method == 'POST':
        name = request.POST.get('habit_name', '').strip()
        frequency = request.POST.get('frequency', 'daily')
        start_date_str = request.POST.get('start_date')
        reminder_enabled = request.POST.get('reminder_enabled') == 'on'
        reminder_time_str = request.POST.get('reminder_time')

        if not name:
            messages.error(request, 'Habit name cannot be empty.')
            return redirect('habit_page')

        if Habit.objects.filter(user=request.user, name__iexact=name).exists():
            messages.error(request, 'You already have an active habit with this name.')
            return redirect('habit_page')

        start_date = (
            datetime.strptime(start_date_str, '%Y-%m-%d').date()
            if start_date_str else timezone.localdate()
        )
        reminder_time = (
            datetime.strptime(reminder_time_str, '%H:%M').time()
            if (reminder_enabled and reminder_time_str) else None
        )

        Habit.objects.create(
            user=request.user,
            name=name,
            frequency=frequency,
            start_date=start_date,
            reminder_enabled=reminder_enabled,
            reminder_time=reminder_time,
        )
        messages.success(request, f'Habit "{name}" created successfully!')
    return redirect('habit_page')


@login_required
@require_POST
def edit_habit(request, pk):
    habit = get_object_or_404(Habit, pk=pk, user=request.user)
    name = request.POST.get('habit_name', '').strip()
    frequency = request.POST.get('frequency', '').strip()
    start_date_str = request.POST.get('start_date', '').strip()
    reminder_enabled = request.POST.get('reminder_enabled') == 'on'
    reminder_time_str = request.POST.get('reminder_time', '').strip()

    if not name:
        messages.error(request, 'Habit name cannot be empty.')
        return redirect('habit_page')

    if Habit.objects.filter(user=request.user, name__iexact=name).exclude(pk=habit.pk).exists():
        messages.error(request, 'You already have an active habit with this name.')
        return redirect('habit_page')

    habit.name = name
    if frequency:
        habit.frequency = frequency
    if start_date_str:
        try:
            habit.start_date = date.fromisoformat(start_date_str)
        except ValueError:
            pass

    habit.reminder_enabled = reminder_enabled
    if reminder_enabled and reminder_time_str:
        try:
            hh, mm = map(int, reminder_time_str.split(':'))
            habit.reminder_time = time(hh, mm)
        except ValueError:
            pass
    else:
        habit.reminder_time = None

    habit.save()
    messages.success(request, f'Habit "{habit.name}" updated successfully.')
    return redirect('habit_page')


@login_required
def delete_habit(request, pk):
    if request.method == 'POST':
        habit = get_object_or_404(Habit, pk=pk, user=request.user)
        habit.delete()
        messages.success(request, 'Habit deleted.')
    return redirect('habit_page')


# ==========================================
# MODULE 6: SUBSCRIPTION MANAGER VIEWS
# ==========================================
CURRENCY_SYMBOLS = {
    'MYR': 'RM',
    'SGD': 'SGD',
    'USD': 'USD',
    'EUR': 'EUR',
    'GBP': 'GBP',
}

# Approximate rates relative to 1 MYR (used only to normalize mixed-currency KPI totals)
RATES_FROM_MYR = {
    'MYR': Decimal('1.0000'),
    'SGD': Decimal('0.3030'),
    'USD': Decimal('0.2270'),
    'EUR': Decimal('0.2100'),
    'GBP': Decimal('0.1790'),
}


def convert_currency(amount, from_curr, to_curr):
    amt = Decimal(str(amount))
    from_code = (from_curr or 'MYR').upper()
    to_code = (to_curr or 'MYR').upper()
    if from_code == to_code:
        return amt
    in_myr = amt / RATES_FROM_MYR.get(from_code, Decimal('1.0000'))
    return in_myr * RATES_FROM_MYR.get(to_code, Decimal('1.0000'))


SUBSCRIPTION_BRANDS = {
    # AI & Developer Tools
    'claude':      {'domain': 'claude.ai',          'bg': '#ffffff', 'color': '#d97757', 'label': 'C'},
    'anthropic':   {'domain': 'claude.ai',          'bg': '#ffffff', 'color': '#d97757', 'label': 'C'},
    'chatgpt':     {'domain': 'chatgpt.com',        'bg': '#ffffff', 'color': '#0f172a', 'label': 'G'},
    'openai':      {'domain': 'chatgpt.com',        'bg': '#ffffff', 'color': '#0f172a', 'label': 'G'},
    'gemini':      {'domain': 'gemini.google.com',  'bg': '#ffffff', 'color': '#4285f4', 'label': '✦'},
    'copilot':     {'domain': 'github.com',         'bg': '#ffffff', 'color': '#18181b', 'label': 'CP'},
    'cursor':      {'domain': 'cursor.com',         'bg': '#09090b', 'color': '#ffffff', 'label': 'CR'},
    'midjourney':  {'domain': 'midjourney.com',     'bg': '#ffffff', 'color': '#0f172a', 'label': 'MJ'},
    'perplexity':  {'domain': 'perplexity.ai',      'bg': '#111827', 'color': '#22d3ee', 'label': 'PX'},
    'github':      {'domain': 'github.com',         'bg': '#ffffff', 'color': '#18181b', 'label': 'GH'},

    # Video Streaming (Global & Malaysia)
    'netflix':     {'domain': 'netflix.com',        'bg': '#0b0b0d', 'color': '#e50914', 'label': 'N'},
    'youtube':     {'domain': 'youtube.com',        'bg': '#ffffff', 'color': '#ff0000', 'label': 'Y'},
    'disney':      {'domain': 'disneyplus.com',     'bg': '#0c1f6b', 'color': '#ffffff', 'label': 'D+'},
    'hotstar':     {'domain': 'hotstar.com',        'bg': '#0c1f6b', 'color': '#ffffff', 'label': 'D+'},
    'prime':       {'domain': 'primevideo.com',     'bg': '#00a8e1', 'color': '#ffffff', 'label': 'PV'},
    'amazon':      {'domain': 'amazon.com',         'bg': '#ffffff', 'color': '#ff9900', 'label': 'a'},
    'hbo':         {'domain': 'max.com',            'bg': '#090d16', 'color': '#ffffff', 'label': 'MAX'},
    'max':         {'domain': 'max.com',            'bg': '#090d16', 'color': '#ffffff', 'label': 'MAX'},
    'viu':         {'domain': 'viu.com',            'bg': '#ffb800', 'color': '#111827', 'label': 'viu'},
    'iqiyi':       {'domain': 'iq.com',             'bg': '#00be06', 'color': '#ffffff', 'label': 'iQIYI'},
    'astro':       {'domain': 'astro.com.my',       'bg': '#ffffff', 'color': '#e11d48', 'label': 'astro'},
    'sooka':       {'domain': 'sooka.my',           'bg': '#111827', 'color': '#ec4899', 'label': 'sooka'},
    'unifi':       {'domain': 'unifi.com.my',       'bg': '#ffffff', 'color': '#f97316', 'label': 'unifi'},
    'crunchyroll': {'domain': 'crunchyroll.com',    'bg': '#ffffff', 'color': '#f47521', 'label': 'CR'},
    'bilibili':    {'domain': 'bilibili.tv',        'bg': '#ffffff', 'color': '#fb7299', 'label': 'B'},
    'twitch':      {'domain': 'twitch.tv',          'bg': '#9146ff', 'color': '#ffffff', 'label': 'TW'},

    # Music & Audio
    'spotify':     {'domain': 'open.spotify.com',   'bg': '#191414', 'color': '#1ed760', 'label': 'S'},
    'apple music': {'domain': 'music.apple.com',    'bg': '#fa243c', 'color': '#ffffff', 'label': '♪'},
    'joox':        {'domain': 'joox.com',           'bg': '#10b981', 'color': '#ffffff', 'label': 'JOOX'},
    'tidal':       {'domain': 'tidal.com',          'bg': '#09090b', 'color': '#ffffff', 'label': 'TD'},
    'audible':     {'domain': 'audible.com',        'bg': '#ffffff', 'color': '#f59e0b', 'label': 'AU'},

    # Design, Productivity & Cloud
    'figma':       {'domain': 'figma.com',          'bg': '#1e1e1e', 'color': '#a259ff', 'label': 'F'},
    'canva':       {'domain': 'canva.com',          'bg': '#ffffff', 'color': '#00c4cc', 'label': 'C'},
    'adobe':       {'domain': 'adobe.com',          'bg': '#fa0f00', 'color': '#ffffff', 'label': 'Ai'},
    'notion':      {'domain': 'notion.so',          'bg': '#ffffff', 'color': '#0f172a', 'label': 'N'},
    'microsoft':   {'domain': 'microsoft.com',      'bg': '#ffffff', 'color': '#f25022', 'label': 'M365'},
    'office':      {'domain': 'office.com',         'bg': '#ffffff', 'color': '#f25022', 'label': 'M365'},
    'google':      {'domain': 'one.google.com',     'bg': '#ffffff', 'color': '#4285f4', 'label': 'G'},
    'icloud':      {'domain': 'icloud.com',         'bg': '#ffffff', 'color': '#0ea5e9', 'label': 'iC'},
    'apple':       {'domain': 'apple.com',          'bg': '#ffffff', 'color': '#18181b', 'label': 'A'},
    'dropbox':     {'domain': 'dropbox.com',        'bg': '#ffffff', 'color': '#0061ff', 'label': 'DB'},
    'grammarly':   {'domain': 'grammarly.com',      'bg': '#15c39a', 'color': '#ffffff', 'label': 'G'},
    'duolingo':    {'domain': 'duolingo.com',       'bg': '#58cc02', 'color': '#ffffff', 'label': 'DUO'},
    'linkedin':    {'domain': 'linkedin.com',       'bg': '#0a66c2', 'color': '#ffffff', 'label': 'in'},
    'zoom':        {'domain': 'zoom.us',            'bg': '#2d8cff', 'color': '#ffffff', 'label': 'ZM'},

    # Malaysia Everyday & Lifestyle
    'grab':        {'domain': 'grab.com',           'bg': '#ffffff', 'color': '#00b14f', 'label': 'Grab'},
    'shopee':      {'domain': 'shopee.com.my',      'bg': '#ee4d2d', 'color': '#ffffff', 'label': 'S'},
    'foodpanda':   {'domain': 'foodpanda.my',       'bg': '#d70f64', 'color': '#ffffff', 'label': 'fp'},
    'tng':         {'domain': 'touchngo.com.my',    'bg': '#015abf', 'color': '#ffffff', 'label': 'TNG'},
    'touch':       {'domain': 'touchngo.com.my',    'bg': '#015abf', 'color': '#ffffff', 'label': 'TNG'},

    # Gaming & VPN
    'playstation': {'domain': 'playstation.com',    'bg': '#003791', 'color': '#ffffff', 'label': 'PS'},
    'ps plus':     {'domain': 'playstation.com',    'bg': '#003791', 'color': '#ffffff', 'label': 'PS'},
    'xbox':        {'domain': 'xbox.com',           'bg': '#107c10', 'color': '#ffffff', 'label': 'XB'},
    'nintendo':    {'domain': 'nintendo.com',       'bg': '#e60012', 'color': '#ffffff', 'label': 'NS'},
    'discord':     {'domain': 'discord.com',        'bg': '#5865f2', 'color': '#ffffff', 'label': 'DC'},
    'nordvpn':     {'domain': 'nordvpn.com',        'bg': '#ffffff', 'color': '#4687ff', 'label': 'VPN'},
    'expressvpn':  {'domain': 'expressvpn.com',     'bg': '#da3940', 'color': '#ffffff', 'label': 'VPN'},

    # Fitness
    'anytime':     {'domain': 'anytimefitness.my',  'bg': '#ffffff', 'color': '#7c3aed', 'label': 'AF'},
    'fitness':     {'domain': 'fitnessfirst.com.my','bg': '#ffffff', 'color': '#ef4444', 'label': 'FF'},
    'gym':         {'domain': 'anytimefitness.my',  'bg': '#f97316', 'color': '#ffffff', 'label': 'GYM'},
    'strava':      {'domain': 'strava.com',         'bg': '#fc4c02', 'color': '#ffffff', 'label': 'ST'},
}

SUBSCRIPTION_OPTIONS = [
    'Netflix', 'Spotify', 'YouTube Premium', 'ChatGPT Plus', 'Claude Pro',
    'Gemini Advanced', 'Google One', 'iCloud+', 'Apple Music', 'Apple One',
    'Disney+ Hotstar', 'Amazon Prime', 'HBO Max', 'Viu', 'iQIYI', 'Astro',
    'sooka', 'Unifi TV', 'Crunchyroll', 'Bilibili', 'Twitch', 'Figma',
    'Canva Pro', 'Adobe Creative Cloud', 'Notion', 'Microsoft 365',
    'GitHub Copilot', 'Cursor Pro', 'Midjourney', 'Perplexity Pro',
    'Dropbox', 'Grammarly', 'Duolingo Super', 'LinkedIn Premium', 'Zoom Pro',
    'GrabUnlimited', 'ShopeeVIP', 'pandapro', 'PlayStation Plus',
    'Xbox Game Pass', 'Nintendo Switch Online', 'Discord Nitro',
    'NordVPN', 'ExpressVPN', 'Anytime Fitness', 'Fitness First', 'Strava',
]


def get_subscription_brand(service_name):
    clean = (service_name or '').strip().lower()
    for key in sorted(SUBSCRIPTION_BRANDS.keys(), key=len, reverse=True):
        if key in clean:
            brand = SUBSCRIPTION_BRANDS[key].copy()
            brand['logo_url'] = f"https://www.google.com/s2/favicons?domain={brand['domain']}&sz=128"
            brand['url'] = f"https://{brand['domain']}"
            return brand

    first_word = re.sub(r'[^a-z0-9]', '', clean.split()[0]) if clean else ''
    domain = f"{first_word}.com" if len(first_word) >= 3 else ''
    logo_url = f"https://www.google.com/s2/favicons?domain={domain}&sz=128" if domain else ''

    return {
        'domain': domain,
        'url': f"https://{domain}" if domain else '',
        'logo_url': logo_url,
        'bg': 'rgba(56, 189, 248, 0.18)',
        'color': '#38bdf8',
        'label': (service_name or 'S').strip()[:1].upper(),
    }


@never_cache
@login_required
def subscription_page(request):
    today = timezone.localdate()
    user_settings, _ = UserSettings.objects.get_or_create(user=request.user)
    reminder_window = getattr(user_settings, 'sub_reminder_days', 3) or 3
    default_currency = (getattr(user_settings, 'currency', 'MYR') or 'MYR').upper()
    currency_symbol = CURRENCY_SYMBOLS.get(default_currency, default_currency)

    subs = list(
        Subscription.objects.filter(user=request.user, is_active=True).order_by('next_billing_date', 'pk')
    )

    monthly_total = Decimal('0.00')
    yearly_estimate = Decimal('0.00')
    monthly_count = 0
    yearly_count = 0

    for sub in subs:
        sub_curr = (getattr(sub, 'currency', '') or default_currency).upper()
        sub.currency_code = sub_curr
        sub.display_symbol = CURRENCY_SYMBOLS.get(sub_curr, sub_curr)

        converted_cost = convert_currency(sub.cost, sub_curr, default_currency)
        converted_annual = convert_currency(sub.annual_cost, sub_curr, default_currency)

        if sub.billing_cycle == 'YEARLY':
            yearly_count += 1
            monthly_total += converted_cost / Decimal('12')
            sub.cycle_label = 'year'
        else:
            monthly_count += 1
            monthly_total += converted_cost
            sub.cycle_label = 'month'

        yearly_estimate += converted_annual
        days_until = (sub.next_billing_date - today).days
        sub.days_until = days_until
        sub.brand = get_subscription_brand(sub.service_name)
        sub.filter_bucket = 'today' if days_until == 0 else ('upcoming' if 0 < days_until <= 7 else 'later')

        if days_until < 0:
            sub.warning_label = f"Overdue ({abs(days_until)}d)"
        elif days_until == 0:
            sub.warning_label = "Due today"
        elif days_until <= reminder_window:
            sub.warning_label = f"{days_until} day" if days_until == 1 else f"{days_until} days"
        else:
            sub.warning_label = None

    active_count = len(subs)
    avg_per_service = (monthly_total / active_count) if active_count > 0 else Decimal('0.00')

    return render(request, 'dashboard/subscriptions.html', {
        'module_title': 'Module 6: Subscriptions',
        'today_iso': today.isoformat(),
        'reminder_window': reminder_window,
        'default_currency': default_currency,
        'currency_symbol': currency_symbol,
        'currency_choices': list(CURRENCY_SYMBOLS.keys()),
        'subscriptions': subs,
        'active_count': active_count,
        'monthly_total': f"{monthly_total:.2f}",
        'yearly_estimate': f"{yearly_estimate:.2f}",
        'avg_per_service': f"{avg_per_service:.2f}",
        'monthly_count': monthly_count,
        'yearly_count': yearly_count,
        'service_options': SUBSCRIPTION_OPTIONS,
    })


@login_required
@require_POST
def add_subscription(request):
    today = timezone.localdate()
    user_settings, _ = UserSettings.objects.get_or_create(user=request.user)
    default_currency = (getattr(user_settings, 'currency', 'MYR') or 'MYR').upper()

    service_name = re.sub(r'\s+', ' ', request.POST.get('service_name', '')).strip()
    raw_cost = request.POST.get('cost', '0').strip()
    currency = request.POST.get('currency', default_currency).strip().upper()
    billing_cycle = request.POST.get('billing_cycle', 'MONTHLY').strip().upper()
    date_str = request.POST.get('next_billing_date', '').strip()

    if not service_name:
        messages.error(request, 'Service name cannot be empty.')
        return redirect('subscription_page')

    if Subscription.objects.filter(
        user=request.user,
        is_active=True,
        service_name__iexact=service_name,
    ).exists():
        messages.error(request, f'You already have an active "{service_name}" subscription.')
        return redirect('subscription_page')

    if currency not in CURRENCY_SYMBOLS:
        currency = default_currency
    if billing_cycle not in ('MONTHLY', 'YEARLY'):
        billing_cycle = 'MONTHLY'

    try:
        cost_val = Decimal(raw_cost)
    except (InvalidOperation, ValueError):
        cost_val = Decimal('0.00')

    try:
        next_date = date.fromisoformat(date_str) if date_str else today
    except ValueError:
        next_date = today

    if cost_val > 0:
        Subscription.objects.create(
            user=request.user,
            service_name=service_name,
            cost=cost_val,
            currency=currency,
            billing_cycle=billing_cycle,
            next_billing_date=next_date,
        )
        messages.success(request, f'Added {service_name} subscription.')
    return redirect('subscription_page')


@login_required
@require_POST
def edit_subscription(request, pk):
    sub = get_object_or_404(Subscription, pk=pk, user=request.user)
    service_name = re.sub(r'\s+', ' ', request.POST.get('service_name', '')).strip()
    raw_cost = request.POST.get('cost', '').strip()
    currency = request.POST.get('currency', '').strip().upper()
    billing_cycle = request.POST.get('billing_cycle', '').strip().upper()
    date_str = request.POST.get('next_billing_date', '').strip()

    if not service_name:
        messages.error(request, 'Service name cannot be empty.')
        return redirect('subscription_page')

    if Subscription.objects.filter(
        user=request.user,
        is_active=True,
        service_name__iexact=service_name,
    ).exclude(pk=sub.pk).exists():
        messages.error(request, f'You already have an active "{service_name}" subscription.')
        return redirect('subscription_page')

    sub.service_name = service_name
    if raw_cost:
        try:
            amt = Decimal(raw_cost)
            if amt > 0:
                sub.cost = amt
        except (InvalidOperation, ValueError):
            pass
    if currency in CURRENCY_SYMBOLS:
        sub.currency = currency
    if billing_cycle in ('MONTHLY', 'YEARLY'):
        sub.billing_cycle = billing_cycle
    if date_str:
        try:
            sub.next_billing_date = date.fromisoformat(date_str)
        except ValueError:
            pass

    sub.save()
    messages.success(request, f'Updated {sub.service_name}.')
    return redirect('subscription_page')


@login_required
@require_POST
def delete_subscription(request, pk):
    sub = get_object_or_404(Subscription, pk=pk, user=request.user)
    sub.delete()
    messages.success(request, 'Subscription removed.')
    return redirect('subscription_page')