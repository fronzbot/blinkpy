===========================================================================================================
blinkpy |Build Status| |Tests Status| |Coverage Status| |PyPi Version| |Codestyle|
===========================================================================================================

A Python library for the Blink Camera system (Python 3.10+).

Like the library? Consider buying me a cup of coffee!

`Buy me a Coffee! <https://buymeacoffee.com/kevinfronczak>`__

**Disclaimer:**
Published under the MIT license - see ``LICENSE`` for more details.

"Blink Wire-Free HS Home Monitoring & Alert Systems" is a trademark owned by Immedia Inc.; see
www.blinkforhome.com for more information. I am in no way affiliated with Blink, nor Immedia Inc.

Original protocol hacking by MattTW: https://github.com/MattTW/BlinkMonitorProtocol

API calls faster than 60 seconds are not recommended as they can overwhelm Blink's servers.
Please use this module responsibly.

Installation
============

.. code:: bash

    pip install blinkpy

Installing Development Version
------------------------------

Install directly from the ``dev`` branch:

.. code:: bash

    pip install git+https://github.com/fronzbot/blinkpy.git@dev

Or clone the repository locally (note that the default branch for development is ``dev``):

.. code:: bash

    git clone -b dev https://github.com/fronzbot/blinkpy.git
    cd blinkpy
    pip install .

If you'd like to contribute to this library, please read the
`contributing instructions <https://github.com/fronzbot/blinkpy/blob/dev/CONTRIBUTING.rst>`__.

Purpose
=======

This library was built with the intention of allowing easy communication with Blink camera systems,
specifically to support the
`Blink integration <https://www.home-assistant.io/integrations/blink/>`__ in
`Home Assistant <https://www.home-assistant.io/>`__.

Quick Start
===========

The simplest way to use this package from a terminal is to call ``await blink.start()``, which will
prompt for your Blink username and password and then log you in via OAuth 2.0 + PKCE. HTTP requests
are throttled internally using ``blink.refresh_rate``, which can be set at initialization and
defaults to 30 seconds.

When passing an ``aiohttp.ClientSession`` into ``Blink`` or ``Auth``, the caller is responsible for
closing that session (for example, using ``async with ClientSession() as session:``).

.. code:: python

    import asyncio
    from aiohttp import ClientSession
    from blinkpy.auth import BlinkTwoFARequiredError
    from blinkpy.blinkpy import Blink

    async def main():
        async with ClientSession() as session:
            blink = Blink(session=session)
            try:
                await blink.start()
            except BlinkTwoFARequiredError:
                await blink.prompt_2fa()
            return blink

    asyncio.run(main())

This flow prompts for your username and password. Once entered, you will likely need to send a 2FA
code to the Blink servers (sent to your email or phone). Enter the code at the prompt and
``blinkpy`` will finish setup.

Starting blink without a prompt
-------------------------------

In non-interactive environments (such as scripts or integrations), pass ``no_prompt=True`` and
supply your credentials dictionary directly to ``Auth``. Pass the same ``ClientSession`` to both
``Blink`` and ``Auth`` so no extra session is leaked.

When 2FA is required, catch ``BlinkTwoFARequiredError`` and complete verification with
``await blink.send_2fa_code(code)``, which verifies the code and completes post-verify setup
automatically:

.. code:: python

    import asyncio
    from aiohttp import ClientSession
    from blinkpy.auth import Auth, BlinkTwoFARequiredError
    from blinkpy.blinkpy import Blink

    async def main():
        async with ClientSession() as session:
            blink = Blink(session=session)
            auth = Auth(
                {"username": "<your username>", "password": "<your password>"},
                no_prompt=True,
                session=session,
            )
            blink.auth = auth
            try:
                await blink.start()
            except BlinkTwoFARequiredError:
                await blink.send_2fa_code("<your 2fa code>")
            return blink

    asyncio.run(main())

Supplying credentials from file
-------------------------------

Other use cases may involve loading credentials from a JSON file containing at least ``username``
and ``password``. The ``json_load`` helper in ``blinkpy.helpers.util`` can load this file
asynchronously:

