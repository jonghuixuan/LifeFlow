self.addEventListener("install", (event) => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "SHOW_HABIT_REMINDER") {
    self.registration.showNotification("LifeFlow Habit Reminder", {
      body: event.data.body,
      icon: "/static/dashboard/images/logo.png",
      tag: "lifeflow-habit-" + event.data.habitId,
    });
  }
});