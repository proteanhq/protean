# FieldSpec

The internal field declaration object that all field factories (`String()`, `Integer()`, etc.) return. A `FieldSpec` holds the field type, constraints, and configuration until the element class is finalized.

Carry a field's declared type and options until its class is built.

A `FieldSpec` records a declaration such as `String(max_length=50)`. During class creation, `resolve_fieldspecs` turns it into a Pydantic `Annotated[type, Field(...)]` annotation and drops it from the class. A `FieldSpec` is not a descriptor.

Declaring `required=True` together with a default emits a warning: the field keeps the default, so it is not required.

| PARAMETER         | DESCRIPTION                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| ----------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `python_type`     | The type of the field's value. **TYPE:** `type`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `field_kind`      | The kind that adapters read to choose storage, such as "text" for a field with no length limit. **TYPE:** `str` **DEFAULT:** `'standard'`                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `required`        | Whether a value must be present. A required string field also rejects an empty string. **TYPE:** `bool` **DEFAULT:** `False`                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `default`         | A value. A callable is called for each instance that gets no value, and its return value is the default. A list or dict default is copied for each instance. **TYPE:** `Any` **DEFAULT:** `_UNSET`                                                                                                                                                                                                                                                                                                                                                                                            |
| `default_factory` | A function of no arguments that returns the default. **TYPE:** \`Callable\[[], Any\]                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `identifier`      | Whether the field is the element's identity. **TYPE:** `bool` **DEFAULT:** `False`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `unique`          | Whether the value must be unique in the repository. **TYPE:** `bool` **DEFAULT:** `False`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `choices`         | An Enum class, or a list or tuple, of the allowed values. Each value must be of exactly python_type, except on a status field. The class that holds the field checks it when it is created. **TYPE:** \`type[Enum]                                                                                                                                                                                                                                                                                                                                                                            |
| `description`     | A description of the field. **TYPE:** `str` **DEFAULT:** `''`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `referenced_as`   | The name of the attribute in the data store. **TYPE:** \`str                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `max_length`      | The most characters a string allows, the most items a list or set holds, or the most keys a dict holds. **TYPE:** \`int                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `min_length`      | The fewest characters a string allows, the fewest items a list or set holds, or the fewest keys a dict holds. **TYPE:** \`int                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `max_value`       | The highest value allowed. **TYPE:** \`float                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `min_value`       | The lowest value allowed. **TYPE:** \`float                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `greater_than`    | A value the field's value must be greater than. The bound itself fails. **TYPE:** \`float                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `less_than`       | A value the field's value must be less than. The bound itself fails. **TYPE:** \`float                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `precision`       | The total number of digits of a Decimal. It needs a scale. **TYPE:** \`int                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `scale`           | The number of digits after the decimal point of a Decimal. It needs a precision. **TYPE:** \`int                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `content_type`    | The item type of a List, or the value type of a Dict. **TYPE:** `Any` **DEFAULT:** `None`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `sanitize`        | For a string or text field, as on String. **TYPE:** \`bool                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `auto_now_add`    | For a date or datetime field: set the value to the current time on the first save. **TYPE:** `bool` **DEFAULT:** `False`                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `auto_now`        | For a date or datetime field: set the value to the current time on every save. **TYPE:** `bool` **DEFAULT:** `False`                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `validators`      | Callables that check the value. A validator fails by raising ValidationError. **TYPE:** `Iterable[Callable[..., Any]]` **DEFAULT:** `()`                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `error_messages`  | Texts that replace the default message of a check, keyed by the name of the argument that declares the check, such as max_length or unique. required covers a missing value, None and an empty value the field refuses. type covers any other failure on the value, except a validators failure. A text may name its own key in braces, as in "At most {max_length}", and {{ and }} write a literal brace. Texts under required, type, unique and frozen take no placeholder. The class that holds the field refuses a key for a check the field does not declare. **TYPE:** \`dict[str, str] |
| `transitions`     | For a status field: a map from each state to the states it may change to. An empty map makes every state terminal. **TYPE:** \`Mapping\[Any, Iterable[Any]\]                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `deprecated`      | Marks the field as deprecated. Either a version string, or a dict with a since key and an optional removal key. **TYPE:** \`str                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `renamed_from`    | An old name, or a list of old names, for the field. A stored payload that uses an old name loads into this field. No upcaster is needed. **TYPE:** \`str                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `pattern`         | For a string field: a regular expression the whole value must match. The check runs after sanitize, and a None value skips it. **TYPE:** \`str                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `init`            | False marks a field that the class's own methods set. **TYPE:** `bool` **DEFAULT:** `True`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `frozen`          | True refuses every assignment to the field after the element is built, except from an @apply handler of the element's own aggregate. **TYPE:** `bool` **DEFAULT:** `False`                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `time_role`       | "create" or "save" for a field declared with timestamp(on=...), and None for any other field. Protean fills a time-role field from the domain clock when the constructor gets no value for it, and refreshes a "save" field before each save. **TYPE:** \`TimeRole                                                                                                                                                                                                                                                                                                                            |
| `conversion`      | The converter, the serializer and the stored type of a field declared with field(converter=..., serializer=...). **TYPE:** \`Conversion                                                                                                                                                                                                                                                                                                                                                                                                                                                       |

| RAISES                | DESCRIPTION                                                                                                                                                                                                                                                                                                                                                                  |
| --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ValidationError`     | auto_now or auto_now_add is set on a field that is not a date or datetime, both are set, auto_now is set with frozen, or the field is also required. min_value, max_value, greater_than or less_than is NaN or infinite, a decimal.Decimal or numeric string too large for a float where the IR writes it as one, or an integer with more digits than Python writes as text. |
| `IncorrectUsageError` | Both default and default_factory are passed, or default_factory is not callable.                                                                                                                                                                                                                                                                                             |

