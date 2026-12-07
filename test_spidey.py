import asyncio
import aiohttp
import pytest
import pytest_asyncio
import spidey
from spidey import parser, crawler, allowed_subdomains


class MockResponse:
    def __init__(self, text, url, status):
        self._text = text
        self._url = url
        self.status = status

    async def text(self):
        return self._text

    async def url(self):
        return self._url

    async def __aexit__(self, exc_type, exc, tb):
        pass

    async def __aenter__(self):
        return self


@pytest_asyncio.fixture
async def urls():
    q = asyncio.Queue()
    await q.put("https://www.web.slinger")
    return q


@pytest_asyncio.fixture
async def htmls():
    q = asyncio.Queue()
    await q.put(
        (
            "https://peter.parker",
            '<html><a href="https://wall.crawler"/>'
            '<a src="https://www.eddie.brock"></a>'
            '<a href="https://www.web.head"></a>'
            '<a href="/relative/path"/>'
            '<a href="another/relative/path"/>'
            '<a href="../unexpected/path/"/>'
            '</html>',
        )
    )
    return q


@pytest_asyncio.fixture
async def response():
    return MockResponse(
        "<html>mocked response</html>", "https://fake.url", 200
    )


@pytest.mark.asyncio
async def test_parser(htmls):
    urls = asyncio.Queue()
    spidey.ALLOWED_DOMAINS = [
        "https://wall.crawler",
        "https://www.web.head",
        "https://peter.parker",
    ]
    # run parser to get html and put url
    task = asyncio.create_task(parser(htmls, urls))
    await asyncio.sleep(1)
    # has parser consumed the html
    assert htmls.empty() == True
    # has parser extracted the correct urls
    assert (await urls.get()) == "https://wall.crawler"
    assert (await urls.get()) == "https://www.web.head"
    assert (await urls.get()) == "https://peter.parker/relative/path"
    assert (await urls.get()) == "https://peter.parker/another/relative/path"
    assert (await urls.get()) == "https://peter.parker/unexpected/path/"
    task.cancel()


@pytest.mark.asyncio
async def test_crawler(urls, response, mocker):
    # mock aiohttp GET request
    mocker.patch("aiohttp.ClientSession.get", return_value=response)
    htmls = asyncio.Queue()
    # run crawler to fetch url and put html
    async with aiohttp.ClientSession() as client:
        task = asyncio.create_task(crawler(urls, htmls, client))
        await asyncio.sleep(1)
        # has crawler consumed the url
        assert urls.empty() == True
        # has crawler fetched the html body
        assert (await htmls.get())[1] == "<html>mocked response</html>"
        task.cancel()


def test_allowed_subdomains():
    assert allowed_subdomains("https://amazing.spiderman") == set(
        [
            "https://www.amazing.spiderman",
            "http://www.amazing.spiderman",
            "https://amazing.spiderman",
            "http://amazing.spiderman",
        ]
    )


# --- additional tests -------------------------------------------------------

from unittest.mock import AsyncMock


@pytest.fixture(autouse=True)
def reset_state(monkeypatch):
    """`visited` and `ALLOWED_DOMAINS` are module globals; isolate each test."""
    monkeypatch.setattr(spidey, "visited", set())
    monkeypatch.setattr(spidey, "ALLOWED_DOMAINS", set())


def drain(q: asyncio.Queue) -> list:
    items = []
    while not q.empty():
        items.append(q.get_nowait())
    return items


async def run_parser(pages, allowed):
    """Feed (url, body) pages through one parser worker; return emitted urls."""
    spidey.ALLOWED_DOMAINS = set(allowed)
    htmls, urls = asyncio.Queue(), asyncio.Queue()
    for page in pages:
        htmls.put_nowait(page)
    task = asyncio.create_task(parser(htmls, urls))
    await asyncio.wait_for(htmls.join(), timeout=2)
    task.cancel()
    return drain(urls)


def test_allowed_subdomains_strips_www():
    assert allowed_subdomains("http://www.amazing.spiderman") == {
        "https://www.amazing.spiderman",
        "http://www.amazing.spiderman",
        "https://amazing.spiderman",
        "http://amazing.spiderman",
    }


def test_allowed_subdomains_keeps_path():
    assert "https://www.daily.bugle/news" in allowed_subdomains(
        "https://daily.bugle/news"
    )


async def test_parser_ignores_other_domains_and_schemes():
    body = (
        '<a href="https://oscorp.com/labs"></a>'
        '<a href="mailto:mj@peter.parker"></a>'
        '<a href="ftp://peter.parker/file"></a>'
        '<a href="https://peter.parker/ok"></a>'
    )
    assert await run_parser(
        [("https://peter.parker", body)],
        allowed_subdomains("https://peter.parker"),
    ) == ["https://peter.parker/ok"]


