"""Bootstrap local settings or execute the production server."""
import argparse
import os
from .local_setup import configure_local

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["configure-local", "serve"])
    if parser.parse_args().command == "configure-local":
        print("Created private local configuration." if configure_local()
              else "Existing local configuration preserved.")
    else:
        os.execvp("gunicorn", [
            "gunicorn", "lift_annotations:create_app()", "--bind",
            "0.0.0.0:" + os.environ.get("PORT", "5000"),
            "--workers", "1", "--threads", "4", "--access-logfile", "-",
        ])
if __name__ == "__main__":
    main()
