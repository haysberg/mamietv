import asyncio
import os

import httpx
import pytest

from utils.images import _filename, _small_variant, _validate_icon, localize_icons

ICON = (
	'https://www.programme-tv.net/imgre/fit/~2~channel~f2b6de26acc4dc3e.png'
	'/480x480/quality/100/tf1.png'
)
PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 16


class _FakeClient:
	def __init__(self, response):
		self.response = response
		self.calls = 0

	async def get(self, url):
		self.calls += 1
		if isinstance(self.response, Exception):
			raise self.response
		return self.response


def _response(status=200, content=PNG, content_type='image/png'):
	request = httpx.Request('GET', _small_variant(ICON))
	return httpx.Response(
		status,
		content=content,
		headers={'content-type': content_type},
		request=request,
	)


def test_small_variant_rewrites_the_size_segment():
	assert _small_variant(ICON) == (
		'https://www.programme-tv.net/imgre/fit/~2~channel~f2b6de26acc4dc3e.png'
		'/96x96/quality/80/tf1.png'
	)


def test_small_variant_leaves_other_urls_untouched():
	url = 'https://img.example.org/logo.png'
	assert _small_variant(url) == url


def test_filename_is_a_safe_slug_with_the_right_extension():
	assert _filename('TF1.fr', ICON) == 'TF1_fr.png'
	assert _filename('6ter.fr', ICON) == '6ter_fr.png'
	assert _filename('France 2', 'https://x/logo.JPEG') == 'France_2.jpg'
	assert _filename('M6', 'https://x/logo') == 'M6.png'


def test_validate_icon_accepts_known_image_formats():
	_validate_icon('image/png', PNG)
	_validate_icon('image/jpeg; charset=binary', b'\xff\xd8\xff\xe0' + b'\x00' * 8)
	_validate_icon('image/webp', b'RIFF\x00\x00\x00\x00WEBP' + b'\x00' * 8)
	_validate_icon('image/svg+xml', b'<?xml version="1.0"?><svg/>')


@pytest.mark.parametrize(
	('content_type', 'data'),
	[
		('text/html', b'<html>error</html>'),
		('image/png', b'<html>error</html>'),
		('image/png', b''),
		('image/png', PNG + b'\x00' * (2 * 1024 * 1024)),
		(None, PNG),
	],
)
def test_validate_icon_rejects_error_pages_and_oversized_payloads(content_type, data):
	with pytest.raises(ValueError):
		_validate_icon(content_type, data)


def test_localize_icons_downloads_and_rewrites_to_a_local_path(tmp_path):
	channel = {'id': 'TF1.fr', 'icon': ICON}
	client = _FakeClient(_response())

	localized = asyncio.run(
		localize_icons([channel], client, str(tmp_path / 'channels'), str(tmp_path / 'cache'))
	)

	assert localized == 1
	assert channel['icon'] == 'channels/TF1_fr.png'
	assert (tmp_path / 'channels' / 'TF1_fr.png').read_bytes() == PNG
	assert (tmp_path / 'cache' / 'TF1_fr.png').read_bytes() == PNG


def test_localize_icons_uses_the_persistent_cache_without_network(tmp_path):
	channel = {'id': 'TF1.fr', 'icon': ICON}
	cache = tmp_path / 'cache'
	cache.mkdir()
	(cache / 'TF1_fr.png').write_bytes(PNG)
	client = _FakeClient(AssertionError('network should not be called'))

	localized = asyncio.run(
		localize_icons([channel], client, str(tmp_path / 'channels'), str(cache))
	)

	assert localized == 1
	assert channel['icon'] == 'channels/TF1_fr.png'
	assert client.calls == 0


def test_localize_icons_failure_falls_back_to_local_placeholder(tmp_path):
	channel = {'id': 'TF1.fr', 'icon': ICON}
	client = _FakeClient(_response(status=404, content=b'nope', content_type='text/plain'))

	localized = asyncio.run(
		localize_icons([channel], client, str(tmp_path / 'channels'), str(tmp_path / 'cache'))
	)

	assert localized == 0
	assert channel['icon'] is None
	assert not os.path.exists(tmp_path / 'channels' / 'TF1_fr.png')


def test_localize_icons_rejects_html_served_as_an_image(tmp_path):
	channel = {'id': 'TF1.fr', 'icon': ICON}
	client = _FakeClient(_response(content=b'<html>oops</html>', content_type='image/png'))

	localized = asyncio.run(
		localize_icons([channel], client, str(tmp_path / 'channels'), str(tmp_path / 'cache'))
	)

	assert localized == 0
	assert channel['icon'] is None
	assert not os.path.exists(tmp_path / 'channels' / 'TF1_fr.png')
