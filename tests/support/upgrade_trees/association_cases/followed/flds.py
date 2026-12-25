from protean.fields import String

CODE = String(identifier=True, max_length=5)
FIELDS = {"code": CODE}


def key():
    return String(identifier=True, max_length=5)
