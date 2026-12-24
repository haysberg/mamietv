"""Typed view of `mamietv.toml`.

Kept deliberately tiny: the whole config is a handful of scalars, so dataclasses
beat a settings library and keep the parsing obvious and testable.
"""

import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path


@dataclass(frozen=True)
class SourceConfig:
	url: str


@dataclass(frozen=True)
class EveningConfig:
	# "Ce soir" window, in Paris wall-clock time. end_hour may be smaller than
	# start_hour (e.g. 20 -> 0) and then refers to the following day.
	start_hour: int = 21
	start_minute: int = 0
	end_hour: int = 0
	end_minute: int = 0
	# A show that began before the window is kept when at least this many
	# minutes of it remain at the window start (a match kicking off at 20:35).
	carry_over_minutes: int = 30
	# Télé-Loisirs-style selection: keep at most `max_programs` "real" shows per
	# channel (the headliner and its follow-up). Shows shorter than
	# `min_duration_minutes` (weather, fillers) are ignored when choosing.
	max_programs: int = 2
	min_duration_minutes: int = 25
	# Empty means "every channel present in the guide".
	channels: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class Config:
	source: SourceConfig
	evening: EveningConfig = field(default_factory=EveningConfig)


def _from_section(cls, section: str, raw: object):
	if not isinstance(raw, dict):
		raise ValueError(f'[{section}] must be a table')
	try:
		return cls(**raw)
	except TypeError as exc:
		raise ValueError(f'invalid [{section}] config: {exc}') from exc


def _check_int(name: str, value: object, minimum: int, maximum: int) -> None:
	if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
		raise ValueError(f'[{name}] must be an integer between {minimum} and {maximum}')


def _validate_evening(evening: EveningConfig) -> None:
	_check_int('evening.start_hour', evening.start_hour, 0, 23)
	_check_int('evening.end_hour', evening.end_hour, 0, 23)
	_check_int('evening.start_minute', evening.start_minute, 0, 59)
	_check_int('evening.end_minute', evening.end_minute, 0, 59)
	_check_int('evening.carry_over_minutes', evening.carry_over_minutes, 0, 24 * 60)
	_check_int('evening.max_programs', evening.max_programs, 0, 100)
	_check_int('evening.min_duration_minutes', evening.min_duration_minutes, 0, 24 * 60)
	if not all(isinstance(channel, str) and channel for channel in evening.channels):
		raise ValueError('[evening.channels] must be a list of channel ids')


def load_config(path: str | Path) -> Config:
	with open(path, 'rb') as f:
		raw = tomllib.load(f)

	source = _from_section(SourceConfig, 'source', raw.get('source', {}))
	if not isinstance(source.url, str) or not source.url.strip():
		raise ValueError('[source.url] must be a non-empty string')

	evening = _from_section(EveningConfig, 'evening', raw.get('evening', {}))
	if not isinstance(evening.channels, (list, tuple)):
		raise ValueError('[evening.channels] must be a list of channel ids')
	evening = replace(evening, channels=tuple(evening.channels))
	_validate_evening(evening)
	return Config(source=source, evening=evening)
