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
