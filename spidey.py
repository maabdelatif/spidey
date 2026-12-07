#!/usr/bin/env python3
import aiohttp
import asyncio
import logging
import random
import urllib.parse
import sys
from bs4 import BeautifulSoup, SoupStrainer

logging.basicConfig(
    level=logging.ERROR,
    format="%(message)s",
    stream=sys.stdout,
)

ALLOWED_DOMAINS: set = set()
# Limit number of coroutines
CONCURRENT_REQUESTS_LIMIT = 10
POOL_SIZE = 8

visited = set()


def allowed_subdomains(url) -> set:
    """
    Calculate the allowed subdomains given a url
    for example, http://amazing.spiderman returns a set of
    {
      "https://www.amazing.spiderman",
      "http://www.amazing.spiderman",
      "https://amazing.spiderman",
      "http://amazing.spiderman", # we might not want to follow insecure pages
    }
    This prevents different protocols and links such as mailto:
    """
    allowed = set()

    netloc = urllib.parse.urlparse(url).netloc.replace("www.", "")
    allowed.add(
        urllib.parse.urlparse(url)
        ._replace(scheme="https", netloc=netloc)
        .geturl()
    )
    allowed.add(
        urllib.parse.urlparse(url)
        ._replace(scheme="http", netloc=netloc)
        .geturl()
    )
    allowed.add(
        urllib.parse.urlparse(url)
        ._replace(scheme="https", netloc=f"www.{netloc}")
        .geturl()
    )
    allowed.add(
        urllib.parse.urlparse(url)
        ._replace(scheme="http", netloc=f"www.{netloc}")
        .geturl()
    )
    return allowed


async def parser(htmls: asyncio.Queue, urls: asyncio.Queue) -> None:
    """
    Worker coroutine that spins waiting to consume from htmls and produce to urls
    """
    while True:
        url, body = await htmls.get()
        try:
            # get <a></a> tags
            anchors = list(
                BeautifulSoup(
                    body, "html.parser", parse_only=SoupStrainer("a")
                )
            )
            # get hyperlinks href=""
            links = [
                anchor["href"] for anchor in anchors if anchor.has_attr("href")
            ]
            logging.info((f"url={url}", f"links={links}"))

            for link in links:

                child = urllib.parse.urlparse(link)
                # special case of ../ path which throws aiohttp.client_exceptions.InvalidURL
                # https://github.com/aio-libs/aiohttp/blob/7514f220947ce078d4dd039cd0be49929b9976cc/aiohttp/client.py#L323
                if child.path.startswith("../"):
                    child = child._replace(path=child.path.replace("../", "/"))

                # special case of relative paths
                parent = urllib.parse.urlparse(url)
                if child.netloc == child.scheme == "":
                    link = child._replace(
                        scheme=parent.scheme, netloc=parent.netloc
                    ).geturl()

                if any(
                    [
                        # as the links should now begin with a protocol and FQDN
                        urllib.parse.unquote(link).startswith(subdomain)
                        for subdomain in ALLOWED_DOMAINS
                    ],
                ):
                    # prevent cyclic crawls
                    if link not in visited:
                        visited.add(link)
                        await urls.put(link)
        except Exception as e:
            # log exception and carry on as to not stall coroutine
            logging.error(f'Parser Error: "{str(e)}" for {body}')
        htmls.task_done()


async def fetch(url, client, max_tries: int = 6) -> str:
    """
    GET url, retrying on aiohttp.ClientError with exponential backoff
    (1s, 2s, 4s, ...) and full jitter, up to max_tries attempts
    """
    for attempt in range(max_tries):
        try:
            async with client.get(url) as response:
                return await response.text()
        except aiohttp.ClientError:
            if attempt == max_tries - 1:
                raise
            await asyncio.sleep(random.uniform(0, 2**attempt))
    raise AssertionError("unreachable")


async def crawler(
    urls: asyncio.Queue, htmls: asyncio.Queue, client: aiohttp.ClientSession
) -> None:
    """
    Worker coroutine that spins waiting to consume from urls and produce to htmls
    """
    while True:
        url = await urls.get()
        try:
            html = await fetch(url, client)
            await htmls.put((url, html))
        except Exception as e:
            # log exception and carry on as to not stall coroutine
            logging.error(f'Crawler Error: "{str(e)}" for {url}')
            # further down the line we could decide which class
            # of transient exceptions to place back in the queue
            # await urls.put(url)
        urls.task_done()


async def main(url: str) -> None:
    htmls: asyncio.Queue = asyncio.Queue()  # store html bodies
    urls: asyncio.Queue = asyncio.Queue()  # store crawled links
    # seeder url
    await urls.put(url)

    # use the same client session as the urls are in the same domain
    # take advantage of connection pooling and keepalives
    async with aiohttp.ClientSession() as client:
        # start pool of async functions
        crawlers = [
            asyncio.create_task(crawler(urls, htmls, client))
            for _ in range(CONCURRENT_REQUESTS_LIMIT)
        ]
        parsers = [
            asyncio.create_task(parser(htmls, urls)) for _ in range(POOL_SIZE)
        ]

        # this would cause a problem if the first url fetch takes more than 10s
        await asyncio.sleep(10)

        # wait for the queues to be gotten and processed
        await htmls.join()
        await urls.join()

        # cancel the crawlers and parsers, which are now idle
        for task in crawlers + parsers:
            task.cancel()


if __name__ == "__main__":
    url = "https://bbc.co.uk/" if len(sys.argv) == 1 else sys.argv[1]
    ALLOWED_DOMAINS = allowed_subdomains(url)
    asyncio.run(main(url=url))
