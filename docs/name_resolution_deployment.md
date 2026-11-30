# Name resolution settings and server update

How the host application resolves object names on the light-curve discovery page, which `.env` keys control it, and what to do on the server after an update.

## Settings in `.env`

| Key | Values | Default | Effect |
| --- | --- | --- | --- |
| `NAME_RESOLVER` | `simbad`, `vsx` | `simbad` | Resolver used on the light-curve discovery page. |
| `SIMBAD_MIRROR` | `cds`, `harvard`, `idia` | `cds` | Simbad host. `idia` is `simbad.idia.ac.za`. Used only when the resolver is `simbad`. |

- A blank or missing key means the default.
- A value outside the list stops the app at start-up with an explicit error. There is no silent fallback.
- To switch back, change the value and restart the app.

## What each resolver gives

- **Simbad:** main identifier, position and the list of other identifiers. The search can take a TIC, KIC or other archive id from that list.
- **VSX (AAVSO):** the VSX name and the position only. It gives no other identifiers, so the search goes straight to the cone search around that position. Variable stars only. One request per search; do not loop over long lists (the server has bot protection).

## Scope

`NAME_RESOLVER` applies to the light-curve discovery page only. `tess_processor.py` and `tess_cache.py` still use Simbad directly. (The old Gaia id lookup in `ask_simbad.py` and `request_gaia.py` was unused and has been removed.)

## Why the `idia` mirror needs a setting

astroquery 0.4.11 accepts only the CDS and Harvard hosts for `Simbad.server`. `configure_simbad_server` in `skvo_veb/config.py` adds the selected host to astroquery's public `conf.servers_list` before assigning it.

## Updating the server

1. **Update `lc_discovery` as well as the host.** The host imports `lc_discovery.vsx` at start-up, even with `NAME_RESOLVER=simbad`; with an older `lc_discovery` the app will not start. Commit and push `lc_discovery`, then `git pull` in its folder on the server. If it was installed as `pip install -e ../lc_discovery`, the pull is enough; for a normal install, reinstall it.
2. **Check the `astroquery` version.** `requirements.txt` says `astroquery~=0.4.7`; the `idia` mirror was tested on 0.4.11. Check with `pip list | grep -i astroquery`. Do not change the pin without a reason.
3. **Edit `.env`:** add `SIMBAD_MIRROR=idia`. `NAME_RESOLVER=simbad` is optional, it is the default.
4. **Check outbound access.** The server must reach `simbad.idia.ac.za` over HTTPS:
   ```
   curl -sI https://simbad.idia.ac.za/simbad/sim-tap/capabilities
   ```
   It should answer `200`.
5. **Restart the app and the Celery worker.** Both read `.env` and the code at start-up. Use `deployment/restart-skvo-veb-2.sh`, and restart `celery-skvo-veb-2.service` if the discovery search runs there.

## Tests

`skvo_veb/tests/test_simbad_mirror.py` (mirror keys and registration in astroquery) and `skvo_veb/tests/test_name_resolver.py` (resolver switch and VSX mapping).
