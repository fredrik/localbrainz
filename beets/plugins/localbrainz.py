"""beets plugin: let beets talk to a private MusicBrainz mirror at full speed.

beets (2.14) starts its HTTP requests at least 0.25 s apart, whatever
`musicbrainz.ratelimit` says: a fixed ceiling of four requests per second
that protects public servers and has no setting. Against your own mirror it
is the only thing left that slows an import down.

This plugin removes that spacing for requests to the server configured as
`musicbrainz.host`, and for nothing else:

- requests to any other host (cover art, lyrics, ...) keep beets' behaviour;
- when `musicbrainz.host` is musicbrainz.org, or any other server that is not
  on a private network, the plugin does nothing;
- `musicbrainz.ratelimit` still applies, so it has to be raised as well.

Configuration (~/.config/beets/config.yaml):

    pluginpath: /path/to/localbrainz/beets/plugins
    plugins: [musicbrainz, localbrainz]

    musicbrainz:
      host: 127.0.0.1:5000
      https: no
      ratelimit: 100        # requests per second beets may send; default 1

    localbrainz:
      min_interval: 0       # seconds between requests to the mirror
      allow_public_address: no   # yes if your own mirror has a public address

How it works: beets enforces the spacing in an HTTP adapter that takes the
interval as a constructor argument. The plugin mounts a second instance of
that adapter, with `min_interval` instead of 0.25 s, for URLs that start with
the mirror's address, on the session beets uses for MusicBrainz. It relies on
beets internals (beetsplug._utils.musicbrainz.MusicBrainzAPI and
beetsplug._utils.requests.RateLimitAdapter, as of beets 2.14.1). If a beets
version no longer has them in that shape, the plugin logs a warning and beets
runs at its normal speed. Run `beet -vv version` to see what it did.
"""

import ipaddress
import socket
from urllib.parse import urlsplit

from beets import plugins
from beets.plugins import BeetsPlugin

PUBLIC_DOMAIN = "musicbrainz.org"


def on_private_network(hostname):
    """True if every address `hostname` resolves to is one that cannot be
    reached from the internet: loopback, RFC 1918, link-local, CGNAT, ..."""
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(hostname, None)}
        return bool(addresses) and not any(
            ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses
        )
    except (OSError, ValueError):
        return False


class LocalBrainzPlugin(BeetsPlugin):
    def __init__(self):
        super().__init__()
        self.config.add({"min_interval": 0.0, "allow_public_address": False})
        # Once every plugin is loaded, so that their sessions can be found.
        self.register_listener("pluginload", self.loaded)

    def loaded(self):
        try:
            self.remove_spacing()
        except Exception as exc:  # beets internals changed, or a bad setting
            self._log.warning(
                "request spacing not changed, beets keeps its 4 requests per second ({}: {})",
                type(exc).__name__,
                exc,
            )

    def remove_spacing(self):
        from beetsplug._utils.musicbrainz import MusicBrainzAPI
        from beetsplug._utils.requests import RateLimitAdapter

        api = MusicBrainzAPI()  # reads musicbrainz.host exactly as beets does
        hostname = (urlsplit(api.api_host).hostname or "").rstrip(".")
        if hostname == PUBLIC_DOMAIN or hostname.endswith("." + PUBLIC_DOMAIN):
            self._log.debug("musicbrainz.host is the public server: nothing changed")
            return
        if not self.config["allow_public_address"].get(bool) and not on_private_network(hostname):
            self._log.warning(
                "{} is not on a private network: request spacing not changed "
                "(set localbrainz.allow_public_address: yes if it is your own server)",
                hostname,
            )
            return

        interval = max(0.0, float(self.config["min_interval"].as_number()))
        prefix = api.api_host + "/"
        # beets 2.14.1 shares one session between everything that talks to
        # MusicBrainz. Should the musicbrainz plugin ever get its own, take
        # that one as well.
        sessions = {id(api.session): api.session}
        for plugin in plugins.find_plugins():
            if plugin.name == "musicbrainz":
                sessions[id(plugin.mb_api.session)] = plugin.mb_api.session
        for session in sessions.values():
            stock = session.get_adapter(prefix)  # for its retry settings
            session.mount(prefix, RateLimitAdapter(rate_limit=interval, max_retries=stock.max_retries))
        self._log.debug(
            "requests to {} are now at least {} s apart instead of 0.25 s",
            prefix,
            interval,
        )
        if api.rate_limit < 4:
            self._log.warning(
                "musicbrainz.ratelimit still allows only {} requests per second; "
                "raise it (for example to 100) to gain anything",
                api.rate_limit,
            )
