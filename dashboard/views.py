from django.shortcuts import render, redirect, get_object_or_404
from .models import Task
from .forms import TaskForm

# 1. Read
def task_list(request):
    tasks = Task.objects.all().order_by('-created_at')
    return render(request, 'dashboard/task_list.html', {'tasks': tasks})

# 2. Create
def task_create(request):
    if request.method == 'POST':
        form = TaskForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect('task_list')
    else:
        form = TaskForm()
    return render(request, 'dashboard/task_form.html', {'form': form, 'title': 'New Task'})

# 3. Update
def task_update(request, pk):
    task = get_object_or_404(Task, pk=pk)
    if request.method == 'POST':
        form = TaskForm(request.POST, instance=task)
        if form.is_valid():
            form.save()
            return redirect('task_list')
    else:
        form = TaskForm(instance=task)
    return render(request, 'dashboard/task_form.html', {'form': form, 'title': '编辑任务'})

# 4. Delete
def task_delete(request, pk):
    task = get_object_or_404(Task, pk=pk)
    if request.method == 'POST':
        task.delete()
        return redirect('task_list')
    return render(request, 'dashboard/task_confirm_delete.html', {'task': task})