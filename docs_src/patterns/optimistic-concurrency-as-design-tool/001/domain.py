from protean import (
    Aggregate,
    ApplicationService,
    Domain,
    Event,
    UnitOfWork,
    current_domain,
)
from protean.fields import auto

domain = Domain(name="OptimisticConcurrencyPreferences")


# --8<-- [start:aggregate]
class UserPreferences(Aggregate):
    user_id: str = auto(identifier=True)
    theme: str = "light"
    language: str = "en"
    notifications_enabled: bool = True
    sidebar_collapsed: bool = False

    def update_theme(self, theme: str) -> None:
        self.theme = theme
        self.raise_(
            ThemeUpdated(
                user_id=self.user_id,
                theme=theme,
            )
        )

    def toggle_notifications(self, enabled: bool) -> None:
        self.notifications_enabled = enabled
        self.raise_(
            NotificationsToggled(
                user_id=self.user_id,
                enabled=enabled,
            )
        )


class ThemeUpdated(Event, part_of=UserPreferences):
    user_id: str
    theme: str


class NotificationsToggled(Event, part_of=UserPreferences):
    user_id: str
    enabled: bool


# --8<-- [end:aggregate]


# --8<-- [start:service]
from protean.exceptions import ExpectedVersionError

MAX_RETRIES = 3


class PreferencesService(ApplicationService, part_of=UserPreferences):
    def update_theme(self, user_id: str, theme: str) -> UserPreferences:
        attempt = 1
        while True:
            try:
                # Each attempt is its own transaction. A conflict can surface
                # when the unit of work commits, so the except clause must
                # sit outside the `with` block.
                with UnitOfWork():
                    repo = current_domain.repository_for(UserPreferences)
                    prefs = repo.get(user_id)
                    prefs.update_theme(theme)
                    repo.add(prefs)
                return prefs
            except ExpectedVersionError:
                if attempt == MAX_RETRIES:
                    raise
                attempt += 1


# --8<-- [end:service]

domain.init()
