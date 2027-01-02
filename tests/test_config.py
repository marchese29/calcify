"""Loading the config file."""

import traceback
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from calcify.config import ConfigError, load_config
from calcify.model.config import CalDavConfig, Config, OidcConfig

PASSWORD = 'caldav-hunter2'
CLIENT_SECRET = 'oidc-hunter2'

TOP = {
    'database': '"/var/lib/calcify/calcify.db"',
    'public_url': '"https://calcify.example"',
    'timezone': '"America/Los_Angeles"',
    'admin': '"dana-2"',
}
CALDAV = {
    'url': '"https://dav.example/"',
    'username': '"household"',
    'password': f'"{PASSWORD}"',
    'exclude_lists': '["work", "old"]',
    'poll_interval_seconds': '30',
    'jmap_url': '"https://mail.example/.well-known/jmap"',
}
OIDC = {
    'issuer': '"https://id.example/"',
    'client_id': '"calcify"',
    'client_secret': f'"{CLIENT_SECRET}"',
}
TABLES = {'': TOP, 'caldav': CALDAV, 'oidc': OIDC}

Tables = dict[str, dict[str, str]]


def toml(tables: Tables) -> str:
    """The top-level table is the one named ``''``, and has to come first."""
    return ''.join(
        (f'[{name}]\n' if name else '') + ''.join(f'{key} = {value}\n' for key, value in keys.items())
        for name, keys in tables.items()
    )


def changed(key: str, value: str) -> Tables:
    """Every key, with ``key`` (written like ``caldav.url``) set to the TOML ``value``."""
    table, _, name = key.rpartition('.')
    return TABLES | {table: TABLES[table] | {name: value}}


def without(key: str) -> Tables:
    table, _, name = key.rpartition('.')
    return TABLES | {table: {other: value for other, value in TABLES[table].items() if other != name}}


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / 'calcify.toml'


def load(path: Path, tables: Tables) -> Config:
    _ = path.write_text(toml(tables))
    return load_config(path)


def refusal(path: Path) -> ConfigError:
    with pytest.raises(ConfigError) as caught:
        _ = load_config(path)
    assert str(path) in str(caught.value)
    return caught.value


def refusal_of(path: Path, tables: Tables) -> str:
    _ = path.write_text(toml(tables))
    return str(refusal(path))


def test_a_file_with_every_key(path: Path):
    assert load(path, TABLES) == Config(
        database=Path('/var/lib/calcify/calcify.db'),
        public_url='https://calcify.example',
        timezone=ZoneInfo('America/Los_Angeles'),
        caldav=CalDavConfig(
            'https://dav.example/',
            'household',
            PASSWORD,
            ('work', 'old'),
            30,
            'https://mail.example/.well-known/jmap',
        ),
        oidc=OidcConfig('https://id.example/', 'calcify', CLIENT_SECRET),
        admin='dana-2',
    )


def test_defaults(path: Path):
    tables = without('caldav.exclude_lists')
    del tables['caldav']['poll_interval_seconds']
    del tables['caldav']['jmap_url']
    del tables['']['admin']

    config = load(path, tables)

    assert (config.caldav.exclude_lists, config.caldav.poll_interval_seconds, config.admin) == ((), 45, None)
    assert config.caldav.only_lists == ()
    assert config.caldav.jmap_url is None


def with_only_lists(value: str) -> Tables:
    """Every key but ``exclude_lists``, with ``only_lists`` set to the TOML ``value``."""
    tables = without('caldav.exclude_lists')
    tables['caldav']['only_lists'] = value
    return tables


def test_only_lists(path: Path):
    config = load(path, with_only_lists('["chores", "errands"]'))

    assert (config.caldav.only_lists, config.caldav.exclude_lists) == (('chores', 'errands'), ())


@pytest.mark.parametrize('value', ['[]', '"chores"', '["chores", 1]'], ids=['empty', 'a string', 'a number in it'])
def test_a_refused_only_lists(path: Path, value: str):
    assert 'caldav.only_lists' in refusal_of(path, with_only_lists(value))


