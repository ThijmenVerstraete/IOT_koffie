"""Create the accounts and print their passwords (only shown once!).

    python create_users.py                 create missing accounts
    python create_users.py --reset sander  give 'sander' a new password
"""
import secrets
import sys

import auth
import handlers

USERS = [
    # (username, display name, role)
    ("admin", "Admin", "admin"),
    ("thijmen", "Thijmen Verstraete", "user"),
    ("sander", "Sander Jansen", "user"),
    ("tijs", "Tijs Van Vinckenroye", "user"),
    ("celine", "Céline Cuypers", "user"),
]


def new_password():
    return secrets.token_urlsafe(9)  # 12 characters

# admin      InZOM2RpVGOI
# thijmen    0DFKpuktbvH2
# sander     0DioPDmpoBwD
# tijs       7_Pt0LG8jRHU
# celine     VV1X5esmFG_s

def main():
    handlers.init_db()
    if len(sys.argv) == 3 and sys.argv[1] == "--reset":
        password = new_password()
        if not auth.set_password(sys.argv[2], password):
            sys.exit(f"Unknown user: {sys.argv[2]}")
        print(f"{sys.argv[2].lower():10} {password}")
        return
    if len(sys.argv) != 1:
        sys.exit(__doc__)

    with handlers.get_db() as conn:
        existing = {row[0] for row in conn.execute("SELECT username FROM users")}
    for username, name, role in USERS:
        if username in existing:
            print(f"{username:10} (already exists)")
            continue
        password = new_password()
        auth.create_user(username, name, password, role)
        print(f"{username:10} {password}   {name} [{role}]")


if __name__ == "__main__":
    main()
