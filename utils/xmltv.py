"""Fetch the XMLTV guide and turn it into the small structure the site serves.

The upstream guide is compressed and lives on another origin, but here the fetch
happens server-side, so neither CORS nor the browser's parsing budget is a
concern: we download once, parse with ElementTree, and hand the front-end a
compact JSON.
"""

import asyncio
import gzip
import re
from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

import httpx

from utils.config import Config
from utils.logs import logger

PARIS = ZoneInfo('Europe/Paris')

# Official French DTT (TNT) channel numbers, shown as a badge on each card.
TNT_NUMBERS = {
	'TF1.fr': 1,
	'France2.fr': 2,
	'France3.fr': 3,
	'France4.fr': 4,
	'France5.fr': 5,
	'M6.fr': 6,
	'Arte.fr': 7,
	'LaChaineParlementaire.fr': 8,
	'W9.fr': 9,
	'TMC.fr': 10,
	'NT1.fr': 11,
	'Gulli.fr': 12,
	'BFMTV.fr': 13,
	'CNews.fr': 14,
	'LCI.fr': 15,
	'FranceInfo.fr': 16,
	'CStar.fr': 17,
	'T18.fr': 18,
	'NOVO19.fr': 19,
	'TF1SeriesFilms.fr': 20,
	'LEquipe21.fr': 21,
	'6ter.fr': 22,
	'Numero23.fr': 23,
	'RMCDecouverte.fr': 24,
	'Cherie25.fr': 25,
}

FETCH_TIMEOUT = 60
CONNECT_TIMEOUT = 10
FETCH_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 1.0
USER_AGENT = 'MamieTV/1.0 (+https://github.com/haysberg/mamietv)'

# XMLTV Fr labels that say nothing about the show ("Programme / Divertissement",
# "Autre", "Services / Météo"...). The first category outside this set is used.
_GENERIC_CATEGORIES = frozenset(
	{'Programme', 'Programme indéterminé', 'Autre', 'Divers', 'Services', 'Fin'}
)

# Before this hour, "ce soir" still refers to the previous calendar day.
DAY_RESET_HOUR = 6

# XMLTV timestamps look like "20260919004000 +0200" (seconds and offset are
# sometimes omitted).
_TIME_RE = re.compile(r'^(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})?\s*([+-]\d{2}:?\d{2}|Z)?$')

_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
	global _client
	if _client is None:
		_client = httpx.AsyncClient(
			timeout=httpx.Timeout(FETCH_TIMEOUT, connect=CONNECT_TIMEOUT),
			follow_redirects=True,
			headers={'User-Agent': USER_AGENT},
		)
	return _client


async def close_client() -> None:
	"""Close the shared HTTP client, if one was ever opened."""
	global _client
	if _client is not None:
		await _client.aclose()
		_client = None


async def fetch_xml(config: Config) -> bytes:
	"""Download the guide and return the (decompressed) XML bytes.

	Transient network errors and 5xx/429 responses are retried with a short
	linear backoff so a blip does not leave the site stale for six hours.
	"""
	for attempt in range(1, FETCH_ATTEMPTS + 1):
		try:
			response = await get_client().get(config.source.url)
			response.raise_for_status()

			data = response.content
			# The feed is served as a .gz file (Content-Type: application/x-gzip)
			# with no Content-Encoding, so httpx hands back the compressed bytes
			# untouched.
			if data[:2] == b'\x1f\x8b':
				data = gzip.decompress(data)
			return data
		except (httpx.TransportError, httpx.HTTPStatusError, OSError) as exc:
			retryable = not isinstance(exc, httpx.HTTPStatusError) or (
				exc.response.status_code == 429 or exc.response.status_code >= 500
			)
			if not retryable or attempt == FETCH_ATTEMPTS:
				raise
			logger.warning(
				'Guide download failed, retrying',
				attempt=attempt,
				max_attempts=FETCH_ATTEMPTS,
				error=str(exc),
			)
			await asyncio.sleep(RETRY_BACKOFF_SECONDS * attempt)
	raise AssertionError('unreachable')


def _timezone(offset: str | None):
	"""Turn an XMLTV offset ('+0200', '+02:00', 'Z', absent) into a tzinfo."""
	if not offset:
		# No offset: XMLTV times are Paris wall-clock by convention here.
		return PARIS
	if offset in ('Z', 'z'):
		return timezone.utc
	digits = offset[1:].replace(':', '')
	sign = 1 if offset[0] == '+' else -1
	return timezone(sign * timedelta(hours=int(digits[:2]), minutes=int(digits[2:4])))


def parse_xmltv_time(value: str) -> datetime:
	"""Parse an XMLTV timestamp into an aware Europe/Paris datetime.

	The minutes/seconds and the offset are optional, so the digit count is read
	from the regex rather than guessed: `strptime('202609190040 +0200',
	'%Y%m%d%H%M%S %z')` silently succeeds and yields the wrong minute.
	"""
	match = _TIME_RE.match((value or '').strip())
	if not match:
		raise ValueError(f'unparseable XMLTV time: {value!r}')
	year, month, day, hour, minute, second, offset = match.groups()
	parsed = datetime(
		int(year),
		int(month),
		int(day),
		int(hour),
		int(minute),
		int(second or 0),
		tzinfo=_timezone(offset),
	)
	return parsed.astimezone(PARIS)


