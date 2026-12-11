from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parent
COMMON_DIR = PROJECT_DIR.parent / "scraper-common"
EXTRACTED_DIR = PROJECT_DIR / "extracted_content"
sys.path.insert(0, str(COMMON_DIR))

from common.git_sync import sync_repos_before_run  # noqa: E402


def remove_path(path: Path) -> None:
    if not path.exists():
        return
    if path.is_dir():
        shutil.rmtree(path)
        print(f"Deleted folder: {path.name}")
    else:
        path.unlink()
        print(f"Deleted file: {path.name}")


def cleanup() -> None:
    print("Cleaning __pycache__ folders...")
    for path in PROJECT_DIR.rglob("__pycache__"):
        remove_path(path)

    print("Cleaning extracted_content folder...")
    remove_path(EXTRACTED_DIR)
    EXTRACTED_DIR.mkdir(parents=True, exist_ok=True)
    print("Created fresh extracted_content folder")


def scraper_env(*, auth_refreshed: bool = False) -> dict[str, str]:
    env = os.environ.copy()
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{COMMON_DIR}{os.pathsep}{existing_pythonpath}"
        if existing_pythonpath
        else str(COMMON_DIR)
    )
    env["SCRAPER_NETWORK_GUARD"] = "1"
    if auth_refreshed:
        env["APOLLO_AUTH_ALREADY_REFRESHED"] = "1"
    return env


def ensure_scraper_dependencies() -> None:
    missing: list[str] = []
    for module_name, package_name in (("curl_cffi", "curl-cffi"), ("pandas", "pandas")):
        try:
            __import__(module_name)
        except ImportError:
            missing.append(package_name)
    if not missing:
        return
    print(
        "Missing Python packages required for scraping/alerts:",
        ", ".join(missing),
        flush=True,
    )
    print("On Termux, run:", flush=True)
    print("  pkg install -y clang libcurl openssl", flush=True)
    print(f"  {sys.executable} -m pip install -U {' '.join(missing)}", flush=True)
    raise SystemExit(1)


def refresh_apollo_auth() -> None:
    """Refresh JWT in-process so main does not depend on a subprocess-only file."""
    print("\nRefreshing Apollo auth token ...", flush=True)
    sys.path.insert(0, str(PROJECT_DIR))
    try:
        from refresh_auth_token import main as refresh_main  # noqa: WPS433
    except ImportError:
        from product_scraper import load_config, refresh_auth_for_run  # noqa: WPS433

        refresh_auth_for_run(load_config(), force_refresh=True)
        print("Apollo auth token refresh completed successfully.", flush=True)
        return
    code = refresh_main()
    if code != 0:
        raise SystemExit("Apollo token refresh failed")
    print("Apollo auth token refresh completed successfully.", flush=True)


def run_step(script_name: str, *, auth_refreshed: bool = False) -> None:
    print(f"\nRunning {script_name} ...", flush=True)
    result = subprocess.run(
        [sys.executable, script_name],
        cwd=PROJECT_DIR,
        env=scraper_env(auth_refreshed=auth_refreshed),
    )
    if result.returncode != 0:
        raise SystemExit(f"{script_name} failed with exit code {result.returncode}")
    print(f"{script_name} completed successfully.", flush=True)


def main() -> int:
    os.chdir(PROJECT_DIR)
    sync_repos_before_run(PROJECT_DIR)
    print("Starting Apollo Pharmacy category extraction...\n", flush=True)
    cleanup()
    run_step("categories.py")
    ensure_scraper_dependencies()
    refresh_apollo_auth()
    run_step("product_scraper.py", auth_refreshed=True)
    run_step("apollopharmacy_alerts.py")
    print("\nApollo Pharmacy extraction completed.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
