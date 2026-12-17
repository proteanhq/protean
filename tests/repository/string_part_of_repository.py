from protean import Repository


class AccountRepository(Repository, part_of="Account"):
    def find_active(self):
        return []
