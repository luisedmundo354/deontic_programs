"""Create only this application's private local configuration."""
import os
import secrets
from pathlib import Path
from .config import APP_ROOT

def configure_local(root=APP_ROOT):
    root = Path(root)
    path = root / ".env"
    if path.exists() or path.is_symlink():
        if path.is_symlink() or not path.is_file():
            raise RuntimeError("Refusing a conflicting local configuration path.")
        return False
    password = secrets.token_urlsafe(32)
    secret = secrets.token_urlsafe(48)
    contents = (
        "ANNOTATION_ENV=development\n"
        "ANNOTATION_POSTGRES_USER=annotation_app\n"
        "ANNOTATION_POSTGRES_DB=deonticbench_annotations\n"
        f"ANNOTATION_POSTGRES_PASSWORD={password}\n"
        f"ANNOTATION_SECRET_KEY={secret}\n"
        f"ANNOTATION_DATABASE_URL=postgresql+psycopg://annotation_app:{password}@127.0.0.1:5434/deonticbench_annotations\n"
    )
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as target:
        target.write(contents)
    (root / "instance").mkdir(mode=0o700, exist_ok=True)
    return True
