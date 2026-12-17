# LifeFlow — Personal Productivity & Wellness System

LifeFlow is a full-stack **Django** web application designed to help users manage their daily routines, finances, tasks, mood, subscriptions, and physical wellness in one unified dashboard. Built with a clean, responsive UI, real-time AJAX interactions, and integrated AI/NLP pipelines, LifeFlow keeps all metrics synchronized around a single source of truth.

## Core Modules & Features

### 1. Finance Tracker Module

* **Income & Expense Management:** Record, edit, categorize, and delete daily financial transactions (`Transaction`).

* **Monthly Budget & Category Breakdown:** Track monthly income, spending, budget limit progress, month-over-month spending change, and a category donut chart alongside a full monthly history view.

* **Dual-Layer Receipt Scanner (Gemini 2.5 Flash + Local EasyOCR Fallback):** Upload receipt images to automatically extract merchant title, amount, category, and date. Inspects images for quality issues (`blurry`, `destroyed`, `cropped`, `low_light`, `not_receipt`) via **Gemini 2.5 Flash** first, and automatically falls back to **EasyOCR** + NumPy brightness/sharpness checks if the API is unavailable.

### 2. Health & Fitness Module

* **Daily KPI Tracking:** Log and monitor **Current Weight** (with automatic delta calculation against the previous log), **Water Intake** (interactive stepper increments with AJAX updates), and **Calories Burned** (compared against yesterday).

* **MET-Based Calorie Calculator:** Automatically estimates calories burned for workouts using each activity's base MET value (`ACTIVITIES`), intensity multiplier (`low`, `moderate`, `high`, `vigorous`), duration, and the user's latest logged `HealthMetric` weight.

* **Workout CRUD & Activity Trend Chart:** Add, edit, and delete workouts with strict non-future date and weight validation (`20–350 kg`), plus a dynamic **Activity Trend Chart** aggregating workout minutes across `7D`, `30D`, and `90D`.

### 3. Tasks & To-Do Module

* **Kanban Task Management:** Organize tasks across `TODO`, `IN_PROGRESS`, and `DONE` statuses with priority levels (`LOW`, `MEDIUM`, `HIGH`), subjects, deadlines, and focus timers (`total_focus_seconds`).

* **Real-Time Board Sync:** Supports drag-and-drop status moves, AJAX completion toggles, and bulk JSON board synchronization (`sync_tasks_api`).

### 4. Mood Journal Module

* **Daily Emotional Check-Ins:** Log daily mood rating (`1–5`), stress level (`0–5`), anxiety level (`0–5`), and journal reflections (`MoodEntry`).

* **Multimodal Sentiment Analysis (VADER NLP + Sarcasm/Masking Detection):** Blends VADER's `compound` text polarity (`45%`) with normalized mood, stress, and anxiety signals (`55%`). Explicitly detects **Sarcastic / Masked** entries when positive text contradicts low mood or high stress/anxiety, weighting the user's actual emotional state more heavily.

* **Historical Calendar & Monthly Insights:** Browse past mood entries by date and view monthly average mood, stress, polarity, and sentiment counts.

### 5. Habit Tracker Module

* **Full-Completion Streak Engine:** A day counts toward the active streak only when **100% of scheduled habits** for that day are completed, paired with an *"In progress"* grace state for the current day, a **5-tier flame badge** (`0`, `1–6`, `7–29`, `30–45`, `45+` days), and **Personal Best** tracking.

* **4-State Consistency Calendar Heatmap:** Color-coded monthly view distinguishing **All Done** (`all-done`), **Partial** (`partial`), **Missed** (`none-done`), and **In Progress**, with AJAX month navigation.

* **Schedule-Aware Locking:** Weekday-specific habits (`Daily` or `Every Mon–Sun`) automatically lock on non-scheduled days on both the frontend UI and backend `toggle_habit_checkin` endpoint.

* **Reminder Sync & Duplicate Protection:** Configure habit reminder times synced to LifeFlow's global **Notifications & Alerts** center, with case-insensitive duplicate habit name prevention (`name__iexact`).

### 6. Subscriptions Tracker Module

* **Recurring Payment Tracking:** Manage active monthly and yearly subscriptions (`Subscription`) with duplicate active-service protection (`service_name__iexact`) and automatic brand logo/domain detection.

* **Multi-Currency Normalization:** Supports `MYR`, `SGD`, `USD`, `EUR`, and `GBP`, converting mixed-currency subscriptions into the user's default workspace currency for accurate monthly and yearly KPI totals.

* **Renewal Warnings:** Flags overdue, due-today, and upcoming renewals based on each user's configured `sub_reminder_days` window.

### Main Dashboard, Search, Notifications & Data Portability

* **Unified Summary View:** Real-time overview syncing net balance, weekly income/expense series, active tasks, today's habits, current streak, and weekly mood trend.

* **Global Cross-Module Search:** Instant JSON search endpoint (`global_search`) querying Tasks, Habits, Mood entries, Finance transactions, Fitness logs, and active Subscriptions.

