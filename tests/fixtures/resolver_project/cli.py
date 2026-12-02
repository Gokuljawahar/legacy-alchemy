import sys

from app import User, charge, services


def main():
    user = User(1)
    charge(user, 5)
    services.get_user(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