@pytest.mark.parametrize('excluded', ['["work"]', '[]'], ids=['with names', 'empty'])
def test_both_ways_of_choosing_lists(path: Path, excluded: str):
    tables = TABLES | {'caldav': CALDAV | {'exclude_lists': excluded, 'only_lists': '["chores"]'}}
    _ = path.write_text(toml(tables))

    error = refusal(path)

    assert 'only_lists' in str(error)
    assert 'exclude_lists' in str(error)
    printed = ''.join(traceback.format_exception(error))
    assert PASSWORD not in printed
    assert CLIENT_SECRET not in printed


@pytest.mark.parametrize('url', ['http://localhost:5173', 'http://127.0.0.1:8100', 'http://[::1]:8000'])
def test_a_pinned_day_on_this_machine(path: Path, url: str):
    tables = changed('public_url', f'"{url}"') | {'testing': {'today': '2027-01-12'}}

    assert load(path, tables).pinned_today == date(2027, 1, 12)


@pytest.mark.parametrize(
    'url', ['http://192.168.10.40:8100', 'http://10.0.0.7:8100', 'http://172.16.4.2:8100', 'http://[fd00::7]:8100']
)
def test_a_pinned_day_on_this_machines_own_network(path: Path, url: str):
    tables = changed('public_url', f'"{url}"') | {'testing': {'today': '2027-01-12'}}

    assert load(path, tables).pinned_today == date(2027, 1, 12)


@pytest.mark.parametrize(
    'url',
    [
        'https://calcify.example',
        'http://192.168.1.20.example:8100',
        'http://8.8.8.8:8100',
        'http://172.32.0.1:8100',
        'http://[2001:4860:4860::8888]:8100',
        'http://[::ffff:8.8.8.8]:8100',
        'http://100.64.0.1:8100',
        'http://169.254.1.1:8100',
        'http://[fe80::1]:8100',
        'http://0.0.0.0:8100',
        'http://[::]:8100',
        'http://192.0.2.1:8100',
    ],
    ids=[
        'a name',
        'a name that starts like an address',
        'a public address',
        'just past the private range',
        'a public IPv6 address',
        'a public address mapped into IPv6',
        'carrier-grade NAT',
        'link-local',
        'IPv6 link-local',
        'every interface',
        'every IPv6 interface',
        'a documentation address',
    ],
)
def test_a_pinned_day_is_refused_for_a_server_others_reach(path: Path, url: str):
    refused = refusal_of(path, changed('public_url', f'"{url}"') | {'testing': {'today': '2027-01-12'}})

    assert '[testing] is refused' in refused


def test_the_poll_is_slow_by_default_with_push(path: Path):
    assert load(path, without('caldav.poll_interval_seconds')).caldav.poll_interval_seconds == 300


def test_an_http_jmap_url(path: Path):
    config = load(path, changed('caldav.jmap_url', '"http://mail.example:8080/jmap/session"'))

    assert config.caldav.jmap_url == 'http://mail.example:8080/jmap/session'


def test_a_poll_interval_without_push_is_used_as_given(path: Path):
    assert load(path, without('caldav.jmap_url')).caldav.poll_interval_seconds == 30


@pytest.mark.parametrize(
    'key',
    [
        'database',
        'public_url',
        'timezone',
        'caldav.url',
        'caldav.username',
        'caldav.password',
        'oidc.issuer',
        'oidc.client_id',
        'oidc.client_secret',
    ],
)
def test_a_missing_key(path: Path, key: str):
    assert f'{key}: Field required' in refusal_of(path, without(key))


@pytest.mark.parametrize('section', ['caldav', 'oidc'])
def test_a_missing_section(path: Path, section: str):
    tables = {name: keys for name, keys in TABLES.items() if name != section}

    assert f'{section}: Field required' in refusal_of(path, tables)


@pytest.mark.parametrize('key', ['colour', 'caldav.colour', 'oidc.colour'])
def test_an_unknown_key(path: Path, key: str):
    assert f'{key}: Extra inputs' in refusal_of(path, changed(key, '"red"'))


def test_an_unknown_section(path: Path):
    assert 'smtp: Extra inputs' in refusal_of(path, TABLES | {'smtp': {'host': '"mail.example"'}})


def test_a_poll_interval_of_one_second(path: Path):
    assert load(path, changed('caldav.poll_interval_seconds', '1')).caldav.poll_interval_seconds == 1