* **Centralized Notifications & Alerts:** Automatically surfaces task deadlines, scheduled habit reminders, streak-at-risk alerts, and upcoming subscription renewals.

* **Google OAuth & Account Security:** Supports standard authentication alongside Google OAuth (`django-allauth`) with password management and safe account deletion.

* **JSON Account Export:** Machine-readable full-account backup (`export_user_data`) exporting `account`, `settings`, `finance_transactions`, `health_metrics`, `fitness_logs`, `tasks`, `mood_entries`, `habits`, `habit_checkins`, and `subscriptions` in one portable JSON file.

## AI & Intelligent Automation

* **Multimodal VADER NLP (`vaderSentiment`):** Combines local rule-based sentiment scoring on journal text with self-reported mood, stress, and anxiety ratings to accurately classify entries and catch **Sarcastic / Masked** emotions with zero API latency.

* **Gemini 2.5 Flash (`google-genai`):** Primary receipt parser for the Finance module, returning strict structured JSON with built-in image quality diagnostics (`blurry`, `destroyed`, `cropped`, `low_light`, `not_receipt`).

* **EasyOCR Fallback (`easyocr` + `numpy` + `Pillow`):** Local OCR fallback pipeline that runs brightness and Laplacian sharpness checks before extracting merchant names, totals, dates, and category guesses from receipt images.

## Database Design & Integrity

LifeFlow uses Django ORM with SQLite (version-controlled via migrations) to enforce relational integrity and multi-user isolation across all six modules:

| Model | Module | Purpose | Key Constraints / Relationships |
| :--- | :--- | :--- | :--- |
| **`UserProfile` / `UserSettings`** | Account | Avatar, theme, currency, budget & reminder preferences | Linked to `User` |
| **`Transaction`** | Finance | Income & expense records | `ForeignKey(User, on_delete=models.CASCADE)` |
| **`HealthMetric`** | Health & Fitness | Daily weight & water summary | `ForeignKey(User, on_delete=models.CASCADE)` · `unique_together = ('user', 'date')` |
| **`FitnessLog`** | Health & Fitness | Individual workout sessions | `ForeignKey(User, on_delete=models.CASCADE)` · `PositiveIntegerField` for duration |
| **`Task`** | Tasks | User Kanban items, deadlines & focus time | `ForeignKey(User, on_delete=models.CASCADE)` |
| **`MoodEntry`** | Mood Journal | Daily mood, stress, anxiety, journal & sentiment | `ForeignKey(User, on_delete=models.CASCADE)` |
| **`Habit`** | Habit Tracker | User routine, frequency & reminder rule | `ForeignKey(User, on_delete=models.CASCADE)` · Duplicate `name__iexact` check |
| **`HabitCheckin`** | Habit Tracker | Daily completion records | `ForeignKey(Habit, on_delete=models.CASCADE)` · `unique_together = ('habit', 'date')` |
| **`Subscription`** | Subscriptions | Recurring bills, currency & billing cycles | `ForeignKey(User, on_delete=models.CASCADE)` · Duplicate active `service_name__iexact` check |

* **User-Scoped Security:** All queries filter explicitly by `user=request.user` via `get_object_or_404`.
* **Cascading Deletes:** Deleting a parent `Habit` or `User` automatically cleans up dependent child records (`on_delete=models.CASCADE`) to prevent orphaned rows.
* **Dynamic Single Source of Truth:** Streaks, completion percentages, and calendar heatmaps derive dynamically from `is_habit_active_on` to prevent out-of-sync historical snapshots.

## Tech Stack

* **Backend:** Python, Django (ORM, Auth, `django-allauth` Google OAuth, Admin Panel)
* **Frontend:** HTML5, CSS3, JavaScript (AJAX `fetch`, `DOMParser`)
* **Database:** SQLite3 (`db.sqlite3`)
* **AI / NLP / OCR / Imaging:** `google-genai` (Gemini 2.5 Flash), `vaderSentiment`, `easyocr`, `Pillow`, `numpy`
* **Developer Tools:** Django Debug Toolbar (for query inspection during development)

## Local Setup & Installation

1. **Clone the repository**
   ```bash
   git clone https://github.com/<your-username>/<your-repo-name>.git
   cd <your-repo-name>
   ```

2. **Create and activate a virtual environment**
   ```bash
   python -m venv venv
   # Windows (PowerShell):
   .\venv\Scripts\Activate.ps1
   # macOS / Linux:
   source venv/bin/activate
   ```

3. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure environment variables**
   Add your Gemini API key to your `.env` file (optional — the receipt scanner falls back to local EasyOCR if not set):
   ```env
   GEMINI_API_KEY=your_api_key_here
   ```

5. **Apply database migrations**
   ```bash
   python manage.py migrate
   ```

6. **Create a superuser (optional, for `/admin/`)**
   ```bash
   python manage.py createsuperuser
   ```

7. **Run the development server**
   ```bash
   python manage.py runserver
   ```
   Open `http://127.0.0.1:8000/dashboard/` in your browser.