Source code in `src/protean/fields/spec.py`

```
def __init__(
    self,
    python_type: type,
    *,
    field_kind: str = "standard",
    required: bool = False,
    default: Any = _UNSET,
    default_factory: Callable[[], Any] | None = None,
    identifier: bool = False,
    unique: bool = False,
    choices: type[Enum] | list[Any] | tuple[Any, ...] | None = None,
    description: str = "",
    referenced_as: str | None = None,
    max_length: int | None = None,
    min_length: int | None = None,
    max_value: float | decimal.Decimal | None = None,
    min_value: float | decimal.Decimal | None = None,
    precision: int | None = None,
    scale: int | None = None,
    content_type: Any = None,
    sanitize: bool | None = None,
    auto_now_add: bool = False,
    auto_now: bool = False,
    validators: Iterable[Callable[..., Any]] = (),
    error_messages: dict[str, str] | None = None,
    transitions: Mapping[Any, Iterable[Any]] | None = None,
    deprecated: str | dict[str, Any] | None = None,
    renamed_from: str | list[str] | tuple[str, ...] | None = None,
    greater_than: float | decimal.Decimal | None = None,
    less_than: float | decimal.Decimal | None = None,
    pattern: str | None = None,
    init: bool = True,
    frozen: bool = False,
    time_role: TimeRole | None = None,
    conversion: Conversion | None = None,
) -> None:
    self.python_type = python_type
    self.conversion = conversion
    self.field_kind = field_kind
    self.required = required
    _check_one_default(default, default_factory)
    self.default = default
    self.default_factory = default_factory
    self.identifier = identifier
    self.unique = unique
    # The class-creation type check and ``resolve_type`` each read the
    # choices, so a one-pass iterable, such as a generator, is kept as a tuple.
    if isinstance(choices, Iterator):
        choices = tuple(choices)
    self.choices = _utc_datetime_choices(python_type, choices)
    self.description = description
    self.referenced_as = referenced_as
    self.max_length = max_length
    self.min_length = min_length
    self.max_value = max_value
    self.min_value = min_value
    self.greater_than = greater_than
    self.less_than = less_than
    self.pattern = pattern
    self.init = init
    # ``field()`` passes only ``frozen=True``. The legacy form takes any
    # value, so a truthy non-bool such as ``1`` does not freeze the field.
    self.frozen = frozen is True
    self.time_role = time_role
    self.precision = precision
    self.scale = scale
    self.content_type = content_type
    self.sanitize = sanitize
    self.auto_now_add = auto_now_add
    self.auto_now = auto_now
    self.validators = list(validators)
    # A copy, so a change to the caller's dict skips no class-creation check.
    self.error_messages = (
        dict(error_messages) if isinstance(error_messages, dict) else error_messages
    )
    # ``_check_transition_states`` names the field when it refuses a map of
    # the wrong shape, so a malformed map is left unnormalized here.
    self.transitions = None
    if transitions is not None and _transitions_shape_error(transitions) is None:
        # Normalizing exhausts an iterator of targets, so both the normalized
        # map and the state check read one list per source.
        transitions = {
            source: list(targets) for source, targets in transitions.items()
        }
        self.transitions = self._normalize_transitions(transitions)
    # The normalized map no longer tells a member of the field's Enum from a
    # member of another Enum with an equal value, so ``resolve_fieldspecs``
    # checks each state against this one.
    self._declared_transitions = transitions
    self._auto_generated = False
    self._annotated_auto = False
    self._from_annotation = False
    self._default_is_value = False
    self._accepts_none = None
    self._none_default = False
    # The field reader sets these for a field typed with a shared type, a
    # ``type`` statement. ``_item_spec`` holds the item's merged options.
    self.shared_type: str | None = None
    self.content_shared_type: str | None = None
    self._item_spec: FieldSpec | None = None
    # The IR names a shared type by its module and lists the field's own
    # options apart from the shared type's.
    self._shared_alias: TypeAliasType | None = None
    self._content_shared_alias: TypeAliasType | None = None
    self._own_options: Mapping[str, Any] = {}
    self.deprecated = _normalize_deprecated(deprecated)
    self.renamed_from = normalize_field_renamed_from(renamed_from)

    if self.required and (
        self.default is not _UNSET or self.default_factory is not None
    ):
        warnings.warn(
            "Field declared with required=True and an explicit default. "
            "The default will be honored; the field is effectively not required.",
            stacklevel=3,
        )

    _check_auto_now(self)
    _check_new_rules(self)
    _check_bounds(self)
```

