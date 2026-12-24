"""Build the publishable site once: fetch, parse, download logos, render."""

import asyncio
import os
import shutil
import tempfile
from datetime import datetime

from utils import CACHE_DIR, CONFIG_FILE, DIST_DIR
from utils.config import Config, load_config
from utils.images import localize_icons
from utils.logs import logger
from utils.render import copy_assets, write_site
from utils.xmltv import PARIS, build_epg, close_client, fetch_xml, get_client


def _publish(stage: str, dest: str) -> None:
	"""Swap the freshly built directory into place, restoring the old one on error."""
	parent = os.path.dirname(dest) or '.'
	backup = tempfile.mkdtemp(prefix='.mamietv-old-', dir=parent)
	os.rmdir(backup)
	had_old = os.path.exists(dest)
	if had_old:
		os.replace(dest, backup)
	try:
		os.replace(stage, dest)
	except BaseException:
		if had_old and os.path.exists(backup):
			os.replace(backup, dest)
		raise
	if had_old:
		shutil.rmtree(backup, ignore_errors=True)


async def build(
	dest: str = DIST_DIR,
	config: Config | None = None,
	now: datetime | None = None,
) -> dict:
	"""Regenerate the whole `dest` tree from the current guide."""
	config = config or load_config(CONFIG_FILE)
	dest = os.path.abspath(dest)
	try:
		xml = await fetch_xml(config)
		epg = build_epg(xml, config, now or datetime.now(PARIS))
		if not epg['channels']:
			raise RuntimeError('no programs found in the evening window')

		parent = os.path.dirname(dest) or '.'
		os.makedirs(parent, exist_ok=True)
		stage = tempfile.mkdtemp(prefix='.mamietv-build-', dir=parent)
		try:
			# Lay down the committed assets, drop in the logos, then render on top.
			await asyncio.to_thread(copy_assets, stage)
			icons = await localize_icons(
				epg['channels'],
				get_client(),
				os.path.join(stage, 'channels'),
				os.path.join(CACHE_DIR, 'logos'),
			)
			# minify-html is CPU-bound; keep it off the event loop.
			summary = await asyncio.to_thread(write_site, epg, stage)
			await asyncio.to_thread(_publish, stage, dest)
		finally:
			if os.path.exists(stage):
				shutil.rmtree(stage, ignore_errors=True)
	finally:
		await close_client()

	logger.info('Site generated', day=epg['day'], icons=icons, dist=dest, **summary)
	return summary
