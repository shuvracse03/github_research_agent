#!/usr/bin/env python
"""
Standalone test for all GitHub code tools.
Run from the project root:
    python test_github_tools.py

Does NOT require Django to be running — bootstraps Django settings directly.
"""

import os
import sys

# Bootstrap Django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "codebase_agent.settings")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import django
django.setup()

# Import tools AFTER django.setup()
from research.agent.tools.code_tools import (
    list_files,
    read_file,
    search_code,
    get_file_summary,
)

REPO_URL = "https://github.com/tiangolo/fastapi"
PASS = "✅"
FAIL = "❌"


def check(label, result: dict):
    if result.get("error"):
        print(f"  {FAIL}  {label}: ERROR — {result['error']}")
        return False
    data = result.get("result")
    preview = str(data)[:120].replace("\n", " ")
    print(f"  {PASS}  {label}: {preview}")
    return True


def main():
    print(f"\n{'='*60}")
    print(f"GitHub Code Tools Test — {REPO_URL}")
    print(f"{'='*60}\n")

    all_ok = True

    # 1. list_files — root
    print("1. list_files(path='')")
    r = list_files(REPO_URL, path="")
    ok = check("root listing", r)
    all_ok = all_ok and ok
    if ok:
        items = r["result"]
        names = [i["name"] for i in items]
        print(f"     Found {len(items)} items: {names[:8]} ...")

    print()

    # 2. list_files — subdirectory
    print("2. list_files(path='fastapi')")
    r = list_files(REPO_URL, path="fastapi")
    ok = check("fastapi/ subdirectory", r)
    all_ok = all_ok and ok
    if ok:
        names = [i["name"] for i in r["result"]]
        print(f"     Files: {names[:10]} ...")

    print()

    # 3. read_file
    print("3. read_file(path='fastapi/__init__.py', max_lines=30)")
    r = read_file(REPO_URL, path="fastapi/__init__.py", max_lines=30)
    ok = check("read __init__.py", r)
    all_ok = all_ok and ok
    if ok:
        print(f"     Total lines: {r.get('total_lines')}")
        print(f"     Content preview:\n{'-'*40}")
        for line in str(r['result']).splitlines()[:8]:
            print(f"     {line}")
        print(f"{'-'*40}")

    print()

    # 4. get_file_summary
    print("4. get_file_summary(path='fastapi/routing.py')")
    r = get_file_summary(REPO_URL, path="fastapi/routing.py")
    ok = check("summary of routing.py", r)
    all_ok = all_ok and ok
    if ok:
        summary = r["result"]
        print(f"     Total lines : {summary['total_lines']}")
        print(f"     Classes     : {[c['definition'][:60] for c in summary['classes'][:3]]}")
        print(f"     Functions   : {[f['definition'][:60] for f in summary['functions'][:5]]}")

    print()

    # 5. search_code
    print("5. search_code(query='Depends', file_pattern='*.py')")
    r = search_code(REPO_URL, query="Depends", file_pattern="*.py")
    ok = check("search for 'Depends'", r)
    all_ok = all_ok and ok
    if ok:
        matches = r["result"]
        print(f"     Total GitHub matches: {r.get('total_count')}  |  Shown: {r.get('shown')}")
        for m in matches[:4]:
            print(f"     → {m['path']}")

    print()
    print("=" * 60)
    if all_ok:
        print(f"{PASS}  All tools working correctly!")
    else:
        print(f"{FAIL}  Some tools failed — check errors above.")
    print("=" * 60 + "\n")


if __name__ == "__main__":
    main()
