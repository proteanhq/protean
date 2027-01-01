from myapp import domain
from myapp.models import User
from protean import ApplicationService, use_case
from protean.utils.globals import current_domain


class UserApplicationServices(ApplicationService, part_of=User):
    @use_case
    def register_user(self, email, name):
        user = User(email=email, name=name)
        current_domain.repository_for(User).add(user)
        return user.user_id

    @use_case
    def activate_user(self, user_id):
        repo = current_domain.repository_for(User)
        user = repo.get(user_id)
        user.activate()
        repo.add(user)


domain.register(UserApplicationServices)