def evening_window(now: datetime, config: Config) -> tuple[datetime, datetime, str]:
	"""Return the (start, end, day) of the evening containing ``now``.

	``end`` can fall on the next calendar day (18 h -> 1 h). Before
	``DAY_RESET_HOUR`` the evening of the previous day is still the relevant one.
	"""
	local = now.astimezone(PARIS)
	day = local.date()
	if local.hour < DAY_RESET_HOUR:
		day -= timedelta(days=1)

	start = datetime(
		day.year,
		day.month,
		day.day,
		config.evening.start_hour,
		config.evening.start_minute,
		tzinfo=PARIS,
	)
	end_day = (
		day + timedelta(days=1) if config.evening.end_hour <= config.evening.start_hour else day
	)
	end = datetime(
		end_day.year,
		end_day.month,
		end_day.day,
		config.evening.end_hour,
		config.evening.end_minute,
		tzinfo=PARIS,
	)
	return start, end, day.isoformat()


def _text(element: ET.Element | None) -> str:
	return element.text.strip() if element is not None and element.text else ''


def parse_channels(root: ET.Element, only: tuple[str, ...]) -> dict[str, dict]:
	"""Collect <channel> entries, preserving the guide's own (TNT) order."""
	allowed = set(only)
	channels: dict[str, dict] = {}
	for channel in root.findall('channel'):
		cid = channel.get('id')
		if not cid or (allowed and cid not in allowed):
			continue
		icon = channel.find('icon')
		channels[cid] = {
			'id': cid,
			'name': _text(channel.find('display-name')) or cid,
			'number': TNT_NUMBERS.get(cid),
			'icon': icon.get('src') if icon is not None else None,
			'programs': [],
		}
	return channels


def _category(programme: ET.Element) -> str:
	for element in programme.findall('category'):
		label = _text(element)
		if label and label not in _GENERIC_CATEGORIES:
			return label
	return ''


def parse_programs(
	root: ET.Element,
	channels: dict[str, dict],
	start: datetime,
	end: datetime,
	carry_over: timedelta,
) -> None:
	"""Attach the programs of the evening to their channel.

	That is every program starting within [start, end), plus the ones that began
	a little earlier but still have at least `carry_over` to run at `start`: a
	match kicking off at 20:35 is the evening's headliner, whereas a sitcom
	ending at 21:10 is not.
	"""
	for programme in root.findall('programme'):
		channel = channels.get(programme.get('channel'))
		if channel is None:
			continue
		try:
			prog_start = parse_xmltv_time(programme.get('start'))
		except ValueError:
			continue
		try:
			prog_stop = parse_xmltv_time(programme.get('stop'))
		except ValueError:
			prog_stop = prog_start + timedelta(hours=1)

		starts_inside = start <= prog_start < end
		carried_over = prog_start < start and prog_stop - start >= carry_over
		if not (starts_inside or carried_over):
			continue

		channel['programs'].append(
			{
				'start': prog_start.isoformat(),
				'stop': prog_stop.isoformat(),
				'title': _text(programme.find('title')) or '(Sans titre)',
				'subtitle': _text(programme.find('sub-title')),
				'desc': _text(programme.find('desc')),
				'category': _category(programme),
			}
		)


def _duration_minutes(program: dict) -> float:
	return (
		datetime.fromisoformat(program['stop']) - datetime.fromisoformat(program['start'])
	).total_seconds() / 60


def select_programs(programs: list[dict], limit: int, min_duration_minutes: int) -> list[dict]:
	"""Pick the evening's headliners, Télé-Loisirs style.

	Programs shorter than `min_duration_minutes` (weather, fillers, trailers) are
	ignored when choosing, so TF1 surfaces "Equalizer 3" and "Spider-Man" rather
	than a stack of five-minute interludes. When nothing clears the bar we fall
	back to the first programs so a channel is never left empty.
	"""
	if limit <= 0:
		return programs
	significant = [p for p in programs if _duration_minutes(p) >= min_duration_minutes]
	return (significant or programs)[:limit]


def build_epg(xml_bytes: bytes, config: Config, now: datetime) -> dict:
	"""Parse the guide into the JSON structure served to the front-end."""
	start, end, day = evening_window(now, config)
	carry_over = timedelta(minutes=config.evening.carry_over_minutes)

	root = ET.fromstring(xml_bytes)
	channels = parse_channels(root, config.evening.channels)
	parse_programs(root, channels, start, end, carry_over)

	served = []
	for channel in channels.values():
		if not channel['programs']:
			continue
		channel['programs'].sort(key=lambda program: program['start'])
		channel['programs'] = select_programs(
			channel['programs'],
			config.evening.max_programs,
			config.evening.min_duration_minutes,
		)
		served.append(channel)

	# Display in channel-number order (unknown numbers last).
	served.sort(key=lambda channel: (channel['number'] is None, channel['number'] or 0))

	return {
		'generated_at': now.astimezone(PARIS).isoformat(),
		'day': day,
		'evening_start': start.isoformat(),
		'evening_end': end.isoformat(),
		'source': config.source.url,
		'channels': served,
	}
