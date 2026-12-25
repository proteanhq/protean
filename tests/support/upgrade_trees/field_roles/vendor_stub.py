"""Stands for the ``vendor`` package that the other modules import."""

from datetime import UTC, datetime


class VendorBase:
    pass


Base = VendorBase


def make_base():
    return VendorBase


def make_key():
    return "K1"


def utc_now():
    return datetime.now(UTC)


uuid = None
