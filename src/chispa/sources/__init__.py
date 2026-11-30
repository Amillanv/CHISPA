"""The sources: the one layer that gets data from outside.

Most modules of this folder are one external data source each: its requests, its raw files
and its parser. A source imports no different source. A new source is a new module here.
The other modules are fixed. `fetch.py` starts the fetch of one source for `chispa fetch`, and
`bucket.py` copies raw files to and from the public bucket. `live.py` is the live poller,
`polls.py` is its log, and `arrival.py` says when CHISPA could use a live row.
`weather_fetch.py` gets the weather that a live pass needs. `earthengine.py` is the client
that the sources in Google Earth Engine share.
"""
