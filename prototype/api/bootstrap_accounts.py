"""Run from the project directory using the local Python environment."""
import json
import secrets
import subprocess
from pathlib import Path
from argon2 import PasswordHasher

accounts = ["student","student2","teacher","teacher2","admin"]
program = """
import asyncio,sys,json
from app.storage import engine,execute,rows,initialize
from app.auth.password import verify
async def setup():
    await initialize()
    values=json.load(sys.stdin)
    async with engine.begin() as conn:
        current=await rows(conn,"SELECT id,username,password_hash,status FROM users FOR UPDATE")
        for row in current:
            if not row['password_hash'] and row['id'] not in values:
                raise RuntimeError('Additional accounts require initialization')
            if not row['password_hash']:
                await execute(conn,'UPDATE users SET password_hash=:h WHERE id=:u AND password_hash IS NULL',
                              h=values[row['id']],u=row['id'])
        print('Accounts checked:',len(current))
    await engine.dispose()
asyncio.run(setup())
"""
if __name__ == "__main__":
    folder = Path.home() / ".edu_rag"
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / "initial-accounts.json"
    if not path.exists():
        with path.open("x",encoding="utf8") as f:
            json.dump({user:secrets.token_urlsafe(18) for user in accounts}, f, indent=2)
    values=json.loads(path.read_text(encoding="utf8"))
    hashes={user:PasswordHasher().hash(values[user]) for user in accounts}
    subprocess.run(["wsl","-d","Ubuntu-24.04","-u","root","--","docker","compose","run",
                    "--rm","--no-deps","-T","api","python","-c",program],
                   input=json.dumps(hashes), text=True, check=True)
    print("Local initial password file:",path)