@pytest.mark.parametrize(
    ('key', 'value'),
    [
        ('caldav.poll_interval_seconds', '0'),
        ('caldav.poll_interval_seconds', '1.5'),
        ('caldav.poll_interval_seconds', '45.0'),
        ('caldav.poll_interval_seconds', '"45"'),
        ('caldav.poll_interval_seconds', 'true'),
        ('caldav.password', '12345'),
        ('caldav.jmap_url', '1'),
        ('caldav.jmap_url', 'true'),
        ('database', '""'),
        ('caldav.username', '""'),
        ('caldav.password', '""'),
        ('oidc.client_id', '""'),
        ('oidc.client_secret', '""'),
        ('caldav.exclude_lists', '"work"'),
        ('timezone', '"Mars/Olympus_Mons"'),
        ('timezone', '""'),
        ('admin', '""'),
        ('admin', '"Dana"'),
        ('admin', '"dana smith"'),
        ('admin', r'"dana\n"'),
        ('admin', '1'),
    ],
)
def test_a_refused_value(path: Path, key: str, value: str):
    assert f'{key}: ' in refusal_of(path, changed(key, value))


@pytest.mark.parametrize('key', ['public_url', 'caldav.url', 'caldav.jmap_url', 'oidc.issuer'])
@pytest.mark.parametrize(
    'url',
    [
        '',
        'https://',
        'https://:443/',
        'dav.example',
        'ftp://dav.example/',
        'https://[',
        'https://dav.example:abc/',
        'https://dav.example:99999/',
        'https://dav.example:0/',
        ' https://dav.example/',
        'https://dav .example/',
        'https://dav.example/a b',
        r'https://dav.example/\t',
    ],
)
def test_a_refused_url(path: Path, key: str, url: str):
    assert f'{key}: ' in refusal_of(path, changed(key, f'"{url}"'))


@pytest.mark.parametrize('suffix', ['/?q=1', '/#top', '?', '#'])
def test_a_public_url_with_a_query_or_fragment(path: Path, suffix: str):
    assert 'public_url: ' in refusal_of(path, changed('public_url', f'"https://calcify.example{suffix}"'))


def test_only_the_public_url_loses_its_trailing_slash(path: Path):
    tables = changed('public_url', '"https://calcify.example/"')

    config = load(path, tables)

    assert config.public_url == 'https://calcify.example'
    assert config.caldav.url == 'https://dav.example/'
    assert config.oidc.issuer == 'https://id.example/'


def test_a_missing_file(path: Path):
    _ = refusal(path)


def test_a_directory(tmp_path: Path):
    _ = refusal(tmp_path)


@pytest.mark.parametrize('content', [b'database = ', b'database = "\xff"'], ids=['not TOML', 'not UTF-8'])
def test_a_file_that_cannot_be_parsed(path: Path, content: bytes):
    _ = path.write_bytes(content)

    _ = refusal(path)


@pytest.mark.parametrize(
    'content',
    [
        toml(changed('caldav.password', f'["{PASSWORD}"]')),
        toml(changed('oidc.client_secret', f'["{CLIENT_SECRET}"]')),
        toml(changed('timezone', '"nowhere"')),
        toml(without('caldav.username')),
        toml(TABLES) + 'broken',
        toml(TABLES) + '# \udcff',
        toml(changed('caldav.url', f'"https://user:{PASSWORD}@["')),
    ],
    ids=[
        'password of the wrong type',
        'client secret of the wrong type',
        'another value refused',
        'a key missing beside the password',
        'not TOML',
        'not UTF-8',
        'password inside a bad URL',
    ],
)
def test_no_secret_is_in_the_traceback(path: Path, content: str):
    _ = path.write_bytes(content.encode(errors='surrogateescape'))

    printed = ''.join(traceback.format_exception(refusal(path)))

    assert PASSWORD not in printed
    assert CLIENT_SECRET not in printed


def test_the_database_is_not_created(path: Path, tmp_path: Path):
    database = tmp_path / 'calcify.db'

    config = load(path, changed('database', f'"{database}"'))

    assert config.database == database
    assert not database.exists()
