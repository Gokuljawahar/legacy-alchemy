"""Billing helpers."""

import os, sys as system
import pkg.helpers
from . import sibling
from .sub import thing as other
from pkg.models import User, Order
from typing import *

try:
    import json
except ImportError:
    json = None


@decorator(1)
def charge(amount, currency="USD", *args, **kwargs) -> float:
    """Charge an amount."""
    import inner_mod

    def fee():
        return round(amount * 0.01)

    return fee() + inner_mod.base(amount)


async def refund(order: Order):
    await notify(order)


class Account(Base, metaclass=Meta):
    """A customer account."""

    rate = default_rate()

    def balance(self):
        super().balance()
        return self.ledger.total(handlers[0]())

    @property
    def owner(self):
        return User.lookup(self.id)

    class Meta:
        def describe(self):
            return [name() for name in names()]


total = charge(5)
