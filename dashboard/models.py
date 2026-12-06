import datetime
from django.db import models
from django.contrib.auth.models import User
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

class UserProfile(models.Model):
    THEME_CHOICES = [
        ('dark', 'Dark'),
        ('light', 'Light'),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    full_name = models.CharField(max_length=100, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    about_me = models.TextField(blank=True, default="A student who loves productivity!")
    avatar = models.ImageField(upload_to='avatars/', null=True, blank=True)
    theme_preference = models.CharField(max_length=10, choices=THEME_CHOICES, default='dark')
    email_notifications = models.BooleanField(default=True)
    push_notifications = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.user.username}'s Profile"

class UserSettings(models.Model):
    CURRENCY_CHOICES = [
        ('MYR', 'MYR (RM)'),
        ('USD', 'USD ($)'),
        ('SGD', 'SGD ($)'),
        ('EUR', 'EUR (€)'),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='settings')
    currency = models.CharField(max_length=5, choices=CURRENCY_CHOICES, default='MYR')
    monthly_budget_limit = models.DecimalField(max_digits=10, decimal_places=2, default=1500.00)
    task_reminder_days = models.PositiveSmallIntegerField(default=3)
    sub_reminder_days = models.PositiveSmallIntegerField(default=5)
    auto_archive_tasks = models.BooleanField(default=False)
    use_24h_time = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.user.username}'s Settings"

# ==========================================
# MODULE 1: Smart Expense & Budget Management
# ==========================================
class Transaction(models.Model):
    TYPE_CHOICES = [
        ('expense', 'Expense'),
        ('income', 'Income'),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='transactions')
    title = models.CharField(max_length=150)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    transaction_type = models.CharField(max_length=10, choices=TYPE_CHOICES, default='expense')
    category = models.CharField(max_length=60, default='Daily Uses')
    date = models.DateField(default=timezone.now)
    notes = models.TextField(blank=True, null=True)
    receipt_image = models.ImageField(upload_to='receipts/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-pk']

    @property
    def type(self):
        return self.transaction_type

    def __str__(self):
        return f"{self.title} ({self.transaction_type}: RM {self.amount})"


# ==========================================
# MODULE 2: Physical Health & Fitness Tracking
# ==========================================
class FitnessLog(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='fitness_logs')
    activity_name = models.CharField(max_length=100)  # e.g., Running, Gym, Swimming
    duration_minutes = models.PositiveIntegerField()
    calories_burned = models.PositiveIntegerField(default=0)
    date = models.DateField(default=timezone.now)

    def __str__(self):
        return f"{self.user.username} - {self.activity_name} ({self.duration_minutes} mins)"


class HealthMetric(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='health_metrics')
    date = models.DateField(default=timezone.now)
    weight_kg = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    water_intake_ml = models.PositiveIntegerField(default=0)  # Total ml for the day
    target_weight_kg = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    target_water_ml = models.PositiveIntegerField(default=2000)

    class Meta:
        unique_together = ('user', 'date')

    def __str__(self):
        return f"{self.user.username} - Health ({self.date})"


# ==========================================
# MODULE 3: Task & Academic Goal Management
# ==========================================
class Task(models.Model):
    STATUS_CHOICES = [
        ('TODO', 'To-Do'),
        ('IN_PROGRESS', 'In Progress'),
        ('DONE', 'Done'),
    ]

    PRIORITY_CHOICES = [
        ('LOW', 'Low'),
        ('MEDIUM', 'Medium'),
        ('HIGH', 'High'),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='tasks')
    title = models.CharField(max_length=200)
    subject = models.CharField(max_length=100, blank=True, null=True)  # e.g., Math, CS
    deadline = models.DateTimeField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='TODO')
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default='MEDIUM')
    estimated_hours = models.DecimalField(max_digits=4, decimal_places=1, default=1.0)
    total_focus_seconds = models.PositiveIntegerField(default=0)  # Recorded by Focus Timer
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['deadline', '-priority']

    def __str__(self):
        return f"{self.title} [{self.status}]"


