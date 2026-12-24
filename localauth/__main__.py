"""python -m localauth reset you@example.com   (there is no email server, so resets happen here)
Resetting also turns off authenticator codes and passkeys and signs every session out."""

import secrets
import sys

from localauth import revoke
from localauth.app import db, hashed

if len(sys.argv) != 3 or sys.argv[1] != "reset":
    sys.exit(__doc__)
password, salt = secrets.token_urlsafe(12), secrets.token_bytes(16)
email = sys.argv[2].lower()
with db() as c:
    row = c.execute("select id from accounts where email = ? and demo = 0", (email,)).fetchone()
    if row:
        c.execute("update accounts set salt = ?, hash = ? where id = ?", (salt, hashed(password, salt), row[0]))
        for table in ("totp", "recovery", "passkeys"):
            c.execute(f"delete from {table} where account_id = ?", (row[0],))  # noqa: S608  (fixed names)
if row:
    revoke(row[0])
print(f"new password: {password}" if row else "no such account")
