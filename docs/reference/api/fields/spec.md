# `auto()` and FieldSpec

## `auto()`

See the [`auto()` reference](../../fields/simple-fields.md#auto) for examples.

::: protean.fields.spec.auto
    options:
      show_root_heading: false

## FieldSpec

!!! warning "Internal"
    `FieldSpec` is the internal field declaration object, and it can change in any
    release. Declare a field with an annotation and `field()`. See
    [Stable Surface](../../stable-surface.md).

A `FieldSpec` holds the constraints and configuration of a field until Protean
creates the element class.

::: protean.fields.spec.FieldSpec
    options:
      show_root_heading: false
