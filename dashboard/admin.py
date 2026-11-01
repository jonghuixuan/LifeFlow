from django.contrib import admin
from .models import *

admin.site.register(Tag)
admin.site.register(Task)
admin.site.register(Habit)
admin.site.register(Transaction)
admin.site.register(WishList)
admin.site.register(Diary)