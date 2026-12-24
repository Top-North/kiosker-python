"""Tests of the client itself, with mocked HTTP answers. No device is needed."""
import json

import httpx
import pytest

from kiosker import (
    KioskerAPI, Tab, ASAMState, ConnectionError, ForbiddenError, IPAuthenticationError,
    NotFoundError, ConflictError, NotSupportedError,
)


class Device:
    """Answers every request with ``status`` and ``body``, and keeps the last request."""

    def __init__(self, monkeypatch):
        self.status = 200
        self.body = {'error': False}
        self.request = None
        self.timeout = None
        monkeypatch.setattr(httpx, 'request', self._answer)

    def answer(self, body, status=200):
        self.body = body
        self.status = status

    def _answer(self, method, url, headers=None, json=None, verify=None, timeout=None):
        self.request = httpx.Request(method, url, headers=headers, json=json)
        self.timeout = timeout
        return httpx.Response(self.status, json=self.body, request=self.request)

    @property
    def call(self):
        content = self.request.content
        return self.request.method, self.request.url.path, json.loads(content) if content else None


@pytest.fixture
def device(monkeypatch):
    return Device(monkeypatch)


@pytest.fixture
def api():
    return KioskerAPI('device', 'token')


# Tabs

def test_tabs_list(api, device):
    device.answer({'error': False, 'function': 'tab', 'tabs': [
        {'id': 1, 'url': 'https://example.com', 'title': 'Example', 'active': True, 'home': True},
        {'id': 2, 'active': False, 'home': False},
    ]})
    assert api.tabs_list() == [
        Tab(id=1, url='https://example.com', title='Example', active=True, home=True),
        Tab(id=2, url=None, title=None, active=False, home=False),
    ]
    assert device.call == ('GET', '/api/v1/tab', None)


@pytest.mark.parametrize('args, body', [
    ((), {}),
    (('https://example.com',), {'url': 'https://example.com'}),
])
def test_tab_open(api, device, args, body):
    device.answer({'error': False, 'tab': {'id': 3, 'active': True, 'home': False}})
    assert api.tab_open(*args) == Tab(id=3, active=True, home=False)
    assert device.call == ('POST', '/api/v1/tab', body)


def test_tab_show(api, device):
    device.answer({'error': False, 'tab': {'id': 2, 'active': True, 'home': False}})
    assert api.tab_show(2).id == 2
    assert device.call == ('PUT', '/api/v1/tab', {'tab': 2})


def test_tab_close(api, device):
    device.answer({'error': False, 'function': 'tab'})
    assert api.tab_close(2).error is False
    assert device.call == ('DELETE', '/api/v1/tab', {'tab': 2})


@pytest.mark.parametrize('call', [
    lambda api: api.tabs_list(),
    lambda api: api.tab_open(),
    lambda api: api.tab_close(1),
])
def test_tabs_not_supported(api, device, call):
    # What app versions before 27.1.1 answer, with status 200
    device.answer({'error': True, 'reason': 'API function "tab" not defined.'})
    with pytest.raises(NotSupportedError, match='not defined'):
        call(api)


@pytest.mark.parametrize('method, path', [
    ('navigate_home', '/navigate/home'),
    ('navigate_refresh', '/navigate/refresh'),
    ('navigate_forward', '/navigate/forward'),
    ('navigate_backward', '/navigate/backward'),
    ('print', '/print'),
])
def test_action_in_tab(api, device, method, path):
    getattr(api, method)()
    assert device.call == ('POST', '/api/v1' + path, {})
    getattr(api, method)(tab=2)
    assert device.call == ('POST', '/api/v1' + path, {'tab': 2})


def test_navigate_url_in_tab(api, device):
    api.navigate_url('https://example.com')
    assert device.call == ('POST', '/api/v1/navigate/url', {'url': 'https://example.com'})
    api.navigate_url('https://example.com', tab=2)
    assert device.call == ('POST', '/api/v1/navigate/url', {'url': 'https://example.com', 'tab': 2})


# Errors

def test_forbidden_by_settings(api, device):
    device.answer({'error': True, 'reason': 'New tabs are not allowed.'}, status=403)
    with pytest.raises(ForbiddenError, match='New tabs are not allowed') as e:
        api.tab_open()
    assert not isinstance(e.value, IPAuthenticationError)


@pytest.mark.parametrize('body', [
    {'error': True, 'reason': 'IP Filtering failed: IP 10.0.0.2 not in whitelist'},
    {'error': True},
])
def test_forbidden_by_ip_filter(api, device, body):
    device.answer(body, status=403)
    with pytest.raises(IPAuthenticationError):
        api.ping()


@pytest.mark.parametrize('status, exception', [(404, NotFoundError), (409, ConflictError), (500, ConnectionError)])
def test_error_reason(api, device, status, exception):
    device.answer({'error': True, 'reason': 'The reason'}, status=status)
    with pytest.raises(exception, match='The reason'):
        api.tab_close(9)


def test_unexpected_status_without_reason(api, device):
    device.answer({}, status=500)
    with pytest.raises(ConnectionError, match='^500$'):
        api.ping()


# Guided Access

@pytest.mark.parametrize('timeout, expected', [(10, 15), (30, 30)])
def test_asam_set_timeout(device, timeout, expected):
    KioskerAPI('device', 'token', timeout=timeout).asam_set_enabled_state(True)
    assert device.call == ('POST', '/api/v1/asam/state', {'enabled': True})
    assert device.timeout == expected


def test_asam_mode(api, device):
    device.answer({'error': False, 'asam': {'enabled': True, 'mode': 'ios'}})
    assert api.asam_get_state() == ASAMState(enabled=True, mode='ios')
    device.answer({'error': False, 'asam': {'enabled': False}})
    assert api.asam_get_state() == ASAMState(enabled=False, mode=None)
