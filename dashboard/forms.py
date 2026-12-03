from django import forms
from .models import Transaction, FitnessLog, HealthMetric, Task, MoodEntry, Habit, Subscription

# 1. Smart Expense & Budget Form
class TransactionForm(forms.ModelForm):
    class Meta:
        model = Transaction
        fields = ['title', 'amount', 'transaction_type', 'category', 'date', 'receipt_image', 'notes']
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }

# 2. Physical Health & Fitness Forms
class FitnessLogForm(forms.ModelForm):
    class Meta:
        model = FitnessLog
        fields = ['activity_name', 'duration_minutes', 'calories_burned', 'date']
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
        }

class HealthMetricForm(forms.ModelForm):
    class Meta:
        model = HealthMetric
        fields = ['weight_kg', 'water_intake_ml', 'target_weight_kg', 'target_water_ml', 'date']
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
        }

# 3. Task & Academic Goal Form
class TaskForm(forms.ModelForm):
    class Meta:
        model = Task
        fields = ['title', 'subject', 'deadline', 'status', 'priority', 'estimated_hours']
        widgets = {
            'deadline': forms.DateTimeInput(attrs={'type': 'datetime-local', 'class': 'form-control'}),
            'title': forms.TextInput(attrs={'class': 'form-control'}),
            'subject': forms.TextInput(attrs={'class': 'form-control'}),
            'status': forms.Select(attrs={'class': 'form-select'}),
            'priority': forms.Select(attrs={'class': 'form-select'}),
            'estimated_hours': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.5'}),
        }

# 4. Mental Well-being & Mood Tracker Form
class MoodEntryForm(forms.ModelForm):
    class Meta:
        model = MoodEntry
        fields = ['mood_rating', 'stress_level', 'journal_text', 'date']
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'stress_level': forms.NumberInput(attrs={'min': 1, 'max': 10, 'class': 'form-control'}),
            'journal_text': forms.Textarea(attrs={'rows': 4, 'class': 'form-control'}),
        }

# 5. Habit Building & Streak Tracker Form
class HabitForm(forms.ModelForm):
    class Meta:
        model = Habit
        fields = ['name', 'frequency', 'start_date', 'reminder_enabled', 'reminder_time']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'lf-input'}),
            'frequency': forms.Select(attrs={'class': 'lf-input'}),
            'start_date': forms.DateInput(attrs={'type': 'date', 'class': 'lf-input'}),
            'reminder_enabled': forms.CheckboxInput(),
            'reminder_time': forms.TimeInput(attrs={'type': 'time', 'class': 'lf-input'}),
        }

# 6. Subscription & Recurring Expense Form
class SubscriptionForm(forms.ModelForm):
    class Meta:
        model = Subscription
        fields = ['service_name', 'cost', 'billing_cycle', 'next_billing_date', 'payment_method', 'is_active']
        widgets = {
            'next_billing_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'service_name': forms.TextInput(attrs={'class': 'form-control'}),
            'cost': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
        }