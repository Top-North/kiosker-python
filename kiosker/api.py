import ssl
from typing import Any
import httpx
from .data import Printer, Status, Result, Blackout, ScreensaverState, ASAMState, Certificate, Tab
from .exceptions import ConnectionError, TimeoutError, TLSVerificationError, AuthenticationError, ForbiddenError, IPAuthenticationError, BadRequestError, PingError, NotFoundError, ConflictError, NotSupportedError

API_PATH = '/api/v1'

# Seconds to wait for an answer. httpx's own default (5 s) is too short for calls the device
# answers slowly, eg. printer discovery.
DEFAULT_TIMEOUT = 10.0

# printer/list searches the network for about 5 seconds before it answers.
PRINTER_DISCOVERY_TIMEOUT = 15.0

# Setting asam/state waits up to 10 seconds for iOS before it answers.
ASAM_TIMEOUT = 15.0

# How the device's reason starts when the IP filter rejects a request. Other 403 answers mean that
# the kiosk's settings don't allow the action.
IP_FILTER_REASON = 'IP Filtering failed'

class KioskerAPI:
    """Client for the Kiosker REST API.

    All methods can raise the following exceptions, in addition to the ones listed per method:

    - ConnectionError: The device can't be reached, or it returned an unexpected status code.
    - TimeoutError: The device didn't answer within the timeout. A subclass of ConnectionError.
    - TLSVerificationError: TLS certificate verification failed (only when ``ssl=True`` and ``verify`` is set).
    - AuthenticationError: The token is missing or invalid (HTTP 401).
    - IPAuthenticationError: The client IP isn't in the device's IP filter whitelist (HTTP 403).
      A subclass of ForbiddenError, which is raised for other actions the device doesn't allow.
    - BadRequestError: The request was rejected as invalid (HTTP 400). The message contains the device's reason.
    """

    def __init__(self, host, token, port=8081, ssl=False, verify: bool | ssl.SSLContext =False, timeout: float = DEFAULT_TIMEOUT):
        """Create an API client for a Kiosker device.

        Args:
            host: IP address or host name of the device.
            token: The API bearer token, generated in the Kiosker app.
            port: The API port. Defaults to 8081.
            ssl: Connect over HTTPS. Requires TLS to be enabled in the Kiosker app.
            verify: TLS verification. ``False`` (default) accepts any certificate, such as a
                self-signed one, ``True`` uses the system CA store, or pass an ``ssl.SSLContext``
                to trust a specific certificate.
            timeout: Seconds to wait for the device to answer. Defaults to 10.
                ``printers_list()`` always waits at least 15 seconds, since printer discovery
                takes about 5 seconds on the device. So does ``asam_set_enabled_state()``, since
                the device waits up to 10 seconds for iOS.
        """
        if ssl:
            self.conf_host = f'https://{host}:{port}'
        else:
            self.conf_host = f'http://{host}:{port}'

        self.conf_headers = {'accept': 'application/json',
                             'Authorization': f'Bearer {token}'}

        self.verify = verify
        self.timeout = timeout

    def _request(self, method: str, path: str, json=None, timeout: float | None = None):
        # httpx.delete() can't send a body, so every method goes through request()
        try:
            r = httpx.request(method, f'{self.conf_host}{API_PATH}{path}', headers=self.conf_headers, json=json,
                              verify=self.verify, timeout=timeout if timeout is not None else self.timeout)
        except httpx.TimeoutException as e:
            raise TimeoutError(f"The device didn't answer in time ({e})")
        except httpx.ConnectError as e:
            if "CERTIFICATE_VERIFY_FAILED" in str(e) or "SSL" in str(e):
                raise TLSVerificationError(e)
            raise ConnectionError(e)
        except Exception as e:
            raise ConnectionError(e)
        return self._handle(r)

    def _get(self, path: str, timeout: float | None = None):
        return self._request('GET', path, timeout=timeout)

    def _post(self, path: str, json=None, timeout: float | None = None):
        return self._request('POST', path, json=json if json is not None else {}, timeout=timeout)

    def _put(self, path: str, json=None, timeout: float | None = None):
        return self._request('PUT', path, json=json if json is not None else {}, timeout=timeout)

    def _delete(self, path: str, json=None, timeout: float | None = None):
        return self._request('DELETE', path, json=json, timeout=timeout)

    @staticmethod
    def _reason(r, default: str) -> str:
        try:
            return r.json().get('reason') or default
        except Exception:
            return default

    def _handle(self, r):
        if r.status_code == 200:
            return r.json()
        elif r.status_code == 401:
            raise AuthenticationError("Unauthorized")
        elif r.status_code == 403:
            reason = self._reason(r, '')
            if not reason or reason.startswith(IP_FILTER_REASON):
                raise IPAuthenticationError(reason or "IP not allowed")
            raise ForbiddenError(reason)
        elif r.status_code == 400:
            raise BadRequestError(self._reason(r, "Bad request"))
        elif r.status_code == 404:
            raise NotFoundError(self._reason(r, "Not found"))
        elif r.status_code == 409:
            raise ConflictError(self._reason(r, "Conflict"))
        else:
            reason = self._reason(r, '')
            raise ConnectionError(f'{r.status_code}: {reason}' if reason else r.status_code)

    def status(self):
        """Get the current device status.

        Returns:
            Status: Battery, device, app, and interaction details, such as the last interaction,
            last detected motion, ambient light, and app start time.
        """
        status_data = self._get('/status').get('status')
        return Status.from_dict(status_data)

    def ping(self):
        """Check that the API is reachable and Kiosker is running in the foreground.

        Returns:
            bool: Always ``True``. Failures are raised as exceptions.

        Raises:
            PingError: The device responded but reported an error.
        """
        response_json = self._get('/ping')
        result = Result.from_dict(response_json)
        if result.error is False:
            return True
        else:
            raise PingError(result.reason if result.reason else "Ping failed with unknown error")

    @staticmethod
    def _tab_reference(tab: int | None) -> dict[str, int]:
        return {} if tab is None else {'tab': tab}

    # Navigation
    def navigate_home(self, tab: int | None = None):
        """Navigate to the configured start page.

        Without ``tab``, this ends the visit (from app version 27.1.1): tabs other than the home
        tabs close, each home tab loads its home address, and the first tab is shown. With
        ``tab``, only that tab loads its home address.

        Args:
            tab: The id of the tab to use, from ``tabs_list()``. The tab isn't shown. Leave out to end
                the visit. Requires app version 27.1.1; earlier versions ignore it and use the
                page that is shown.

        Returns:
            Result: The result of the operation.

        Raises:
            NotFoundError: No tab has that id.
        """
        return Result.from_dict(self._post('/navigate/home', json=self._tab_reference(tab)))

    def navigate_refresh(self, tab: int | None = None):
        """Reload the current page.

        Args:
            tab: The id of the tab to use, from ``tabs_list()``. The tab isn't shown. Leave out to use
                the tab that is shown. Requires app version 27.1.1; earlier versions ignore it and
                use the page that is shown.

        Returns:
            Result: The result of the operation.

        Raises:
            NotFoundError: No tab has that id.
        """
        return Result.from_dict(self._post('/navigate/refresh', json=self._tab_reference(tab)))

    def navigate_forward(self, tab: int | None = None):
        """Navigate forward in the browsing history.

        Args:
            tab: The id of the tab to use, from ``tabs_list()``. The tab isn't shown. Leave out to use
                the tab that is shown. Requires app version 27.1.1; earlier versions ignore it and
                use the page that is shown.

        Returns:
            Result: The result of the operation.

        Raises:
            NotFoundError: No tab has that id.
        """
        return Result.from_dict(self._post('/navigate/forward', json=self._tab_reference(tab)))

    def navigate_backward(self, tab: int | None = None):
        """Navigate back in the browsing history.

        Args:
            tab: The id of the tab to use, from ``tabs_list()``. The tab isn't shown. Leave out to use
                the tab that is shown. Requires app version 27.1.1; earlier versions ignore it and
                use the page that is shown.

        Returns:
            Result: The result of the operation.

        Raises:
            NotFoundError: No tab has that id.
        """
        return Result.from_dict(self._post('/navigate/backward', json=self._tab_reference(tab)))

    def navigate_url(self, url: str, tab: int | None = None):
        """Navigate to a URL.

        Args:
            url: The URL to load, eg. ``https://example.com``.
            tab: The id of the tab to use, from ``tabs_list()``. The tab isn't shown. Leave out to use
                the tab that is shown. Requires app version 27.1.1; earlier versions ignore it and
                use the page that is shown.

        Returns:
            Result: The result of the operation.

        Raises:
            NotFoundError: No tab has that id.
        """
        return Result.from_dict(self._post('/navigate/url', json={'url': url, **self._tab_reference(tab)}))

    # Tabs
    @staticmethod
    def _require_tab_support(response: dict[str, Any]) -> dict[str, Any]:
        # App versions without tabs answer 200 with error: true, not an HTTP error.
        if response.get('error'):
            raise NotSupportedError(response.get('reason') or "Tabs aren't supported by this app version")
        return response

    def tabs_list(self) -> list[Tab]:
        """List the open tabs, in tab bar order. Requires app version 27.1.1.

        Returns:
            list[Tab]: The open tabs. The tab that is shown has ``active`` set to ``True``.

        Raises:
            NotSupportedError: The app version doesn't support tabs.
        """
        response = self._require_tab_support(self._get('/tab'))
        return [Tab.from_dict(t) for t in response.get('tabs') or []]

    def tab_open(self, url: str | None = None) -> Tab:
        """Open a tab at the end of the tab bar and show it. Requires app version 27.1.1.

        Args:
            url: The address to load: http, https, or ``about:blank``. Leave out to open what the
                "New tab page" setting chooses.

        Returns:
            Tab: The new tab, without ``url`` and ``title`` since it hasn't loaded yet.

        Raises:
            BadRequestError: The address can't be opened, eg. because of the domain restriction.
            ForbiddenError: New tabs aren't allowed (the ``allowNewTabs`` setting is off).
            ConflictError: The maximum number of tabs (10) is already open.
            NotSupportedError: The app version doesn't support tabs.
        """
        response = self._require_tab_support(self._post('/tab', json={} if url is None else {'url': url}))
        return Tab.from_dict(response['tab'])

    def tab_show(self, tab: int) -> Tab:
        """Show a tab, as tapping it in the tab bar does. Requires app version 27.1.1.

        Args:
            tab: The id of the tab, from ``tabs_list()``.

        Returns:
            Tab: The tab that is now shown.

        Raises:
            NotFoundError: No tab has that id, or the app version doesn't support tabs.
        """
        response = self._require_tab_support(self._put('/tab', json=self._tab_reference(tab)))
        return Tab.from_dict(response['tab'])

    def tab_close(self, tab: int):
        """Close a tab. Requires app version 27.1.1.

        Home tabs can be closed too, and come back when the visit ends. When the last tab closes,
        a new one opens. The ids of the tabs after the closed one change.

        Args:
            tab: The id of the tab, from ``tabs_list()``.

        Returns:
            Result: The result of the operation.

        Raises:
            NotFoundError: No tab has that id.
            NotSupportedError: The app version doesn't support tabs.
        """
        return Result.from_dict(self._require_tab_support(self._delete('/tab', json=self._tab_reference(tab))))

    # Print
    def print(self, tab: int | None = None):
        """Print the current page.

        Uses silent printing to the default printer if it's enabled in the Kiosker app,
        otherwise the print dialog is shown on the device.

        Args:
            tab: The id of the tab to use, from ``tabs_list()``. The tab isn't shown. Leave out to use
                the tab that is shown. Requires app version 27.1.1; earlier versions ignore it and
                use the page that is shown.

        Returns:
            Result: The result of the operation.

        Raises:
            NotFoundError: No tab has that id.
        """
        return Result.from_dict(self._post('/print', json=self._tab_reference(tab)))

    # Clear
    def clear_cookies(self):
        """Clear all cookies.

        Returns:
            Result: The result of the operation.
        """
        return Result.from_dict(self._post('/clear/cookies'))

    def clear_cache(self):
        """Clear the web cache and website data.

        Returns:
            Result: The result of the operation.
        """
        return Result.from_dict(self._post('/clear/cache'))

    def clear_history(self):
        """Clear the browsing history.

        Returns:
            Result: The result of the operation.
        """
        return Result.from_dict(self._post('/clear/history'))

    # Screensaver
    def screensaver_interact(self):
        """Simulate a user interaction, hiding the screensaver if it's visible.

        Unlike a real touch, this doesn't reset the idle timer or the browsing time limit.

        Returns:
            Result: The result of the operation.
        """
        return Result.from_dict(self._post('/screensaver/interact'))

    def screensaver_set_disabled_state(self, disabled: bool):
        """Disable or enable the screensaver.

        Args:
            disabled: ``True`` to stop the screensaver from appearing, ``False`` to allow it again.

        Returns:
            Result: The result of the operation.
        """
        return Result.from_dict(self._post('/screensaver/state', json={'disabled': disabled}))

    def screensaver_get_state(self):
        """Get the screensaver state.

        Returns:
            ScreensaverState: Whether the screensaver is disabled by the API and whether it's currently visible.
        """
        screensaver_status_data = self._get('/screensaver/state').get('screensaver')
        return ScreensaverState.from_dict(screensaver_status_data)

    # Blackout
    def blackout_set(self, blackout: Blackout):
        """Show a blackout screen, eg. to close the kiosk for maintenance.

        Calling it again while a blackout is shown replaces it.

        Args:
            blackout: The blackout configuration. Only ``visible`` is required; leaving out the
                rest gives a black screen that expires after 24 hours.

        Returns:
            Result: The result of the operation.
        """
        return Result.from_dict(self._post('/blackout', json=blackout.to_dict()))

    def blackout_get(self):
        """Get the current blackout.

        Returns:
            Blackout | None: The active blackout, with ``expire`` as the remaining seconds,
            or ``None`` if no blackout is set.
        """
        blackout_data = self._get('/blackout/state').get('blackout')
        if blackout_data is None:
            return None
        return Blackout.from_dict(blackout_data)

    def blackout_clear(self):
        """Remove the blackout screen.

        Returns:
            Result: The result of the operation.
        """
        return Result.from_dict(self._post('/blackout', json={'visible': False}))

    # ASAM
    def asam_set_enabled_state(self, enabled: bool):
        """Enable or disable Guided Access (Autonomous Single App Mode).

        The device must be supervised and allow Kiosker to use Autonomous Single App Mode.
        From app version 27.1.1, the call waits for iOS (at most 10 seconds) and only succeeds if
        the state is the requested one. Earlier versions answer before iOS has applied the change:
        use ``asam_get_state()`` to verify.

        Args:
            enabled: ``True`` to lock the device to Kiosker, ``False`` to unlock it.

        Returns:
            Result: The result of the request.

        Raises:
            ConflictError: iOS refused the change.
            ConnectionError: iOS didn't answer in time and the state hasn't changed (HTTP 500).
        """
        return Result.from_dict(self._post('/asam/state', json={'enabled': enabled}, timeout=max(self.timeout, ASAM_TIMEOUT)))

    def asam_get_state(self):
        """Get the Guided Access (Autonomous Single App Mode) state.

        Returns:
            ASAMState: Whether Guided Access is currently enabled.
        """
        asam_status_data = self._get('/asam/state').get('asam')
        return ASAMState.from_dict(asam_status_data)

    # Settings
    def settings_get(self) -> dict[str, Any]:
        """Get the full settings object.

        The settings contain sensitive values, such as AutoFill values and the settings
        password hash, so we recommend using TLS.

        Returns:
            dict[str, Any]: The settings, keyed by setting name.

        Raises:
            ValueError: The device returned no settings object.
        """
        settings_data = self._get('/settings').get('settings')
        if not isinstance(settings_data, dict):
            raise ValueError(f"unexpected settings payload: {settings_data!r}")
        return settings_data

    def settings_set(self, settings: dict[str, Any]):
        """Merge the given keys into the current settings.

        Keys left out keep their current value, nested objects are merged key by key, and
        arrays and values are replaced. Protected API and MDM keys (``apiActive``, ``apiTLS``,
        ``apiIpFilter``, and ``apiIpWhitelist``) are skipped and listed
        in ``Result.reason``.

        Args:
            settings: One or more keys from the settings object, eg. ``{'url': 'https://example.com'}``.
                See ``settings_get()`` for the available keys.

        Returns:
            Result: The result of the operation. ``reason`` lists any skipped protected keys.

        Raises:
            BadRequestError: A value has the wrong type. The message names the key.
            ConflictError: The settings are managed by MDM.
        """
        return Result.from_dict(self._post('/settings', json=settings))

    def settings_clear(self):
        """Reset all settings to their defaults.

        Warning: the defaults disable the API, so the device stops responding to API calls
        afterwards until the API is enabled again in the Kiosker app.

        Returns:
            Result: The result of the operation.

        Raises:
            ConflictError: The settings are managed by MDM.
        """
        return Result.from_dict(self._delete('/settings'))

    #Printer
    def printer_default_set(self, printer: Printer):
        """Set the default printer used for silent printing.

        Args:
            printer: The printer. Both ``name`` and ``url`` are required. Use ``printers_list()``
                to find available printers.

        Returns:
            Result: The result of the operation.

        Raises:
            BadRequestError: ``name`` or ``url`` is missing or invalid.
        """
        return Result.from_dict(self._post('/printer/default', json=printer.to_dict()))

    def printer_default_get(self):
        """Get the default printer.

        Returns:
            Printer: The default printer. ``name`` and ``url`` are ``None`` if no printer is set.
        """
        printer_data = self._get('/printer/default').get('printer')
        return Printer.from_dict(printer_data)

    def printers_list(self):
        """Discover AirPrint printers on the local network.

        Discovery runs on the device for about 5 seconds before the call returns.

        Returns:
            list[Printer]: The printers found, possibly empty.
        """
        printer_data = self._get('/printer/list', timeout=max(self.timeout, PRINTER_DISCOVERY_TIMEOUT)).get('printers') or []
        return [Printer.from_dict(p) for p in printer_data]

    # Client certificates
    @staticmethod
    def _certificate_reference(id: str | None, fingerprint: str | None) -> dict[str, str]:
        if id is None and fingerprint is None:
            raise ValueError("id or fingerprint is required")
        reference = {}
        if id is not None:
            reference['id'] = id
        if fingerprint is not None:
            reference['fingerprint'] = fingerprint
        return reference

    def client_certificates_list(self) -> list[Certificate]:
        """List the client certificates used for mutual TLS when browsing.

        Only certificates added on the device or through the API are listed, not ones provided
        by MDM. The certificate data and password are never returned.

        Returns:
            list[Certificate]: The certificates with id, fingerprint, hosts, and metadata.
        """
        certificate_data = self._get('/client_certificate').get('clientCertificates') or []
        return [Certificate.from_dict(c) for c in certificate_data]

    def client_certificate_add(self, base64: str, password: str, hosts: list[str] | None = None):
        """Add a PKCS#12 (.p12) client certificate.

        Only one default certificate is allowed, and a host can only belong to one certificate.

        Args:
            base64: The .p12 file contents, base64 encoded.
            password: The password protecting the .p12 data.
            hosts: Hosts the certificate is used for. Leave out (or empty) to make it the
                default certificate, used for hosts that don't match any other certificate.

        Returns:
            Result: The result of the operation.

        Raises:
            BadRequestError: The data or password is wrong, a host is already used, or a default
                certificate already exists.
            ConflictError: Client certificates are managed by MDM.
        """
        return Result.from_dict(self._post('/client_certificate', json={'base64': base64, 'password': password, 'hosts': hosts or []}))

    def client_certificate_delete(self, id: str | None = None, fingerprint: str | None = None):
        """Delete a client certificate.

        Args:
            id: The certificate id. Used if both id and fingerprint are given.
            fingerprint: The certificate's SHA-256 fingerprint, as lowercase hex.

        Returns:
            Result: The result of the operation.

        Raises:
            ValueError: Neither id nor fingerprint was given.
            NotFoundError: No certificate matches the id or fingerprint.
            ConflictError: Client certificates are managed by MDM.
        """
        return Result.from_dict(self._delete('/client_certificate', json=self._certificate_reference(id, fingerprint)))

    def client_certificate_set_hosts(self, hosts: list[str], id: str | None = None, fingerprint: str | None = None):
        """Replace the hosts a client certificate is used for.

        Args:
            hosts: The new hosts. An empty list makes it the default certificate.
            id: The certificate id. Used if both id and fingerprint are given.
            fingerprint: The certificate's SHA-256 fingerprint, as lowercase hex.

        Returns:
            Result: The result of the operation.

        Raises:
            ValueError: Neither id nor fingerprint was given.
            BadRequestError: A host is already used by another certificate, or a default
                certificate already exists.
            NotFoundError: No certificate matches the id or fingerprint.
            ConflictError: Client certificates are managed by MDM.
        """
        return Result.from_dict(self._post('/client_certificate/hosts', json={**self._certificate_reference(id, fingerprint), 'hosts': hosts}))
