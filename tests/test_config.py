import pytest

from utils.config import EveningConfig, load_config


def _write_config(tmp_path, body):
	path = tmp_path / 'mamietv.toml'
	path.write_text(body, encoding='utf-8')
	return path


def test_load_config_uses_the_dataclass_defaults(tmp_path):
	path = _write_config(
		tmp_path,
		'[source]\nurl = "https://example.test/guide.xml.gz"\n',
	)
	config = load_config(path)
	assert config.evening == EveningConfig()
	assert config.evening.start_hour == 21


def test_load_config_parses_channels_as_a_tuple(tmp_path):
	path = _write_config(
		tmp_path,
		'[source]\nurl = "https://example.test/guide.xml.gz"\n'
		'[evening]\nchannels = ["TF1.fr", "M6.fr"]\n',
	)
	config = load_config(path)
	assert config.evening.channels == ('TF1.fr', 'M6.fr')


def test_load_config_rejects_out_of_range_values(tmp_path):
	path = _write_config(
		tmp_path,
		'[source]\nurl = "https://example.test/guide.xml.gz"\n[evening]\nstart_hour = 25\n',
	)
	with pytest.raises(ValueError, match='start_hour'):
		load_config(path)


def test_load_config_rejects_unknown_keys_and_wrong_channel_type(tmp_path):
	unknown = _write_config(
		tmp_path,
		'[source]\nurl = "https://example.test/guide.xml.gz"\n[evening]\nstart_hours = 21\n',
	)
	with pytest.raises(ValueError, match=r'\[evening\]'):
		load_config(unknown)

	channels = _write_config(
		tmp_path,
		'[source]\nurl = "https://example.test/guide.xml.gz"\n[evening]\nchannels = "TF1.fr"\n',
	)
	with pytest.raises(ValueError, match='channels'):
		load_config(channels)
