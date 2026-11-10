from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from .models import Task
from .forms import TaskForm

# ==========================================
# AUTHENTICATION VIEWS
# ==========================================
def login_view(request):
    if request.user.is_authenticated:
        return redirect('dashboard_home')
        
    if request.method == 'POST':
        action = request.POST.get('action')
        
        # Handle Sign In
        if action == 'login':
            username_or_email = request.POST.get('email')
            password = request.POST.get('password')
            
            user = authenticate(request, username=username_or_email, password=password)
            if user is None:
                try:
                    user_obj = User.objects.get(email=username_or_email)
                    user = authenticate(request, username=user_obj.username, password=password)
                except User.DoesNotExist:
                    user = None
                    
            if user is not None:
                login(request, user)
                return redirect('dashboard_home')
            else:
                messages.error(request, 'Invalid email/username or password.')
                
        # Handle Sign Up
        elif action == 'register':
            username = request.POST.get('username')
            email = request.POST.get('email')
            password = request.POST.get('password')
            
            if User.objects.filter(username=username).exists():
                messages.error(request, 'Username already taken.')
            elif User.objects.filter(email=email).exists():
                messages.error(request, 'Email already registered.')
            else:
                user = User.objects.create_user(username=username, email=email, password=password)
                login(request, user)
                return redirect('dashboard_home')

    return render(request, 'dashboard/auth.html')

def logout_view(request):
    logout(request)
    return redirect('login')

@login_required
def dashboard_home(request):
    return render(request, 'dashboard/index.html')


# ==========================================
# MODULE 3: TASK MANAGEMENT CRUD VIEWS
# ==========================================
# 1. Read (Filter tasks for logged-in user only)
@login_required
def task_list(request):
    tasks = Task.objects.filter(user=request.user)
    return render(request, 'dashboard/task_list.html', {'tasks': tasks})

# 2. Create (Assign current logged-in user automatically)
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

# 3. Update (Ensure task belongs to logged-in user)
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

# 4. Delete (Ensure task belongs to logged-in user)
@login_required
def task_delete(request, pk):
    task = get_object_or_404(Task, pk=pk, user=request.user)
    if request.method == 'POST':
        task.delete()
        return redirect('task_list')
    return render(request, 'dashboard/task_confirm_delete.html', {'task': task})