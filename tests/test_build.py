import asyncio
import os
from datetime import datetime

import pytest

import utils.build as build_module
from utils.config import Config, EveningConfig, SourceConfig
from utils.xmltv import PARIS

CONFIG = Config(
	source=SourceConfig(url='http://example.test/guide.xml.gz'),
	evening=EveningConfig(),
)


def _epg():
	return {
		'generated_at': '2026-09-20T21:00:00+02:00',
		'day': '2026-09-20',
		'evening_start': '2026-09-20T21:00:00+02:00',
		'evening_end': '2026-09-21T00:00:00+02:00',
		'source': CONFIG.source.url,
		'channels': [
			{
				'id': 'TF1.fr',
				'name': 'TF1',
				'number': 1,
				'icon': None,
				'programs': [{'title': 'Film du soir'}],
			}
		],
	}


def _patch_pipeline(monkeypatch, write_site):
	async def fake_fetch(config):
		return b'<tv/>'

	async def fake_icons(*args, **kwargs):
		return 0

	async def fake_close():
		pass

	def fake_copy_assets(dest):
		os.makedirs(dest, exist_ok=True)
		with open(os.path.join(dest, 'marker'), 'w', encoding='utf-8') as f:
			f.write('new')

	monkeypatch.setattr(build_module, 'fetch_xml', fake_fetch)
	monkeypatch.setattr(build_module, 'build_epg', lambda xml, config, now: _epg())
	monkeypatch.setattr(build_module, 'copy_assets', fake_copy_assets)
	monkeypatch.setattr(build_module, 'localize_icons', fake_icons)
	monkeypatch.setattr(build_module, 'get_client', lambda: object())
	monkeypatch.setattr(build_module, 'close_client', fake_close)
	monkeypatch.setattr(build_module, 'write_site', write_site)


def test_build_publishes_the_staged_tree_atomically(tmp_path, monkeypatch):
	dest = tmp_path / 'dist'
	dest.mkdir()
	(dest / 'old.txt').write_text('old', encoding='utf-8')

	def fake_write_site(epg, stage):
		return {'channels': 1, 'programs': 1, 'bytes': 10}

	_patch_pipeline(monkeypatch, fake_write_site)
	summary = asyncio.run(
		build_module.build(
			dest=str(dest),
			config=CONFIG,
			now=datetime(2026, 9, 20, 12, 0, tzinfo=PARIS),
		)
	)

	assert summary == {'channels': 1, 'programs': 1, 'bytes': 10}
	assert (dest / 'marker').read_text(encoding='utf-8') == 'new'
	assert not (dest / 'old.txt').exists()
	assert not list(tmp_path.glob('.mamietv-build-*'))
	assert not list(tmp_path.glob('.mamietv-old-*'))


def test_build_keeps_the_previous_dist_when_rendering_fails(tmp_path, monkeypatch):
	dest = tmp_path / 'dist'
	dest.mkdir()
	(dest / 'old.txt').write_text('old', encoding='utf-8')

	def failing_write_site(epg, stage):
		raise RuntimeError('boom')

	_patch_pipeline(monkeypatch, failing_write_site)
	with pytest.raises(RuntimeError, match='boom'):
		asyncio.run(
			build_module.build(
				dest=str(dest),
				config=CONFIG,
				now=datetime(2026, 9, 20, 12, 0, tzinfo=PARIS),
			)
		)

	assert (dest / 'old.txt').read_text(encoding='utf-8') == 'old'
	assert not (dest / 'marker').exists()
	assert not list(tmp_path.glob('.mamietv-build-*'))
	assert not list(tmp_path.glob('.mamietv-old-*'))
