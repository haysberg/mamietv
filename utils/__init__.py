import os
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]


def _path_from_env(name: str, default: str) -> str:
	value = os.environ.get(name)
	return value if value else str(_ROOT / default)


# Source inputs (committed): assets, templates and config.
STATIC_DIR = _path_from_env('MAMIETV_STATIC_DIR', 'static')
TEMPLATES_DIR = _path_from_env('MAMIETV_TEMPLATES_DIR', 'templates')
CONFIG_FILE = _path_from_env('MAMIETV_CONFIG', 'mamietv.toml')

# Output: a self-contained folder ready to publish (GitHub Pages, any static
# host, or `python -m http.server -d dist`). Rebuilt from scratch every run.
DIST_DIR = _path_from_env('MAMIETV_DIST_DIR', 'dist')

# Build cache (currently the downloaded channel logos), kept between runs.
CACHE_DIR = _path_from_env('MAMIETV_CACHE_DIR', '.cache')
