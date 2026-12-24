"""python -m localauth reset you@example.com   (there is no email server, so resets happen here)"""

import secrets
import sys

from localauth.app import db, hashed

if len(sys.argv) != 3 or sys.argv[1] != "reset":
    sys.exit(__doc__)
password, salt = secrets.token_urlsafe(12), secrets.token_bytes(16)
with db() as c:
    changed = c.execute("update accounts set salt = ?, hash = ? where email = ? and demo = 0", (salt, hashed(password, salt), sys.argv[2].lower())).rowcount
print(f"new password: {password}" if changed else "no such account")
