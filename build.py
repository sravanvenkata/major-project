"""Validate templates and assemble a clean Waitress deployment archive."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from app import app

for name in app.jinja_env.list_templates():
    app.jinja_env.get_template(name)
Path("dist").mkdir(exist_ok=True)
with ZipFile("dist/khims.zip", "w", ZIP_DEFLATED) as archive:
    for name in [
        "app.py",
        "operations.py",
        "hrms.py",
        "metrics.py",
        "admin.py",
        "db.py",
        "schema.sql",
        "requirements.txt",
        "seed.py",
        "README.md",
    ]:
        archive.write(name)
    for folder in ["templates", "static"]:
        for path in Path(folder).iterdir():
            if path.is_file():
                archive.write(path)
