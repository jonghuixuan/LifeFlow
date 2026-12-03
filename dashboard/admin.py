from django.contrib import admin
from .models import *

admin.site.register(Transaction)
admin.site.register(FitnessLog)
admin.site.register(HealthMetric)
admin.site.register(Task)
admin.site.register(MoodEntry)
admin.site.register(Habit)
admin.site.register(HabitCheckin)
admin.site.register(Subscription)