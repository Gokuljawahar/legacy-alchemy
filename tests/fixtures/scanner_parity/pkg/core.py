"""Module docstring."""

import os, sys as system
import pkg.helpers
from . import sibling
from .sub import thing as other
from pkg.models import User, Order
from typing import *

try:
    import json
except ImportError:
    import simplejson as json

if True:
    import conditional_mod


@decorator
def top_function(a, b=1, *args, **kwargs):
    import inner_mod

    def nested():
        return inner_mod.run()

    return nested


async def top_async():
    await top_function()


class Service(Base, metaclass=Meta):
    attr = make()

    def method(self):
        return self.helper()

    async def amethod(self):
        return super().amethod()

    class Inner:
        def deep(self):
            return [x for x in range(3)]


value = top_function(1)