# ==========================================
# MODULE 4: Mental Well-being & Mood Tracker
# ==========================================
class MoodEntry(models.Model):
    MOOD_CHOICES = [
        (1, 'Very Bad 😠'),
        (2, 'Bad 🙁'),
        (3, 'Neutral 😐'),
        (4, 'Good 🙂'),
        (5, 'Great 😊'),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='mood_entries')
    date = models.DateField(default=timezone.now)
    mood_rating = models.IntegerField(choices=MOOD_CHOICES, default=3)
    stress_level = models.IntegerField(default=5)  # 1 to 10 scale
    journal_text = models.TextField(blank=True, null=True)
    sentiment_polarity = models.FloatField(default=0.0)  # Calculated via VADER NLP
    sentiment_label = models.CharField(max_length=15, default='Neutral')

    class Meta:
        ordering = ['-date']

    def __str__(self):
        return f"{self.user.username} - Mood {self.mood_rating}/5 ({self.date})"

# ==========================================
# MODULE 5: Habit Building & Streak Tracker
# ==========================================
class Habit(models.Model):
    FREQUENCY_CHOICES = [
        ("daily", "Daily"),
        ("mon", "Every Mon"),
        ("tue", "Every Tue"),
        ("wed", "Every Wed"),
        ("thu", "Every Thu"),
        ("fri", "Every Fri"),
        ("sat", "Every Sat"),
        ("sun", "Every Sun"),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="habits")
    name = models.CharField(max_length=120)
    frequency = models.CharField(max_length=10, choices=FREQUENCY_CHOICES, default="daily")
    start_date = models.DateField(default=timezone.localdate)
    reminder_enabled = models.BooleanField(default=False)
    reminder_time = models.TimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def frequency_label(self):
        return dict(self.FREQUENCY_CHOICES).get(self.frequency, "Daily")

    def is_scheduled_on(self, target_date):
        if target_date < self.start_date:
            return False
        if self.frequency == "daily":
            return True
        weekday_map = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
        return weekday_map[target_date.weekday()] == self.frequency
    

class HabitCheckin(models.Model):
    habit = models.ForeignKey(Habit, on_delete=models.CASCADE, related_name='logs')
    date = models.DateField(default=timezone.now)
    completed = models.BooleanField(default=True)

    class Meta:
        unique_together = ('habit', 'date')

    def __str__(self):
        return f"{self.habit.name} - {self.date}"


# --- Django Signal for Automated Streak Calculation ---
@receiver(post_save, sender=HabitCheckin)
def update_habit_streak(sender, instance, created, **kwargs):
    # if created and instance.completed:
    #     habit = instance.habit
    #     today = timezone.now().date()
    #     logs = habit.logs.filter(completed=True).values_list('date', flat=True).order_by('-date')

    #     # Recalculate consecutive streak
    #     streak = 0
    #     check_date = today
    #     for log_date in logs:
    #         if log_date == check_date:
    #             streak += 1
    #             check_date -= datetime.timedelta(days=1)
    #         elif log_date < check_date:
    #             break

    #     habit.current_streak = streak
    #     update_fields = ['current_streak']
    #     if hasattr(habit, 'longest_streak') and streak > habit.longest_streak:
    #         habit.longest_streak = streak
    #         update_fields.append('longest_streak')
    #     habit.save(update_fields=update_fields)
    pass


# ==========================================
# MODULE 6: Subscription & Recurring Payments
# ==========================================
class Subscription(models.Model):
    BILLING_CYCLES = [
        ('MONTHLY', 'Monthly'),
        ('YEARLY', 'Yearly'),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='subscriptions')
    service_name = models.CharField(max_length=100)  # e.g., Netflix, Spotify
    cost = models.DecimalField(max_digits=8, decimal_places=2)
    billing_cycle = models.CharField(max_length=10, choices=BILLING_CYCLES, default='MONTHLY')
    next_billing_date = models.DateField()
    payment_method = models.CharField(max_length=50, blank=True, null=True)  # e.g., Visa **** 1234
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['next_billing_date']

    @property
    def is_expiring_soon(self):
        """Returns True if billing date is within 3 days."""
        today = timezone.now().date()
        days_left = (self.next_billing_date - today).days
        return 0 <= days_left <= 3

    @property
    def annual_cost(self):
        """Converts monthly fees to annual cost."""
        if self.billing_cycle == 'MONTHLY':
            return self.cost * 12
        return self.cost

    def __str__(self):
        return f"{self.service_name} - RM{self.cost} ({self.billing_cycle})"