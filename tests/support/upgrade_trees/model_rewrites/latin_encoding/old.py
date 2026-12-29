# -*- coding: latin-1 -*-
# isort: skip_file
from protean import Domain
from protean.fields import String

d = Domain()


@d.aggregate(schema_name="crm_\u6f22")
class Customer:
    name = String(max_length=50, referenced_as="\u6f22")
    mood = String(max_length=50, referenced_as="mood_\U0001f600")
