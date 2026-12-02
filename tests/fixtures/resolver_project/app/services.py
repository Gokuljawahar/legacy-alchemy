"""Billing services."""

import logging

from app.models import Order, User

from . import utils

log = logging.getLogger(__name__)


def get_user(uid):
    return User(uid)


def charge(order: Order, amount):
    log.info("charge")
    total = utils.round_money(amount)
    user = get_user(order.owner)
    return finalize(total, user.label())


def finalize(total, label):
    return utils.format_line(label, total)


class Ledger:
    def add(self, entry):
        self.entries.append(entry)
        self.audit(entry)

    def audit(self, entry):
        print(entry)