.. code:: python

    import asyncio
    from aiohttp import ClientSession
    from blinkpy.auth import Auth, BlinkTwoFARequiredError
    from blinkpy.blinkpy import Blink
    from blinkpy.helpers.util import json_load

    async def main():
        async with ClientSession() as session:
            blink = Blink(session=session)
            auth = Auth(await json_load("<path/to/creds.json>"), session=session)
            blink.auth = auth
            try:
                await blink.start()
            except BlinkTwoFARequiredError:
                await blink.prompt_2fa()
            return blink

    asyncio.run(main())

Saving credentials
------------------

You can persist your credentials and tokens for future sessions:

.. code:: python

    await blink.save("<path/to/creds.json>")

Saved attributes include ``token``, ``refresh_token``, and ``hardware_id``. Persisting
``hardware_id`` across sessions avoids repeated 2FA prompts. For long-running applications or
integrations, you can also pass a zero-argument callable via ``Auth(..., callback=on_token_refresh)``
to be notified whenever tokens are refreshed so you can save the updated
``blink.auth.login_attributes`` immediately.

The saved attributes also include your password. To leave it out, create the handler with
``Auth(..., save_password=False)``.

Getting cameras
===============

Cameras are instantiated as ``BlinkCamera`` (or ``BlinkCameraMini`` / ``BlinkDoorbell``) objects
within a ``BlinkSyncModule`` instance. Sync modules are stored in ``blink.sync`` keyed by the sync
module name shown in the Blink app, and all cameras are aggregated in ``blink.cameras``.

.. code:: python

    for name, camera in blink.cameras.items():
        print(name)                # Name of the camera
        print(camera.attributes)   # Available attributes of the camera

The most recent images and videos are accessible as ``bytes`` objects from cache. These update on
``await blink.refresh()`` only when motion is detected or metadata changes. You can override this
with ``force=True``, but use it only for debugging since it bypasses internal refresh gating:

.. code:: python

    blink = Blink()                   # pass cache_video=False to skip automatic video clip caching
    camera = blink.cameras["SOME CAMERA NAME"]
    await blink.refresh(force=True)   # force a cache update - USE WITH CAUTION
    camera.image_from_cache           # bytes-like image object (jpg)
    camera.video_from_cache           # bytes-like video object (mp4, unless cache_video=False)

You can also snap a new thumbnail and save images or videos to disk:

.. code:: python

    camera = blink.cameras["SOME CAMERA NAME"]
    await camera.snap_picture()      # Take a new picture with the camera
    await blink.refresh()            # Get new information from server
    await camera.image_to_file("/local/path/for/image.jpg")
    await camera.video_to_file("/local/path/for/video.mp4")

Additional Camera Controls
--------------------------

``blinkpy`` exposes several additional camera actions and controls:

.. code:: python

    camera = blink.cameras["SOME CAMERA NAME"]

    # Trigger a new clip recording
    await camera.record()

    # Night vision / IR illuminator ("on", "off", or "auto")
    status = await camera.night_vision
    await camera.async_set_night_vision("auto")

    # Wired floodlight cameras (product_type == "superior")
    await camera.async_set_floodlight(True)
    print(camera.floodlight_enabled)

    # Save all recent clips using a filename pattern
    await camera.save_recent_clips(
        output_dir="/tmp",
        file_pattern="${created}_${name}.mp4",
    )

Video metadata and AI descriptions
----------------------------------

``Blink.get_videos_metadata()`` returns clip metadata including AI video descriptions in the ``ai_vd`` field (``full_description`` and ``short_description``) when available. By default, descriptions are returned in English; pass ``accept_language`` to ``Blink()`` or ``get_videos_metadata()`` to request another language:

.. code:: python

    blink = Blink(accept_language="de-DE,de;q=0.9")
    clips = await blink.get_videos_metadata(since="2026/12/01 00:00")
    for clip in clips:
        ai_desc = clip.get("ai_vd", {})
        print(ai_desc.get("short_description"), ai_desc.get("full_description"))

Arming Blink
============

Arm or disarm an entire sync module:

.. code:: python

    # Arm a sync module
    await blink.sync["SYNC MODULE NAME"].async_arm(True)

    # Disarm a sync module
    await blink.sync["SYNC MODULE NAME"].async_arm(False)

    # Print arm status of a sync module - perform a refresh first
    await blink.refresh()
    sync = blink.sync["SYNC MODULE NAME"]
    print(f"{sync.name} status: {sync.arm}")

Enable or disable motion detection for individual cameras:

.. code:: python

    camera = blink.cameras["SOME CAMERA NAME"]

    # Enable motion detection on a camera
    await camera.async_arm(True)

    # Disable motion detection on a camera
    await camera.async_arm(False)

    # Print motion detection status of a camera - perform a refresh first
    await blink.refresh()
    print(f"{camera.name} status: {camera.arm}")

Downloading Videos
==================

You can download videos from the Blink servers by specifying an output ``path``. Optional arguments
include:

- ``since``: how far back in time to retrieve videos (e.g., ``"2018/07/04 09:34"``).
- ``stop``: maximum number of pages to traverse (default: ``10``).
- ``camera``: a camera name string, a list of camera names, or ``"all"`` (default).
- ``delay``: seconds to wait between downloads (default: ``1``).
- ``filename_format``: optional callable ``(created_at, camera_name, path) -> str`` to customize
  output filenames.
- ``skip_watched``: skip videos already marked as watched (default: ``False``).
- ``debug``: log matching videos instead of downloading them (default: ``False``).

Example usage downloading all videos recorded since July 4th, 2018 at 9:34am to ``/home/blink``
with a 2-second delay between calls:

.. code:: python

    await blink.download_videos(
        "/home/blink",
        since="2018/07/04 09:34",
        delay=2,
        skip_watched=True,
    )

To inspect video metadata without downloading any files:

.. code:: python

    videos = await blink.get_videos_metadata(since="2018/07/04 09:34", stop=10)

LiveView / Livestreaming
========================

For cameras that return an ``immis://`` LiveView stream, ``blinkpy`` provides both direct
MPEG-TS iteration and a local TCP proxy mode.

Direct MPEG-TS Streaming
------------------------

Use the ``camera.liveview()`` async context manager to stream raw MPEG-TS chunks and automatically
clean up the session on exit:

.. code:: python

    camera = blink.cameras["SOME CAMERA NAME"]
    async with camera.liveview() as stream:
        async for chunk in stream.iter_mpegts():
            # Process raw MPEG-TS bytes
            ...

Local TCP Proxy Mode
--------------------

For external players or tools (such as ``ffmpeg``, VLC, or Home Assistant), start a local TCP
proxy server:

.. code:: python

    stream = await camera.init_livestream()
    await stream.start()
    print(stream.url)         # e.g. tcp://127.0.0.1:<port>
    print(stream.is_joinable) # True while clients can still connect
    await stream.feed()       # Authenticates and relays until stopped/closed
    stream.stop()

To inspect full session metadata (such as command ID, polling interval, or multi-client state)
without starting a stream, call ``await camera.get_liveview_info()``, which returns a
``LiveViewSessionInfo`` object. See `API.md <https://github.com/fronzbot/blinkpy/blob/dev/API.md>`__
for details on the IMMI protocol.

Sync Module Local Storage
=========================

How Blink Local Storage Works
-----------------------------

Since local storage is within a customer's residence, there are no guarantees for latency
and availability. As a result, the API seems to be built to deal with these conditions.

In general, the approach appears to be this: the Blink app has to query the sync
module for all information regarding the stored clips. On a click to view a clip, the app asks
for the full list of stored clips, finds the clip in question, uploads the clip to the
cloud, and then downloads the clip back from a cloud URL. Each interaction requires polling for
the response since networking conditions are uncertain. The app also caches recent clips and the
manifest.

Using Local Storage in Python
-----------------------------

Check whether local storage is active and inspect USB drive usage on a sync module:

.. code:: python

    sync = blink.sync["SYNC MODULE NAME"]
    if sync.local_storage:
        await sync.update_local_storage_status()
        print(sync.local_storage_used)  # Percentage used, if reported
        print(sync.local_storage_full)  # True if reported as full

