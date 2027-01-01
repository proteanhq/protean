from protean.fields import FieldSpec


def test_identifier_in_repr():
    email = FieldSpec(str, identifier=True)
    ssn = FieldSpec(str, identifier=True, required=True)

    assert repr(email) == str(email) == "String(identifier=True)"
    assert repr(ssn) == str(ssn) == "String(identifier=True)"


def test_required_in_repr():
    name = FieldSpec(str, required=True)
    email = FieldSpec(str, default="John Doe")

    assert repr(name) == str(name) == "String(required=True)"
    assert repr(email) == str(email) == "String(default='John Doe')"


def test_description_in_repr():
    permit = FieldSpec(str, description="Licences and Approvals", required=True)
    name = FieldSpec(str, description="Full Name", required=True)

    assert (
        repr(permit)
        == str(permit)
        == "String(description='Licences and Approvals', required=True)"
    )
    assert repr(name) == str(name) == "String(description='Full Name', required=True)"


def test_string_repr_and_str():
    # A spec leaves sanitize unset, so both explicit values show. An unset
    # field cleans under `[field_defaults] sanitize = true`. An explicit
    # sanitize=False stays raw.
    str_obj1 = FieldSpec(str, max_length=50)
    str_obj2 = FieldSpec(str, max_length=255, min_length=50)
    str_obj3 = FieldSpec(str, sanitize=True)
    str_obj4 = FieldSpec(str, max_length=50, min_length=50, sanitize=True)
    str_obj5 = FieldSpec(str, default="John Doe")
    str_obj6 = FieldSpec(str, default="John Doe", min_length=50, max_length=50)
    str_obj7 = FieldSpec(str, sanitize=False)

    assert repr(str_obj1) == str(str_obj1) == "String(max_length=50)"
    assert repr(str_obj2) == str(str_obj2) == "String(max_length=255, min_length=50)"
    assert repr(str_obj3) == str(str_obj3) == "String(sanitize=True)"
    assert (
        repr(str_obj4)
        == str(str_obj4)
        == "String(max_length=50, min_length=50, sanitize=True)"
    )
    assert repr(str_obj5) == str(str_obj5) == "String(default='John Doe')"
    assert (
        repr(str_obj6)
        == str(str_obj6)
        == "String(default='John Doe', max_length=50, min_length=50)"
    )
    # An explicit opt-out is shown, so it stays distinguishable from unset.
    assert repr(str_obj7) == str(str_obj7) == "String(sanitize=False)"


def test_text_repr_and_str():
    text_obj1 = FieldSpec(str, field_kind="text", sanitize=True)
    text_obj2 = FieldSpec(str, field_kind="text", default="John Doe")
    text_obj3 = FieldSpec(str, field_kind="text", required=True, sanitize=True)
    text_obj4 = FieldSpec(str, field_kind="text", default="John Doe")
    text_obj5 = FieldSpec(str, field_kind="text", sanitize=False)

    assert repr(text_obj1) == str(text_obj1) == "Text(sanitize=True)"
    assert repr(text_obj2) == str(text_obj2) == "Text(default='John Doe')"
    assert repr(text_obj3) == str(text_obj3) == "Text(required=True, sanitize=True)"
    assert repr(text_obj4) == str(text_obj4) == "Text(default='John Doe')"
    assert repr(text_obj5) == str(text_obj5) == "Text(sanitize=False)"
    # Unset is the default, so it prints nothing.
    assert (
        repr(FieldSpec(str, field_kind="text"))
        == str(FieldSpec(str, field_kind="text"))
        == "Text()"
    )


def test_integer_repr_and_str():
    int_obj1 = FieldSpec(int, required=True)
    int_obj2 = FieldSpec(int, default=100)
    int_obj3 = FieldSpec(int, required=True, min_value=0, max_value=100)
    int_obj4 = FieldSpec(int, default=100, min_value=0, max_value=100)

    assert repr(int_obj1) == str(int_obj1) == "Integer(required=True)"
    assert repr(int_obj2) == str(int_obj2) == "Integer(default=100)"
    assert (
        repr(int_obj3)
        == str(int_obj3)
        == "Integer(required=True, max_value=100, min_value=0)"
    )
    assert (
        repr(int_obj4)
        == str(int_obj4)
        == "Integer(default=100, max_value=100, min_value=0)"
    )


def test_float_repr_and_str():
    float_obj1 = FieldSpec(float, required=True)
    float_obj2 = FieldSpec(float, default=100.0)
    float_obj3 = FieldSpec(float, required=True, min_value=0.0, max_value=100.0)
    float_obj4 = FieldSpec(float, default=100.0, min_value=0.0, max_value=100.0)

    assert repr(float_obj1) == str(float_obj1) == "Float(required=True)"
    assert repr(float_obj2) == str(float_obj2) == "Float(default=100.0)"
    assert (
        repr(float_obj3)
        == str(float_obj3)
        == "Float(required=True, max_value=100.0, min_value=0.0)"
    )
    assert (
        repr(float_obj4)
        == str(float_obj4)
        == "Float(default=100.0, max_value=100.0, min_value=0.0)"
    )


def test_auto_repr_and_str():
    auto_obj1 = FieldSpec(str, field_kind="auto")
    auto_obj2 = FieldSpec(str, field_kind="auto", identifier=True)

    assert repr(auto_obj1) == str(auto_obj1) == "Auto()"
    assert repr(auto_obj2) == str(auto_obj2) == "Auto(identifier=True)"
