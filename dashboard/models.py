from django.db import models

class Task(models.Model):
    title = models.CharField(max_length=200, verbose_name="Task Title")
    description = models.TextField(blank=True, verbose_name="Description")
    due_date = models.DateField(verbose_name="Due Date")
    is_completed = models.BooleanField(default=False, verbose_name="Is Completed")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title