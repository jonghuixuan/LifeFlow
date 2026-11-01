from django.db import models

class Tag(models.Model):
    name = models.CharField(max_length=50, unique=True, verbose_name="Tag Name")

    def __str__(self):
        return self.name

class Task(models.Model):
    title = models.CharField(max_length=200, verbose_name="Task Title")
    description = models.TextField(blank=True, verbose_name="Description")
    due_date = models.DateField(verbose_name="Due Date")
    is_completed = models.BooleanField(default=False, verbose_name="Is Completed")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title

class Habit(models.Model):
    name = models.CharField(max_length=100, unique=True, verbose_name="Habit Name")
    target_days = models.IntegerField(default=21, verbose_name="Target Days")
    current_streak = models.IntegerField(default=0, verbose_name="Current Streak")
    created_at = models.DateField(auto_now_add=True)

    def __str__(self):
        return self.name

class Transaction(models.Model):
    TRANSACTION_TYPES = [
        ('income', 'Income'),
        ('expense', 'Expense'),
    ]
    title = models.CharField(max_length=200, verbose_name="Transaction Title")
    amount = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="Amount")
    transaction_type = models.CharField(max_length=10, choices=TRANSACTION_TYPES, verbose_name="Transaction Type")
    date = models.DateField(verbose_name="Date")

    def __str__(self):
        return f"{self.title} ({self.amount})"

class WishList(models.Model):
    CATEGORY_CHOICES = [
        ('MOVIES', 'Movies'),
        ('BOOKS', 'Books'),
    ]

    STATUS_CHOICES = [
        ('WANT', 'Want to Read/Watch'),
        ('IN_PROGRESS', 'In Progress'),
        ('DONE', 'Completed'),
    ]

    title = models.CharField(max_length=200, verbose_name="Wish List Item")
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, verbose_name="Category")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='WANT', verbose_name="Status")
    
    def __str__(self):
        return self.title

class Diary(models.Model):
    title = models.CharField(max_length=200, verbose_name="Diary Title")
    content = models.TextField(verbose_name="Content")
    mood = models.CharField(max_length=50, verbose_name="Mood")
    date = models.DateField(auto_now_add=True, verbose_name="Date")

    def __str__(self):
        return self.title

class Milestone(models.Model):
    title = models.CharField(max_length=200, verbose_name="Milestone Title")
    target_date = models.DateField(verbose_name="Target Date")

    def __str__(self):
        return self.title

class Bookmark(models.Model):
    title = models.CharField(max_length=200, verbose_name="Bookmark Title")
    url = models.URLField(verbose_name="URL")
    remark = models.TextField(blank=True, verbose_name="Remark")

    def __str__(self):
        return self.title