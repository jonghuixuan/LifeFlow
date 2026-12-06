import calendar
import json
from datetime import date, datetime, time, timedelta
from allauth.socialaccount.models import SocialAccount
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import User
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from .forms import TaskForm
from .models import Habit, HabitCheckin, Task, UserProfile, UserSettings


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
        # 1. Task Deadline Alerts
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

        # 2. Scheduled Habit Reminders (from habits with reminder_enabled=True)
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

        # 3. Proactive Habit Streak-at-Risk Alerts (only for habits scheduled today)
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
    tasks = list(
        Task.objects.filter(user=request.user).values(
            'title', 'subject', 'priority', 'status', 'deadline', 'estimated_hours'
        )
    )
    habits = list(
        Habit.objects.filter(user=request.user).values(
            'name', 'frequency', 'start_date', 'reminder_enabled', 'reminder_time', 'created_at'
        )
    )
    payload = {
        'account': {
            'username': request.user.username,
            'email': request.user.email,
            'date_joined': request.user.date_joined.isoformat(),
        },
        'tasks': tasks,
        'habits': habits,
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

@never_cache
@login_required
def habit_page(request):
    today = timezone.localdate()

    # Handle Month Navigation (?year=2026&month=4)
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

    # Fetch completed HabitCheckin entries for calendar month + 365-day streak lookback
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

    # 1. Today's Habits & Progress
    todays_habits = [h for h in habits if is_habit_active_on(h, today)]
    todays_completed_ids = completed_map.get(today, set())

    for h in habits:
        h.is_scheduled_today = is_habit_active_on(h, today)
        h.is_completed_today = h.pk in todays_completed_ids

    today_total = len(todays_habits)
    today_done = sum(1 for h in todays_habits if h.is_completed_today)
    today_remaining = max(0, today_total - today_done)
    today_pct = round((today_done / today_total) * 100) if today_total > 0 else 0

    # 2. Weekly Completion (Sunday to Saturday of current week)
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

    # 3. Full-Completion Streak & 5-Tier Flame Logic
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

    personal_best = max([getattr(h, 'longest_streak', 0) for h in habits] + [full_streak])
    streak_flame = get_streak_tier(full_streak)

    # 4. Calendar Grid Highlight Logic (Blue = all-done, Yellow = partial, Red = none-done)
    cal = calendar.Calendar(firstweekday=6)
    month_weeks = []
    for week in cal.monthdatescalendar(year, month):
        week_cells = []
        for cell_date in week:
            if cell_date.month != month:
                week_cells.append({'day': '', 'status': 'empty'})
                continue

            status = 'future'
            if cell_date <= today:
                active = [h for h in habits if is_habit_active_on(h, cell_date)]
                if active:
                    done_ids = completed_map.get(cell_date, set())
                    done_count = sum(1 for h in active if h.pk in done_ids)
                    if done_count == len(active):
                        status = 'all-done'
                    elif done_count > 0:
                        status = 'partial'
                    else:
                        status = 'none-done' if cell_date < today else 'in-progress-zero'
                else:
                    status = 'no-habits'

            week_cells.append({
                'day': cell_date.day,
                'date_str': cell_date.isoformat(),
                'is_today': cell_date == today,
                'status': status,
            })
        month_weeks.append(week_cells)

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
def subscription_page(request):
    return render(request, 'dashboard/subscriptions.html', {'module_title': 'Module 6: Subscriptions'})


# ==========================================
# MODULE 5: HABIT TRACKER CRUD VIEWS
# ==========================================
@login_required
@require_POST
def toggle_habit_checkin(request, pk):
    habit = get_object_or_404(Habit, pk=pk, user=request.user)
    today = timezone.localdate()

    # Safely toggle today's check-in
    existing_qs = HabitCheckin.objects.filter(habit=habit, date=today).order_by('pk')
    if existing_qs.exists():
        checkin = existing_qs.first()
        new_state = not checkin.completed
        existing_qs.update(completed=new_state)
        is_completed = new_state
    else:
        HabitCheckin.objects.create(habit=habit, date=today, completed=True)
        is_completed = True

    # Recalculate individual habit streak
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

    # If AJAX request, return exact updated stats immediately (no 302 redirect)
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

        personal_best = max([getattr(h, 'longest_streak', 0) for h in habits] + [full_streak])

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

    if is_completed:
        messages.success(request, f"Checked in '{habit.name}'!")
    return redirect('habit_page')

@login_required
def add_habit(request):
    if request.method == 'POST':
        name = request.POST.get('habit_name', '').strip()
        frequency = request.POST.get('frequency', 'daily')
        start_date_str = request.POST.get('start_date')
        reminder_enabled = request.POST.get('reminder_enabled') == 'on'
        reminder_time_str = request.POST.get('reminder_time')

        start_date = (
            datetime.strptime(start_date_str, '%Y-%m-%d').date()
            if start_date_str else timezone.localdate()
        )
        reminder_time = (
            datetime.strptime(reminder_time_str, '%H:%M').time()
            if (reminder_enabled and reminder_time_str) else None
        )

        if name:
            Habit.objects.create(
                user=request.user,
                name=name,
                frequency=frequency,
                start_date=start_date,
                reminder_enabled=reminder_enabled,
                reminder_time=reminder_time,
            )
            messages.success(request, f"Habit '{name}' added!")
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

    if name:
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
    return redirect('habit_page')

@login_required
def delete_habit(request, pk):
    if request.method == 'POST':
        habit = get_object_or_404(Habit, pk=pk, user=request.user)
        habit.delete()
        messages.success(request, 'Habit deleted.')
    return redirect('habit_page')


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