"""Domain models."""


class Base:
    def describe(self):
        return type(self).__name__


class User(Base):
    def __init__(self, uid):
        self.uid = uid

    def label(self):
        return self.describe()


class Order(Base):
    def total(self):
        return sum(self.items)
