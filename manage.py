#!/usr/bin/env python
"""Django command-line entry point. Settings module: CLINIXMR_SETTINGS (default clinixmr.settings.dev); tests use clinixmr.settings.test."""
import os
import sys


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", os.environ.get("CLINIXMR_SETTINGS", "clinixmr.settings.dev"))
    from django.core.management import execute_from_command_line
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
