"""Sites present in Jules-WinnfieldX/CyberDropDownloader but absent from CDL 10.18."""

from cyberdrop_dl.config.crawlers import KemonoConfig
from cyberdrop_dl.crawlers._chevereto import CheveretoCrawler
from cyberdrop_dl.crawlers.crawler import Crawler, URLConfig
from cyberdrop_dl.crawlers.kemono.api import KemonoAPI
from cyberdrop_dl.crawlers.kemono.kemono import KemonoBaseCrawler
from cyberdrop_dl.crawlers.kemono.models import PostModel
from cyberdrop_dl.network.http import HTTPConfig
from cyberdrop_dl.utils.errors import error_handling_wrapper
from cyberdrop_dl.url_objects import AbsoluteHttpURL as URL


class ImgKiwiCrawler(CheveretoCrawler):
    DOMAIN = "img.kiwi"
    PRIMARY_URL = URL("https://img.kiwi")
    FOLDER_DOMAIN = "Img.Kiwi"


class XBunkrCrawler(Crawler):
    DOMAIN = "xbunkr"
    PRIMARY_URL = URL("https://xbunkr.com")
    FOLDER_DOMAIN = "XBunkr"
    SUPPORTED_PATHS = {"Album": "/a/<album_id>", "Direct links": ""}

    @error_handling_wrapper
    async def fetch(self, item):
        if item.url.parts[1:2] != ("a",):
            return await self.direct_file(item)
        soup = await self.request_soup(item.url)
        item.setup_as_album(self.create_title(soup.select_one("h1#title").text))
        for url in self.iter_urls(soup, "a.image[href]", origin=item.url):
            await self.direct_file(item.create_child(url))


class ImageBanCrawler(Crawler):
    DOMAIN = "imageban"
    FOLDER_DOMAIN = "ImageBan"
    PRIMARY_URL = URL("https://imageban.ru")
    SUPPORTED_PATHS = {"Album": "/a/<id>", "Compilation": "/c/<id>",
                       "Image": "/show/...", "Direct links": ""}

    @error_handling_wrapper
    async def fetch(self, item):
        match item.url.parts[1:]:
            case ["a", *_]:
                async for page in self.web_pager(item.url, "a.page-link.next"):
                    if not item.folders:
                        title = page.title.get_text(strip=True).removeprefix("Просмотр альбома: ")
                        item.setup_as_album(self.create_title(title))
                    for child in self.iter_children(item, page, '.row.text-center a[href*="/show/"]'):
                        self.create_task(self.run(child))
                return
            case ["c", *_]:
                soup = await self.request_soup(item.url)
                item.setup_as_album(self.create_title(soup.select_one("blockquote").text))
                section, selector = soup.select("div.container-fluid")[-1], "img[src]"
            case ["show", *_]:
                section, selector = await self.request_soup(item.url), "img#img_main[src]"
            case _:
                return await self.direct_file(item)
        for link in self.iter_urls(section, selector, "src", item.url):
            await self.direct_file(item, link)


class CoomerAPI(KemonoAPI):
    CDN = URL("https://coomer.st")
    ENTRYPOINT = CDN / "api/v1"


class ArchiveAPI(KemonoAPI):
    CDN = URL("https://kemono.cr")
    ENTRYPOINT = CDN / "api/v1"


@HTTPConfig(rate_limit=(2, 1))
class ArchiveCrawler(KemonoBaseCrawler, is_abc=True):
    def __post_init__(self):
        self.api = self.api_type.from_crawler(self)

    async def __async_post_init__(self):
        # Resolve just the requested creator on demand via CreatorEndpoint.
        pass

    @property
    def __kemono_config__(self):
        return KemonoConfig()


class CoomerCrawler(ArchiveCrawler):
    DOMAIN = "coomer"
    PRIMARY_URL = CoomerAPI.CDN
    OLD_DOMAINS = ("coomer.su", "coomer.party")
    api_type = CoomerAPI


@URLConfig(ignore_fragment=False)
class KemonoCrawler(ArchiveCrawler):
    DOMAIN = "kemono"
    PRIMARY_URL = ArchiveAPI.CDN
    OLD_DOMAINS = ("kemono.su", "kemono.party")
    SUPPORTED_PATHS = ArchiveCrawler.SUPPORTED_PATHS | {"Channel": "/discord/server/<id>#<channel>"}
    api_type = ArchiveAPI

    @error_handling_wrapper
    async def fetch(self, item):
        if item.url.parts[1:3] != ("discord", "server") or not item.url.fragment.isdecimal():
            return await super().fetch(item)
        channel = item.url.fragment
        item.setup_as_album(self.create_title(channel))
        url = self.api.ENTRYPOINT / "discord/channel" / channel
        async for posts in self.api.pager(url, step_size=150):
            for post in posts:
                await self._post(item, PostModel.model_validate(post))
