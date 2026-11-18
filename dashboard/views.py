from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from allauth.socialaccount.models import SocialAccount
from .models import Task
from .forms import TaskForm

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
            user_obj = User.objects.filter(email__iexact=raw_input).first() or \
                       User.objects.filter(username__iexact=raw_input).first()

            if user_obj:
                # 2. Check if linked to Google OR missing a usable password
                is_google = SocialAccount.objects.filter(user=user_obj, provider='google').exists()
                has_no_pass = not user_obj.has_usable_password()

                if is_google or has_no_pass:
                    messages.error(
                        request,
                        "This account was created with Google. Please click 'Continue with Google' to sign in."
                    )
                    return render(request, 'dashboard/auth.html')

                # 3. Standard local user login check
                user = authenticate(request, username=user_obj.username, password=password)
                if user is not None:
                    login(request, user)
                    return redirect('workspace_hub')

            # Fallback error for invalid inputs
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
                            "An account with this email exists via Google. Please sign in with Google."
                        )
                    else:
                        messages.error(request, 'Email already registered.')
                else:
                    # Create user and assign backend explicitly for allauth compatibility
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
# QUICK STARTUP PAGE, MAIN DASHBOARD & SETTINGS
# ==========================================
@login_required
def workspace_hub(request):
    return render(request, 'dashboard/workspace.html')


@login_required
def dashboard_home(request):
    return render(request, 'dashboard/index.html')


@login_required
def settings_page(request):
    return render(request, 'dashboard/settings.html')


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