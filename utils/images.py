"""Download channel logos so the published site never hits third-party hosts.

Hotlinking `programme-tv.net` is fragile (tracking protection, CDNs, referrer
rules) and heavy (the default logo is 480x480, ~130 kB). The build fetches a
small variant once, writes it under `dist/channels/`, and rewrites the JSON to a
relative `channels/...` path.
"""

import asyncio
import os
import re
import shutil
import tempfile

import httpx

from utils import DIST_DIR
from utils.logs import logger

# programme-tv.net serves every size from the same URL by swapping the
# "/<w>x<h>/quality/<q>/" segment. Requesting 96x96 drops each logo from
# ~130 kB to ~6 kB, which is plenty for the 40 px slot it is shown in.
_SIZE_RE = re.compile(r'/\d+x\d+/quality/\d+(?=/)')
_EXT_RE = re.compile(r'\.(png|jpe?g|gif|webp|svg)(?:[?#]|$)', re.IGNORECASE)
MAX_ICON_BYTES = 2 * 1024 * 1024


def _small_variant(url: str) -> str:
	return _SIZE_RE.sub('/96x96/quality/80', url)


def _filename(channel_id: str, url: str) -> str:
	safe = re.sub(r'[^A-Za-z0-9]+', '_', channel_id).strip('_') or 'channel'
	match = _EXT_RE.search(url)
	ext = match.group(1).lower() if match else 'png'
	return f'{safe}.{"jpg" if ext == "jpeg" else ext}'


def _validate_icon(content_type: str | None, data: bytes) -> None:
	"""Reject error pages and unexpected payloads before they reach `dist/`."""
	if not data:
		raise ValueError('empty response body')
	if len(data) > MAX_ICON_BYTES:
		raise ValueError(f'icon too large ({len(data)} bytes)')
	media_type = (content_type or '').split(';', 1)[0].strip().lower()
	if not media_type.startswith('image/'):
		raise ValueError(f'unexpected content type: {media_type or "missing"}')
	is_known_image = (
		data.startswith(b'\x89PNG\r\n\x1a\n')
		or data.startswith(b'\xff\xd8\xff')
		or data[:6] in (b'GIF87a', b'GIF89a')
		or (data[:4] == b'RIFF' and data[8:12] == b'WEBP')
		or b'<svg' in data[:1024].lower()
	)
	if not is_known_image:
		raise ValueError('response body is not a recognised image')


def _has_file(path: str | None) -> bool:
	return bool(path) and os.path.exists(path) and os.path.getsize(path) > 0


def _write_atomic(path: str, data: bytes) -> None:
	directory = os.path.dirname(path) or '.'
	os.makedirs(directory, exist_ok=True)
	fd, tmp = tempfile.mkstemp(prefix='.logo-', suffix='.tmp', dir=directory)
	try:
		with os.fdopen(fd, 'wb') as f:
			f.write(data)
		os.replace(tmp, path)
	except BaseException:
		try:
			os.unlink(tmp)
		except FileNotFoundError:
			pass
		raise


def _is_remote(url: str | None) -> bool:
	return (url or '').lower().startswith(('http://', 'https://'))


async def _download(
	client: httpx.AsyncClient,
	channel: dict,
	channel_dir: str,
	cache_dir: str | None,
) -> None:
	filename = _filename(channel['id'], channel['icon'])
	path = os.path.join(channel_dir, filename)
	cache_path = os.path.join(cache_dir, filename) if cache_dir else None
	local_url = f'channels/{filename}'

	try:
		if _has_file(cache_path):
			shutil.copyfile(cache_path, path)
			channel['icon'] = local_url
			return
		if cache_path is None and _has_file(path):
			channel['icon'] = local_url
			return
	except OSError as exc:
		logger.warning('Channel icon cache copy failed', channel=channel['id'], error=str(exc))
		channel['icon'] = None
		return

	try:
		response = await client.get(_small_variant(channel['icon']))
		response.raise_for_status()
		_validate_icon(response.headers.get('content-type'), response.content)
	except (httpx.HTTPError, ValueError) as exc:
		# Never fall back to hotlinking: the template shows its local placeholder.
		logger.warning('Channel icon download failed', channel=channel['id'], error=str(exc))
		channel['icon'] = None
		return

	try:
		if cache_path:
			_write_atomic(cache_path, response.content)
		_write_atomic(path, response.content)
	except OSError as exc:
		logger.warning('Channel icon write failed', channel=channel['id'], error=str(exc))
		channel['icon'] = None
		return

	channel['icon'] = local_url


async def localize_icons(
	channels: list[dict],
	client: httpx.AsyncClient,
	channel_dir: str | None = None,
	cache_dir: str | None = None,
) -> int:
	"""Download missing channel logos into `channel_dir`; rewrite URLs to relative."""
	channel_dir = channel_dir or os.path.join(DIST_DIR, 'channels')
	os.makedirs(channel_dir, exist_ok=True)
	if cache_dir:
		os.makedirs(cache_dir, exist_ok=True)
	pending = [channel for channel in channels if _is_remote(channel.get('icon'))]
	await asyncio.gather(
		*(_download(client, channel, channel_dir, cache_dir) for channel in pending)
	)
	return sum(1 for channel in channels if (channel.get('icon') or '').startswith('channels/'))