## resolve_type

```
resolve_type() -> Any
```

Return the type annotation Pydantic validates the field against.

`choices` become a `Literal` of their values. A spec built from an annotation is Optional when the annotation has `| None`. For any other spec, a field that is not required, has no default and is not an identifier becomes Optional. A field declared with a field function such as `Integer(default=None)` is Optional when its default is `None`, so the validated default passes.

Source code in `src/protean/fields/spec.py`

```
def resolve_type(self) -> Any:
    """Return the type annotation Pydantic validates the field against.

    ``choices`` become a ``Literal`` of their values. A spec built from an
    annotation is Optional when the annotation has ``| None``. For any other
    spec, a field that is not required, has no default and is not an
    identifier becomes Optional. A field declared with a field function such as
    ``Integer(default=None)`` is Optional when its default is ``None``, so
    the validated default passes.
    """
    resolved: Any = _with_item_floor(self)

    if self.choices is not None:
        resolved = Literal[_choice_values(self.choices, self.python_type)]

    # Pydantic needs a custom type's validators and serializers to parse it.
    custom_metadata = getattr(self, "_custom_metadata", ())
    if custom_metadata:
        resolved = Annotated[(resolved, *custom_metadata)]
    # Inside ``| None``, so a field that accepts ``None`` keeps it.
    if self.conversion is not None:
        resolved = Annotated[resolved, self.conversion]

    accepts_none = self._accepts_none
    if accepts_none is None:
        accepts_none = (
            not self.required
            and self.default is _UNSET
            and self.default_factory is None
            and not self.identifier
        ) or self.default is None
    if accepts_none:
        resolved = resolved | None

    return resolved
```

## resolve_field_kwargs

```
resolve_field_kwargs() -> dict[str, Any]
```

Return the keyword arguments for `pydantic.Field(...)`.

Source code in `src/protean/fields/spec.py`

```
def resolve_field_kwargs(self) -> dict[str, Any]:
    """Return the keyword arguments for ``pydantic.Field(...)``."""
    kwargs: dict[str, Any] = {}
    json_extra: dict[str, Any] = {}

    _add_length_and_value_bounds(self, kwargs)
    _add_decimal_precision(self, kwargs, json_extra)
    _add_identifier_default(self, kwargs, json_extra)
    _add_default(self, kwargs)
    if self.description:
        kwargs["description"] = self.description

    _add_protean_metadata(self, json_extra)

    if json_extra:
        kwargs["json_schema_extra"] = json_extra

    return kwargs
```

## resolve_annotated

```
resolve_annotated() -> Any
```

Return the field as `Annotated[type, Field(...)]`.

The field's `validators` run in an `AfterValidator`. An explicit `sanitize=True` adds a sanitizing `AfterValidator`, and `pattern` adds an `AfterValidator` that runs after it. A String or Text field that leaves `sanitize` unset gets one too. The domain's `[field_defaults] sanitize` setting is known only at validation time, so the unset field cannot decide at build time whether it sanitizes. Its validator returns the value untouched when that setting is off. Only an explicit `sanitize=False` gets no sanitizing validator.

Source code in `src/protean/fields/spec.py`

```
def resolve_annotated(self) -> Any:
    """Return the field as ``Annotated[type, Field(...)]``.

    The field's ``validators`` run in an ``AfterValidator``. An explicit
    ``sanitize=True`` adds a sanitizing ``AfterValidator``, and ``pattern``
    adds an ``AfterValidator`` that runs after it. A String or Text
    field that leaves ``sanitize`` unset gets one too. The domain's
    ``[field_defaults] sanitize`` setting is known only at validation time, so
    the unset field cannot decide at build time whether it sanitizes. Its
    validator returns the value untouched when that setting is off. Only an
    explicit ``sanitize=False`` gets no sanitizing validator.
    """
    return _annotated(self, self.resolve_field_kwargs())
```