Low-level USB management helpers are also available in ``blinkpy.api``:

- ``request_local_storage_delete_all(blink, network, sync_id)``
- ``request_local_storage_format(blink, network, sync_id)``
- ``request_local_storage_eject(blink, network, sync_id)``
- ``request_local_storage_mount(blink, network, sync_id)``

**Warning:** ``request_local_storage_delete_all`` and ``request_local_storage_format`` are
destructive and cannot be undone.

API steps
---------

1. Request the local storage manifest be created by the sync module.

   * POST **{base_url}/api/v1/accounts/{account_id}/networks/{network_id}/sync_modules/{sync_id}/local_storage/manifest/request**
   * Returns an ID that is used to get the manifest.

2. Retrieve the local storage manifest.

   * GET **{base_url}/api/v1/accounts/{account_id}/networks/{network_id}/sync_modules/{sync_id}/local_storage/manifest/request/{manifest_request_id}**
   * Returns full manifest.
   * Extract the manifest ID from the response.

3. Find a clip ID in the clips list from the manifest to retrieve, and request an upload.

   * POST **{base_url}/api/v1/accounts/{account_id}/networks/{network_id}/sync_modules/{sync_id}/local_storage/manifest/{manifest_id}/clip/request/{clip_id}**
   * When the response is returned, the upload has finished.

4. Download the clip using the same clip ID.

   * GET **{base_url}/api/v1/accounts/{account_id}/networks/{network_id}/sync_modules/{sync_id}/local_storage/manifest/{manifest_id}/clip/request/{clip_id}**

5. Delete a single clip.

   * POST **{base_url}/api/v1/accounts/{account_id}/networks/{network_id}/sync_modules/{sync_id}/local_storage/manifest/{manifest_id}/clip/delete/{clip_id}**

6. Delete every clip, or manage the USB drive itself.

   * DELETE **{base_url}/api/v1/accounts/{account_id}/networks/{network_id}/sync_modules/{sync_id}/local_storage**
     deletes every clip, including clips that are missing from the manifest
     (the Blink app's "Delete all" action).
   * POST **{base_url}/api/v1/accounts/{account_id}/networks/{network_id}/sync_modules/{sync_id}/local_storage/format**
     formats the drive. This is destructive and erases all data on it.
   * POST **{base_url}/api/v1/accounts/{account_id}/networks/{network_id}/sync_modules/{sync_id}/local_storage/eject**
     safely ejects the drive.
   * POST **{base_url}/api/v1/accounts/{account_id}/networks/{network_id}/sync_modules/{sync_id}/local_storage/mount**
     mounts the drive.

The routes in step 6 are not documented publicly. They were identified by
static analysis of the Blink Android app.

Documentation & Contributing
============================

- `API.md <https://github.com/fronzbot/blinkpy/blob/dev/API.md>`__ — Unofficial Blink API and
  LiveView protocol notes.
- `CHANGES.rst <https://github.com/fronzbot/blinkpy/blob/dev/CHANGES.rst>`__ — Release history.
- `CONTRIBUTING.rst <https://github.com/fronzbot/blinkpy/blob/dev/CONTRIBUTING.rst>`__ —
  Development setup and contribution guidelines.


.. |Build Status| image:: https://github.com/fronzbot/blinkpy/actions/workflows/build.yml/badge.svg
   :target: https://github.com/fronzbot/blinkpy/actions/workflows/build.yml
.. |Tests Status| image:: https://github.com/fronzbot/blinkpy/actions/workflows/tests.yml/badge.svg
   :target: https://github.com/fronzbot/blinkpy/actions/workflows/tests.yml
.. |Coverage Status| image:: https://codecov.io/gh/fronzbot/blinkpy/branch/dev/graph/badge.svg
   :target: https://codecov.io/gh/fronzbot/blinkpy
.. |PyPi Version| image:: https://img.shields.io/pypi/v/blinkpy.svg
   :target: https://pypi.python.org/pypi/blinkpy
.. |Codestyle| image:: https://img.shields.io/badge/code%20style-black-000000.svg
   :target: https://github.com/psf/black