async def test_parser_skips_already_visited_links():
    page = ("https://peter.parker", '<a href="/a"></a><a href="/a"></a>')
    # the same link twice on a page, and the same page parsed twice
    assert await run_parser(
        [page, page], allowed_subdomains("https://peter.parker")
    ) == ["https://peter.parker/a"]
    assert spidey.visited == {"https://peter.parker/a"}


async def test_parser_page_without_links_emits_nothing():
    assert await run_parser(
        [("https://peter.parker", "<html><p>no links</p></html>")],
        allowed_subdomains("https://peter.parker"),
    ) == []


async def test_parser_survives_errors(mocker):
    real = spidey.BeautifulSoup
    mocker.patch(
        "spidey.BeautifulSoup",
        side_effect=[ValueError("bad html"), real('<a href="/b"></a>', "html.parser")],
    )
    log = mocker.patch("spidey.logging.error")
    # the first page blows up, the worker must still process the second
    assert await run_parser(
        [("https://peter.parker", "x"), ("https://peter.parker", "y")],
        allowed_subdomains("https://peter.parker"),
    ) == ["https://peter.parker/b"]
    assert "Parser Error" in log.call_args_list[0].args[0]


async def test_crawler_survives_fetch_errors(mocker):
    mocker.patch(
        "spidey.fetch", side_effect=[RuntimeError("boom"), "<html>ok</html>"]
    )
    log = mocker.patch("spidey.logging.error")
    urls, htmls = asyncio.Queue(), asyncio.Queue()
    urls.put_nowait("https://peter.parker/broken")
    urls.put_nowait("https://peter.parker/fine")
    task = asyncio.create_task(crawler(urls, htmls, client=None))
    await asyncio.wait_for(urls.join(), timeout=2)
    task.cancel()
    assert drain(htmls) == [("https://peter.parker/fine", "<html>ok</html>")]
    assert "https://peter.parker/broken" in log.call_args.args[0]


class FlakyClient:
    """Fails with a ClientError `failures` times, then serves `text`."""

    def __init__(self, failures, text="<html>ok</html>"):
        self.failures = failures
        self.text = text
        self.calls = 0

    def get(self, url):
        self.calls += 1
        if self.calls <= self.failures:
            raise aiohttp.ClientConnectionError("connection reset")
        return MockResponse(self.text, url, 200)


@pytest.fixture
def no_backoff_sleep(mocker):
    # backoff awaits asyncio.sleep between retries; make that instant
    return mocker.patch("asyncio.sleep", new=AsyncMock())


async def test_fetch_retries_client_errors(no_backoff_sleep):
    client = FlakyClient(failures=2)
    assert await spidey.fetch("https://peter.parker", client) == "<html>ok</html>"
    assert client.calls == 3


async def test_fetch_gives_up_after_max_tries(no_backoff_sleep):
    client = FlakyClient(failures=100)
    with pytest.raises(aiohttp.ClientConnectionError):
        await spidey.fetch("https://peter.parker", client)
    assert client.calls == 6


async def test_fetch_does_not_retry_other_errors():
    client = mock_client = FlakyClient(failures=0)
    mock_client.get = lambda url: (_ for _ in ()).throw(ValueError("nope"))
    with pytest.raises(ValueError):
        await spidey.fetch("https://peter.parker", client)


SITE = {
    "https://peter.parker/": '<a href="/a"></a><a href="https://oscorp.com"></a>',
    "https://peter.parker/a": '<a href="/b"></a><a href="../c"></a>',
    "https://peter.parker/b": '<a href="/"></a><a href="/a"></a>',
    "https://peter.parker/c": "<p>dead end</p>",
}


async def crawl_site(mocker, warmup):
    """Run main() against SITE with fetch mocked; return the urls fetched."""
    fetched = []

    async def fake_fetch(url, client):
        fetched.append(url)
        return SITE[url]

    real_sleep = asyncio.sleep
    mocker.patch("spidey.fetch", side_effect=fake_fetch)
    # replace main's fixed 10s warm-up sleep
    mocker.patch("spidey.asyncio.sleep", new=lambda _: real_sleep(warmup))
    spidey.ALLOWED_DOMAINS = allowed_subdomains("https://peter.parker/")
    await asyncio.wait_for(spidey.main("https://peter.parker/"), timeout=5)
    return fetched


async def test_main_crawls_whole_site(mocker):
    fetched = await crawl_site(mocker, warmup=0.2)
    # every page fetched once (the seed again when /b links back to /),
    # and the external link is never followed
    assert sorted(fetched) == [
        "https://peter.parker/",
        "https://peter.parker/",
        "https://peter.parker/a",
        "https://peter.parker/b",
        "https://peter.parker/c",
    ]


@pytest.mark.xfail(
    strict=True,
    reason="main() relies on its fixed warm-up sleep; with no warm-up it joins "
    "the queues before any page is parsed and stops after the seed url",
)
async def test_main_does_not_depend_on_warmup_sleep(mocker):
    fetched = await crawl_site(mocker, warmup=0)
    assert len(fetched) == 5
