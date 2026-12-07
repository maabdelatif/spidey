Spidey
==================================
A simple web crawler written in Python

============
Getting Started
===============

Dependencies are managed with [uv](https://docs.astral.sh/uv/). Install them (into a local `.venv`) with

```shell
uv sync
```

Run the script

```shell
uv run spidey.py
```

Or provide a url to crawl
```shell
uv run spidey.py https://bbc.co.uk
```

To run the tests
```shell
uv run pytest
```

To add or upgrade dependencies
```shell
uv add <package>        # runtime dependency
uv add --dev <package>  # dev/test dependency
uv lock --upgrade       # upgrade everything within constraints
```

Design
======

                                    ┌──────────────────────────────────────────┐
                                    │                                          │
                                    │                urls queue                │
                                    │                                          │
                                    └──┬──────────────────────────────────▲────┘
                                       │                                  │
                                       │get                               │put
                                       │                                  │
                            ┌──────────▼──────┐                    ┌──────┴───────────┐
                            │                 │                    │                  │
                            │                 │                    │                  │
                            │    crawler      │                    │    parser        │
                            │                 │                    │                  │
                            │                 │                    │                  │
                            └───────────┬─────┘                    └──────▲───────────┘
                                        │                                 │
                                        │put                              │get
                                        │                                 │
                                     ┌──▼─────────────────────────────────┴────┐
                                     │                                         │
                                     │              htmls queue                │
                                     │                                         │
                                     └─────────────────────────────────────────┘


- Separate workers for fetching (I/O bound) and parsing (CPU bound) for specific optimised workflows and separate scaling
- Non-blocking network/socket requests for concurrency (using `aiohttp`)
- Throttling concurrent requests to mitigate HTTP 429 Too Many Requests
- Exponential backoff and retry mechanism (using `backoff`)
- Use the same client session as the urls are in the same domain take advantage of connection pooling and keepalives

TODO
====

- Allow for the use of proxies or multiple IP bindings to work around IP blocking
- `visited` could grow unbounded for a huge web crawl which would eat up memory
- Limit catch to a class of `Exception` types as this is better practice
- Prevent following hyperlinks that resolve to binary files
- Crawl clickable links - requires sending JavaScript events
